// Settings → Online Sources: repositories of Mangayomi extensions, installed extensions and their options.

import { call } from '../api.js';
import { attempt, button, confirm, dialog, h, icon, select, toast } from '../dom.js';
import { android, setSetting, state } from '../state.js';
import { run, stopSource } from '../sources/host.js';

const KIND_NAMES = { manga: 'Manga', novel: 'Novel' };

const setting = (title, hint, control) => h('div', { class: 'setting' },
  h('div', { class: 'text' }, h('strong', {}, title), hint && h('span', { class: 'small' }, hint)), h('div', { class: 'control' }, control));

function extensionLine(info, ...actions) {
  return h('div', { class: 'card line' },
    h('div', { class: 'grow stack', style: 'gap: 2px; min-width: 0' },
      h('div', { class: 'row wrap', style: 'gap: 8px' }, h('strong', { class: 'clip' }, info.name),
        h('span', { class: 'tag' }, KIND_NAMES[info.kind] ?? info.kind), info.adult && h('span', { class: 'tag bad' }, '18+')),
      h('span', { class: 'mono soft small clip' }, [info.language.toUpperCase(), info.version && `v${info.version}`, info.website].filter(Boolean).join(' · '))),
    ...actions);
}

function repositoryDialog(address, redraw) {
  dialog('Extensions of the repository', (close) => {
    const box = h('div', { class: 'list', style: 'max-height: 60vh; overflow: auto' }, h('div', { class: 'loading' }));
    const filter = h('input', { class: 'field', type: 'search', placeholder: 'Filter by name or language' });
    let found = null;
    const draw = () => {
      if (!found) return;
      const words = filter.value.trim().toLowerCase();
      const shown = found.extensions.filter((e) => (state.app.settings.sources_adult || !e.adult)
        && (!words || `${e.name} ${e.language}`.toLowerCase().includes(words)));
      box.replaceChildren(
        h('p', { class: 'small soft' }, `${found.extensions.length} extensions TempestRead can run`,
          found.unsupported ? ` · ${found.unsupported} others (anime, or not JavaScript) are not shown` : '',
          !state.app.settings.sources_adult && found.extensions.some((e) => e.adult) ? ' · adult extensions are hidden' : ''),
        ...shown.slice(0, 300).map((e) => {
          const update = e.installed && e.installed !== e.version;
          return extensionLine(e, e.installed && !update
            ? h('span', { class: 'mono good small' }, 'INSTALLED')
            : button(update ? 'Update' : 'Install', async (event) => {
              event.currentTarget.disabled = true;
              const done = await attempt(() => call('install_source', { address, source_id: e.id }));
              if (done) {
                stopSource(e.id);
                e.installed = done.version;
                toast(`${done.name} ${update ? 'updated' : 'installed'}`);
                draw();
                redraw();
              } else {
                event.currentTarget.disabled = false;
              }
            }, { style: 'small primary', symbol: update ? 'update' : 'download' }));
        }),
        ...(shown.length > 300 ? [h('p', { class: 'small soft' }, `${shown.length - 300} more: filter to find them.`)] : []));
    };
    filter.addEventListener('input', draw);
    call('source_repository', { address }).then((data) => { found = data; draw(); })
      .catch((problem) => box.replaceChildren(h('div', { class: 'notice bad' }, icon('error', 'bad'), problem.message)));
    return { content: [h('p', { class: 'mono small soft clip' }, address), filter, box], end: [button('Close', close)] };
  });
}

/** The options an extension offers (getSourcePreferences), saved for it by TempestRead. */
async function optionsDialog(info, redraw) {
  let entries;
  try {
    entries = await run(info.id, 'getSourcePreferences');
  } catch (problem) {
    toast(problem.message, { failed: true });
    return;
  }
  entries = Array.isArray(entries) ? entries.filter((e) => e && typeof e.key === 'string') : [];
  if (!entries.length) { toast(`${info.name} has no options`); return; }
  const chosen = { ...info.options };
  const save = async (key, value) => {
    const saved = await attempt(() => call('set_source_option', { source_id: info.id, key, value }));
    if (saved) { chosen[key] = value; info.options = saved.options; stopSource(info.id); }
  };
  dialog(`Options of ${info.name}`, (close) => ({
    content: h('div', { class: 'stack', style: 'max-height: 60vh; overflow: auto' }, entries.map((entry) => {
      const key = entry.key;
      const text = (part) => String(part?.title ?? key);
      const hint = (part) => (part?.summary ? String(part.summary) : null);
      if (entry.listPreference) {
        const part = entry.listPreference;
        const values = Array.from(part.entryValues ?? [], String);
        const names = Array.from(part.entries ?? [], String);
        const current = chosen[key] ?? values[Math.max(0, part.valueIndex ?? 0)];
        return setting(text(part), hint(part), select(values.map((v, i) => [v, names[i] ?? v]), String(current ?? ''), (value) => save(key, value)));
      }
      if (entry.multiSelectListPreference) {
        const part = entry.multiSelectListPreference;
        const values = Array.from(part.entryValues ?? [], String);
        const names = Array.from(part.entries ?? [], String);
        const current = new Set(Array.from(chosen[key] ?? part.values ?? [], String));
        return h('div', { class: 'setting', style: 'align-items: start' },
          h('div', { class: 'text' }, h('strong', {}, text(part)), hint(part) && h('span', { class: 'small' }, hint(part))),
          h('div', { class: 'stack', style: 'gap: 4px' }, values.map((value, i) => h('label', { class: 'row small' },
            h('input', { type: 'checkbox', checked: current.has(value), onchange: (event) => {
              if (event.target.checked) current.add(value); else current.delete(value);
              save(key, values.filter((v) => current.has(v)));
            } }), names[i] ?? value))));
      }
      if (entry.editTextPreference) {
        const part = entry.editTextPreference;
        const input = h('input', { class: 'field', value: String(chosen[key] ?? part.value ?? '') });
        input.addEventListener('change', () => save(key, input.value));
        return setting(text(part), hint(part) ?? (part.dialogMessage ? String(part.dialogMessage) : null), input);
      }
      const part = entry.checkBoxPreference ?? entry.switchPreferenceCompat;
      if (part) {
        return setting(text(part), hint(part), h('input', { type: 'checkbox', class: 'switch', checked: Boolean(chosen[key] ?? part.value),
          onchange: (event) => save(key, event.target.checked) }));
      }
      return null;
    })),
    end: [button('Done', () => { close(); redraw(); }, { style: 'primary' })],
  }));
}

