// The EPUB reader. Each chapter is shown in a sandboxed frame without scripts (the server also forbids them).
// Two engines show the frames: "paged" turns one chapter into pages with CSS columns; "scroll" stacks the
// chapters below each other and loads the next and previous ones while you scroll, so the book scrolls endlessly.
// A position is { chapter, fraction }: the spine index and how far into that chapter (0..1).

import { call } from '../api.js';
import { ask, attempt, button, chip, copy, h, iconButton, select, toast } from '../dom.js';
import { MARK_COLORS, percent } from '../format.js';
import { gestures, touch } from '../phone.js';
import { setSetting, state } from '../state.js';
import { currentTheme } from '../tempest.js';
import { marksList } from './side.js';

export const FONTS = {
  ubuntu: 'Ubuntu, sans-serif', 'space-grotesk': '"Space Grotesk", sans-serif', 'atkinson-hyperlegible': '"Atkinson Hyperlegible", sans-serif',
  'alegreya-sans': '"Alegreya Sans", sans-serif', serif: 'Georgia, Cambria, "Times New Roman", serif', sans: '"Segoe UI", Arial, sans-serif',
};
const PAPERS = {
  obsidian: { background: '#0D1516', text: '#DCE4E5', link: '#00E5FF' },
  sepia: { background: '#F4ECD8', text: '#4B3A2A', link: '#8B5E34' },
  paper: { background: '#FAFAF7', text: '#1E1E1E', link: '#006875' },
};
// Highlight colours: strong enough on dark and light paper, the text stays readable through them.
const HIGHLIGHTS = MARK_COLORS;
const solid = (color, fallback) => (typeof color === 'string' && /^#[0-9a-f]{6}/i.test(color) ? color.slice(0, 7) : fallback);
const encodePath = (path) => path.split('/').map(encodeURIComponent).join('/');
const nextFrame = () => new Promise((done) => requestAnimationFrame(() => done()));

export function paper() {
  const chosen = state.app.settings.reader_theme;
  if (PAPERS[chosen]) return PAPERS[chosen];
  const colors = currentTheme()?.colors ?? {};
  return { background: solid(colors.background, '#080F11'), text: solid(colors.onSurface, '#DCE4E5'), link: solid(colors.primary, '#00E5FF') };
}

/** The CSS TempestRead puts into every chapter. width: the frame's width (paged only). */
function bookStyle(paged, width) {
  const set = state.app.settings;
  const colors = paper();
  const margin = set.reader_margin;
  const font = set.reader_font === 'theme' ? getComputedStyle(document.body).fontFamily : FONTS[set.reader_font];
  const pagedCss = `
    html { height: 100% !important; overflow: hidden !important; }
    body { box-sizing: border-box !important; height: 100vh !important; margin: 0 !important; padding: 32px ${margin}px !important;
           column-width: ${Math.max(100, width - 2 * margin)}px !important; column-gap: ${2 * margin}px !important; column-fill: auto !important; max-width: none !important; }
    img, svg, video { max-height: calc(100vh - 64px) !important; }`;
  // The frame is exactly as tall as its chapter; the page around it scrolls.
  const scrollCss = `
    html { overflow: hidden !important; height: auto !important; }
    body { box-sizing: border-box !important; max-width: ${set.reader_width + 2 * margin}px !important; margin: 0 auto !important;
           padding: 24px ${margin}px 24px !important; height: auto !important; min-height: 0 !important; overflow: visible !important; }
    img, svg, video { max-height: 90vh !important; }`;
  return `
    html { background: ${colors.background} !important; font-size: ${set.reader_size}px !important; }
    body { font-family: ${font} !important; line-height: ${set.reader_line} !important; text-align: ${set.reader_align} !important;
           background: transparent !important; -webkit-font-smoothing: antialiased; }
    body, body * { color: ${colors.text} !important; background-color: transparent !important; border-color: color-mix(in srgb, ${colors.text} 30%, transparent) !important; }
    body p, body div, body li { line-height: ${set.reader_line} !important; font-family: inherit !important; }
    p { margin-top: 0 !important; margin-bottom: ${set.reader_paragraph}em !important; }
    a, a * { color: ${colors.link} !important; }
    img, svg, video { max-width: 100% !important; height: auto; object-fit: contain; }
    ::selection { background: color-mix(in srgb, ${colors.link} 35%, transparent); }
    ${Object.entries(HIGHLIGHTS).map(([name, color]) => `::highlight(tr-${name}) { background-color: color-mix(in srgb, ${color} 45%, transparent); }`).join('\n')}
    ::highlight(tr-note) { text-decoration: underline dotted ${colors.link} 2px; text-underline-offset: 3px; }
    ${paged ? pagedCss : scrollCss}`;
}

/** Put TempestRead's style and fonts into a chapter. */
function dress(doc, css) {
  let tag = doc.getElementById('tempestread-style');
  if (!tag) {
    tag = doc.createElement('style');
    tag.id = 'tempestread-style';
    for (const sheet of ['css/fonts.css', 'tt/web/fonts.css']) {
      const link = doc.createElement('link');
      link.rel = 'stylesheet';
      link.href = new URL(sheet, location.href).href;
      doc.head?.append(link);
    }
    (doc.head ?? doc.documentElement).append(tag);
  }
  tag.textContent = css;
}

/** Wait for fonts and pictures, but not forever. */
async function ready(doc) {
  try { await doc.fonts?.ready; } catch { /* fonts are optional */ }
  await Promise.race([Promise.all([...doc.images].filter((img) => !img.complete).map((img) => new Promise((done) => { img.onload = img.onerror = done; }))),
    new Promise((done) => setTimeout(done, 1500))]);
}

/** The nth place in a chapter where text occurs (counted within single text nodes), selected. */
function findRange(doc, text, nth) {
  const range = findText(doc, text, nth);
  if (range) {
    doc.getSelection().removeAllRanges();
    doc.getSelection().addRange(range);
  }
  return range;
}

const textRoot = (doc) => doc.body ?? doc.documentElement;

/** How many characters of the chapter's text come before a point (the offsets highlights are stored with). */
function textOffset(doc, node, offset) {
  const range = doc.createRange();
  range.setStart(textRoot(doc), 0);
  range.setEnd(node, offset);
  return range.toString().length;
}

/** The range between two text offsets, or null if the chapter is shorter. */
function rangeAt(doc, start, end) {
  const walker = doc.createTreeWalker(textRoot(doc), NodeFilter.SHOW_TEXT);
  const range = doc.createRange();
  let seen = 0;
  let started = false;
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const length = node.nodeValue.length;
    if (!started && start <= seen + length) { range.setStart(node, start - seen); started = true; }
    if (started && end <= seen + length) { range.setEnd(node, end - seen); return range; }
    seen += length;
  }
  return null;
}

