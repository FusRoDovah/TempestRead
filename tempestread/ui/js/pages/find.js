// “Look in your sources”: one search in every installed online source, for any words or for a title of the AniList list.

import { call } from '../api.js';
import { button, chip, empty, h, icon } from '../dom.js';
import { searchSource } from './browse.js';

const KINDS = [['', 'All sources'], ['manga', 'Manga'], ['novel', 'Light Novels']];

/** media: the AniList entry the words belong to, linked when the title is followed. kind: manga or novel. */
export function findHref({ words = '', media = null, kind = '' }) {
  const query = new URLSearchParams();
  if (words) query.set('q', words);
  if (media) query.set('media', media);
  if (kind) query.set('kind', kind);
  return `#/find?${query}`;
}

export async function find(view) {
  const media = Number(view.query.get('media')) || null;
  const [info, found] = await Promise.all([call('sources'), media ? call('anilist_entry', { media_id: media }).catch(() => null) : null]);
  if (!view.current()) return null;
  const entry = found?.entry ?? null; // null as well for a linked series that is not on the list
  const start = (view.query.get('q') ?? entry?.title ?? '').trim();
  const back = button('Back', () => history.back(), { style: 'ghost small', symbol: 'arrow_back' });
  if (media && !entry && !start) { view.show(back, empty('search_off', 'This title is not on your list any more.')); return () => {}; }
  let kind = entry ? (entry.kind === 'lightnovel' ? 'novel' : 'manga') : view.query.get('kind') ?? '';
  const installed = info.installed.filter((e) => ['manga', 'novel'].includes(e.kind) && (info.adult || !e.adult));
  const results = h('div', { class: 'stack loose' });
  const input = h('input', { type: 'search', class: 'field', value: start, placeholder: 'Title of a manga or light novel', 'aria-label': 'Search the sources' });
  const kinds = h('div', { class: 'row wrap' });
  let turn = 0;
  const run = async () => {
    const words = input.value.trim();
    const mine = ++turn;
    const sources = installed.filter((e) => !kind || e.kind === kind);
    history.replaceState(null, '', findHref({ words, media, kind: entry ? '' : kind })); // so that Back comes back to this search
    if (!sources.length) {
      results.replaceChildren(empty('extension', kind === 'novel' ? 'No novel source is installed.' : kind ? 'No manga source is installed.' : 'No online source is installed.',
        button('Online Sources', () => { location.hash = '#/settings/sources'; }, { style: 'primary', symbol: 'settings' })));
      return;
    }
    if (!words) { results.replaceChildren(empty('travel_explore', `Type a title to look for it in ${sources.length === 1 ? sources[0].name : `all ${sources.length} sources`}.`)); return; }
    const boxes = sources.map((source) => {
      const list = h('div', { class: 'grid' });
      const note = h('div', { class: 'loading', style: 'margin: 12px auto' });
      const all = h('a', { class: 'btn ghost small', href: `#/browse/${source.id}?q=${encodeURIComponent(words)}` }, 'All results', icon('chevron_right'));
      const box = h('section', { class: 'stack' }, h('div', { class: 'heading' }, h('h2', {}, source.name), all), list, note);
      return { source, list, note, box };
    });
    results.replaceChildren(...boxes.map((b) => b.box));
    const waiting = [...boxes];
    const work = async () => { // three sources at a time
      while (waiting.length && mine === turn && view.current()) {
        const { source, list, note } = waiting.shift();
        try {
          const tiles = await searchSource(source, words === entry?.title ? entry.names : [words], media);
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
  const drawKinds = () => kinds.replaceChildren(...KINDS.map(([key, name]) => chip(name, kind === key, () => { kind = key; drawKinds(); run(); })));
  if (!entry && new Set(installed.map((e) => e.kind)).size > 1) drawKinds();
  input.addEventListener('keydown', (event) => { if (event.key === 'Enter') run(); });
  view.show(h('section', { class: 'stack loose' }, h('div', { class: 'row' }, back),
    h('div', { class: 'heading' }, h('h1', {}, entry ? `Find “${entry.title}”` : 'Look in your sources'), kinds),
    media && h('p', { class: 'soft small' }, 'Pick the title in one of your sources. When you follow it there, it is linked to this AniList entry.'),
    h('div', { class: 'row' }, h('label', { class: 'search grow' }, icon('search'), input), button('Search', run, { style: 'primary', symbol: 'search' })),
    entry?.names.length > 1 && h('div', { class: 'row wrap' }, entry.names.map((name) => chip(name, false, () => { input.value = name; run(); }))),
    results));
  if (!start) input.focus();
  run();
  return () => {}; // searching again would ask every website again
}
