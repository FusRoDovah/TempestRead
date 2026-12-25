// Book Details: a series with its volumes or chapters, editing, and its AniList link.

import { call, fileData } from '../api.js';
import { ask, attempt, bar, button, confirm, cover, dialog, empty, h, icon, iconButton, labelled, menu, select, toast } from '../dom.js';
import { FORMATS, KINDS, STATUSES, STATUS_STYLE, ago, duration, percent, size, unitName } from '../format.js';
import { readButton } from '../parts.js';
import { entryLine } from '../entry.js';
import { relatedBox } from '../related.js';
import { collectionMenu } from './collections.js';
import { findHref } from './find.js';
import { android, loadLibrary, state } from '../state.js';

/** Save the bookmarks, notes and highlights of one series (or all) as a Markdown file. */
export async function exportMarks(seriesId = null) {
  const made = await attempt(() => call('export_marks', { series_id: seriesId }));
  if (made) toast(`${made.count} ${made.count === 1 ? 'mark' : 'marks'} saved: ${made.path}`, { time: 8000 });
}

const KIND_CHOICES = Object.entries(KINDS).map(([key, kind]) => [key, kind.name]);

function numberOrNull(text) {
  if (text === null) return undefined;
  const trimmed = text.trim().replace(',', '.');
  if (!trimmed) return null;
  const value = Number(trimmed);
  return Number.isFinite(value) && value >= 0 ? value : undefined;
}

async function editItem(item, redraw) {
  const title = await ask('Title', 'Title of this file', item.title);
  if (title === null) return;
  const volume = numberOrNull(await ask('Volume', 'Volume number (empty: none)', item.volume ?? ''));
  const chapter = numberOrNull(await ask('Chapter', 'Chapter number (empty: none)', item.chapter ?? ''));
  const changes = { title };
  if (volume !== undefined) changes.volume = volume;
  if (chapter !== undefined) changes.chapter = chapter;
  if (await attempt(() => call('update_item', { item_id: item.id, changes }))) redraw();
}

function moveItem(item, data, redraw) {
  const others = state.library.filter((c) => c.id !== data.id && ((c.kind === 'manga' || c.kind === 'comic') === (data.kind === 'manga' || data.kind === 'comic')));
  dialog('Move to another series', (close) => {
    const choice = select([['', 'A new series…'], ...others.map((c) => [c.id, c.title])], '', null);
    return {
      content: [h('p', { class: 'soft' }, `“${item.title}” leaves “${data.title}”.`), labelled('Series', choice)],
      end: [button('Cancel', close), button('Move', async () => {
        let target = choice.value || null;
        let title = null;
        if (!target) {
          title = await ask('New series', 'Name of the new series', data.title);
          if (!title) return;
        }
        const moved = await attempt(() => call('move_item', { item_id: item.id, series_id: target, title }));
        close();
        if (moved) {
          await loadLibrary();
          if (data.items.length === 1) location.hash = `#/series/${moved}`; else redraw();
        }
      }, { style: 'primary' })],
    };
  });
}

function mergeSeries(data) {
  const others = state.library.filter((c) => c.id !== data.id);
  dialog('Merge into another series', (close) => {
    const choice = select(others.map((c) => [c.id, `${c.title} (${KINDS[c.kind].name})`]), others[0]?.id, null);
    return {
      content: [h('p', { class: 'soft' }, `All ${data.count} files of “${data.title}” join the chosen series. Use this when volumes were not grouped automatically.`),
        labelled('Series', choice)],
      end: [button('Cancel', close), button('Merge', async () => {
        const merged = await attempt(() => call('merge_series', { source_id: data.id, target_id: choice.value }));
        close();
        if (merged) { await loadLibrary(); location.hash = `#/series/${merged.id}`; }
      }, { style: 'primary', disabled: !others.length })],
    };
  });
}