const squash = (text) => text.replace(/\s+/g, '');

/** Where a highlight or note is in its chapter: by its offsets, or by its text if the offsets no longer fit. */
function markRange(doc, mark) {
  const { start, end } = mark.position;
  if (Number.isInteger(start) && Number.isInteger(end) && end > start) {
    const range = rangeAt(doc, start, end);
    const quote = squash(mark.quote);
    if (range && (!quote || squash(range.toString()).startsWith(quote.slice(0, 200)))) return range;
  }
  if (!mark.quote || mark.quote.length > 300) return null;
  const range = findText(doc, mark.quote, 0);
  return range;
}

/** The nth place in a chapter where text occurs, without selecting it. */
function findText(doc, text, nth) {
  const lower = text.toLowerCase();
  const walker = doc.createTreeWalker(textRoot(doc), NodeFilter.SHOW_TEXT);
  let seen = 0;
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const raw = node.nodeValue.toLowerCase();
    for (let at = raw.indexOf(lower); at !== -1; at = raw.indexOf(lower, at + lower.length)) {
      if (seen++ === nth) {
        const range = doc.createRange();
        range.setStart(node, at);
        range.setEnd(node, at + text.length);
        return range;
      }
    }
  }
  return null;
}

/** Where a target points inside a chapter document: a rectangle relative to the document, or null. */
function targetRect(doc, target) {
  if (Number.isInteger(target.start) && Number.isInteger(target.end)) {
    const range = rangeAt(doc, target.start, target.end);
    if (range) return range.getBoundingClientRect();
  }
  if (target.fragment) {
    const element = doc.getElementById(target.fragment) ?? doc.getElementsByName(target.fragment)[0];
    return element?.getBoundingClientRect() ?? null;
  }
  if (target.find) return findRange(doc, target.find, target.nth ?? 0)?.getBoundingClientRect() ?? null;
  return null;
}

function newFrame() {
  return h('iframe', { class: 'book-frame', sandbox: 'allow-same-origin', title: 'Book page' });
}

