// Browse: titles of an online source (popular, latest, search) and the page of one title with its chapters.
// Everything here comes from websites through extensions, so it is only ever shown as text.

import { call } from '../api.js';
import { attempt, button, chip, confirm, cover, empty, h, icon, iconButton, select, toast } from '../dom.js';
import { plural } from '../format.js';
import { pictures, run, sourceSetup, withHeaders } from '../sources/host.js';
import { changedCount, chooseFilters } from '../sources/filters.js';
import { chapterList, followBox } from './follows.js';
import { relatedBox } from '../related.js';
import { state } from '../state.js';
import { findHref } from './find.js';

const STATUS = ['Ongoing', 'Completed', 'On hiatus', 'Cancelled', 'Publishing finished', 'Unknown'];
const lists = new Map(); // what was shown last per source, mode and search, to come back to
const details = new Map();
const searches = new Map(); // first results per source and words, so coming back does not ask every website again
const listed = new Map(); // name and cover from the lists, for details that leave them out (as Mangayomi does)
let lastSource = null;
const filterSets = new Map(); // per source: { start, chosen } search filters

const text = (value) => (value === null || value === undefined ? '' : String(value)).trim();
/** media: the AniList entry the user looks for, linked when the title is followed. */
export const titleHref = (id, link, media = null) => `#/browse/${id}/title?link=${encodeURIComponent(link)}${media ? `&media=${media}` : ''}`;
export const onlineHref = (id, link, chapter) => `#/online/${id}?link=${encodeURIComponent(link)}&chapter=${encodeURIComponent(chapter)}`;

/** The details of a title with its chapters, asked once per visit. */
export async function sourceDetail(id, link, fresh = false) {
  const key = `${id}\n${link}`;
  if (fresh || !details.has(key)) {
    const asked = run(id, 'getDetail', link).then((found) => {
      if (!found || typeof found !== 'object') throw new Error('The source found nothing');
      found.chapters = Array.isArray(found.chapters) ? found.chapters.filter((c) => c && text(c.url)) : [];
      const known = listed.get(key);
      if (!text(found.name) && known) found.name = known.name;
      if (!text(found.imageUrl) && known) found.imageUrl = known.imageUrl;
      return found;
    });
    details.set(key, asked);
    asked.catch(() => details.delete(key));
  }
  return details.get(key);
}

async function coverAddresses(id, items) {
  const wanted = items.map((item) => text(item.imageUrl));
  const tokens = await pictures(id, wanted.map((url) => url || 'about:blank')).catch(() => []);
  items.forEach((item, i) => { item.picture = wanted[i] ? tokens[i] ?? null : null; });
}

function tile(id, kind, item, media = null) {
  return h('a', { class: 'card link tile', href: titleHref(id, text(item.link), media), title: text(item.name) },
    cover(item.picture, kind === 'novel' ? 'lightnovel' : 'manga'),
    h('h3', {}, text(item.name) || 'Untitled'));
}

/** Some websites find nothing when a name has an apostrophe or a colon in it. */
const plainWords = (words) => words.replace(/[^\p{L}\p{M}\p{N}]+/gu, ' ').trim();

/** The first results of a source as tiles (for the page of an AniList entry): the first of the names that finds something. */
export async function searchSource(source, names, media) {
  const tries = [...new Set(names.flatMap((name) => [name, plainWords(name)]))].filter(Boolean).slice(0, 5);
  const exact = new Set(names.map((name) => plainWords(name).toLowerCase()));
  const key = JSON.stringify([source.id, names]);
  if (searches.has(key)) return searches.get(key).map((item) => tile(source.id, source.kind, item, media));
  let items = [];
  for (const words of tries) {
    const found = await run(source.id, 'search', words, 1, []);
    items = (Array.isArray(found?.list) ? found.list : []).filter((item) => item && text(item.link));
    if (items.length) break;
  }
  const same = (item) => exact.has(plainWords(text(item.name)).toLowerCase());
  items = [...items.filter(same), ...items.filter((item) => !same(item))].slice(0, 12);
  await coverAddresses(source.id, items);
  for (const item of items) listed.set(`${source.id}\n${text(item.link)}`, { name: text(item.name), imageUrl: text(item.imageUrl) });
  if (items.length) searches.set(key, items);
  if (searches.size > 100) searches.delete(searches.keys().next().value);
  return items.map((item) => tile(source.id, source.kind, item, media));
}

