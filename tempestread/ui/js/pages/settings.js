// Settings: appearance (Tempest themes), library, both readers and AniList.

import { call } from '../api.js';
import { attempt, button, h, icon, select, toast } from '../dom.js';
import { paintTheme } from '../tempest.js';
import { android, loadLibrary, setSetting, state } from '../state.js';
import { sourcesPart } from './sources.js';

const SECTIONS = [['appearance', 'palette', 'Appearance'], ['library', 'local_library', 'Library'], ['reader', 'auto_stories', 'Ebook Reader'],
  ['manga', 'view_carousel', 'Manga Reader'], ['sources', 'travel_explore', 'Online Sources'], ['anilist', 'sync', 'AniList'], ['tempest', 'hub', 'Tempest Apps'], ['discord', 'forum', 'Discord'], ['data', 'backup', 'Data & Backup'], ['about', 'info', 'About']];

const setting = (title, hint, control) => h('div', { class: 'setting' },
  h('div', { class: 'text' }, h('strong', {}, title), hint && h('span', { class: 'small' }, hint)), h('div', { class: 'control' }, control));

function toggle(key, after) {
  return h('input', { type: 'checkbox', class: 'switch', checked: state.app.settings[key], 'aria-label': key,
    onchange: async (event) => { await attempt(() => setSetting(key, event.target.checked)); after?.(event.target.checked); } });
}

function choice(key, choices, after) {
  return select(choices, state.app.settings[key], async (value) => { await attempt(() => setSetting(key, value)); after?.(value); });
}

function range(key, min, max, step, unit = '') {
  const label = h('span', { class: 'mono soft', style: 'width: 56px; text-align: right' }, `${state.app.settings[key]}${unit}`);
  const input = h('input', { type: 'range', min, max, step, value: state.app.settings[key], style: 'width: 180px',
    oninput: (event) => { label.textContent = `${event.target.value}${unit}`; },
    onchange: (event) => attempt(() => setSetting(key, Number(event.target.value))) });
  return [input, label];
}

async function appearance() {
  const overview = await call('tempest_themes');
  const box = h('div', { class: 'themes' });
  const pick = async (theme) => {
    const next = await attempt(() => call('set_tempest_theme', { theme }));
    if (next) { await paintTheme(); appearanceDraw(next); }
  };
  const appearanceDraw = (data) => {
    const card = (id, name, colors, pressed, note) => h('button', { type: 'button', class: 'theme-choice', 'aria-pressed': String(pressed), onclick: () => pick(id) },
      h('span', { class: 'swatches' }, ['background', 'surface', 'primary', 'secondary', 'onSurface'].map((k) => h('span', { style: `background: ${colors?.[k] ?? 'transparent'}` }))),
      h('strong', { class: 'small' }, name), note && h('span', { class: 'mono faint' }, note));
    const global = data.themes.find((t) => t.id === data.global);
    box.replaceChildren(card(null, `Follow Tempest (${data.globalName})`, global?.colors, data.own === null, 'GLOBAL THEME'),
      ...data.themes.map((t) => card(t.id, t.name, t.colors, data.own === t.id, t.author && t.author !== 'Tempest' ? t.author.toUpperCase() : null)));
  };
  appearanceDraw(overview);
  return [
    h('p', { class: 'soft' }, android() ? 'Pick one of the Tempest themes.' : 'TempestRead uses the shared Tempest themes. “Follow Tempest” uses the theme chosen for all Tempest apps (for example in TempestHome); picking a theme here gives TempestRead its own. TempestHome is not needed for this.'),
    box,
    setting('Background art', 'Animated art of the theme behind the pages', toggle('theme_art', (on) => paintTheme(on))),
  ];
}

