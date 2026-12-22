// Collections: the reader's own lists of series ("To Read", "Favorite Manga", …), each in its own order.

import { call, fileData } from '../api.js';
import { ask, attempt, button, confirm, cover, dialog, empty, h, icon, iconButton, menu, toast } from '../dom.js';
import { KINDS, plural } from '../format.js';
import { tile } from '../parts.js';
import { loadLibrary, state } from '../state.js';

/** Ask for a name and make a collection. Returns it, or null. */
export async function newCollection(seriesIds = []) {
  const name = await ask('New collection', 'Name', '', { hint: 'For example “To Read”, “Favorite Manga” or “Study Material”.' });
  if (!name?.trim()) return null;
  const made = await attempt(() => call('create_collection', { name, series_ids: seriesIds }));
  if (made) await loadLibrary();
  return made ?? null;
}

/** A menu to put a series into collections or take it out. */
export function collectionMenu(anchor, seriesId, member, changed) {
  const toggle = (collection) => async () => {
    const inside = member.includes(collection.id);
    const done = await attempt(() => (inside
      ? call('remove_from_collection', { collection_id: collection.id, series_id: seriesId })
      : call('add_to_collection', { collection_id: collection.id, series_ids: [seriesId] })));
    if (done) { toast(inside ? `Removed from “${collection.name}”` : `Added to “${collection.name}”`); await loadLibrary(); changed(); }
  };
  menu(anchor, [
    ...state.collections.map((c) => [member.includes(c.id) ? 'check_box' : 'check_box_outline_blank', c.name, toggle(c)]),
    ['add', 'New collection…', async () => { if (await newCollection([seriesId])) changed(); }],
  ]);
}

function mosaic(collection, style = '') {
  if (collection.cover) return cover(collection.cover, 'book', style);
  const box = h('span', { class: `cover mosaic ${style}` }, icon('collections_bookmark', 'big'));
  if (collection.covers.length) {
    box.append(h('span', { class: `tiles n${Math.min(4, collection.covers.length)}` },
      collection.covers.slice(0, 4).map((src) => h('img', { src, alt: '', loading: 'lazy', onerror: (event) => event.target.remove() }))));
  }
  return box;
}

function collectionTile(collection) {
  return h('a', { class: 'card link tile', href: `#/collection/${collection.id}`, title: collection.name }, mosaic(collection),
    h('div', { class: 'stack', style: 'gap: 4px' }, h('h3', {}, collection.name),
      h('span', { class: 'small soft clip' }, collection.description || ' '),
      h('span', { class: 'mono soft' }, plural(collection.count, 'entry', 'entries'))));
}

export async function collections(view) {
  const draw = () => {
    const list = state.collections;
    view.show(h('section', {},
      h('div', { class: 'heading' }, h('h1', {}, `Collections (${list.length})`),
        button('New collection', async () => { if (await newCollection()) draw(); }, { style: 'primary', symbol: 'add' })),
      list.length ? h('div', { class: 'grid' }, list.map(collectionTile))
        : empty('collections_bookmark', 'No collections yet. Make lists like “To Read” or “Favorite Manga” and put series into them.',
          button('New collection', async () => { if (await newCollection()) draw(); }, { style: 'primary', symbol: 'add' }))));
  };
  draw();
  return draw;
}

function addSeries(data, done) {
  const inside = new Set(data.cards.map((c) => c.id));
  const chosen = new Set();
  dialog(`Add to “${data.name}”`, (close) => {
    const list = h('div', { class: 'stack pick-list' });
    const filter = h('input', { class: 'field', type: 'search', placeholder: 'Filter by title or author' });
    const draw = () => {
      const text = filter.value.trim().toLowerCase();
      const cards = state.library.filter((c) => !inside.has(c.id) && (!text || [c.title, c.author].some((v) => v?.toLowerCase().includes(text))))
        .sort((a, b) => a.title.localeCompare(b.title, undefined, { numeric: true, sensitivity: 'base' }));
      list.replaceChildren(...(cards.length ? cards.map((card) => h('label', { class: 'row pick' },
        h('input', { type: 'checkbox', checked: chosen.has(card.id), onchange: (event) => { if (event.target.checked) chosen.add(card.id); else chosen.delete(card.id); } }),
        cover(card.cover, card.kind, 'w11'), h('span', { class: 'grow clip' }, card.title), h('span', { class: 'mono faint' }, KINDS[card.kind]?.name ?? card.kind)))
        : [h('p', { class: 'small faint' }, inside.size === state.library.length ? 'Everything is in this collection already.' : 'Nothing matches.')]));
    };
    filter.addEventListener('input', draw);
    draw();
    setTimeout(() => filter.focus(), 0);
    return {
      content: [filter, list],
      end: [button('Cancel', close), button('Add', async () => {
        if (chosen.size && await attempt(() => call('add_to_collection', { collection_id: data.id, series_ids: [...chosen] }))) { await loadLibrary(); done(); }
        close();
      }, { style: 'primary' })],
    };
  });
}

