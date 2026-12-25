// Pieces several pages use: library tiles, AniList badges, entries by the grouping setting.

import { bar, button, cover, h, icon } from './dom.js';
import { FORMATS, KINDS, STATUSES, STATUS_STYLE, percent, unitName } from './format.js';
import { android, state } from './state.js';

/** The library as the user wants to see it: one entry per series, or one per file. */
export function entries(cards) {
  const grouped = state.app.settings.group_series;
  const out = [];
  for (const card of cards) {
    if (grouped && !card.split) {
      out.push({ ...card, entry: 'series' });
    } else {
      for (const item of card.items) {
        out.push({ ...card, entry: 'item', id: item.id, series_id: card.id, title: card.count > 1 && unitName(item, true)
          ? `${card.title}, ${unitName(item, true)}` : item.title, cover: item.cover ?? card.cover, count: 1,
          done: item.status === 'finished' ? 1 : 0, progress: item.progress, opened: item.opened, state: item.status,
          resume: item, added: card.added, author: item.author || card.author });
      }
    }
  }
  return out;
}

export function anilistBadge(card) {
  if (card.anilist === 'linked') return h('span', { class: 'tag', title: 'Linked to AniList' }, 'AL');
  if (card.anilist === 'unsure') return h('span', { class: 'tag warm', title: 'AniList match needs your choice' }, 'AL ?');
  return null;
}

export const readHref = (item) => `#/read/${item.id}`;
export const seriesHref = (card) => `#/series/${card.entry === 'item' ? card.series_id : card.id}`;

export function tile(card) {
  const unit = KINDS[card.kind]?.unit ?? 'Vol.';
  const counter = card.entry === 'series' && card.count > 1
    ? `${card.done} / ${card.count} ${unit === 'Ch.' ? 'ch.' : 'vol.'}` : percent(card.progress);
  const pic = cover(card.cover, card.kind, '');
  pic.append(h('span', { class: 'badges' }, h('span', { class: 'tag' }, KINDS[card.kind]?.name ?? card.kind), anilistBadge(card)),
    card.missing ? h('span', { class: 'tag bad count' }, 'Missing') : card.entry === 'series' && card.count > 1 ? h('span', { class: 'tag violet count' }, String(card.count)) : '');
  return h('a', { class: 'card link tile', href: seriesHref(card), title: card.title }, pic,
    h('div', { class: 'stack', style: 'gap: 4px' },
      h('h3', {}, card.title),
      h('span', { class: 'small soft clip' }, card.author || ' '),
      h('div', { class: 'row between mono' }, h('span', { class: STATUS_STYLE[card.state] ?? 'soft' }, STATUSES[card.state] ?? card.state),
        h('span', { class: 'soft' }, counter)),
      bar(card.progress, 'thin')));
}

/** A short line about where the reader is in an item. */
export function whereText(item) {
  const unit = unitName(item, true);
  const parts = [];
  if (unit) parts.push(unit);
  parts.push(FORMATS[item.format] ?? item.format);
  parts.push(percent(item.progress));
  return parts.join(' · ');
}

export function readButton(item, label = null) {
  if (!item) return null;
  const text = label ?? (item.status === 'finished' ? 'Read again' : item.progress > 0 ? 'Continue' : 'Start reading');
  return button(text, () => { location.hash = readHref(item); }, { style: 'primary', symbol: 'auto_stories' });
}

export const emptyLibrary = () => h('div', { class: 'empty' }, icon('library_add', 'huge'),
  h('p', {}, `Your library is empty. Import EPUB and PDF files, comic archives (${android() ? 'CBZ' : 'CBZ, CBR, CB7'}) or folders of pictures.`),
  h('p', { class: 'small faint' }, android() ? 'TempestRead makes its own copies; your files stay as they are.' : 'Files stay where they are; TempestRead only remembers where they are.'));