function libraryPart() {
  return [
    setting('Group series', 'Volumes and chapters of one work are shown as one entry. Single series can still be split on their page.',
      toggle('group_series', () => loadLibrary())),
    setting('Start page', null, choice('start_page', [['home', 'Reading Overview'], ['library', 'Library']])),
    h('p', { class: 'small soft' }, android() ? 'Supported: EPUB, PDF, TXT, comic archives (CBZ, ZIP) and folders of pictures (JPEG, PNG, WEBP, GIF, AVIF). TempestRead makes its own copies; removing an entry deletes its copy, never your file. Uninstalling the app deletes them all.'
      : 'Supported: EPUB, PDF, TXT, comic archives (CBZ, ZIP, CBR, CB7; plain RAR and 7z when chosen one by one) and folders of pictures (JPEG, PNG, WEBP, GIF, AVIF). Files stay where they are; removing an entry never deletes a file.'),
  ];
}

function readerPart() {
  return [
    setting('Font', 'Theme uses the body font of the Tempest theme', choice('reader_font', [['theme', 'Theme font'], ['ubuntu', 'Ubuntu'], ['space-grotesk', 'Space Grotesk'],
      ['atkinson-hyperlegible', 'Atkinson Hyperlegible'], ['alegreya-sans', 'Alegreya Sans'], ['serif', 'Serif (system)'], ['sans', 'Sans serif (system)']])),
    setting('Font size', null, range('reader_size', 12, 36, 1, 'px')),
    setting('Line height', null, range('reader_line', 1, 2.4, 0.05)),
    setting('Paragraph spacing', null, range('reader_paragraph', 0, 2, 0.1, 'em')),
    setting('Margins', null, range('reader_margin', 0, 160, 4, 'px')),
    setting('Text width', 'Widest line in the paged view', range('reader_width', 420, 1400, 20, 'px')),
    setting('Alignment', null, choice('reader_align', [['start', 'Left'], ['justify', 'Justified']])),
    setting('Reader theme', 'Tempest follows the app theme', choice('reader_theme', [['tempest', 'Tempest theme'], ['obsidian', 'Obsidian'], ['sepia', 'Sepia'], ['paper', 'Paper']])),
    setting('Layout', null, choice('reader_layout', [['paged', 'Pages'], ['scroll', 'Scrolling']])),
  ];
}

function mangaPart() {
  const directions = [['rtl', 'Right to left (Japanese)'], ['ltr', 'Left to right (Western)'], ['vertical', 'Vertical strip (Webtoon)']];
  return [
    setting('Manga direction', 'For series without their own setting', choice('manga_direction', directions)),
    setting('Comic direction', null, choice('comic_direction', directions)),
    setting('Pages', null, choice('manga_layout', [['single', 'Single page'], ['double', 'Double page']])),
    setting('Fit', null, choice('manga_fit', [['height', 'Fit height'], ['width', 'Fit width'], ['original', 'Original size']])),
    setting('Gap between pages', 'Vertical strip and double pages', range('manga_gap', 0, 64, 2, 'px')),
    setting('Background', null, h('input', { type: 'color', value: state.app.settings.manga_background,
      onchange: (event) => attempt(() => setSetting('manga_background', event.target.value)) })),
  ];
}