export async function collection(view) {
  const id = view.parts[0];
  let arranging = false;
  const draw = async () => {
    const data = await call('collection', { collection_id: id }).catch(() => null);
    if (!view.current()) return;
    if (!data) { view.show(empty('search_off', 'This collection no longer exists.')); return; }
    const refresh = async () => { await loadLibrary(); draw(); };
    const change = async (changes) => { if (await attempt(() => call('update_collection', { collection_id: id, changes }))) refresh(); };
    const coverInput = h('input', { type: 'file', accept: 'image/*', hidden: true, onchange: async (event) => {
      const file = event.target.files[0];
      if (file && await attempt(async () => call('set_collection_cover', { collection_id: id, data: await fileData(file) }))) refresh();
    } });
    const order = data.cards.map((c) => c.id);
    const reorder = async (from, to) => {
      if (to < 0 || to >= order.length) return;
      const [moved] = order.splice(from, 1);
      order.splice(to, 0, moved);
      if (await attempt(() => call('reorder_collection', { collection_id: id, series_ids: order }))) draw();
    };
    let dragged = null;
    const arrangeRow = (card, index) => h('div', { class: 'card volume arrange', draggable: 'true',
      ondragstart: (event) => { dragged = index; event.dataTransfer.effectAllowed = 'move'; },
      ondragover: (event) => { event.preventDefault(); event.currentTarget.classList.add('over'); },
      ondragleave: (event) => event.currentTarget.classList.remove('over'),
      ondrop: (event) => { event.preventDefault(); if (dragged !== null && dragged !== index) reorder(dragged, index); dragged = null; } },
      icon('drag_indicator', 'faint'), h('span', { class: 'num mono accent' }, String(index + 1)), cover(card.cover, card.kind, 'w11'),
      h('div', { class: 'grow stack', style: 'gap: 2px' }, h('strong', { class: 'clip' }, card.title), h('span', { class: 'small soft' }, card.author)),
      iconButton('arrow_upward', 'Move up', () => reorder(index, index - 1), 'ghost small'),
      iconButton('arrow_downward', 'Move down', () => reorder(index, index + 1), 'ghost small'),
      iconButton('remove_circle', 'Remove from collection', async () => {
        if (await attempt(() => call('remove_from_collection', { collection_id: id, series_id: card.id }))) refresh();
      }, 'ghost small'));
    view.show(
      h('div', { class: 'row' }, button('Collections', () => { location.hash = '#/collections'; }, { style: 'ghost', symbol: 'arrow_back' })),
      h('div', { class: 'details' },
        h('div', { class: 'stack' }, mosaic({ ...data, covers: data.cards.map((c) => c.cover).filter(Boolean) }, 'w48'), coverInput,
          h('div', { class: 'row wrap' }, button('Cover…', () => coverInput.click(), { style: 'small ghost', symbol: 'image' }),
            data.cover && button('Reset', async () => { if (await attempt(() => call('set_collection_cover', { collection_id: id, data: null }))) refresh(); }, { style: 'small ghost' }))),
        h('div', { class: 'stack loose' },
          h('div', { class: 'stack', style: 'gap: 4px' }, h('span', { class: 'tag', style: 'align-self: flex-start' }, 'Collection'), h('h1', {}, data.name),
            h('p', { class: 'mono soft' }, plural(data.cards.length, 'entry', 'entries'))),
          data.description ? h('p', { class: 'soft pre', style: 'max-width: 860px' }, data.description) : null,
          h('div', { class: 'row wrap' },
            button('Add series', () => addSeries(data, draw), { style: 'primary', symbol: 'add' }),
            data.cards.length > 1 && button(arranging ? 'Done' : 'Arrange', () => { arranging = !arranging; draw(); }, { symbol: arranging ? 'check' : 'swap_vert' }),
            iconButton('more_vert', 'More', (event) => menu(event.currentTarget, [
              ['edit', 'Rename', async () => { const name = await ask('Rename collection', 'Name', data.name); if (name) change({ name }); }],
              ['notes', 'Edit description', async () => { const description = await ask('Description', 'Description', data.description, { multiline: true }); if (description !== null) change({ description }); }],
              ['delete', 'Delete collection', async () => {
                if (await confirm('Delete collection', `“${data.name}” is deleted. The series in it stay in your library.`, 'Delete')) {
                  if (await attempt(() => call('delete_collection', { collection_id: id }))) { await loadLibrary(); location.hash = '#/collections'; }
                }
              }],
            ]))))),
      h('section', {},
        data.cards.length
          ? (arranging ? h('div', { class: 'list' }, data.cards.map(arrangeRow))
            : h('div', { class: 'grid' }, data.cards.map((card) => tile({ ...card, entry: 'series' }))))
          : empty('collections_bookmark', 'This collection is empty.', button('Add series', () => addSeries(data, draw), { style: 'primary', symbol: 'add' }))));
  };
  await draw();
  return draw;
}