function sourcePicker(installed, id, mode, query) {
  return select(installed.map((e) => [e.id, `${e.name} (${e.language.toUpperCase()})`]), id, (chosen) => {
    location.hash = `#/browse/${chosen}${mode !== 'popular' ? `?mode=${mode}${query ? `&q=${encodeURIComponent(query)}` : ''}` : ''}`;
  }, { 'aria-label': 'Source' });
}

async function listPage(view, installed, id) {
  const info = installed.find((e) => e.id === id);
  const query = text(view.query.get('q'));
  const set = filterSets.get(id);
  const filtered = view.query.has('filtered') && Boolean(set);
  const mode = query || filtered ? 'search' : view.query.get('mode') === 'latest' ? 'latest' : 'popular';
  const chosenFilters = filtered ? set.chosen : [];
  const key = `${id}\n${mode}\n${query}\n${filtered ? JSON.stringify(chosenFilters) : ''}`;
  const searchHref = (words, withFilters) => {
    const parts = new URLSearchParams();
    if (words) parts.set('q', words);
    if (withFilters) parts.set('filtered', '1');
    return `#/browse/${id}${parts.toString() ? `?${parts}` : ''}`;
  };
  const openFilters = async () => {
    let known = filterSets.get(id);
    if (!known) {
      const start = await attempt(() => run(id, 'getFilterList'));
      if (!Array.isArray(start)) return;
      if (!start.length) { toast(`${info.name} has no search filters`); return; }
      known = { start, chosen: structuredClone(start) };
      filterSets.set(id, known);
    }
    const chosen = await chooseFilters(`Search filters of ${info.name}`, known.chosen, known.start);
    if (!chosen) return;
    known.chosen = chosen;
    const changed = changedCount(chosen, known.start) > 0;
    const target = searchHref(search.value.trim(), changed);
    if (location.hash === target) listPage(view, installed, id); // the same address with other filters
    else location.hash = target;
  };
  const kept = lists.get(key) ?? { items: [], page: 0, more: true, failed: null };
  lists.set(key, kept);
  const grid = h('div', { class: 'grid' });
  const status = h('div', {});
  const search = h('input', { type: 'search', class: 'field', placeholder: `Search ${info.name}`, value: query, style: 'min-width: 240px' });
  search.addEventListener('keydown', (event) => {
    if (event.key === 'Enter') location.hash = searchHref(search.value.trim(), filtered);
  });
  let busy = false;
  const drawStatus = () => {
    status.replaceChildren(...[
      kept.failed ? h('div', { class: 'notice bad' }, icon('error', 'bad'), h('span', { class: 'grow' }, kept.failed), button('Try again', more, { style: 'small' }))
        : busy ? h('div', { class: 'loading' })
          : !kept.items.length ? empty('search_off', mode === 'search' ? (query ? `Nothing found for “${query}”.` : 'Nothing found with these filters.') : 'This source shows nothing here.')
            : kept.more ? h('div', { class: 'row', style: 'justify-content: center' }, button('Load more', more, { symbol: 'expand_more' })) : null].filter(Boolean));
  };
  async function more() {
    if (busy || !kept.more) return;
    busy = true;
    kept.failed = null;
    drawStatus();
    try {
      const page = kept.page + 1;
      const ask = () => run(id, 'search', kept.words ?? query, page, chosenFilters);
      let found = mode === 'search' ? await ask()
        : await run(id, mode === 'latest' ? 'getLatestUpdates' : 'getPopular', page);
      if (mode === 'search' && page === 1 && !found?.list?.length && plainWords(query) && plainWords(query) !== query) {
        kept.words = plainWords(query);
        found = await ask();
      }
      const items = Array.isArray(found?.list) ? found.list.filter((item) => item && text(item.link)) : [];
      await coverAddresses(id, items);
      const known = new Set(kept.items.map((item) => text(item.link)));
      const fresh = items.filter((item) => !known.has(text(item.link)));
      for (const item of fresh) listed.set(`${id}\n${text(item.link)}`, { name: text(item.name), imageUrl: text(item.imageUrl) });
      kept.items.push(...fresh);
      kept.page = page;
      kept.more = Boolean(found?.hasNextPage) && fresh.length > 0;
      if (view.current()) grid.append(...fresh.map((item) => tile(id, info.kind, item)));
    } catch (problem) {
      kept.failed = problem.message;
    }
    busy = false;
    if (view.current()) drawStatus();
  }
  grid.append(...kept.items.map((item) => tile(id, info.kind, item)));
  view.show(h('section', {},
    h('div', { class: 'heading' }, h('h1', {}, 'Browse'),
      h('div', { class: 'row wrap' }, sourcePicker(installed, id, mode, query),
        installed.length > 1 && button('All sources', () => { location.hash = findHref({ words: search.value.trim() }); }, { style: 'small', symbol: 'travel_explore', title: 'Look in all your sources at once' }),
        button('Options', () => { location.hash = '#/settings/sources'; }, { style: 'ghost small', symbol: 'tune' }))),
    h('div', { class: 'row wrap between browse-tools' },
      h('div', { class: 'row wrap' }, chip('Popular', mode === 'popular', () => { location.hash = `#/browse/${id}`; }),
        chip('Latest', mode === 'latest', () => { location.hash = `#/browse/${id}?mode=latest`; }),
        query && chip(`Search: “${query}” ✕`, true, () => { location.hash = searchHref('', filtered); }),
        filtered && chip(`Filters (${changedCount(chosenFilters, set.start)}) ✕`, true, () => { location.hash = searchHref(query, false); })),
      h('div', { class: 'row' }, h('label', { class: 'search' }, icon('search'), search),
        button(filtered ? `Filters · ${changedCount(chosenFilters, set.start)}` : 'Filters', openFilters, { style: filtered ? 'small' : 'ghost small', symbol: 'filter_list' }))),
    grid, status));
  drawStatus();
  if (!kept.page) more();
  return () => {}; // the library changed (a saved chapter arrived): nothing on this page depends on it
}

