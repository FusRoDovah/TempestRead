// Reading Overview: what is being read, what came in, notes and a few numbers.

import { call } from '../api.js';
import { bar, button, cover, h, icon } from '../dom.js';
import { KINDS, MARK_COLORS, MARK_ICONS, ago, duration, percent, plural, unitName } from '../format.js';
import { anilistBadge, emptyLibrary, readButton, readHref, seriesHref, tile, whereText } from '../parts.js';

function featured(card) {
  const item = card.resume;
  return h('article', { class: 'card featured' },
    cover(item.cover ?? card.cover, card.kind, 'w32'),
    h('div', { class: 'info' },
      h('div', { class: 'stack', style: 'gap: 4px' },
        h('div', { class: 'row between' }, h('span', { class: 'row' }, h('span', { class: 'tag' }, `${KINDS[card.kind].name} · ${item.format.toUpperCase()}`), anilistBadge(card)),
          h('span', { class: 'mono soft' }, `Opened ${ago(item.opened)}`)),
        h('h2', {}, card.count > 1 && unitName(item, true) ? `${card.title}, ${unitName(item, true)}` : item.title),
        h('p', { class: 'small soft' }, [card.author, card.count > 1 ? `${card.done} of ${card.count} read` : null].filter(Boolean).join(' · '))),
      h('div', { class: 'stack' },
        h('div', { class: 'row between mono' }, h('span', { class: 'soft' }, 'Progress: ', h('strong', { class: 'accent' }, percent(item.progress))),
          h('span', { class: 'violet' }, whereText(item))),
        bar(item.progress),
        h('div', { class: 'row' }, readButton(item, 'Continue Reading'),
          button('Details', () => { location.hash = seriesHref(card); })))));
}

function mini(card) {
  const item = card.resume;
  return h('article', { class: 'card mini' },
    h('div', { class: 'row grow' }, cover(item.cover ?? card.cover, card.kind, 'w11'),
      h('div', { class: 'grow' }, h('span', { class: 'mono accent upper' }, `${KINDS[card.kind].name} · ${item.format}`),
        h('h3', { class: 'clip' }, card.title), h('p', { class: 'mono soft' }, whereText(item)))),
    button(card.kind === 'manga' || card.kind === 'comic' ? 'Read Manga' : 'Resume', () => { location.hash = readHref(item); }, { style: 'small' }));
}

export async function home(view) {
  const data = await call('home');
  if (!view.current()) return null;
  if (!data.count) {
    view.show(h('section', {}, h('h1', {}, 'Reading Overview'), emptyLibrary()));
    return null;
  }
  const reading = data.reading.filter((card) => card.resume);
  const blocks = [];
  blocks.push(h('section', {},
    h('div', { class: 'heading' }, h('h1', {}, 'Currently Reading'), h('span', { class: 'mono accent upper' }, `${plural(reading.length, 'active title')}`)),
    reading.length
      ? h('div', { class: 'hero' }, featured(reading[0]), h('div', { class: 'stack loose' }, reading.slice(1, 4).map(mini)))
      : h('div', { class: 'notice' }, icon('info', 'accent'), 'Nothing is being read right now. Pick something from the library below.')));
  const followed = await call('follows').catch(() => ({ follows: [] }));
  const fresh = followed.follows.filter((f) => f.unread > 0);
  if (fresh.length) {
    blocks.push(h('section', {},
      h('div', { class: 'heading' }, h('h2', {}, 'New Chapters'), h('a', { class: 'btn ghost small', href: '#/following' }, 'Following', icon('chevron_right'))),
      h('div', { class: 'list' }, fresh.slice(0, 6).map((f) => h('a', { class: 'card link line', href: `#/browse/${f.source_id}/title?link=${encodeURIComponent(f.link)}` },
        icon('notifications_active', 'accent'), h('div', { class: 'grow' }, h('h3', {}, f.name),
          h('span', { class: 'small soft' }, [f.latest_name && `Latest: ${f.latest_name}`, f.last_name && `last read: ${f.last_name}`].filter(Boolean).join(' · '))),
        h('span', { class: 'tag good' }, `${f.unread} new`))))));
  }
  if (data.unsure.length) {
    blocks.push(h('section', {},
      h('div', { class: 'heading' }, h('h2', {}, 'AniList needs your choice'),
        h('span', { class: 'mono warm' }, 'These were not matched automatically')),
      h('div', { class: 'list' }, data.unsure.map((card) => h('a', { class: 'card link line', href: seriesHref(card) },
        cover(card.cover, card.kind, 'w11'), h('div', { class: 'grow' }, h('h3', {}, card.title),
          h('span', { class: 'small soft' }, `${KINDS[card.kind].name} · choose the right AniList entry`)), icon('chevron_right'))))));
  }
  blocks.push(h('section', {},
    h('div', { class: 'heading' }, h('h2', {}, 'Recently Added to Library'), h('a', { class: 'btn ghost small', href: '#/library?sort=added' }, 'All', icon('chevron_right'))),
    h('div', { class: 'grid' }, data.added.slice(0, 8).map((card) => tile({ ...card, entry: 'series' })))));
  const stats = data.stats;
  blocks.push(h('section', {}, h('div', { class: 'heading' }, h('h2', {}, 'Reading Statistics'), h('a', { class: 'btn ghost small', href: '#/stats' }, 'More', icon('chevron_right'))),
    h('div', { class: 'stats' },
      [['Entries', stats.series], ['Files', stats.items], ['Finished', stats.finished],
       ['Reading time', duration(stats.seconds)], ['Last 7 days', duration(stats.week)]].map(([label, value]) =>
        h('div', { class: 'card stat' }, h('span', { class: 'mono soft upper' }, label), h('div', { class: 'value' }, String(value)))))));
  if (data.marks.length) {
    blocks.push(h('section', {},
      h('div', { class: 'heading' }, h('h2', {}, 'Bookmarks & Notes'), h('a', { class: 'btn ghost small', href: '#/marks' }, 'All', icon('chevron_right'))),
      h('div', { class: 'list' }, data.marks.map((mark) => h('a', { class: 'card link line', href: `#/read/${mark.item_id}?mark=${mark.id}` },
        h('span', { style: mark.color ? `color: ${MARK_COLORS[mark.color]}` : '' }, icon(MARK_ICONS[mark.kind] ?? 'bookmark', mark.color ? '' : 'violet')),
        h('div', { class: 'grow' }, h('span', { class: 'mono soft' }, `${mark.item_title} · ${mark.label}`),
          mark.quote && h('p', { class: 'small', style: 'font-style: italic' }, `“${mark.quote}”`),
          mark.note && h('p', { class: 'small soft' }, mark.note)))))));
  }
  view.show(blocks);
  return () => home(view);
}