async function anilistPart(view) {
  const info = await call('anilist');
  const parts = [];
  if (info.user) {
    parts.push(h('div', { class: 'notice' }, icon('check_circle', 'good'), h('span', { class: 'grow' }, 'Connected as ', h('strong', {}, info.user)),
      button('Show my list', () => { location.hash = '#/anilist'; }, { style: 'small', symbol: 'checklist' }),
      button('Disconnect', async () => { await attempt(() => call('disconnect')); await loadLibrary(); view.redraw(); }, { style: 'small' })));
    parts.push(setting('Send progress automatically', 'Finishing a manga chapter or a light novel volume updates AniList. Progress there is never lowered.', toggle('anilist_push')),
      setting('Match new series', 'Find the AniList entry of new light novel and manga series. Unclear matches wait for your choice.', toggle('anilist_match')));
    if (info.waiting.length) {
      parts.push(h('div', { class: `notice ${info.problem ? 'warn' : ''}` }, icon('schedule', 'warm'),
        h('span', { class: 'grow' }, `${info.waiting.length} update${info.waiting.length === 1 ? '' : 's'} waiting: `,
          info.waiting.slice(0, 4).map((w) => w.title).join(', '), info.problem ? ` (${info.problem})` : ''),
        button('Retry', async () => { const sent = await attempt(() => call('anilist_retry')); if (sent !== undefined) { toast(`${sent} sent`); view.redraw(); } }, { style: 'small' })));
    }
  } else {
    const clientInput = h('input', { class: 'field', value: info.client_id, placeholder: 'Optional', style: 'width: 140px' });
    const tokenInput = h('input', { class: 'field grow', placeholder: 'Paste the address or token here' });
    parts.push(h('p', { class: 'soft' }, 'Connect your AniList account to update your manga and light novel progress there while you read. Only status, chapter and volume progress, dates and the scores you give are sent. Your list is loaded to show it on the AniList page.'),
      h('div', { class: 'row' }, button(info.login.waiting ? 'Open AniList again' : 'Connect AniList', async () => {
        await attempt(() => call('start_login', { client_id: clientInput.value }));
        view.redraw();
        poll();
      }, { style: 'primary', symbol: 'link' }), info.login.waiting && h('span', { class: 'small soft' }, 'Waiting for AniList in your browser…')),
      info.login.error && h('div', { class: 'notice bad' }, icon('error', 'bad'), info.login.error),
      h('details', {}, h('summary', { class: 'small soft', style: 'cursor: pointer' }, 'If the normal login does not work'),
        h('div', { class: 'stack', style: 'margin-top: 12px' },
          setting('Your own client ID', `Create a client at anilist.co/settings/developer with the redirect URL ${info.address}`, clientInput),
          h('div', { class: 'row' }, tokenInput, button('Use', async () => {
            const user = await attempt(() => call('finish_login', { token: tokenInput.value }));
            if (user) { toast(`Connected as ${user}`); await loadLibrary(); view.redraw(); }
          })))));
  }
  let timer = 0;
  const poll = () => {
    clearTimeout(timer);
    timer = setTimeout(async () => {
      if (!view.current()) return;
      const now = await call('anilist');
      if (now.user) { toast(`Connected as ${now.user}`); await loadLibrary(); view.redraw(); }
      else if (now.login.waiting) poll();
      else view.redraw();
    }, 1500);
  };
  if (info.login.waiting) poll();
  return parts;
}

function tempestPart() {
  return [
    h('p', { class: 'soft' }, 'TempestRead works on its own. When other Tempest apps are installed, it shares a little with them. It never opens their libraries, and they never open TempestRead’s.'),
    setting('Share with TempestHome', 'TempestHome shows the books you are reading, with their progress, and followed titles with new chapters. Its “open” button continues the book here.',
      toggle('home_share')),
    setting('Send to TempestWatch', 'Followed online titles that AniList does not know are added to TempestWatch with the chapters you read.', toggle('watch_sync')),
    h('p', { class: 'small soft' }, 'Files can also be opened with TempestRead from Explorer (“Open with”). New files are added to the library first.'),
  ];
}

async function discordPart(view) {
  const on = state.app.settings.discord;
  const status = h('span', { class: 'mono soft' });
  const look = async () => {
    const { connected } = await call('discord').catch(() => ({}));
    status.textContent = connected ? 'Connected' : 'Waiting for Discord…';
    status.className = `mono ${connected ? 'good' : 'soft'}`;
    setTimeout(() => { if (status.isConnected) look(); }, 2000);
  };
  if (on) look();
  return [
    setting('Show what I read on Discord', 'Your status shows the title, the volume or chapter, and for how long you have been reading.', [on && status, toggle('discord', () => view.redraw())]),
    on && setting('Hide titles', 'Only shows “Reading manga” or “Reading a light novel”.', toggle('discord_hide_titles')),
    h('p', { class: 'small soft' }, 'Uses the Discord app on this computer; no login needed. The cover is shown for titles linked to AniList. File names, your own covers and the online source are never sent, and titles marked as adult are never named. After 10 minutes without turning a page the status goes away until you read on.'),
  ];
}