/** One chapter at a time, as pages. */
function pagedEngine(env) {
  const frame = newFrame();
  let chapter = 0;
  let page = 0;
  let pages = 1;
  let doc = null;
  let loaded = false; // until then the number of pages means nothing
  let width = 1;
  let turn = 0;
  let wheelAt = 0;

  const fraction = () => (pages > 1 ? page / (pages - 1) : 0);
  const restyle = () => {
    frame.style.maxWidth = `${state.app.settings.reader_width + 2 * state.app.settings.reader_margin}px`;
    width = frame.clientWidth || 1;
    if (doc) dress(doc, bookStyle(true, width));
  };
  const measure = () => { width = frame.clientWidth || 1; pages = doc ? Math.max(1, Math.round(doc.scrollingElement.scrollWidth / width)) : 1; };
  const showPage = (number) => { page = Math.max(0, Math.min(pages - 1, number)); if (doc) doc.scrollingElement.scrollLeft = page * width; };
  const showRect = (rect) => { if (rect) showPage(Math.floor((rect.left + doc.scrollingElement.scrollLeft) / width)); };

  async function go(index, target = { fraction: 0 }) {
    if (index < 0 || index >= env.chapters.length) return;
    const mine = ++turn;
    chapter = index;
    doc = null;
    loaded = false;
    restyle();
    await new Promise((done) => { frame.onload = done; frame.src = env.url(index); });
    if (mine !== turn || !frame.contentDocument?.documentElement) return;
    doc = frame.contentDocument;
    restyle();
    env.attach(doc, index);
    if (touch()) {
      gestures(doc, {
        swipes: () => !doc.getSelection()?.toString(),
        swipe: (way) => ((way > 0) === !env.rtl ? next() : previous()),
      });
    }
    doc.addEventListener('click', (event) => {
      if (event.defaultPrevented || doc.getSelection()?.toString()) return;
      const x = event.clientX / width;
      if (x < 0.25) (env.rtl ? next : previous)();
      else if (x > 0.75) (env.rtl ? previous : next)();
      else if (touch()) env.controls();
    });
    doc.addEventListener('wheel', (event) => {
      if (event.ctrlKey) return;
      event.preventDefault();
      const now = Date.now();
      if (now - wheelAt < 220 || Math.abs(event.deltaY) < 4) return;
      wheelAt = now;
      (event.deltaY > 0 ? next : previous)();
    }, { passive: false });
    await ready(doc);
    if (mine !== turn) return;
    loaded = true;
    measure();
    if (target.page === 'last') showPage(pages - 1);
    else {
      showPage(Math.round((target.fraction ?? 0) * (pages - 1)));
      showRect(targetRect(doc, target));
    }
    env.changed();
  }

  function next() {
    if (page < pages - 1) { showPage(page + 1); env.changed(); }
    else if (chapter < env.chapters.length - 1) go(chapter + 1);
    else env.changed();
  }

  function previous() {
    if (page > 0) { showPage(page - 1); env.changed(); }
    else if (chapter > 0) go(chapter - 1, { page: 'last' });
  }

  return {
    element: frame,
    go, next, previous,
    position: () => ({ chapter, fraction: fraction() }),
    where: () => `page ${page + 1} of ${pages}`,
    atEnd: () => loaded && chapter === env.chapters.length - 1 && page >= pages - 1,
    selection: () => doc?.getSelection()?.toString() ?? '',
    docs: () => (doc ? [[chapter, doc]] : []),
    async refresh() { if (!loaded) return; const keep = fraction(); restyle(); await nextFrame(); measure(); showPage(Math.round(keep * (pages - 1))); env.changed(); },
    destroy() { turn++; },
  };
}

