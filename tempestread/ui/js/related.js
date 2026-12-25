// “Related Titles” on the page of a title that is linked to AniList.

import { call } from './api.js';
import { attempt, button, h } from './dom.js';
import { findHref } from './pages/find.js';
import { titleHref } from './pages/browse.js';

const SHOWN = 8;
const KINDS = { manga: 'Manga', manhwa: 'Manhwa', manhua: 'Manhua', lightnovel: 'Light Novel', anime: 'Anime' };
const words = (name) => name.replaceAll('_', ' ').toLowerCase().replace(/^./, (letter) => letter.toUpperCase());

/** Titles that are here open here, others are looked for in the online sources. Anime only opens on AniList. */
function open(other) {
  if (other.series) location.hash = `#/series/${other.series}`;
  else if (other.follow) location.hash = titleHref(other.follow.source_id, other.follow.link);
  else if (other.kind === 'anime') attempt(() => call('open_link', { url: other.url }));
  else location.hash = findHref({ words: other.title, media: other.id, kind: other.kind === 'lightnovel' ? 'novel' : 'manga' });
}

const tile = (other) => h('button', { type: 'button', class: 'card link candidate', onclick: () => open(other),
  title: other.series || other.follow ? 'Open' : other.kind === 'anime' ? 'Open on AniList' : 'Look in your sources' },
  other.cover ? h('img', { src: other.cover, alt: '', loading: 'lazy', referrerpolicy: 'no-referrer' }) : h('span', { class: 'cover w11' }),
  h('span', { class: 'stack', style: 'gap: 2px; min-width: 0' }, h('span', { class: 'mono accent' }, words(other.relation)), h('strong', { class: 'small' }, other.title),
    h('span', { class: 'mono faint' }, [KINDS[other.kind], other.year].filter(Boolean).join(' · ')),
    other.series ? h('span', { class: 'mono good' }, 'In your library') : other.follow ? h('span', { class: 'mono good' }, 'Following') : null));

/** Stays empty until something was found. */
export function relatedBox(mediaId) {
  const box = h('section', { hidden: true });
  const draw = (found, all) => {
    const list = all ? found : found.slice(0, SHOWN);
    box.replaceChildren(h('div', { class: 'heading' }, h('h2', {}, `Related Titles (${found.length})`),
      list.length < found.length ? button('Show all', () => draw(found, true), { style: 'small ghost' }) : ''),
    h('div', { class: 'candidates' }, list.map(tile)));
    box.hidden = false;
  };
  call('anilist_related', { media_id: mediaId }).then((found) => { if (found.length) draw(found, false); }, () => {}); // without internet: nothing to show
  return box;
}