function anilistBox(data, redraw) {
  const tracked = data.kind !== 'book';
  const box = h('div', { class: 'card stack' });
  const head = h('div', { class: 'row between' }, h('h3', {}, 'AniList'));
  box.append(head);
  if (!tracked) {
    box.append(h('p', { class: 'small soft' }, 'Books are not tracked on AniList. Change the kind to Light Novel or Manga to link this series.'));
    return box;
  }
  if (!state.app.anilist) {
    box.append(h('p', { class: 'small soft' }, 'Connect your AniList account in Settings to keep your progress there up to date.'),
      h('div', { class: 'row' }, button('Open Settings', () => { location.hash = '#/settings/anilist'; }, { style: 'small' })));
    return box;
  }
  const search = async (text) => {
    const list = h('div', { class: 'candidates' }, h('div', { class: 'loading' }));
    results.replaceChildren(list);
    const found = await attempt(() => call('anilist_search', { series_id: data.id, text }));
    list.replaceChildren(...(found?.length ? found.map(candidate) : [h('p', { class: 'small soft' }, 'No results.')]));
  };
  const candidate = (c) => h('button', { type: 'button', class: 'card link candidate', onclick: async () => {
    if (await attempt(() => call('anilist_link', { series_id: data.id, media_id: c.id }))) { toast(`Linked to ${c.title}`); redraw(); }
  } }, c.cover ? h('img', { src: c.cover, alt: '', referrerpolicy: 'no-referrer' }) : h('span', { class: 'cover w11' }),
    h('span', { class: 'stack', style: 'gap: 2px; min-width: 0' }, h('strong', { class: 'small' }, c.title),
      c.romaji && c.romaji !== c.title && h('span', { class: 'small soft clip' }, c.romaji),
      h('span', { class: 'mono faint' }, [c.format, c.year, c.volumes && `${c.volumes} vol.`, c.chapters && `${c.chapters} ch.`, c.status].filter(Boolean).join(' · '))));
  const input = h('input', { class: 'field grow', value: data.title, 'aria-label': 'Search AniList' });
  input.addEventListener('keydown', (event) => { if (event.key === 'Enter') search(input.value); });
  const searchRow = h('div', { class: 'row' }, input, button('Search', () => search(input.value), { symbol: 'search' }));
  const results = h('div', {});
  if (data.anilist === 'linked') {
    const units = data.anilist_units ?? {};
    head.append(h('span', { class: 'tag good' }, 'Linked'));
    box.append(h('div', { class: 'row' }, units.cover && h('img', { src: units.cover, alt: '', referrerpolicy: 'no-referrer', style: 'width: 44px; border-radius: 6px' }),
      h('div', { class: 'grow' }, h('strong', {}, data.anilist_title),
        h('p', { class: 'mono faint' }, [units.format, units.volumes && `${units.volumes} vol.`, units.chapters && `${units.chapters} ch.`, units.status].filter(Boolean).join(' · ')))),
      h('p', { class: 'small soft' }, data.kind === 'lightnovel'
        ? 'When you finish a volume, its number goes to AniList as your volume progress.'
        : 'When you finish a chapter, its number goes to AniList as your chapter progress (volumes without chapter numbers count as volumes).'),
      entryLine(data.anilist_id, data.anilist_title, { series: data.id }, redraw),
      h('div', { class: 'row wrap' },
        units.url && button('Open on AniList', () => call('open_link', { url: units.url }), { style: 'small', symbol: 'open_in_new' }),
        button('Send progress now', async () => {
          const result = await attempt(() => call('anilist_push', { series_id: data.id }));
          if (result) toast(result.sent ? 'AniList is up to date' : 'AniList already has this progress or more');
        }, { style: 'small', symbol: 'cloud_upload' }),
        button('Change', () => { box.append(searchRow, results); search(data.title); }, { style: 'small ghost' }),
        button('Unlink', async () => { if (await attempt(() => call('anilist_unlink', { series_id: data.id, never: true }))) redraw(); }, { style: 'small ghost danger' })));
  } else if (data.anilist === 'unsure') {
    head.append(h('span', { class: 'tag warm' }, 'Choose'));
    box.append(h('p', { class: 'small soft' }, 'There was no clear match. Pick the right entry, or search with another name.'), searchRow, results);
    results.append(data.anilist_candidates.length ? h('div', { class: 'candidates' }, data.anilist_candidates.map(candidate))
      : h('p', { class: 'small soft' }, 'AniList found nothing under this name.'));
    box.append(h('div', { class: 'row' }, button('Don’t link this series', async () => {
      if (await attempt(() => call('anilist_unlink', { series_id: data.id, never: true }))) redraw();
    }, { style: 'small ghost' })));
  } else {
    head.append(h('span', { class: 'tag' }, data.anilist === 'off' ? 'Off' : 'Not linked'));
    box.append(h('p', { class: 'small soft' }, data.anilist === 'off' ? 'This series is not matched automatically.' : 'Not linked yet.'),
      h('div', { class: 'row wrap' }, button('Find automatically', async () => {
        const found = await attempt(() => call('anilist_match', { series_id: data.id }));
        if (found) { toast(found.anilist === 'linked' ? `Linked to ${found.anilist_title}` : 'No clear match, please choose'); redraw(); }
      }, { style: 'small' }), button('Search…', () => { box.append(searchRow, results); search(data.title); }, { style: 'small ghost' })));
  }
  return box;
}