/** All chapters below each other in one scrolling column, loaded when they come near. */
function scrollEngine(env) {
  const column = h('div', { class: 'scroll-book' });
  const slots = new Map(); // chapter index: { frame, doc, observer }
  let turn = 0;
  let filling = false;
  let reportQueued = false;
  const loaded = () => [...slots.values()].some((slot) => slot.doc && heightOf(slot) > 0);

  const ordered = () => [...slots.keys()].sort((a, b) => a - b);
  const heightOf = (slot) => slot.frame.offsetHeight;

  function fit(slot) {
    if (!slot.doc) return;
    const before = slot.frame.offsetTop < column.scrollTop ? heightOf(slot) : null;
    const height = Math.ceil(slot.doc.documentElement.scrollHeight);
    if (height === heightOf(slot)) return;
    slot.frame.style.height = `${height}px`;
    if (before !== null) column.scrollTop += height - before; // a chapter above grew: keep the text in view still
  }

  async function add(index, mine) {
    if (slots.has(index) || index < 0 || index >= env.chapters.length) return null;
    const frame = newFrame();
    frame.classList.add('chapter-frame');
    frame.style.height = '0px';
    const slot = { frame, doc: null, observer: null };
    slots.set(index, slot);
    const after = ordered().find((at) => at > index);
    if (after !== undefined) column.insertBefore(frame, slots.get(after).frame); else column.append(frame);
    await new Promise((done) => { frame.onload = done; frame.src = env.url(index); });
    if (mine !== turn || !frame.contentDocument?.documentElement) return null;
    slot.doc = frame.contentDocument;
    dress(slot.doc, bookStyle(false, 0));
    env.attach(slot.doc, index);
    if (touch()) {
      slot.doc.addEventListener('click', (event) => { if (!event.defaultPrevented && !slot.doc.getSelection()?.toString()) env.controls(); });
    }
    await ready(slot.doc);
    if (mine !== turn) return null;
    fit(slot);
    slot.observer = new ResizeObserver(() => fit(slot));
    slot.observer.observe(slot.doc.documentElement);
    return slot;
  }

  /** Load chapters until there is at least one screen of text above and two below. */
  async function fill() {
    if (filling) return;
    filling = true;
    const mine = turn;
    try {
      for (;;) {
        if (mine !== turn) return;
        const keys = ordered();
        if (!keys.length) return;
        const room = column.clientHeight;
        if (column.scrollHeight - column.scrollTop - room < room * 2 && keys.at(-1) < env.chapters.length - 1) {
          await add(keys.at(-1) + 1, mine);
        } else if (column.scrollTop < room && keys[0] > 0) {
          await add(keys[0] - 1, mine);
        } else {
          return;
        }
      }
    } finally {
      filling = false;
    }
  }

  function position() {
    const last = ordered().at(-1);
    if (last === env.chapters.length - 1 && column.scrollTop > 0 && column.scrollTop + column.clientHeight >= column.scrollHeight - 8) {
      return { chapter: last, fraction: 1 }; // the end of the book
    }
    const y = column.scrollTop + 1;
    for (const index of ordered()) {
      const slot = slots.get(index);
      const top = slot.frame.offsetTop;
      const height = heightOf(slot);
      if (y < top + height || index === ordered().at(-1)) {
        return { chapter: index, fraction: height ? Math.max(0, Math.min(1, (y - top) / height)) : 0 };
      }
    }
    return { chapter: 0, fraction: 0 };
  }

  function scrollTo(index, target) {
    const slot = slots.get(index);
    if (!slot) return;
    const rect = slot.doc ? targetRect(slot.doc, target) : null;
    const offset = rect ? rect.top - column.clientHeight / 4 : (target.fraction ?? 0) * heightOf(slot);
    column.scrollTop = slot.frame.offsetTop + Math.max(0, offset);
  }

  async function go(index, target = { fraction: 0 }) {
    if (index < 0 || index >= env.chapters.length) return;
    if (!slots.get(index)?.doc) {
      const mine = ++turn;
      for (const slot of slots.values()) slot.observer?.disconnect();
      slots.clear();
      column.replaceChildren();
      if (!await add(index, mine)) return;
    }
    scrollTo(index, target);
    env.changed();
    await fill();
    scrollTo(index, target); // chapters loaded above may have moved it
    env.changed();
  }

  column.addEventListener('scroll', () => {
    env.touch();
    if (reportQueued) return;
    reportQueued = true;
    requestAnimationFrame(() => { reportQueued = false; env.changed(); fill(); });
  });

  const atEnd = () => loaded() && slots.get(ordered().at(-1)).doc && ordered().at(-1) === env.chapters.length - 1 && column.scrollTop + column.clientHeight >= column.scrollHeight - 8;
  const step = (direction) => {
    column.scrollBy({ top: direction * column.clientHeight * 0.9, behavior: 'smooth' });
    if (direction > 0 && atEnd()) env.changed();
  };

  return {
    element: column,
    go,
    next: () => step(1),
    previous: () => step(-1),
    line: (direction) => column.scrollBy({ top: direction * 60 }),
    position,
    where: () => percent(position().fraction),
    atEnd,
    selection: () => {
      for (const slot of slots.values()) {
        const text = slot.doc?.getSelection()?.toString();
        if (text) return text;
      }
      return '';
    },
    docs: () => [...slots].filter(([, slot]) => slot.doc).map(([index, slot]) => [index, slot.doc]),
    async refresh() {
      if (!loaded()) return;
      const keep = position();
      for (const slot of slots.values()) if (slot.doc) dress(slot.doc, bookStyle(false, 0));
      await nextFrame();
      for (const slot of slots.values()) fit(slot);
      scrollTo(keep.chapter, { fraction: keep.fraction });
      env.changed();
    },
    destroy() { turn++; for (const slot of slots.values()) slot.observer?.disconnect(); },
  };
}