async function dataPart(view) {
  const info = await call('backup_state');
  const when = (iso) => new Date(iso).toLocaleString();
  return [
    info.restored && h('div', { class: 'notice' }, icon('check_circle', 'good'), 'A backup was restored when TempestRead started. The library before it is kept as a safety copy.'),
    info.waiting && h('div', { class: 'notice' }, icon('schedule', 'warm'),
      h('span', { class: 'grow' }, `A backup from ${when(info.waiting.created)} (${info.waiting.series} entries, ${info.waiting.items} files, ${info.waiting.marks} marks) is restored the next time TempestRead starts.`),
      button('Cancel', async () => { await attempt(() => call('cancel_restore')); view.redraw(); }, { style: 'small' })),
    setting('Export a backup', 'One ZIP file with your library, progress, notes, highlights, collections, settings and covers. The books themselves stay where they are, and the AniList login is not included.',
      button('Export…', async () => {
        const made = await attempt(() => call('export_backup'));
        if (made) toast(`Backup saved: ${made.path}`, { time: 8000 });
      }, { symbol: 'download' })),
    setting('Restore a backup', 'Replaces the current library with the one in the backup when TempestRead starts the next time. The current library is kept as a safety copy first.',
      button('Restore…', async () => {
        const staged = await attempt(() => call('restore_backup'));
        if (staged) {
          toast('Backup checked. Restart TempestRead to restore it.', { time: 20000, ...(android() ? { action: 'Restart', run: () => call('restart') } : {}) });
          view.redraw();
        }
      }, { symbol: 'settings_backup_restore' })),
    setting('Safety copies', `TempestRead copies the library once a day and before updates (${info.copies} kept, the newest 12).`, !android() && button('Open folder', () => attempt(() => call('open_backups')), { symbol: 'folder_open' })),
  ];
}

function about() {
  return [
    setting('Version', null, h('span', { class: 'mono' }, state.app.version)),
    h('p', { class: 'small soft' }, `Your library, progress and notes are kept ${android() ? 'on this phone' : 'on this computer (%LOCALAPPDATA%\\TempestRead)'}, with daily safety copies. TempestRead works without internet; only AniList and online sources need it.`),
  ];
}

export async function settings(view) {
  const shown = SECTIONS.filter(([key]) => !['tempest', 'discord'].includes(key) || !android()); // a phone has no other Tempest apps, and Discord there takes no status from apps
  const section = shown.some(([key]) => key === view.parts[0]) ? view.parts[0] : 'appearance';
  const redraw = async () => {
    const build = { appearance, library: libraryPart, reader: readerPart, manga: mangaPart, sources: () => sourcesPart(view), anilist: () => anilistPart(view), tempest: tempestPart, discord: () => discordPart(view), data: () => dataPart(view), about }[section];
    const content = await build();
    if (!view.current()) return;
    view.show(h('div', { class: 'settings' },
      h('nav', { class: 'card', style: 'padding: 8px' }, shown.map(([key, symbol, name]) =>
        h('a', { href: `#/settings/${key}`, 'aria-current': key === section ? 'page' : null }, icon(symbol), h('span', {}, name)))),
      h('div', { class: 'card stack loose' }, h('h1', {}, SECTIONS.find(([key]) => key === section)[2]), content)));
    const chosen = document.querySelector('.settings nav [aria-current]'); // on a phone the parts are a row that scrolls sideways
    if (chosen) chosen.parentElement.scrollLeft = chosen.offsetLeft - (chosen.parentElement.clientWidth - chosen.offsetWidth) / 2;
  };
  view.redraw = redraw;
  await redraw();
  // The library changed (a chapter downloaded, a followed title checked, ...): only the AniList part shows anything of it.
  // Drawing the other parts again would throw away what is being typed or scrolled, again and again during downloads.
  return section === 'anilist' ? redraw : () => {};
}