// --- One title ---

function readToggle(read, toggle, upToHere) {
  const element = iconButton(read ? 'check_circle' : 'radio_button_unchecked',
    read ? 'Mark as not read' : 'Mark as read (right click: this one and all before it)', toggle, `ghost small${read ? ' good' : ''}`);
  element.addEventListener('contextmenu', (event) => { event.preventDefault(); upToHere(); });
  return element;
}

const at0 = (follow) => (follow.last_name ? `Last read: ${follow.last_name}` : '');

let downloadTimer = 0;

async function savePages(id, detail, link, chapter) {
  const found = await run(id, 'getPageList', text(chapter.url));
  if (!Array.isArray(found) || !found.length) throw new Error(`${text(chapter.name)}: no pages found`);
  const pages = await withHeaders(id, found);
  return call('download_chapter', { source_id: id, chapter: { name: text(chapter.name), url: text(chapter.url) }, pages,
    series: { name: text(detail.name), author: text(detail.author), artist: text(detail.artist), description: text(detail.description),
              genre: Array.isArray(detail.genre) ? detail.genre.map(text).filter(Boolean) : [], link } });
}

function downloadsBox(id, title, view) {
  const box = h('div', { class: 'list' });
  const draw = async () => {
    clearTimeout(downloadTimer);
    if (!view.current()) return;
    const jobs = (await call('downloads').catch(() => [])).filter((job) => job.source === id && job.series === title);
    box.replaceChildren(...jobs.map((job) => h('div', { class: 'card line small download' },
      icon({ done: 'check_circle', failed: 'error', cancelled: 'block' }[job.state] ?? 'downloading', { done: 'good', failed: 'bad' }[job.state] ?? 'soft'),
      h('span', { class: 'grow clip' }, job.chapter),
      h('span', { class: `mono ${job.state === 'failed' ? 'bad' : 'soft'}` }, job.state === 'running' ? `${job.done} / ${job.total}`
        : job.state === 'failed' ? job.error : job.state.toUpperCase()),
      (job.state === 'waiting' || job.state === 'running') && button('Cancel', async () => { await attempt(() => call('cancel_download', { job_id: job.id })); draw(); }, { style: 'small ghost' }),
      (job.state === 'failed' || job.state === 'cancelled') && button('Retry', async () => { await attempt(() => call('retry_download', { job_id: job.id })); draw(); }, { style: 'small' }))));
    if (jobs.some((job) => job.state === 'waiting' || job.state === 'running')) downloadTimer = setTimeout(draw, 1000);
  };
  draw();
  return { box, draw };
}

