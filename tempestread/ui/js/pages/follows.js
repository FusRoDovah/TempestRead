// Followed online titles: the box on a title page, the Following page, and the checks for new chapters.

import { call } from '../api.js';
import { attempt, button, chip, cover, empty, h, icon, toast } from '../dom.js';
import { ago, plural } from '../format.js';
import { android, state } from '../state.js';
import { entryLine } from '../entry.js';
import { pictures } from '../sources/host.js';

const text = (value) => (value === null || value === undefined ? '' : String(value)).trim();
const KIND_NAMES = { manga: 'Manga', manhwa: 'Manhwa', manhua: 'Manhua', webtoon: 'Webtoon', lightnovel: 'Light novel' };
const CHECK_EVERY = 6 * 3600 * 1000;
let checking = null;

/** The chapter list as the follows service wants it. */
export const chapterList = (chapters) => chapters.map((c) => ({ url: text(c.url), name: text(c.name) }));

/** What a title page shows about following: the Follow button and, when followed, where the progress goes. */
export function followBox({ id, link, detail, name, website, chapters, follow, redraw, media = null }) {
  const follow_ = async () => {
    const made = await attempt(() => call('follow_title', { source_id: id, link, media_id: media, info: {
      name, cover_url: text(detail.imageUrl), website: website ?? '', genres: Array.isArray(detail.genre) ? detail.genre.map(text).filter(Boolean) : [] } }));
    if (!made) return;
    await call('follow_checked', { follow_id: made.id, chapters: chapterList(chapters) }).catch(() => null);
    toast(made.anilist_state === 'linked' ? `Following ${name} · linked to AniList` : `Following ${name}`);
    redraw();
  };
  const toggle = follow
    ? button('Following', async () => { await attempt(() => call('unfollow', { follow_id: follow.id })); toast(`No longer following ${name}`); redraw(); },
      { style: 'primary', symbol: 'notifications_active', title: 'Click to stop following' })
    : button('Follow', follow_, { symbol: 'notification_add' });
  return { toggle, panel: follow ? anilistPanel(follow, name, redraw) : null };
}

