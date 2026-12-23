// Small helpers to build the page. Text always goes in as text, so titles from files cannot inject HTML.

export function h(tag, props = {}, ...children) {
  const element = document.createElement(tag);
  for (const [key, value] of Object.entries(props ?? {})) {
    if (value === null || value === undefined || value === false) continue;
    if (key.startsWith('on')) element.addEventListener(key.slice(2), value);
    else if (key === 'value' || key === 'checked') element[key] = value;
    else element.setAttribute(key, value === true ? '' : value);
  }
  element.append(...children.flat(3).filter((child) => child !== null && child !== undefined && child !== false && child !== ''));
  return element;
}

export const icon = (name, style = '') => h('span', { class: `icon ${style}`, 'aria-hidden': 'true' }, name);

export const button = (label, onclick, { style = '', symbol = null, title = null, disabled = false } = {}) =>
  h('button', { type: 'button', class: `btn ${style}`, onclick, title, disabled }, symbol && icon(symbol), label);

export const iconButton = (symbol, label, onclick, style = '') =>
  h('button', { type: 'button', class: `btn round ${style}`, title: label, 'aria-label': label, onclick }, icon(symbol));

export const chip = (label, on, onclick) => h('button', { type: 'button', class: 'chip', 'aria-pressed': String(on), onclick }, label);

export const select = (choices, value, onchange, props = {}) => {
  const element = h('select', { class: 'field', ...props, onchange: (event) => onchange?.(event.target.value) },
    choices.map(([key, text]) => h('option', { value: key }, text)));
  element.value = value ?? '';
  return element;
};

export const labelled = (text, control) => h('label', { class: 'labelled' }, h('span', {}, text), control);

export const empty = (symbol, text, ...more) => h('div', { class: 'empty' }, icon(symbol, 'huge'), h('p', {}, text), ...more);
export const loading = () => h('div', { class: 'loading', role: 'status', 'aria-label': 'Loading' });
export const bar = (fraction, style = '') => h('div', { class: `bar ${style}`, role: 'progressbar', 'aria-valuenow': Math.round(fraction * 100), 'aria-valuemin': 0, 'aria-valuemax': 100 },
  h('span', { style: `width: ${Math.max(0, Math.min(100, fraction * 100)).toFixed(1)}%` }));

const SYMBOLS = { lightnovel: 'auto_stories', book: 'menu_book', manga: 'view_carousel', comic: 'view_carousel' };

export function cover(source, kind, style = '') {
  const box = h('span', { class: `cover ${style}` }, icon(SYMBOLS[kind] ?? 'menu_book', 'big'));
  if (source) box.append(h('img', { src: source, alt: '', loading: 'lazy', decoding: 'async', onerror: (event) => event.target.remove() }));
  return box;
}

// Messages

let timer = 0;
export function toast(text, { failed = false, action = null, run = null, time = null } = {}) {
  const box = document.getElementById('toast');
  box.className = failed ? 'failed' : '';
  box.replaceChildren(icon(failed ? 'error' : 'check_circle'), h('span', {}, text),
    ...(action ? [button(action, () => { box.hidden = true; run(); }, { style: 'small' })] : []));
  box.hidden = false;
  ([...document.querySelectorAll('dialog[open]')].at(-1) ?? document.body).append(box);
  clearTimeout(timer);
  timer = setTimeout(() => { box.hidden = true; }, time ?? (failed || action ? 8000 : 3500));
}

/** Run something and show its problem. Returns undefined if it failed. */
export async function attempt(work) {
  try {
    return await work();
  } catch (problem) {
    toast(problem.message, { failed: true });
    return undefined;
  }
}

/** A dialog. `build(close)` returns { content, end } (end: the buttons). */
export function dialog(title, build, { closed = null } = {}) {
  const box = h('dialog', { 'aria-label': title });
  const close = () => box.close();
  const { content, end } = build(close);
  box.append(h('div', {}, h('div', { class: 'row between' }, h('h2', {}, title), iconButton('close', 'Close', close, 'ghost small')),
    content, end && h('div', { class: 'actions' }, end)));
  box.addEventListener('close', () => {
    if (box.contains(document.getElementById('toast'))) document.body.append(document.getElementById('toast'));
    box.remove();
    closed?.();
  });
  let outside = false;
  box.addEventListener('pointerdown', (event) => { outside = event.target === box; });
  box.addEventListener('click', (event) => { if (event.target === box && outside) close(); });
  document.body.append(box);
  box.showModal();
  return box;
}

export const confirm = (title, text, label, danger = true) => new Promise((resolve) => {
  let answer = false;
  dialog(title, (close) => ({
    content: h('p', { class: 'soft pre' }, text),
    end: [button('Cancel', close), button(label, () => { answer = true; close(); }, { style: danger ? 'danger' : 'primary' })],
  }), { closed: () => resolve(answer) });
});

/** Ask for one line of text. Resolves to null when cancelled. */
export const ask = (title, label, value = '', { multiline = false, hint = '' } = {}) => new Promise((resolve) => {
  let answer = null;
  dialog(title, (close) => {
    const input = multiline ? h('textarea', { class: 'field', rows: 5 }, value) : h('input', { class: 'field', value });
    const done = () => { answer = input.value; close(); };
    if (!multiline) input.addEventListener('keydown', (event) => { if (event.key === 'Enter') done(); });
    setTimeout(() => input.focus(), 0);
    return { content: [labelled(label, input), hint && h('p', { class: 'small soft' }, hint)],
             end: [button('Cancel', close), button('Save', done, { style: 'primary' })] };
  }, { closed: () => resolve(answer) });
});

/** A small menu at a button. Entries: [icon, text, action]. */
export function menu(anchor, entries) {
  document.querySelector('.menu')?.remove();
  const box = h('div', { class: 'menu', role: 'menu' });
  const away = (event) => { if (!box.contains(event.target)) close(false); };
  const close = (focus) => {
    box.remove();
    document.removeEventListener('pointerdown', away, true);
    if (focus) anchor.focus();
  };
  box.append(...entries.filter(Boolean).map(([symbol, text, run]) =>
    h('button', { type: 'button', role: 'menuitem', onclick: () => { close(true); run(); } }, icon(symbol), text)));
  box.addEventListener('keydown', (event) => {
    const all = [...box.children];
    const at = all.indexOf(document.activeElement);
    if (event.key === 'Escape') { event.stopPropagation(); close(true); }
    if (event.key === 'ArrowDown') { event.preventDefault(); all[(at + 1) % all.length].focus(); }
    if (event.key === 'ArrowUp') { event.preventDefault(); all[(at - 1 + all.length) % all.length].focus(); }
  });
  document.body.append(box);
  const spot = anchor.getBoundingClientRect();
  box.style.left = `${Math.max(8, Math.min(spot.left, innerWidth - box.offsetWidth - 8))}px`;
  box.style.top = `${spot.bottom + box.offsetHeight + 12 > innerHeight ? Math.max(8, spot.top - box.offsetHeight - 4) : spot.bottom + 4}px`;
  box.firstElementChild?.focus();
  document.addEventListener('pointerdown', away, true);
}

/** Put text on the clipboard. Falls back to the old way when the clipboard API refuses (for example without focus). */
export async function copy(text) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    const area = h('textarea', { style: 'position: fixed; opacity: 0; pointer-events: none' }, text);
    document.body.append(area);
    area.select();
    const done = document.execCommand('copy');
    area.remove();
    return done;
  }
}