export function epubReader(shell) {
  const { data } = shell;
  const itemId = data.item.id;
  const chapters = data.chapters;
  const total = chapters.reduce((sum, c) => sum + c.size, 0);
  const before = [];
  chapters.reduce((sum, c, i) => { before[i] = sum; return sum + c.size; }, 0);
  const indexOf = new Map(chapters.map((c, i) => [c.href, i]));
  const tocChapter = data.toc.map((entry) => indexOf.get(entry.href.split('#')[0]) ?? -1);
  const s = () => state.app.settings;

  const stage = h('div', { class: 'r-stage' });
  const tocBox = h('nav', { class: 'toc', 'aria-label': 'Table of contents' });
  const marksRefresh = {};
  const left = h('div', { class: 'r-panel', hidden: true });
  const right = h('div', { class: 'r-panel right', hidden: true });
  const where = h('span', { class: 'mono soft where-now' });
  const progressBar = h('div', { class: 'bar' }, h('span'));
  let engine = null;
  let layout = null;

  const current = () => engine?.position() ?? { chapter: 0, fraction: 0 };
  const overall = () => {
    const { chapter, fraction } = current();
    return total ? (before[chapter] + fraction * chapters[chapter].size) / total : 0;
  };
  const tocLabel = (chapter = current().chapter) => {
    let label = `Section ${chapter + 1}`;
    tocChapter.forEach((at, i) => { if (at !== -1 && at <= chapter) label = data.toc[i].label; });
    return label;
  };

  function changed() {
    hideBar();
    const { chapter, fraction } = current();
    const f = overall();
    const label = tocLabel(chapter);
    where.textContent = `${label} · ${engine.where()} · ${percent(f)}`;
    progressBar.firstChild.style.width = `${(f * 100).toFixed(1)}%`;
    shell.box.querySelector('.where-detail').textContent = label;
    for (const [i, link] of [...tocBox.children].entries()) link.setAttribute('aria-current', String(tocChapter[i] === chapter && label === data.toc[i].label));
    shell.report({ chapter, fraction: Math.round(fraction * 10000) / 10000 }, f, engine.atEnd());
  }

  // Highlights: drawn with the CSS Custom Highlight API, which leaves the chapter's DOM (and so the pages and the
  // stored text offsets) untouched. painted: each open chapter document and the ranges of its marks.
  const painted = new Map();
  const drawn = (mark) => mark.kind === 'highlight' || (mark.kind === 'note' && mark.quote && Number.isInteger(mark.position.start));

  function paint(doc, index) {
    const view = doc.defaultView;
    if (!view?.CSS?.highlights) return;
    const found = [];
    for (const mark of data.marks) {
      if (mark.position.chapter !== index || !drawn(mark)) continue;
      const range = markRange(doc, mark);
      if (range) found.push({ mark, range });
    }
    for (const name of [...Object.keys(HIGHLIGHTS), 'note']) {
      const ranges = found.filter(({ mark }) => (mark.color || 'note') === name).map(({ range }) => range);
      if (ranges.length) view.CSS.highlights.set(`tr-${name}`, new view.Highlight(...ranges));
      else view.CSS.highlights.delete(`tr-${name}`);
    }
    painted.set(doc, found);
  }
  const repaint = () => { for (const [index, doc] of engine?.docs() ?? []) paint(doc, index); };

  const bar = h('div', { class: 'hl-bar', hidden: true, role: 'toolbar', 'aria-label': 'Highlight' });
  const hideBar = () => { bar.hidden = true; };

  /** A place in a chapter for a new mark, from a range of text. */
  function placeOf(doc, index, range) {
    const start = textOffset(doc, range.startContainer, range.startOffset);
    const end = start + range.toString().length;
    const length = textRoot(doc).textContent.length || 1;
    return { chapter: index, fraction: Math.round((start / length) * 10000) / 10000, start, end };
  }

  /** The text the reader has selected, with where it is. */
  function selected() {
    for (const [index, doc] of engine?.docs() ?? []) {
      const selection = doc.getSelection();
      if (selection && !selection.isCollapsed && selection.rangeCount && selection.toString().trim()) {
        return { doc, index, range: selection.getRangeAt(0), text: selection.toString() };
      }
    }
    return null;
  }

  function showBar(doc, range, buttons) {
    const frame = doc.defaultView.frameElement.getBoundingClientRect();
    const rect = range.getClientRects()[0] ?? range.getBoundingClientRect();
    bar.replaceChildren(...buttons);
    bar.hidden = false;
    const width = bar.offsetWidth;
    const left = Math.max(8, Math.min(innerWidth - width - 8, frame.left + rect.left + rect.width / 2 - width / 2));
    const above = frame.top + rect.top - bar.offsetHeight - 8;
    bar.style.left = `${left}px`;
    // On phones the system shows its own bar above the selected text, so this one goes below it.
    const last = [...range.getClientRects()].at(-1) ?? rect;
    const below = Math.min(innerHeight - bar.offsetHeight - 8, frame.top + last.bottom + 28);
    bar.style.top = `${touch() ? below : above > 60 ? above : frame.top + rect.bottom + 8}px`;
  }

  const dot = (color, pressed, run) => h('button', { type: 'button', class: 'hl-dot', title: color[0].toUpperCase() + color.slice(1),
    'aria-pressed': String(pressed), style: `background: ${HIGHLIGHTS[color]}`, onclick: run });

  function selectionBar(doc, index, range) {
    const quote = range.toString().trim().replace(/\s+/g, ' ');
    const make = (kind, color) => async () => {
      hideBar();
      const position = placeOf(doc, index, range);
      doc.getSelection().removeAllRanges();
      await addMark(kind, { position, quote, color });
    };
    showBar(doc, range, [
      ...Object.keys(HIGHLIGHTS).map((color) => dot(color, false, make('highlight', color))),
      iconButton('edit_note', 'Note', make('note', ''), 'ghost small'),
      iconButton('content_copy', 'Copy', async () => { hideBar(); toast(await copy(range.toString()) ? 'Copied' : 'The text could not be copied', { failed: false }); }, 'ghost small'),
    ]);
  }

  function markBar(doc, mark, range) {
    const save = async (changes) => {
      const updated = await attempt(() => call('update_mark', { mark_id: mark.id, ...changes }));
      if (!updated) return;
      Object.assign(mark, updated);
      repaint();
      marksRefresh.draw?.();
    };
    showBar(doc, range, [
      ...Object.keys(HIGHLIGHTS).map((color) => dot(color, mark.color === color, () => { hideBar(); save({ color }); })),
      iconButton('edit_note', mark.note ? 'Edit note' : 'Add note', async () => {
        hideBar();
        const note = await ask(mark.note ? 'Edit note' : 'Add note', `Note for “${mark.quote.slice(0, 80)}${mark.quote.length > 80 ? '…' : ''}”`, mark.note, { multiline: true });
        if (note !== null) save({ note });
      }, 'ghost small'),
      iconButton('delete', 'Remove', async () => {
        hideBar();
        await attempt(() => call('remove_mark', { mark_id: mark.id }));
        data.marks = data.marks.filter((m) => m.id !== mark.id);
        repaint();
        marksRefresh.draw?.();
      }, 'ghost small'),
    ]);
  }

  /** The highlight under a point of a chapter, if any. */
  function markAt(doc, x, y) {
    const caret = doc.caretPositionFromPoint?.(x, y);
    const node = caret?.offsetNode ?? doc.caretRangeFromPoint?.(x, y)?.startContainer;
    const offset = caret?.offset ?? doc.caretRangeFromPoint?.(x, y)?.startOffset;
    if (!node) return null;
    return (painted.get(doc) ?? []).find(({ range }) => {
      try { return !range.collapsed && range.isPointInRange(node, offset); } catch { return false; }
    }) ?? null;
  }

  /** Listeners every chapter document gets: links, highlights, keys, and "the reader is in use". */
  function attach(doc, index) {
    paint(doc, index);
    doc.addEventListener('mousedown', hideBar);
    if (touch()) { // a long press selects without any mouse event
      let settled = 0;
      doc.addEventListener('selectionchange', () => {
        clearTimeout(settled);
        settled = setTimeout(() => {
          const now = selected();
          if (now && now.doc === doc) selectionBar(doc, index, now.range);
        }, 350);
      });
    }
    doc.addEventListener('mouseup', () => setTimeout(() => {
      const now = selected();
      if (now && now.doc === doc) selectionBar(doc, index, now.range);
    }, 0));
    doc.addEventListener('click', (event) => {
      shell.touch();
      const link = event.target.closest?.('a[href]');
      if (!link) {
        if (doc.getSelection()?.toString()) return;
        const hit = markAt(doc, event.clientX, event.clientY);
        if (hit) { event.preventDefault(); markBar(doc, hit.mark, hit.range); }
        return;
      }
      event.preventDefault();
      const url = new URL(link.getAttribute('href'), doc.location.href);
      const base = new URL(`book/${itemId}/`, location.href);
      if (url.origin === location.origin && url.pathname.startsWith(base.pathname)) {
        const target = indexOf.get(decodeURIComponent(url.pathname.slice(base.pathname.length)));
        if (target !== undefined) go(target, { fragment: url.hash.slice(1) || null });
      } else if (/^https?:$/.test(url.protocol)) {
        attempt(() => call('open_link', { url: url.href }));
      }
    });
    doc.addEventListener('keydown', (event) => { shell.touch(); window.dispatchEvent(new KeyboardEvent('keydown', { key: event.key, ctrlKey: event.ctrlKey })); });
    doc.addEventListener('wheel', shell.touch, { passive: true });
  }

  const env = { chapters, rtl: data.rtl, url: (index) => `book/${itemId}/${encodePath(chapters[index].href)}`, attach, changed, touch: shell.touch, controls: shell.controls };

  /** Build the engine for the chosen layout, at a position. */
  async function build(position) {
    engine?.destroy();
    layout = s().reader_layout;
    engine = layout === 'paged' ? pagedEngine(env) : scrollEngine(env);
    stage.style.background = paper().background;
    shell.background(paper().background);
    stage.replaceChildren(engine.element);
    await engine.go(Math.min(position?.chapter ?? 0, chapters.length - 1), { ...position, fraction: position?.fraction ?? 0 });
  }

  const go = (index, target) => engine.go(index, target);

  /** Add a bookmark, note or highlight. from: the selected text, else the current place (and selection, if any). */
  async function addMark(kind, from = null) {
    let { position, quote, color } = from ?? {};
    if (!from) {
      const now = kind === 'note' ? selected() : null;
      quote = (now?.text ?? '').trim().replace(/\s+/g, ' ');
      position = now ? placeOf(now.doc, now.index, now.range) : current();
      color = '';
    }
    quote = quote.slice(0, 2000);
    let note = '';
    if (kind === 'note') {
      note = await ask('Add note', quote ? `Note for “${quote.slice(0, 80)}${quote.length > 80 ? '…' : ''}”` : 'Note', '', { multiline: true });
      if (note === null) return;
    }
    const label = `${tocLabel(position.chapter)}${layout === 'paged' ? ` · ${engine.where().replace('page ', 'p. ').replace(/ of \d+/, '')}` : ''}`;
    const mark = await attempt(() => call('add_mark', { item_id: itemId, kind, position, label, quote, note, color }));
    if (mark) {
      data.marks.push(mark);
      repaint();
      marksRefresh.draw?.();
      if (kind !== 'highlight') toast(kind === 'note' ? 'Note saved' : 'Bookmark added');
    }
  }

  async function restyle() {
    stage.style.background = paper().background;
    shell.background(paper().background);
    if (s().reader_layout !== layout) await build(current());
    else await engine.refresh();
  }

  // Side panels

  function showLeft() {
    left.hidden = !left.hidden;
    right.hidden = true;
  }

  tocBox.append(...data.toc.map((entry, i) => h('button', { type: 'button', style: `padding-left: ${8 + entry.level * 14}px`,
    onclick: () => { const at = tocChapter[i]; if (at !== -1) go(at, { fragment: entry.href.split('#')[1] ?? null }); } }, entry.label)));
  left.append(h('div', { class: 'row between' }, h('strong', {}, 'Table of Contents'), h('span', { class: 'mono faint' }, `${data.toc.length || chapters.length} entries`)),
    data.toc.length ? tocBox : h('p', { class: 'small faint' }, 'This book has no table of contents.'),
    marksList(data, (position) => go(position.chapter ?? 0, { ...position, fraction: position.fraction ?? 0 }), marksRefresh, repaint));

  function preferences() {
    const set = s();
    const change = async (key, value) => {
      await attempt(() => setSetting(key, value));
      await restyle();
      preferencesDraw();
    };
    const stepper = (key, step, min, max, unit = '', digits = 0) => h('div', { class: 'row' },
      iconButton('remove', 'Smaller', () => change(key, Math.max(min, +(set[key] - step).toFixed(2))), 'small'),
      h('span', { class: 'mono grow', style: 'text-align: center' }, `${Number(set[key]).toFixed(digits)}${unit}`),
      iconButton('add', 'Larger', () => change(key, Math.min(max, +(set[key] + step).toFixed(2))), 'small'));
    return [
      h('strong', {}, 'Reading Preferences'),
      h('span', { class: 'mono soft upper' }, 'Typography'),
      select([['theme', 'Theme font'], ['ubuntu', 'Ubuntu'], ['space-grotesk', 'Space Grotesk'], ['atkinson-hyperlegible', 'Atkinson Hyperlegible'],
        ['alegreya-sans', 'Alegreya Sans'], ['serif', 'Serif'], ['sans', 'Sans serif']], set.reader_font, (v) => change('reader_font', v)),
      h('span', { class: 'mono soft upper' }, 'Font size'), stepper('reader_size', 1, 12, 36, 'px'),
      h('span', { class: 'mono soft upper' }, 'Line height'), stepper('reader_line', 0.05, 1, 2.4, '', 2),
      h('span', { class: 'mono soft upper' }, 'Margins'), stepper('reader_margin', 8, 0, 160, 'px'),
      h('span', { class: 'mono soft upper' }, 'Text width'), stepper('reader_width', 40, 420, 1400, 'px'),
      h('span', { class: 'mono soft upper' }, 'Reader theme'),
      h('div', { class: 'row wrap' }, [['tempest', 'Tempest'], ['obsidian', 'Obsidian'], ['sepia', 'Sepia'], ['paper', 'Paper']]
        .map(([key, label]) => chip(label, set.reader_theme === key, () => change('reader_theme', key)))),
      h('span', { class: 'mono soft upper' }, 'Layout'),
      h('div', { class: 'row wrap' }, chip('Pages', set.reader_layout === 'paged', () => change('reader_layout', 'paged')),
        chip('Endless scrolling', set.reader_layout === 'scroll', () => change('reader_layout', 'scroll')),
        chip('Justified', set.reader_align === 'justify', () => change('reader_align', set.reader_align === 'justify' ? 'start' : 'justify'))),
    ];
  }
  const preferencesDraw = () => { if (right.dataset.mode === 'look') right.replaceChildren(...preferences()); };

  const texts = new Map();
  async function chapterText(index) {
    if (!texts.has(index)) {
      const reply = await fetch(env.url(index));
      const markup = await reply.text();
      let parsed = new DOMParser().parseFromString(markup, 'application/xhtml+xml');
      if (parsed.querySelector('parsererror')) parsed = new DOMParser().parseFromString(markup, 'text/html');
      texts.set(index, (parsed.body ?? parsed.documentElement).textContent.replace(/\s+/g, ' '));
    }
    return texts.get(index);
  }

  function searchPanel() {
    const input = h('input', { class: 'field', type: 'search', placeholder: 'Search inside the book' });
    const results = h('div', { class: 'stack' });
    const run = async () => {
      const query = input.value.trim();
      if (query.length < 2) return;
      results.replaceChildren(h('div', { class: 'loading' }));
      const hits = [];
      const lower = query.toLowerCase();
      for (let i = 0; i < chapters.length && hits.length < 200; i++) {
        const text = await chapterText(i);
        const low = text.toLowerCase();
        let nth = 0;
        for (let at = low.indexOf(lower); at !== -1 && hits.length < 200; at = low.indexOf(lower, at + lower.length)) {
          hits.push({ chapter: i, nth: nth++, fraction: at / Math.max(1, text.length), before: text.slice(Math.max(0, at - 50), at), match: text.slice(at, at + query.length), after: text.slice(at + query.length, at + query.length + 50) });
        }
      }
      results.replaceChildren(h('span', { class: 'mono soft' }, `${hits.length}${hits.length === 200 ? '+' : ''} matches`),
        ...hits.map((hit) => h('button', { type: 'button', class: 'searchhit small', onclick: () => go(hit.chapter, { fraction: hit.fraction, find: query, nth: hit.nth }) },
          '…', hit.before, h('mark', {}, hit.match), hit.after, '…')));
    };
    input.addEventListener('keydown', (event) => { if (event.key === 'Enter') run(); });
    setTimeout(() => input.focus(), 0);
    return [h('strong', {}, 'Search Inside Book'), h('div', { class: 'row' }, input, iconButton('search', 'Search', run, 'small')), results];
  }

  function showRight(mode) {
    if (!right.hidden && right.dataset.mode === mode) { right.hidden = true; return; }
    right.dataset.mode = mode;
    right.replaceChildren(...(mode === 'look' ? preferences() : searchPanel()));
    right.hidden = false;
    left.hidden = true;
  }

  shell.box.replaceChildren(
    shell.top(
      button('TOC', showLeft, { style: 'ghost small', symbol: 'toc' }),
      button('Bookmark', () => addMark('bookmark'), { style: 'ghost small', symbol: 'bookmark_add' }),
      button('Add Note', () => addMark('note'), { style: 'ghost small', symbol: 'edit_note' }),
      button('Find', () => showRight('search'), { style: 'ghost small', symbol: 'search' }),
      button('Aa', () => showRight('look'), { style: 'ghost small', title: 'Reading preferences' })),
    h('div', { class: 'r-body' }, left, stage, right), bar,
    h('div', { class: 'r-bottom' },
      shell.skip(data.previous, 'skip_previous', 'Previous'),
      button('Prev Chapter', () => go(current().chapter - 1), { style: 'ghost small phone-hide', symbol: 'chevron_left' }),
      h('div', { class: 'row grow', style: 'justify-content: center; gap: 16px' }, where, progressBar),
      button('Next Chapter', () => go(current().chapter + 1), { style: 'ghost small phone-hide', symbol: 'chevron_right' }),
      shell.skip(data.next, 'skip_next', 'Next')));
  const themeChanged = () => restyle();
  window.addEventListener('tempest-theme', themeChanged);

  return {
    start: (position) => build(position),
    key(event) {
      const scrolling = layout === 'scroll';
      if (scrolling && (event.key === 'ArrowDown' || event.key === 'ArrowUp')) {
        event.preventDefault();
        engine.line(event.key === 'ArrowDown' ? 1 : -1);
        return;
      }
      const forward = ['ArrowRight', 'PageDown', ' ', 'ArrowDown'];
      const back = ['ArrowLeft', 'PageUp', 'ArrowUp'];
      let direction = forward.includes(event.key) ? 1 : back.includes(event.key) ? -1 : 0;
      if (scrolling && (event.key === 'ArrowLeft' || event.key === 'ArrowRight')) direction = 0;
      if (data.rtl && (event.key === 'ArrowLeft' || event.key === 'ArrowRight')) direction = -direction;
      if (!direction) {
        if (event.key === 'b') addMark('bookmark');
        if (event.key === 't') showLeft();
        return;
      }
      event.preventDefault();
      (direction > 0 ? engine.next : engine.previous)();
    },
    resize: () => engine?.refresh(),
    close() { window.removeEventListener('tempest-theme', themeChanged); engine?.destroy(); },
  };
}