export async function sourcesPart(view) {
  const info = await call('sources');
  const address = h('input', { class: 'field grow', placeholder: android() ? 'https://…/index.json' : 'https://…/index.json, or a file on this computer' });
  const add = async () => {
    const found = await attempt(() => call('add_source_repository', { address: address.value }));
    if (found) { toast('Repository added'); view.redraw(); }
  };
  address.addEventListener('keydown', (event) => { if (event.key === 'Enter') add(); });
  const installed = info.installed.filter((e) => info.adult || !e.adult);
  return [
    h('p', { class: 'soft' }, 'Read manga and light novels from websites through Mangayomi extensions (JavaScript ones; anime extensions are not supported). ',
      'TempestRead comes without any repository: add the index.json of one you trust. Extensions run sandboxed and may only reach their own website; ',
      'every request is made and checked by TempestRead.'),
    h('h3', {}, 'Repositories'),
    info.repositories.length ? h('div', { class: 'list' }, info.repositories.map((repository) => h('div', { class: 'card line' },
      icon('folder_code'), h('span', { class: 'grow mono small clip', title: repository }, repository),
      button('Extensions', () => repositoryDialog(repository, view.redraw), { style: 'small primary', symbol: 'extension' }),
      button('Remove', async () => {
        if (!await confirm('Remove repository', `Installed extensions stay installed.\n\n${repository}`, 'Remove')) return;
        if (await attempt(() => call('remove_source_repository', { address: repository }))) view.redraw();
      }, { style: 'small ghost', symbol: 'delete' }))))
      : h('p', { class: 'small soft' }, 'No repositories yet.'),
    h('div', { class: 'row' }, address, button('Add', add, { symbol: 'add' })),
    h('h3', {}, `Installed (${installed.length})`),
    installed.length ? h('div', { class: 'list' }, installed.map((e) => extensionLine(e,
      button('Browse', () => { location.hash = `#/browse/${e.id}`; }, { style: 'small', symbol: 'travel_explore' }),
      button('Options', () => optionsDialog(e, view.redraw), { style: 'small ghost', symbol: 'tune' }),
      button('Remove', async () => {
        if (!await confirm('Remove extension', `${e.name} and its options are removed. Saved chapters stay in the library.`, 'Remove')) return;
        stopSource(e.id);
        if (await attempt(() => call('remove_source', { source_id: e.id })) !== undefined) view.redraw();
      }, { style: 'small ghost', symbol: 'delete' }))))
      : h('p', { class: 'small soft' }, 'No extensions installed.'),
    h('h3', {}, 'Options'),
    setting('Adult extensions', 'Show extensions marked 18+ in repositories and in Browse.',
      h('input', { type: 'checkbox', class: 'switch', checked: info.adult, 'aria-label': 'Adult extensions',
        onchange: async (event) => { await attempt(() => setSetting('sources_adult', event.target.checked)); view.redraw(); } })),
    setting('Check followed titles', 'Look for new chapters of followed titles every few hours while TempestRead is open.',
      h('input', { type: 'checkbox', class: 'switch', checked: state.app.settings.follow_check, 'aria-label': 'Check followed titles',
        onchange: async (event) => { await attempt(() => setSetting('follow_check', event.target.checked)); } })),
    !android() && setting('Send to TempestWatch', 'Followed titles that AniList does not know (or that you keep away from AniList) are added to TempestWatch as manga, manhwa, manhua, webtoon or light novel, with the chapters you read.',
      h('input', { type: 'checkbox', class: 'switch', checked: state.app.settings.watch_sync, 'aria-label': 'Send to TempestWatch',
        onchange: async (event) => { await attempt(() => setSetting('watch_sync', event.target.checked)); } })),
    !android() && setting('Saved chapters', 'Chapters you save are written as CBZ files into this folder and added to the library.',
      h('div', { class: 'row' }, h('span', { class: 'mono small soft clip', style: 'max-width: 260px', title: info.download_folder }, info.download_folder),
        button('Change…', async () => {
          const chosen = await attempt(() => call('choose_download_folder'));
          if (chosen) view.redraw();
        }, { style: 'small', symbol: 'folder_open' }))),
  ];
}