async function titlePage(view, installed, id, link) {
  const info = installed.find((e) => e.id === id);
  view.show(h('div', { class: 'loading' }));
  let detail;
  try {
    detail = await sourceDetail(id, link);
  } catch (problem) {
    view.show(h('div', { class: 'notice bad' }, icon('error', 'bad'), h('span', { class: 'grow' }, problem.message),
      button('Try again', () => titlePage(view, installed, id, link), { style: 'small' })));
    return () => {};
  }
  if (!view.current()) return () => {};
  const setup = await sourceSetup(id);
  const manga = setup.kind === 'manga';
  const name = text(detail.name) || 'Untitled';
  const [picture] = text(detail.imageUrl) ? await pictures(id, [text(detail.imageUrl)]).catch(() => [null]) : [null];
  const chapters = detail.chapters;
  const downloads = downloadsBox(id, name.replace(/[<>:"/\\|?*\x00-\x1f]/g, ' ').replace(/\s+/g, ' ').trim().replace(/[. ]+$/, '').slice(0, 120) || 'Untitled', view);
  const save = async (list) => {
    let queued = 0;
    for (const chapter of list) {
      if (!view.current()) break;
      toast(`Preparing ${text(chapter.name)}…`, { time: 60000 });
      if (await attempt(() => savePages(id, detail, link, chapter))) queued++;
      downloads.draw();
    }
    if (queued) toast(`${plural(queued, 'chapter')} saving · they appear in the library when done`);
  };
  const website = (() => { try { return new URL(link, setup.entry?.baseUrl || undefined).href; } catch { return null; } })();
  let follow = await call('follow_get', { source_id: id, link }).catch(() => null);
  if (follow) follow = await call('follow_checked', { follow_id: follow.id, chapters: chapterList(chapters) }).catch(() => follow);
  if (!view.current()) return () => {};
  const readUrls = new Set(follow?.read ?? []);
  const again = () => titlePage(view, installed, id, link);
  const following = followBox({ id, link, detail, name, website, chapters, follow, redraw: again, media: Number(view.query.get('media')) || null });
  const markRead = async (list, read) => {
    if (await attempt(() => call('follow_mark', { follow_id: follow.id, chapters: chapterList(list), read }))) again();
  };
  const meta = [['Author', text(detail.author)], ['Artist', text(detail.artist)], ['Status', STATUS[detail.status] ?? ''], ['Source', info.name]]
    .filter(([, value]) => value);
  const dated = (chapter) => {
    const when = Number(chapter.dateUpload);
    return when > 0 ? new Date(when).toLocaleDateString() : '';
  };
  view.show(h('section', { class: 'stack loose' },
    h('div', { class: 'row' }, button('Back', () => history.back(), { style: 'ghost small', symbol: 'arrow_back' })),
    h('div', { class: 'details' },
      cover(picture, manga ? 'manga' : 'lightnovel', ''),
      h('div', { class: 'stack' },
        h('h1', {}, name),
        h('div', { class: 'meta' }, meta.map(([label, value]) => h('div', { class: 'stack', style: 'gap: 2px' },
          h('span', { class: 'mono soft upper small' }, label), h('span', {}, value)))),
        Array.isArray(detail.genre) && detail.genre.length > 0 && h('div', { class: 'row wrap' }, detail.genre.slice(0, 20).map((g) => h('span', { class: 'tag' }, text(g)))),
        text(detail.description) && h('p', { class: 'soft pre' }, text(detail.description)),
        h('div', { class: 'row wrap' },
          chapters.length > 0 && (follow?.last_url && chapters.some((c) => text(c.url) === follow.last_url)
            ? button('Continue', () => {
              const at = chapters.findIndex((c) => text(c.url) === follow.last_url);
              location.hash = onlineHref(id, link, text(chapters[at > 0 ? at - 1 : 0].url));
            }, { style: 'primary', symbol: 'auto_stories', title: at0(follow) })
            : button('Start reading', () => { location.hash = onlineHref(id, link, text(chapters.at(-1).url)); }, { style: 'primary', symbol: 'auto_stories' })),
          following.toggle,
          manga && chapters.length > 0 && button('Save all', async () => {
            if (await confirm('Save all chapters', `${plural(chapters.length, 'chapter')} of “${name}” are saved as CBZ files and added to the library.`, 'Save all', false)) {
              save([...chapters].reverse());
            }
          }, { symbol: 'download' }),
          website && button('Website', () => attempt(() => call('open_link', { url: website })), { style: 'ghost', symbol: 'open_in_new' }),
          button('Refresh', async () => { await attempt(() => sourceDetail(id, link, true)); titlePage(view, installed, id, link); }, { style: 'ghost', symbol: 'refresh' })))),
    following.panel,
    state.app.anilist && follow?.anilist_state === 'linked' && relatedBox(follow.anilist_id),
    downloads.box,
    h('div', { class: 'row between' }, h('h2', {}, `${plural(chapters.length, 'chapter')}`),
      follow && follow.unread > 0 && h('span', { class: 'tag good' }, `${follow.unread} new`)),
    chapters.length ? h('div', { class: 'list' }, chapters.map((chapter, index) => h('div', { class: `card line chapter${readUrls.has(text(chapter.url)) ? ' read' : ''}` },
      follow && readToggle(readUrls.has(text(chapter.url)), () => markRead([chapter], !readUrls.has(text(chapter.url))),
        () => markRead(chapters.slice(index), true)),
      h('a', { class: 'grow stack', style: 'gap: 2px; min-width: 0', href: onlineHref(id, link, text(chapter.url)) },
        h('strong', { class: 'clip' }, text(chapter.name) || 'Chapter'),
        h('span', { class: 'mono soft small' }, [dated(chapter), text(chapter.scanlator)].filter(Boolean).join(' · ') || ' ')),
      manga && button('Save', () => save([chapter]), { style: 'small ghost', symbol: 'download' }),
      h('a', { class: 'btn small', href: onlineHref(id, link, text(chapter.url)) }, icon('auto_stories'), 'Read'))))
      : empty('menu_book', 'This title has no chapters.')));
  return downloads.draw; // a saved chapter arrived: only the list of downloads changes
}

export async function browse(view) {
  const info = await call('sources');
  const installed = info.installed.filter((e) => info.adult || !e.adult);
  if (!installed.length) {
    view.show(h('section', {}, h('div', { class: 'heading' }, h('h1', {}, 'Browse')),
      empty('travel_explore', 'No online sources yet. Add a Mangayomi repository and install extensions in the settings.',
        button('Online Sources', () => { location.hash = '#/settings/sources'; }, { style: 'primary', symbol: 'settings' }))));
    return () => {};
  }
  const wanted = view.parts[0] ?? lastSource;
  const id = installed.some((e) => e.id === wanted) ? wanted : installed[0].id;
  lastSource = id;
  // Pages of sources keep what they show when the library changes; redrawing them would ask the website again.
  if (view.parts[1] === 'title' && view.query.get('link')) return titlePage(view, installed, id, view.query.get('link'));
  return listPage(view, installed, id);
}