function anilistPanel(follow, name, redraw) {
  const box = h('section', { class: 'card stack' });
  const head = h('div', { class: 'row between' }, h('h3', {}, 'Progress'));
  box.append(head);
  const where = h('p', { class: 'small soft' });
  const progress = follow.last_number ? `Read up to chapter ${follow.last_number}` : 'Nothing read yet';
  const local = android() ? 'On this phone' : 'TempestTrack';
  const sendWatch = h('span', {}, android() ? 'The progress is kept on this phone.' : `TempestTrack gets this title as ${KIND_NAMES[follow.watch_kind] ?? 'Manga'}${state.app.settings.watch_sync ? '' : ' (switched off in Settings)'}.`);
  const results = h('div', {});
  const search = async (words) => {
    results.replaceChildren(h('div', { class: 'loading' }));
    const found = await attempt(() => call('follow_anilist_search', { follow_id: follow.id, text: words }));
    results.replaceChildren(found?.length ? h('div', { class: 'candidates' }, found.map(candidate)) : h('p', { class: 'small soft' }, 'No results.'));
  };
  const candidate = (c) => h('button', { type: 'button', class: 'card link candidate', onclick: async () => {
    if (await attempt(() => call('follow_link', { follow_id: follow.id, media_id: c.id }))) { toast(`Linked to ${c.title}`); redraw(); }
  } }, c.cover ? h('img', { src: c.cover, alt: '', referrerpolicy: 'no-referrer' }) : h('span', { class: 'cover w11' }),
    h('span', { class: 'stack', style: 'gap: 2px; min-width: 0' }, h('strong', { class: 'small' }, c.title),
      h('span', { class: 'mono faint' }, [c.format, c.year, c.chapters && `${c.chapters} ch.`, c.status].filter(Boolean).join(' · '))));
  const input = h('input', { class: 'field grow', value: name, 'aria-label': 'Search AniList' });
  input.addEventListener('keydown', (event) => { if (event.key === 'Enter') search(input.value); });
  const searchRow = h('div', { class: 'row' }, input, button('Search', () => search(input.value), { symbol: 'search' }));
  const away = button('Not on AniList', async () => { if (await attempt(() => call('follow_unlink', { follow_id: follow.id, never: true }))) redraw(); }, { style: 'small ghost' });
  if (!state.app.anilist) {
    head.append(h('span', { class: 'tag' }, local));
    where.append(`${progress}. `, sendWatch, ' Connect AniList in Settings to send it there instead.');
    box.append(where);
  } else if (follow.anilist_state === 'linked') {
    head.append(h('span', { class: 'tag good' }, 'AniList'));
    where.append(`${progress}. Linked to `, h('strong', {}, follow.anilist_title ?? '?'), '; finished chapters go to AniList, never lower than it has.');
    box.append(where, entryLine(follow.anilist_id, follow.anilist_title ?? name, { follow: follow.id }, redraw), h('div', { class: 'row wrap' },
      button('Change', () => { box.append(searchRow, results); search(name); }, { style: 'small ghost' }),
      button('Unlink', async () => { if (await attempt(() => call('follow_unlink', { follow_id: follow.id, never: true }))) redraw(); }, { style: 'small ghost danger' })));
  } else if (follow.anilist_state === 'unsure') {
    head.append(h('span', { class: 'tag warm' }, 'Choose'));
    where.append(`${progress}. AniList has no clear match. Pick the right entry, or keep the title away from AniList.`);
    box.append(where, searchRow, results, h('div', { class: 'row' }, away));
    results.append(h('div', { class: 'candidates' }, (follow.anilist_candidates ?? []).map(candidate)));
  } else if (follow.anilist_state === 'missing' || follow.anilist_state === 'off') {
    head.append(h('span', { class: 'tag' }, local));
    where.append(`${progress}. ${follow.anilist_state === 'missing' ? 'AniList does not know this title. ' : ''}`, sendWatch);
    box.append(where, h('div', { class: 'row wrap' },
      button('Search AniList…', () => { box.append(searchRow, results); search(name); }, { style: 'small ghost' }),
      follow.anilist_state === 'off' && button('Find automatically', async () => { if (await attempt(() => call('follow_match', { follow_id: follow.id }))) redraw(); }, { style: 'small ghost' })));
  } else {
    head.append(h('span', { class: 'tag' }, 'Not linked'));
    where.append(`${progress}. AniList is asked for this title when it can be reached.`);
    box.append(where, h('div', { class: 'row wrap' },
      button('Find now', async () => { if (await attempt(() => call('follow_match', { follow_id: follow.id }))) redraw(); }, { style: 'small' }),
      button('Search…', () => { box.append(searchRow, results); search(name); }, { style: 'small ghost' })));
  }
  return box;
}

/** Ask the sources of followed titles for their chapters. Runs one title after another; quiet unless asked. */
export function checkFollows({ loud = false } = {}) {
  checking ??= (async () => {
    const { sourceDetail } = await import('./browse.js');
    const { follows } = await call('follows');
    let found = 0;
    let failed = 0;
    for (const follow of follows) {
      try {
        const detail = await sourceDetail(follow.source_id, follow.link, true);
        const done = await call('follow_checked', { follow_id: follow.id, chapters: chapterList(detail.chapters),
          info: { name: text(detail.name), cover_url: text(detail.imageUrl), genres: Array.isArray(detail.genre) ? detail.genre.map(text) : [] } });
        found += done.new;
      } catch {
        failed++;
      }
    }
    localStorage.setItem('follows.checked', String(Date.now()));
    if (found) toast(`${plural(found, 'new chapter')} in followed titles`, { action: 'Show', run: () => { location.hash = '#/following'; } });
    else if (loud) toast(failed ? `Checked · ${plural(failed, 'title')} could not be reached` : 'No new chapters');
    return found;
  })().finally(() => { checking = null; });
  return checking;
}

/** Check now and then while TempestRead runs, if the setting allows it. */
export function watchFollows() {
  const tick = () => {
    if (!state.app.settings.follow_check) return;
    const last = Number(localStorage.getItem('follows.checked') || 0);
    if (Date.now() - last >= CHECK_EVERY) checkFollows().catch(() => {});
  };
  setTimeout(tick, 60 * 1000);
  setInterval(tick, 15 * 60 * 1000);
  // Android stops the clock while another app is in front
  document.addEventListener('visibilitychange', () => { if (!document.hidden && android()) setTimeout(tick, 5000); });
}

