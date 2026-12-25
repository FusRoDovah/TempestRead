// The user's AniList list, and the search for one of its titles in the online sources.

import { call } from '../api.js';
import { attempt, bar, button, chip, cover, dialog, empty, h, icon, select, toast } from '../dom.js';
import { ago, plural } from '../format.js';
import { LIST, LIST_KINDS, LIST_STYLE, catchUp, editEntry, progressText, scoreText } from '../entry.js';
import { fold } from './search.js';
import { onlineHref, searchSource, titleHref } from './browse.js';

const SORTS = [['updated', 'Sort: Last changed'], ['title', 'Sort: Title A–Z'], ['score', 'Sort: Score'], ['progress', 'Sort: Progress']];
const PAGE = 120; // tiles drawn at once
const kept = { status: 'CURRENT', kind: '', sort: 'updated', words: '' }; // to come back to

const SORT = {
  updated: (a, b) => b.updated - a.updated,
  title: (a, b) => a.title.localeCompare(b.title, undefined, { numeric: true, sensitivity: 'base' }),
  score: (a, b) => b.score - a.score || SORT.title(a, b),
  progress: (a, b) => Math.max(b.progress, b.progress_volumes) - Math.max(a.progress, a.progress_volumes) || SORT.title(a, b),
};
const findHref = (entry) => `#/find?media=${entry.media_id}`;
const picture = (entry, style = '') => {
  const box = cover(entry.cover, entry.kind === 'lightnovel' ? 'lightnovel' : 'manga', style);
  box.querySelector('img')?.setAttribute('referrerpolicy', 'no-referrer');
  return box;
};
const part = (entry) => {
  const [now, total] = entry.kind === 'lightnovel' && entry.progress_volumes ? [entry.progress_volumes, entry.volumes] : [entry.progress, entry.chapters];
  return entry.status === 'COMPLETED' ? 1 : total ? now / total : 0;
};

function openEntry(entry, scores, reload) {
  const go = (href) => { location.hash = href; };
  dialog(entry.title, (close) => {
    const leave = (href) => () => { close(); go(href); };
    const { series, follow } = entry;
    const target = follow?.behind ? 'follow' : series?.behind ? 'series' : null;
    const facts = [LIST_KINDS[entry.kind], entry.year, entry.volumes && `${entry.volumes} vol.`, entry.chapters && `${entry.chapters} ch.`,
      entry.media_status && entry.media_status.replaceAll('_', ' ').toLowerCase()].filter(Boolean).join(' · ');
    return {
      content: [h('div', { class: 'row', style: 'align-items: flex-start; gap: 16px' }, picture(entry, 'w20'),
        h('div', { class: 'stack grow' }, entry.names.filter((n) => n !== entry.title).map((n) => h('span', { class: 'small soft' }, n)),
          h('span', { class: 'mono faint' }, facts),
          h('div', { class: 'row wrap' }, h('strong', { class: LIST_STYLE[entry.status] }, LIST[entry.status]), h('span', {}, progressText(entry)), h('span', {}, scoreText(entry.score, scores))),
          h('span', { class: 'small soft' }, follow ? 'You follow this title in Browse Online.' : series ? 'In your library.' : 'Not in TempestRead yet.'))),
      target && h('div', { class: 'notice' }, h('span', { class: 'grow small' }, target === 'follow' ? `AniList is at chapter ${entry.progress}, TempestRead at ${follow.last_number ?? 0}.`
        : `AniList counts ${plural(series.behind, 'file')} as read that ${series.behind === 1 ? 'is' : 'are'} not finished here.`),
        button('Mark as read', async () => { if (await catchUp(entry, target)) { close(); reload(); } }, { style: 'small' })),
      h('div', { class: 'row wrap' },
        follow?.last_url && button('Continue', leave(onlineHref(follow.source_id, follow.link, follow.last_url)), { style: 'primary', symbol: 'auto_stories' }),
        follow && button('Chapters', leave(titleHref(follow.source_id, follow.link)), { style: follow.last_url ? '' : 'primary', symbol: 'list' }),
        series && button('Library', leave(`#/series/${series.id}`), { style: follow ? '' : 'primary', symbol: 'local_library' }),
        !follow && button('Find in sources', leave(findHref(entry)), { style: series ? '' : 'primary', symbol: 'travel_explore' }),
        button('Status & score', () => { close(); editEntry(entry, scores, reload); }, { symbol: 'edit' }),
        entry.url && button('AniList', () => attempt(() => call('open_link', { url: entry.url })), { style: 'ghost', symbol: 'open_in_new' }))],
    };
  });
}

