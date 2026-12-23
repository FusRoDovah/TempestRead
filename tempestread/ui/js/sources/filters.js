// Search filters of a Mangayomi source: the list from getFilterList, shown as a form, changed in place.
// Filter types (type_name): HeaderFilter, SeparatorFilter, SelectFilter, TextFilter, SortFilter,
// TriState(Filter), CheckBox(Filter) and GroupFilter (a list of the others, mostly check boxes).

import { button, dialog, h, select } from '../dom.js';

const text = (value) => (value === null || value === undefined ? '' : String(value));
const kind = (filter) => text(filter?.type_name);
const TRI = ['Any', 'Include', 'Exclude'];

/** How many filters differ from how the source starts, for the button label. */
export function changedCount(filters, start) {
  return JSON.stringify(filters) === JSON.stringify(start) ? 0
    : filters.reduce((n, filter, i) => n + (JSON.stringify(filter) === JSON.stringify(start?.[i]) ? 0 : 1), 0);
}

function field(filter) {
  const name = text(filter.name);
  const type = kind(filter);
  if (type.startsWith('Header')) return h('h3', { class: 'small soft upper' }, name);
  if (type.startsWith('Separator')) return h('hr', {});
  if (type.startsWith('Select')) {
    const values = Array.isArray(filter.values) ? filter.values : [];
    return h('label', { class: 'setting' }, h('strong', {}, name),
      select(values.map((v, i) => [String(i), text(v?.name ?? v)]), String(filter.state ?? 0), (chosen) => { filter.state = Number(chosen); }));
  }
  if (type.startsWith('Text')) {
    const input = h('input', { class: 'field', value: text(filter.state) });
    input.addEventListener('input', () => { filter.state = input.value; });
    return h('label', { class: 'setting' }, h('strong', {}, name), input);
  }
  if (type.startsWith('Sort')) {
    const values = Array.isArray(filter.values) ? filter.values : [];
    filter.state = filter.state && typeof filter.state === 'object' ? filter.state : { type_name: 'SortState', index: 0, ascending: false };
    return h('div', { class: 'setting' }, h('strong', {}, name),
      h('div', { class: 'row' },
        select(values.map((v, i) => [String(i), text(v?.name ?? v)]), String(filter.state.index ?? 0), (chosen) => { filter.state.index = Number(chosen); }),
        select([['false', 'Descending'], ['true', 'Ascending']], String(Boolean(filter.state.ascending)), (chosen) => { filter.state.ascending = chosen === 'true'; })));
  }
  if (type.startsWith('TriState')) {
    const box = h('button', { type: 'button', class: 'chip', 'data-state': String(filter.state ?? 0) }, '');
    const show = () => { box.textContent = `${['', '✓ ', '✕ '][filter.state ?? 0]}${name}`; box.setAttribute('aria-pressed', String(Boolean(filter.state))); box.dataset.state = String(filter.state ?? 0); box.title = TRI[filter.state ?? 0]; };
    box.addEventListener('click', () => { filter.state = ((filter.state ?? 0) + 1) % 3; show(); });
    show();
    return box;
  }
  if (type.startsWith('CheckBox')) {
    const box = h('button', { type: 'button', class: 'chip' }, name);
    const show = () => box.setAttribute('aria-pressed', String(Boolean(filter.state)));
    box.addEventListener('click', () => { filter.state = !filter.state; show(); });
    show();
    return box;
  }
  if (type.startsWith('Group')) {
    const parts = Array.isArray(filter.state) ? filter.state : [];
    return h('div', { class: 'stack', style: 'gap: 6px' }, h('strong', {}, name),
      h('div', { class: 'row wrap', style: 'gap: 6px' }, parts.map(field)));
  }
  return null; // unknown types are kept as they are and passed on unchanged
}

/** Show the filters; resolves with the chosen list, or null when cancelled. */
export function chooseFilters(title, current, start) {
  return new Promise((resolve) => {
    const working = structuredClone(current);
    let answer = null;
    dialog(title, (close) => ({
      content: h('div', { class: 'stack filters', style: 'max-height: 62vh; overflow: auto; min-width: min(560px, 80vw)' },
        working.map(field).filter(Boolean)),
      end: [button('Reset', () => { answer = structuredClone(start); close(); }, { style: 'ghost' }), button('Cancel', close),
        button('Search', () => { answer = working; close(); }, { style: 'primary', symbol: 'search' })],
    }), { closed: () => resolve(answer) });
  });
}