function itemRow(item, data, redraw) {
  const done = item.status === 'finished';
  const more = iconButton('more_vert', 'More', (event) => menu(event.currentTarget, [
    !done && ['check_circle', 'Mark as finished', async () => { await attempt(() => call('update_item', { item_id: item.id, changes: { status: 'finished' } })); redraw(); }],
    item.status !== 'unread' && ['restart_alt', 'Mark as unread', async () => { await attempt(() => call('update_item', { item_id: item.id, changes: { status: 'unread' } })); redraw(); }],
    ['pause_circle', 'On hold', async () => { await attempt(() => call('update_item', { item_id: item.id, changes: { status: 'on_hold' } })); redraw(); }],
    ['edit', 'Edit title, volume, chapter', () => editItem(item, redraw)],
    ['drive_file_move', 'Move to another series', () => moveItem(item, data, redraw)],
    !android() && ['folder_open', 'Show in Explorer', () => attempt(() => call('reveal', { item_id: item.id }))],
    ['delete', 'Remove from library', async () => {
      if (await confirm('Remove from library', `“${item.title}” is removed from TempestRead with its progress and notes.\n${android() ? 'The copy TempestRead made of the file is deleted.' : 'The file stays on your disk.'}`, 'Remove')) {
        await attempt(() => call('remove_item', { item_id: item.id }));
        await loadLibrary();
        if (data.items.length === 1) location.hash = '#/library'; else redraw();
      }
    }],
  ]), 'ghost small');
  const unit = unitName(item, true);
  return h('div', { class: `card volume ${done ? 'done' : ''}` },
    h('span', { class: 'num mono accent' }, unit || FORMATS[item.format]),
    cover(item.cover, data.kind, 'w11'),
    h('div', { class: 'grow stack', style: 'gap: 4px' },
      h('strong', { class: 'clip' }, item.title),
      h('div', { class: 'row mono soft wrap' }, h('span', { class: STATUS_STYLE[item.status] }, STATUSES[item.status]),
        h('span', {}, `${percent(item.progress)}`), item.opened && h('span', {}, ago(item.opened)),
        item.marks ? h('span', { class: 'violet' }, `${item.marks} marks`) : null, item.missing ? h('span', { class: 'bad' }, 'FILE MISSING') : null),
      bar(item.progress, 'thin')),
    !item.missing && button(done ? 'Again' : item.progress ? 'Continue' : 'Read', () => { location.hash = `#/read/${item.id}`; }, { style: done ? 'small' : 'small primary' }),
    more);
}