function entryTile(entry, scores, reload) {
  const pic = picture(entry);
  const behind = entry.follow?.behind || entry.series?.behind;
  pic.append(h('span', { class: 'badges' }, h('span', { class: 'tag' }, LIST_KINDS[entry.kind]),
    (entry.follow || entry.series) && h('span', { class: `tag ${behind ? 'warm' : 'good'}`, title: behind ? 'AniList is further than TempestRead' : 'In TempestRead' }, icon(behind ? 'sync_problem' : 'check', 'mini-icon'))));
  return h('button', { type: 'button', class: 'card link tile entry-tile', title: entry.title, onclick: () => openEntry(entry, scores, reload) },
    pic, h('h3', {}, entry.title),
    h('span', { class: 'row between mono' }, h('span', { class: 'soft' }, progressText(entry)), h('span', { class: 'warm' }, scoreText(entry.score, scores))),
    bar(part(entry), 'thin'));
}

export async function anilist(view) {
  const heading = (...more) => h('div', { class: 'heading' }, h('h1', {}, 'AniList'), h('div', { class: 'row wrap' }, more));
  let data = await call('anilist_list');
  if (!view.current()) return null;
  if (!data.user) {
    view.show(h('section', {}, heading(), empty('sync', 'Connect your AniList account to see your manga and light novel list here.',
      button('Connect AniList', () => { location.hash = '#/settings/anilist'; }, { style: 'primary', symbol: 'link' }))));
    return null;
  }
  let loading = false;
  let amount = PAGE;
  const chips = h('div', { class: 'row wrap' });
  const kinds = h('div', { class: 'row wrap' });
  const grid = h('div', { class: 'grid' });
  const below = h('div', {});
  const when = h('span', { class: 'mono small faint' });
  const again = button('Refresh', () => reload(true, true), { style: 'small', symbol: 'sync' });
  const search = h('input', { type: 'search', class: 'field', placeholder: 'Search your list', 'aria-label': 'Search your list', value: kept.words });
  search.addEventListener('input', () => { kept.words = search.value; amount = PAGE; draw(); });
  const set = (name, value) => { kept[name] = value; amount = PAGE; draw(); };
  const draw = () => {
    const words = fold(kept.words.trim()).split(/\s+/).filter(Boolean);
    const matching = data.entries.filter((e) => words.every((w) => fold(e.names.join(' ')).includes(w)));
    const present = Object.keys(LIST_KINDS).filter((k) => data.entries.some((e) => e.kind === k));
    if (kept.kind && !present.includes(kept.kind)) kept.kind = '';
    const ofKind = matching.filter((e) => !kept.kind || e.kind === kept.kind);
    chips.replaceChildren(...[['', 'All'], ...Object.entries(LIST)].map(([key, name]) => [key, name, ofKind.filter((e) => !key || e.status === key).length])
      .filter(([key, , count]) => count || !key || key === kept.status)
      .map(([key, name, count]) => chip(`${name} (${count})`, kept.status === key, () => set('status', key))));
    kinds.replaceChildren(...(present.length > 1 ? [['', 'All kinds'], ...present.map((k) => [k, LIST_KINDS[k]])].map(([key, name]) => chip(name, kept.kind === key, () => set('kind', key))) : []));
    const shown = ofKind.filter((e) => !kept.status || e.status === kept.status).sort(SORT[kept.sort]);
    grid.replaceChildren(...shown.slice(0, amount).map((e) => entryTile(e, data.scores, () => reload(false))));
    below.replaceChildren(...(shown.length > amount ? [h('div', { class: 'row', style: 'justify-content: center' }, button(`Show more (${shown.length - amount})`, () => { amount += PAGE; draw(); }, { symbol: 'expand_more' }))]
      : shown.length ? [] : [loading && !data.loaded ? h('div', { class: 'loading' }) : empty('search_off', data.entries.length ? 'Nothing here.' : 'Your AniList manga list is empty.')]));
  };
  const drawState = () => {
    again.disabled = loading;
    when.textContent = loading ? 'Loading from AniList…' : data.problem ? `${data.problem}${data.loaded ? ` Shown as of ${ago(data.loaded)}.` : ''}` : data.loaded ? `Updated ${ago(data.loaded)}` : '';
  };
  let last = '';
  const take = (next) => { // draw again only if something is different, so nothing jumps while you look
    data = next;
    const now = JSON.stringify([next.entries, next.scores]);
    if (now !== last || !next.entries.length) { last = now; draw(); }
    drawState();
  };
  const reload = async (ask = false, loud = false) => {
    if (ask) {
      if (loading) return;
      loading = true;
      drawState();
      if (!data.entries.length) draw();
      try {
        await call('anilist_refresh');
        if (loud) toast('Your list is up to date');
      } catch (problem) {
        if (loud) toast(problem.message, { failed: true });
      }
      loading = false;
    }
    const next = await call('anilist_list').catch(() => null);
    if (next && view.current()) take(next);
  };
  view.show(h('section', { class: 'stack loose' }, heading(when, again),
    h('div', { class: 'row wrap between browse-tools' }, chips,
      h('div', { class: 'row' }, h('label', { class: 'search' }, icon('search'), search), select(SORTS, kept.sort, (value) => set('sort', value), { 'aria-label': 'Sort' }))),
    kinds, grid, below));
  take(data);
  if (data.stale) reload(true);
  return () => reload(false);
}

