// Frame of the application: navigation, pages by address, import, and news from the background.

import { call } from './api.js';
import { attempt, button, h, icon, menu, toast } from './dom.js';
import { plural } from './format.js';
import { paintTheme } from './tempest.js';
import { screen } from './phone.js';
import { android, state, loadLibrary } from './state.js';
import { home } from './pages/home.js';
import { library } from './pages/library.js';
import { series } from './pages/series.js';
import { marks } from './pages/marks.js';
import { collection, collections } from './pages/collections.js';
import { stats } from './pages/stats.js';
import { search } from './pages/search.js';
import { browse } from './pages/browse.js';
import { downloads } from './pages/downloads.js';
import { following, watchFollows } from './pages/follows.js';
import { anilist } from './pages/anilist.js';
import { find, findHref } from './pages/find.js';
import { settings } from './pages/settings.js';
import { openReader, openOnline, closeReader, readerOpen } from './reader/reader.js';

const PAGES = { home, library, series, marks, settings, collections, collection, stats, search, browse, downloads, following, anilist, find, more };
const header = document.getElementById('header');
const main = document.getElementById('main');
let turn = 0;
let refresh = null;

function navigation(active, kind) {
  const counts = { all: state.library.length };
  for (const card of state.library) counts[card.kind] = (counts[card.kind] ?? 0) + 1;
  const entries = [
    ['home', 'home', 'Reading Overview'],
    ['library', 'local_library', 'Library', counts.all],
    ['library?kind=lightnovel', 'auto_stories', 'Light Novels', counts.lightnovel ?? 0],
    ['library?kind=manga', 'view_carousel', 'Manga & Comics', (counts.manga ?? 0) + (counts.comic ?? 0)],
    ['library?kind=book', 'menu_book', 'Books', counts.book ?? 0],
    ['collections', 'collections_bookmark', 'Collections', state.collections.length],
    ['browse', 'travel_explore', 'Browse Online'],
    ['following', 'notifications', 'Following', state.app.follows_unread || undefined],
    ['anilist', 'checklist', 'AniList'],
    ['downloads', 'download', 'Downloads'],
    ['marks', 'bookmark', 'Bookmarks & Notes'],
    ['stats', 'monitoring', 'Statistics'],
    ['settings', 'settings', 'Settings'],
  ];
  const current = kind ? `library?kind=${kind === 'comic' ? 'manga' : kind}` : active === 'collection' ? 'collections' : active === 'find' ? (/[?&]media=/.test(location.hash) ? 'anilist' : 'browse') : active;
  document.getElementById('nav').replaceChildren(...entries.map(([page, symbol, name, amount]) =>
    h('a', { href: `#/${page}`, 'aria-current': page === current ? 'page' : null }, icon(symbol), h('span', {}, name),
      amount !== undefined && h('span', { class: 'mono' }, String(amount)))));
  // Phones: five tabs, the rest on the page "More"
  const tabs = [['home', 'home', 'Home'], ['library', 'local_library', 'Library'], ['browse', 'travel_explore', 'Browse'],
    ['following', 'notifications', 'Following', state.app.follows_unread || undefined], ['more', 'menu', 'More']];
  const tab = tabs.some(([page]) => page === active) ? active : active === 'series' ? 'library' : active === 'find' && !/[?&]media=/.test(location.hash) ? 'browse' : 'more';
  document.getElementById('tabs').replaceChildren(...tabs.map(([page, symbol, name, amount]) =>
    h('a', { href: `#/${page}`, 'aria-current': page === tab ? 'page' : null }, icon(symbol), h('span', {}, name),
      amount !== undefined && h('span', { class: 'mono' }, String(amount)))));
  const user = state.app.anilist;
  document.getElementById('state').replaceChildren(
    h('div', { class: 'mono' }, h('span', { class: 'soft' }, 'Library'), h('span', { class: 'good' }, 'LOCAL · OFFLINE READY')),
    h('div', { class: 'mono' }, h('span', { class: 'soft' }, 'AniList'),
      h('span', { class: user ? 'accent' : 'faint' }, user ? user.toUpperCase() : 'NOT CONNECTED')),
    h('span', { class: 'mono faint' }, `${plural(state.app.stats.items, 'file')} · ${plural(state.library.length, 'entry', 'entries')}`));
}

/** Phones: everything that has no tab. */
async function more(view) {
  const entries = [['anilist', 'checklist', 'AniList'], ['library?kind=lightnovel', 'auto_stories', 'Light Novels'], ['library?kind=manga', 'view_carousel', 'Manga & Comics'],
    ['library?kind=book', 'menu_book', 'Books'], ['collections', 'collections_bookmark', 'Collections'], ['downloads', 'download', 'Downloads'],
    ['marks', 'bookmark', 'Bookmarks & Notes'], ['stats', 'monitoring', 'Statistics'], ['settings/sources', 'extension', 'Online Sources'],
    ['settings', 'settings', 'Settings']];
  view.show(h('section', {}, h('h1', {}, 'More'),
    h('div', { class: 'more' }, entries.map(([page, symbol, name]) => h('a', { class: 'card link', href: `#/${page}` }, icon(symbol, 'accent big'), h('span', {}, name)))),
    h('p', { class: 'mono faint' }, `TempestRead ${state.app.version} · AniList: ${state.app.anilist ?? 'not connected'}`)));
}

