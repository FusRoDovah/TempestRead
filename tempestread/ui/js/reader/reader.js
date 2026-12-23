// The reader around both engines: opening, the frame, time spent, saving progress and finished volumes.

import { call } from '../api.js';
import { attempt, button, h, icon, iconButton, toast } from '../dom.js';
import { unitName } from '../format.js';
import { loadLibrary, state } from '../state.js';
import { epubReader } from './epub.js';
import { comicReader } from './comic.js';
import { novelReader } from './novel.js';
import { onlineHref, sourceDetail } from '../pages/browse.js';
import { pictures, run, sourceSetup } from '../sources/host.js';

const onlineDirection = new Map(); // direction chosen per online title, while TempestRead runs

const SAVE_AFTER = 1200;
const IDLE = 180_000; // no input for this long: the time does not count as reading

let session = null;

export const readerOpen = () => session !== null;

/** Counts reading time while the window is visible and the reader was used recently. */
function clock() {
  let counted = 0;
  let last = Date.now();
  let lastInput = Date.now();
  const tick = () => {
    const now = Date.now();
    if (!document.hidden && now - lastInput < IDLE) counted += now - last;
    last = now;
  };
  return {
    touch: () => { tick(); lastInput = Date.now(); },
    take: () => { tick(); const seconds = Math.floor(counted / 1000); counted -= seconds * 1000; return seconds; },
  };
}

export async function openReader(itemId) {
  if (session?.itemId === itemId) return;
  if (session) await closeReader();
  const box = document.getElementById('reader');
  box.hidden = false;
  box.className = '';
  box.replaceChildren(h('div', { class: 'loading' }));
  let data;
  try {
    data = await call('open_item', { item_id: itemId });
  } catch (problem) {
    failed(box, problem.message, () => history.back());
    session = { itemId, close: async () => {} };
    return;
  }
  const time = clock();
  let timer = 0;
  let latest = null;
  let finishedShown = false;
  const save = async (finished = false) => {
    clearTimeout(timer);
    if (!latest) return;
    const { position, progress } = latest;
    const result = await call('save_progress', { item_id: itemId, position, progress, seconds: time.take(), finished }).catch((problem) => {
      console.warn(problem);
      return null;
    });
    if (result?.finished && !finishedShown) {
      finishedShown = true;
      const linked = data.series.anilist === 'linked' && state.app.anilist && state.app.settings.anilist_push;
      const tracked = linked && (data.item.volume !== null || data.item.chapter !== null);
      const text = `${unitName(data.item) || data.item.title} finished${tracked ? ' · AniList will be updated' : ''}`;
      if (data.next) toast(text, { action: 'Next', run: () => { location.hash = `#/read/${data.next.id}`; }, time: 12000 });
      else toast(text);
    }
  };
  const report = (position, progress, finished = false) => {
    latest = { position, progress };
    time.touch();
    clearTimeout(timer);
    if (finished) save(true); else timer = setTimeout(() => save(), SAVE_AFTER);
  };
  const leave = () => { location.hash = `#/series/${data.series.id}`; };
  const engine = mount(box, data, { report, leave, touch: time.touch }, data.type === 'epub' ? epubReader : comicReader);
  const hidden = () => { if (document.hidden) save(); };
  document.addEventListener('visibilitychange', hidden);
  session = {
    itemId,
    close: async () => {
      document.removeEventListener('visibilitychange', hidden);
      engine.detach();
      await save();
      engine.close?.();
    },
  };
  const mark = new URLSearchParams(location.hash.split('?')[1]).get('mark');
  const start = data.marks.find((m) => m.id === mark)?.position ?? data.item.position;
  await engine.start(start);
}