/** One title of the list, searched in every installed source of its kind. */
export async function find(view) {
  const { entry } = await call('anilist_entry', { media_id: Number(view.query.get('media')) || 0 });
  if (!view.current()) return null;
  const back = button('Back', () => history.back(), { style: 'ghost small', symbol: 'arrow_back' });
  if (!entry) { view.show(back, empty('search_off', 'This title is not on your list any more.')); return () => {}; }
  const info = await call('sources');
  const kind = entry.kind === 'lightnovel' ? 'novel' : 'manga';
  const sources = info.installed.filter((e) => e.kind === kind && (info.adult || !e.adult));
  const results = h('div', { class: 'stack loose' });
  const input = h('input', { type: 'search', class: 'field', value: view.query.get('q') ?? entry.title, 'aria-label': 'Search the sources' });
  let turn = 0;
  const run = async () => {
    const words = input.value.trim();
    if (!words) return;
    const mine = ++turn;
    const boxes = sources.map((source) => {
      const list = h('div', { class: 'grid' });
      const note = h('div', { class: 'loading', style: 'margin: 12px auto' });
      const box = h('section', { class: 'stack' }, h('h2', {}, source.name), list, note);
      return { source, list, note, box };
    });
    results.replaceChildren(...boxes.map((b) => b.box));
    const waiting = [...boxes];
    const work = async () => { // three sources at a time
      while (waiting.length && mine === turn && view.current()) {
        const { source, list, note } = waiting.shift();
        try {
          const tiles = await searchSource(source, words === entry.title ? entry.names : [words], entry.media_id);
          if (mine !== turn) return;
          list.append(...tiles);
          note.replaceWith(tiles.length ? '' : h('p', { class: 'small soft' }, 'Nothing found.'));
        } catch (problem) {
          note.replaceWith(h('p', { class: 'small bad', title: problem.message }, `${source.name} could not be searched.`));
        }
      }
    };
    await Promise.all([work(), work(), work()]);
  };
  input.addEventListener('keydown', (event) => { if (event.key === 'Enter') run(); });
  view.show(h('section', { class: 'stack loose' }, h('div', { class: 'row' }, back),
    h('div', { class: 'heading' }, h('h1', {}, `Find “${entry.title}”`)),
    h('p', { class: 'soft small' }, 'Pick the title in one of your sources. When you follow it there, it is linked to this AniList entry.'),
    h('div', { class: 'row' }, h('label', { class: 'search grow' }, icon('search'), input), button('Search', run, { symbol: 'search' })),
    entry.names.length > 1 && h('div', { class: 'row wrap' }, entry.names.map((name) => chip(name, false, () => { input.value = name; run(); }))),
    sources.length ? results : empty('extension', kind === 'novel' ? 'No novel source is installed.' : 'No manga source is installed.',
      button('Online Sources', () => { location.hash = '#/settings/sources'; }, { style: 'primary', symbol: 'settings' }))));
  if (sources.length) run();
  return () => {}; // searching again would ask every website again
}