function address() {
  const [path, query] = location.hash.replace(/^#\/?/, '').split('?');
  return [path.split('/').filter(Boolean).map(decodeURIComponent), new URLSearchParams(query)];
}

function searchBox(query) {
  const input = h('input', { type: 'search', class: 'field', placeholder: android() ? 'Search the library…' : 'Search books, manga, collections, notes and highlights…',
                             'aria-label': 'Search', value: query.get('q') ?? '' });
  input.addEventListener('keydown', (event) => {
    if (event.key === 'Enter') location.hash = `#/search?q=${encodeURIComponent(input.value.trim())}`;
  });
  // On a phone there is no room for this button; the search page and Browse have it, too.
  const sources = button('Look in your sources', () => { location.hash = findHref({ words: input.value.trim() }); },
    { style: 'phone-hide', symbol: 'travel_explore', title: 'Search all your online sources at once' });
  return [h('label', { class: 'search' }, icon('search'), input), sources];
}

function importButton() {
  const run = (what) => attempt(async () => watchImport(await call('choose_import', { what })));
  const trigger = button('Import', (event) => menu(event.currentTarget, [
    ['upload_file', android() ? 'Files (EPUB, PDF, TXT, CBZ)…' : 'Files (EPUB, PDF, TXT, CBZ, CBR, CB7)…', () => run('files')],
    ['create_new_folder', 'A folder…', () => run('folder')],
  ]), { style: 'primary', symbol: 'upload_file' });
  return trigger;
}

let importTimer = 0;
function watchImport(job) {
  clearTimeout(importTimer);
  if (!job) return;
  if (job.running) {
    if (job.total) toast(`Importing ${job.done} of ${job.total}…`, { time: 60000 });
    importTimer = setTimeout(async () => watchImport(await call('import_state')), 500);
    return;
  }
  if (job.error) { toast(job.error, { failed: true }); return; }
  const result = job.result;
  if (!result) return;
  const parts = [`${plural(result.added, 'file')} added`];
  if (result.series) parts.push(`${plural(result.series, 'new entry', 'new entries')}`);
  if (result.duplicates.length) parts.push(`${result.duplicates.length} duplicate${result.duplicates.length === 1 ? '' : 's'} skipped`);
  if (result.known) parts.push(`${result.known} already in the library`);
  if (result.failed.length) parts.push(`${result.failed.length} could not be read: ${result.failed.slice(0, 3).map((f) => f.name).join(', ')}`);
  toast(parts.join(' · '), { failed: result.failed.length > 0 && !result.added, time: 9000 });
}

export async function show() {
  const [parts, query] = address();
  if (parts[0] === 'read' && parts[1]) {
    document.body.classList.add('reading');
    await openReader(parts[1]);
    return;
  }
  if (parts[0] === 'online' && parts[1] && query.get('link') && query.get('chapter')) {
    document.body.classList.add('reading');
    await openOnline(parts[1], query.get('link'), query.get('chapter'));
    return;
  }
  if (readerOpen()) await closeReader();
  document.body.classList.remove('reading');
  screen(state.app, false);
  const name = PAGES[parts[0]] ? parts[0] : state.app.settings.start_page === 'home' ? 'home' : 'library';
  const mine = ++turn;
  document.querySelector('.menu')?.remove();
  main.replaceChildren();
  const [box, sources] = searchBox(query);
  header.replaceChildren(box, h('div', { class: 'row' }, !['find', 'search', 'series'].includes(name) && sources, importButton()));
  navigation(name, name === 'library' ? query.get('kind') : null);
  const view = {
    parts: parts.slice(1), query,
    current: () => mine === turn,
    show: (...nodes) => { if (mine === turn) main.replaceChildren(...nodes.flat()); },
  };
  refresh = null;
  try {
    refresh = await PAGES[name](view) ?? null;
  } catch (problem) {
    console.error(problem);
    if (mine === turn) main.replaceChildren(h('div', { class: 'notice bad' }, icon('error', 'bad'), problem.message));
  }
}

// Background work changed the library (import finished, AniList matched a series, ...).
let pending = false;
window.libraryChanged = async () => {
  if (pending) return;
  pending = true;
  setTimeout(async () => {
    pending = false;
    await loadLibrary();
    if (readerOpen()) return;
    const [parts, query] = address();
    navigation(parts[0] || 'home', parts[0] === 'library' ? query.get('kind') : null);
    if (refresh) refresh(); else show();
  }, 150);
};

// Files given from outside: "Open with TempestRead" in Explorer, or a book TempestHome lists.
let opening = false;
window.openGiven = async () => {
  if (opening) return;
  opening = true;
  try {
    let next;
    let item = null;
    while ((next = await call('take_open'))) {
      if (next.error) toast(next.error, { failed: true, time: 8000 }); else item = next.item;
    }
    if (item) { await loadLibrary(); location.hash = `#/read/${item}`; }
  } catch (problem) {
    toast(problem.message, { failed: true });
  } finally {
    opening = false;
  }
};

async function start() {
  try {
    state.app = await call('app');
  } catch (problem) {
    document.body.replaceChildren(h('p', { style: 'margin: 40px' }, problem.message));
    return;
  }
  document.getElementById('version').textContent = `EPUB · PDF · MANGA v${state.app.version}`;
  await Promise.all([paintTheme(state.app.settings.theme_art), loadLibrary()]);
  addEventListener('hashchange', show);
  addEventListener('tempest-theme', () => { if (!readerOpen()) screen(state.app, false); });
  show();
  watchImport(await call('import_state'));
  watchFollows();
  window.openGiven();
}

start();
