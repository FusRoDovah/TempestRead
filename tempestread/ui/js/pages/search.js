// One search for everything local: library entries, single files, collections, and bookmarks, notes and highlights.

import { call } from '../api.js';
import { button, chip, cover, empty, h, icon } from '../dom.js';
import { KINDS, MARK_COLORS, MARK_ICONS, MARK_KINDS, plural, unitName } from '../format.js';
import { tile } from '../parts.js';
import { state } from '../state.js';
import { findHref } from './find.js';

const TYPES = [['all', 'Everything'], ['lightnovel', 'Light Novels'], ['manga', 'Manga & Comics'], ['book', 'Books']];
const SHOWN = 18;

/** Lower case without accents, so “Shōnen” finds “shonen”. */
export const fold = (text) => String(text ?? '').normalize('NFD').replace(/\p{Diacritic}/gu, '').toLowerCase();
const matches = (words, ...fields) => { const all = fold(fields.join(' ')); return words.every((w) => all.includes(w)); };
const ofType = (kind, type) => type === 'all' || kind === type || (type === 'manga' && kind === 'comic');

function section(title, count, body, more = null) {
  return h('section', {}, h('div', { class: 'heading' }, h('h2', {}, `${title} (${count})`), more), body);
}

export async function search(view) {
  const draw = async () => {
    const query = (view.query.get('q') ?? '').trim();
    const type = view.query.get('type') ?? 'all';
    const words = fold(query).split(/\s+/).filter(Boolean);
    const go = (changes) => {
      const next = new URLSearchParams(view.query);
      for (const [key, value] of Object.entries(changes)) { if (value) next.set(key, value); else next.delete(key); }
      location.hash = `#/search?${next}`;
    };
    const filters = h('div', { class: 'row wrap' }, TYPES.map(([key, label]) => chip(label, type === key, () => go({ type: key === 'all' ? null : key }))));
    if (!words.length) {
      view.show(h('section', {}, h('div', { class: 'heading' }, h('h1', {}, 'Search'), filters),
        empty('search', 'Search your library, collections, notes and highlights from the bar at the top.')));
      return;
    }
    const kindOf = new Map(state.library.map((card) => [card.id, card.kind]));
    const entries = state.library.filter((card) => ofType(card.kind, type)
      && matches(words, card.title, card.author, ...(card.tags ?? []), ...card.items.map((item) => item.title)));
    const shownIds = new Set(entries.filter((card) => matches(words, card.title, card.author, ...(card.tags ?? []))).map((card) => card.id));
    // files whose own title matches, when their series did not match by its name
    const files = state.library.filter((card) => ofType(card.kind, type) && !shownIds.has(card.id))
      .flatMap((card) => card.items.filter((item) => matches(words, item.title, item.author)).map((item) => ({ card, item })));
    const collections = state.collections.filter((c) => matches(words, c.name, c.description));
    const marks = (await call('search_marks', { text: query }).catch(() => []))
      .filter((mark) => ofType(kindOf.get(mark.series_id), type));
    if (!view.current()) return;
    const total = entries.length + files.length + collections.length + marks.length;
    const online = () => button('Look in your sources', () => {
      location.hash = findHref({ words: query, kind: { lightnovel: 'novel', manga: 'manga' }[type] });
    }, { symbol: 'travel_explore', style: total ? '' : 'primary' });
    view.show(h('section', { class: 'stack loose' },
      h('div', { class: 'heading' }, h('h1', {}, `Search: “${query}”`), filters),
      total > 0 && h('div', { class: 'row wrap between' }, h('p', { class: 'mono soft' }, `${plural(total, 'result')} in your library`), online()),
      !total && empty('search_off', 'Nothing in your library matches. Check the spelling, or search for fewer words.', online()),
      entries.length > 0 && section('Library', entries.length,
        h('div', { class: 'grid' }, entries.slice(0, SHOWN).map((card) => tile({ ...card, entry: 'series' }))),
        entries.length > SHOWN && h('a', { class: 'btn ghost small', href: `#/library?q=${encodeURIComponent(query)}${type !== 'all' ? `&kind=${type}` : ''}` }, 'All in the library', icon('chevron_right'))),
      files.length > 0 && section('Files', files.length, h('div', { class: 'list' }, files.slice(0, 40).map(({ card, item }) =>
        h('a', { class: 'card link line', href: `#/read/${item.id}` }, cover(item.cover ?? card.cover, card.kind, 'w11'),
          h('div', { class: 'grow stack', style: 'gap: 2px' }, h('strong', { class: 'clip' }, item.title),
            h('span', { class: 'small soft' }, [card.title, unitName(item, true), KINDS[card.kind]?.name].filter(Boolean).join(' · '))),
          icon('chevron_right'))))),
      collections.length > 0 && section('Collections', collections.length, h('div', { class: 'list' }, collections.map((c) =>
        h('a', { class: 'card link line', href: `#/collection/${c.id}` }, icon('collections_bookmark', 'big'),
          h('div', { class: 'grow stack', style: 'gap: 2px' }, h('strong', {}, c.name), h('span', { class: 'small soft' }, c.description || plural(c.count, 'entry', 'entries'))),
          icon('chevron_right'))))),
      marks.length > 0 && section('Bookmarks, Notes & Highlights', marks.length, h('div', { class: 'list' }, marks.map((mark) =>
        h('a', { class: 'card link line', href: `#/read/${mark.item_id}?mark=${mark.id}` },
          h('span', { style: mark.color ? `color: ${MARK_COLORS[mark.color]}` : '' }, icon(MARK_ICONS[mark.kind] ?? 'bookmark', mark.color ? '' : 'violet')),
          h('div', { class: 'grow stack', style: 'gap: 2px' }, h('span', { class: 'mono soft' }, `${MARK_KINDS[mark.kind]} · ${mark.item_title} · ${mark.label}`),
            mark.quote && h('p', { class: 'small', style: 'font-style: italic' }, `“${mark.quote}”`),
            mark.note && h('p', { class: 'small soft' }, mark.note))))),
        marks.length === 100 && h('span', { class: 'mono faint' }, 'the newest 100'))));
  };
  await draw();
  return draw;
}