/** The frame around an engine: top bar, keys, resizing. Returns the engine with detach(). */
function mount(box, data, { report, leave, touch }, make) {
  const go = (unit) => { location.hash = unit.href ?? `#/read/${unit.id}`; };
  const shell = {
    box, data, report, leave, touch, go,
    top: (...controls) => h('div', { class: 'r-top' },
      iconButton('arrow_back', data.online ? 'Back to the title' : 'Back to the series', leave, 'ghost'),
      h('div', { class: 'where' }, h('div', { class: 'title' }, data.series.title),
        h('div', { class: 'mono soft where-detail' }, unitName(data.item) || data.item.title)),
      ...controls,
      data.previous && iconButton('skip_previous', `Previous: ${data.previous.title}`, () => go(data.previous), 'ghost'),
      data.next && iconButton('skip_next', `Next: ${data.next.title}`, () => go(data.next), 'ghost'),
      iconButton('fullscreen', 'Hide the controls (F)', () => box.classList.toggle('immersive'), 'ghost')),
  };
  const engine = make(shell);
  const keys = (event) => {
    if (event.target.closest?.('input, textarea, select, dialog')) return;
    touch();
    if (event.key === 'Escape') {
      if (box.classList.contains('immersive')) box.classList.remove('immersive'); else leave();
    } else if (event.key === 'f' || event.key === 'F11') {
      event.preventDefault();
      box.classList.toggle('immersive');
    } else {
      engine.key(event);
    }
  };
  addEventListener('keydown', keys);
  const resized = () => engine.resize?.();
  addEventListener('resize', resized);
  engine.detach = () => {
    removeEventListener('keydown', keys);
    removeEventListener('resize', resized);
  };
  return engine;
}

function failed(box, text, back) {
  box.replaceChildren(h('div', { class: 'empty' }, icon('error', 'huge'), h('p', {}, text),
    button('Back', back, { symbol: 'arrow_back' })));
}

/** A chapter of an online source: pages through TempestRead's server, or the text of a novel. Nothing is saved. */
export async function openOnline(sourceId, link, chapterUrl) {
  const key = `online:${sourceId}:${link}:${chapterUrl}`;
  if (session?.itemId === key) return;
  if (session) await closeReader();
  const box = document.getElementById('reader');
  box.hidden = false;
  box.className = '';
  box.replaceChildren(h('div', { class: 'loading' }));
  const mine = { itemId: key, close: async () => {} };
  session = mine;
  const leave = () => { location.hash = `#/browse/${sourceId}/title?link=${encodeURIComponent(link)}`; };
  let data;
  let make;
  try {
    const [detail, setup] = await Promise.all([sourceDetail(sourceId, link), sourceSetup(sourceId)]);
    const chapters = detail.chapters;
    const at = chapters.findIndex((c) => String(c.url) === chapterUrl);
    const chapter = chapters[at] ?? { name: 'Chapter', url: chapterUrl };
    const unit = (c) => c && { title: String(c.name ?? 'Chapter'), href: onlineHref(sourceId, link, String(c.url)) };
    data = { online: true, item: { id: key, title: String(chapter.name ?? 'Chapter'), volume: null, chapter: null, format: 'online' },
             series: { id: null, title: String(detail.name ?? ''), kind: setup.kind === 'novel' ? 'lightnovel' : 'manga', direction: onlineDirection.get(`${sourceId}\n${link}`) ?? null },
             marks: [], toc: [], previous: at >= 0 ? unit(chapters[at + 1]) : null, next: at > 0 ? unit(chapters[at - 1]) : null,
             remember: (direction) => onlineDirection.set(`${sourceId}\n${link}`, direction) };
    if (setup.kind === 'novel') {
      data.html = String(await run(sourceId, 'getHtmlContent', data.item.title, chapterUrl) ?? '');
      make = novelReader;
    } else {
      const found = await run(sourceId, 'getPageList', chapterUrl);
      if (!Array.isArray(found) || !found.length) throw new Error('This chapter has no pages');
      data.pageUrls = await pictures(sourceId, found);
      data.pages = data.pageUrls.length;
      make = comicReader;
    }
  } catch (problem) {
    if (session === mine) failed(box, problem.message, leave);
    return;
  }
  if (session !== mine) return;
  // A chapter read to the end counts for a followed title (and from there for AniList or TempestWatch).
  let told = false;
  const report = (position, progress, finished = false) => {
    if (!finished || told) return;
    told = true;
    call('follow_read', { source_id: sourceId, link, chapter_url: chapterUrl, chapter_name: data.item.title }).catch(() => {});
  };
  const engine = mount(box, data, { report, leave, touch: () => {} }, make);
  mine.close = async () => { engine.detach(); engine.close?.(); };
  await engine.start(null);
}

export async function closeReader() {
  const current = session;
  session = null;
  const box = document.getElementById('reader');
  box.hidden = true;
  box.replaceChildren();
  document.body.classList.remove('reading');
  if (current) {
    await current.close();
    await attempt(loadLibrary);
  }
}
