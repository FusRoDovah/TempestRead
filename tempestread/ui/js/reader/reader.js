// The reader around both engines: opening, the frame, time spent, saving progress and finished volumes.

import { call } from '../api.js';
import { attempt, button, h, icon, iconButton, toast } from '../dom.js';
import { unitName } from '../format.js';
import { loadLibrary, state } from '../state.js';
import { epubReader } from './epub.js';
import { comicReader } from './comic.js';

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
    box.replaceChildren(h('div', { class: 'empty' }, icon('error', 'huge'), h('p', {}, problem.message),
      button('Back', () => history.back(), { symbol: 'arrow_back' })));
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
  const shell = {
    box, data, report, leave, touch: time.touch,
    top: (...controls) => h('div', { class: 'r-top' },
      iconButton('arrow_back', 'Back to the series', leave, 'ghost'),
      h('div', { class: 'where' }, h('div', { class: 'title' }, data.series.title),
        h('div', { class: 'mono soft where-detail' }, unitName(data.item) || data.item.title)),
      ...controls,
      data.previous && iconButton('skip_previous', `Previous: ${data.previous.title}`, () => { location.hash = `#/read/${data.previous.id}`; }, 'ghost'),
      data.next && iconButton('skip_next', `Next: ${data.next.title}`, () => { location.hash = `#/read/${data.next.id}`; }, 'ghost'),
      iconButton('fullscreen', 'Hide the controls (F)', () => box.classList.toggle('immersive'), 'ghost')),
  };
  const engine = data.type === 'epub' ? epubReader(shell) : comicReader(shell);
  const hidden = () => { if (document.hidden) save(); };
  document.addEventListener('visibilitychange', hidden);
  const keys = (event) => {
    if (event.target.closest?.('input, textarea, select, dialog')) return;
    time.touch();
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
  session = {
    itemId,
    keys,
    close: async () => {
      removeEventListener('keydown', keys);
      removeEventListener('resize', resized);
      document.removeEventListener('visibilitychange', hidden);
      await save();
      engine.close?.();
    },
  };
  const mark = new URLSearchParams(location.hash.split('?')[1]).get('mark');
  const start = data.marks.find((m) => m.id === mark)?.position ?? data.item.position;
  await engine.start(start);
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