function followTile(follow, picture) {
  const { titleHref, onlineHref } = followTile.links;
  const continueAt = follow.last_url;
  return h('div', { class: 'card line' },
    h('a', { href: titleHref(follow.source_id, follow.link), style: 'flex: none; width: 56px' }, cover(picture, follow.kind === 'novel' ? 'lightnovel' : 'manga', '')),
    h('a', { class: 'grow stack', style: 'gap: 3px; min-width: 0', href: titleHref(follow.source_id, follow.link) },
      h('strong', { class: 'clip' }, follow.name),
      h('span', { class: 'mono small soft clip' }, [KIND_NAMES[follow.watch_kind], follow.last_name ? `Last read: ${follow.last_name}` : 'Not started',
        follow.latest_name && `Latest: ${follow.latest_name}`].filter(Boolean).join(' · ')),
      h('span', { class: 'mono small faint' }, [follow.checked ? `checked ${ago(follow.checked)}` : 'not checked yet',
        { linked: 'AniList', missing: android() ? '' : 'TempestTrack', off: android() ? '' : 'TempestTrack', unsure: 'AniList: choose' }[follow.anilist_state]].filter(Boolean).join(' · '))),
    follow.unread > 0 && h('span', { class: 'tag good' }, `${follow.unread} new`),
    continueAt && h('a', { class: 'btn small', href: onlineHref(follow.source_id, follow.link, continueAt) }, icon('auto_stories'), 'Continue'));
}

/** The Following page: every followed title, those with new chapters first. */
export async function following(view) {
  const browse = await import('./browse.js');
  followTile.links = browse;
  let filter = view.query.get('show') ?? 'all';
  const draw = async () => {
    const data = await call('follows');
    if (!view.current()) return;
    const shown = data.follows.filter((f) => filter === 'all' || (filter === 'new' ? f.unread > 0 : f.watch_kind === filter));
    const kinds = [...new Set(data.follows.map((f) => f.watch_kind))];
    const covers = new Map();
    await Promise.all([...new Set(shown.map((f) => f.source_id))].map(async (source) => {
      const mine = shown.filter((f) => f.source_id === source && f.cover_url);
      const tokens = await pictures(source, mine.map((f) => f.cover_url)).catch(() => []);
      mine.forEach((f, i) => covers.set(f.id, tokens[i] ?? null));
    }));
    if (!view.current()) return;
    view.show(h('section', { class: 'stack loose' },
      h('div', { class: 'heading' }, h('h1', {}, `Following (${data.follows.length})`),
        h('div', { class: 'row wrap' },
          button(checking ? 'Checking…' : 'Check for new chapters', async () => { await checkFollows({ loud: true }); draw(); }, { symbol: 'sync', disabled: Boolean(checking) || !data.follows.length }),
          button('Browse', () => { location.hash = '#/browse'; }, { style: 'ghost', symbol: 'travel_explore' }))),
      data.follows.length > 0 && h('div', { class: 'row wrap' },
        chip('All', filter === 'all', () => { filter = 'all'; draw(); }),
        chip(`New (${data.follows.filter((f) => f.unread > 0).length})`, filter === 'new', () => { filter = 'new'; draw(); }),
        kinds.length > 1 && kinds.map((k) => chip(KIND_NAMES[k] ?? k, filter === k, () => { filter = k; draw(); }))),
      data.watch.installed && h('p', { class: 'small faint' }, data.watch.sync
        ? 'Titles that AniList does not know are added to TempestTrack with their progress.'
        : 'Sending titles to TempestTrack is switched off in Settings.'),
      shown.length ? h('div', { class: 'list' }, shown.map((f) => followTile(f, covers.get(f.id))))
        : empty('notifications', data.follows.length ? 'Nothing here.' : 'Follow titles on their page in Browse Online to see new chapters here.')));
  };
  await draw();
  return draw;
}