export async function series(view) {
  const id = view.parts[0];
  const draw = async () => {
    const data = await call('series', { series_id: id }).catch(() => null);
    if (!view.current()) return;
    if (!data) { view.show(empty('search_off', 'This entry is not in the library any more.')); return; }
    const change = async (changes) => {
      if (await attempt(() => call('update_series', { series_id: id, changes }))) { await loadLibrary(); draw(); }
    };
    const pic = cover(data.cover, data.kind, 'w48');
    const coverInput = h('input', { type: 'file', accept: 'image/*', hidden: true, onchange: async (event) => {
      const file = event.target.files[0];
      if (file && await attempt(async () => call('set_series_cover', { series_id: id, data: await fileData(file) }))) { await loadLibrary(); draw(); }
    } });
    const resume = data.resume ? data.items.find((i) => i.id === data.resume.id) : data.items[0];
    const total = data.items.reduce((sum, i) => sum + i.seconds, 0);
    const first = data.items[0];
    const manga = data.kind === 'manga' || data.kind === 'comic';
    view.show(
      h('div', { class: 'row' }, button('Back', () => history.back(), { style: 'ghost', symbol: 'arrow_back' }),
        h('span', { class: 'mono soft' }, `Last opened: ${ago(data.opened)}`)),
      h('div', { class: 'details' },
        h('div', { class: 'stack' }, pic, coverInput,
          h('div', { class: 'row wrap' }, button('Cover…', () => coverInput.click(), { style: 'small ghost', symbol: 'image' }),
            data.own_cover && button('Reset', async () => { await attempt(() => call('set_series_cover', { series_id: id, data: null })); await loadLibrary(); draw(); }, { style: 'small ghost' }))),
        h('div', { class: 'stack loose' },
          h('div', { class: 'stack', style: 'gap: 4px' },
            h('div', { class: 'row wrap' }, h('span', { class: 'tag' }, KINDS[data.kind].name), h('span', { class: `tag ${STATUS_STYLE[data.state]}` }, STATUSES[data.state]),
              data.favorite && h('span', { class: 'tag violet' }, '★ Favorite'),
              ...state.collections.filter((c) => data.collections.includes(c.id)).map((c) => h('a', { class: 'tag', href: `#/collection/${c.id}` }, c.name))),
            h('h1', {}, data.title),
            h('p', { class: 'soft' }, [data.author, first?.publisher].filter(Boolean).join(' · '))),
          data.tags?.length && h('div', { class: 'row wrap tags' }, data.tags.map((tag) => h('a', { class: 'chip', href: `#/library?tag=${encodeURIComponent(tag)}` }, tag))),
          data.description && h('p', { class: 'soft pre', style: 'max-width: 860px' }, data.description),
          h('div', { class: 'stack' },
            h('div', { class: 'row between mono' }, h('span', { class: 'soft' }, 'Progress: ', h('strong', { class: 'accent' }, percent(data.progress)),
              ` · ${data.done} of ${data.count} ${manga ? 'chapters/volumes' : 'volumes'} read`), h('span', { class: 'soft' }, `Reading time ${duration(total)}`)),
            bar(data.progress)),
          h('div', { class: 'row wrap' }, resume && readButton(resume),
            button(data.favorite ? 'Unfavorite' : 'Favorite', () => change({ favorite: !data.favorite }), { symbol: 'star' }),
            button('Collections', (event) => collectionMenu(event.currentTarget, id, data.collections, draw), { symbol: 'collections_bookmark' }),
            data.kind !== 'book' && button('Look in your sources', () => {
              location.hash = findHref({ words: data.title, media: data.anilist === 'linked' ? data.anilist_id : null, kind: manga ? 'manga' : 'novel' });
            }, { symbol: 'travel_explore' }),
            iconButton('more_vert', 'More', (event) => menu(event.currentTarget, [
              ['edit', 'Rename series', async () => { const title = await ask('Rename', 'Series name', data.title); if (title) change({ title }); }],
              ['person', 'Edit author', async () => { const author = await ask('Author', 'Author', data.author); if (author !== null) change({ author }); }],
              ['notes', 'Edit description', async () => { const description = await ask('Description', 'Description', data.description, { multiline: true }); if (description !== null) change({ description }); }],
              ['sell', 'Edit genres & tags', async () => {
                const text = await ask('Genres & tags', 'Separated by commas', (data.tags ?? []).join(', '));
                if (text !== null) change({ tags: text.split(',').map((t) => t.trim()).filter(Boolean) });
              }],
              ['download', 'Export notes & highlights', () => exportMarks(id)],
              ['call_merge', 'Merge into another series', () => mergeSeries(data)],
              ['delete', 'Remove series from library', async () => {
                if (await confirm('Remove series', `“${data.title}” and its ${data.count} files are removed from TempestRead, with progress and notes.\n${android() ? 'The copies TempestRead made of the files are deleted.' : 'The files stay on your disk.'}`, 'Remove')) {
                  await attempt(() => call('remove_series', { series_id: id }));
                  await loadLibrary();
                  location.hash = '#/library';
                }
              }],
            ]))),
          h('div', { class: 'details meta', style: 'grid-template-columns: repeat(auto-fill, minmax(200px, 1fr))' },
            labelled('Kind', select(KIND_CHOICES, data.kind, (kind) => change({ kind }))),
            labelled('Status', select([['auto', 'Automatic'], ...Object.entries(STATUSES)], data.status, (status) => change({ status }))),
            manga && labelled('Reading direction', select([['', 'As in Settings'], ['rtl', 'Right to left'], ['ltr', 'Left to right'], ['vertical', 'Vertical strip']],
              data.direction ?? '', (value) => change({ direction: value || null }))),
            data.count > 1 && labelled('In the library', select([['grouped', 'One entry for the series'], ['split', 'Every file on its own']],
              data.split ? 'split' : 'grouped', (value) => change({ split: value === 'split' })))),
          anilistBox(data, draw))),
      state.app.anilist && data.anilist === 'linked' && relatedBox(data.anilist_id),
      h('section', {},
        h('div', { class: 'heading' }, h('h2', {}, `${manga ? 'Chapters & Volumes' : 'Volumes'} (${data.count})`),
          first && h('span', { class: 'mono faint' }, `${size(data.items.reduce((s, i) => s + i.size, 0))}`)),
        h('div', { class: 'list' }, data.items.map((item) => itemRow(item, data, draw)))));
  };
  await draw();
  return draw;
}

