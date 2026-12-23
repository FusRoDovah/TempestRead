// Library: every entry, filtered by kind and search, as series or as single files.

import { chip, h, select } from '../dom.js';
import { KINDS } from '../format.js';
import { emptyLibrary, entries, tile } from '../parts.js';
import { setSetting, state } from '../state.js';
import { fold } from './search.js';

const SORTS = [['opened', 'Sort: Last opened'], ['added', 'Sort: Recently added'], ['title', 'Sort: Title A–Z'], ['progress', 'Sort: Progress']];

function sorted(list, how) {
  const by = {
    opened: (a, b) => (b.opened ?? '').localeCompare(a.opened ?? '') || a.title.localeCompare(b.title),
    added: (a, b) => b.added.localeCompare(a.added),
    title: (a, b) => a.title.localeCompare(b.title, undefined, { numeric: true, sensitivity: 'base' }),
    progress: (a, b) => b.progress - a.progress,
  }[how];
  return [...list].sort(by);
}

export async function library(view) {
  const draw = () => {
    const settings = state.app.settings;
    const kind = view.query.get('kind');
    const text = (view.query.get('q') ?? '').trim();
    const words = fold(text).split(/\s+/).filter(Boolean);
    const sort = view.query.get('sort') ?? settings.library_sort;
    const status = view.query.get('status') ?? 'all';
    const tag = view.query.get('tag');
    const inCollection = state.collections.find((c) => c.id === view.query.get('collection'));
    let cards = state.library;
    if (inCollection) cards = cards.filter((c) => inCollection.series.includes(c.id));
    if (kind) cards = cards.filter((c) => c.kind === kind || (kind === 'manga' && c.kind === 'comic'));
    const tags = [...new Set(cards.flatMap((c) => c.tags ?? []))].sort((a, b) => a.localeCompare(b));
    if (tag) cards = cards.filter((c) => (c.tags ?? []).some((t) => t.toLowerCase() === tag.toLowerCase()));
    if (words.length) cards = cards.filter((c) => { const all = fold([c.title, c.author, ...(c.tags ?? []), ...c.items.map((i) => i.title)].join(' ')); return words.every((w) => all.includes(w)); });
    let list = entries(cards);
    if (status !== 'all') list = list.filter((c) => c.state === status);
    list = sorted(list, sort);
    const go = (changes) => {
      const query = new URLSearchParams(view.query);
      for (const [key, value] of Object.entries(changes)) { if (value) query.set(key, value); else query.delete(key); }
      location.hash = `#/library${query.toString() ? `?${query}` : ''}`;
    };
    const heading = kind ? (kind === 'manga' ? 'Manga, Comics & Webtoons' : KINDS[kind]?.plural ?? 'Library') : 'Unified Library';
    view.show(h('section', {},
      h('div', { class: 'heading' }, h('h1', {}, `${heading} (${list.length})`),
        h('div', { class: 'row wrap' },
          h('label', { class: 'row small soft', title: 'Show volumes of a series as one entry' },
            h('input', { type: 'checkbox', class: 'switch', checked: settings.group_series,
                         onchange: async (event) => { await setSetting('group_series', event.target.checked); draw(); } }), 'Group series'),
          state.collections.length > 0 && select([['', 'All collections'], ...state.collections.map((c) => [c.id, c.name])], inCollection?.id ?? '',
            (value) => go({ collection: value || null }), { 'aria-label': 'Collection' }),
          (tags.length > 0 || tag) && select([['', 'All genres'], ...(tag && !tags.includes(tag) ? [tag] : []).map((t) => [t, t]), ...tags.map((t) => [t, t])], tag ?? '',
            (value) => go({ tag: value || null }), { 'aria-label': 'Genre or tag' }),
          select(SORTS, sort, async (value) => { await setSetting('library_sort', value); go({ sort: null }); }))),
      h('div', { class: 'row wrap' },
        [['all', 'All'], ['reading', 'Reading'], ['unread', 'Unread'], ['finished', 'Finished'], ['on_hold', 'On Hold'], ['abandoned', 'Abandoned']]
          .map(([key, label]) => chip(label, status === key, () => go({ status: key === 'all' ? null : key }))),
        text && chip(`Search: “${view.query.get('q')}” ✕`, true, () => go({ q: null }))),
      state.library.length ? (list.length ? h('div', { class: 'grid' }, list.map(tile))
        : h('div', { class: 'empty' }, h('p', {}, 'Nothing matches these filters.'))) : emptyLibrary()));
  };
  draw();
  return draw;
}
