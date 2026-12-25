// The manga and comic reader: single or double pages, right to left or left to right, or a vertical strip.
// A position is { page }: the index of the first page shown.

import { call } from '../api.js';
import { attempt, button, chip, copy, h, iconButton, toast } from '../dom.js';
import { gestures, touch } from '../phone.js';
import { android, setSetting, state } from '../state.js';
import { marksList } from './side.js';

export function comicReader(shell) {
  const { data } = shell;
  const itemId = data.item.id;
  const count = data.pages;
  const s = () => state.app.settings;
  const kind = data.series.kind;
  // Manga and comics have their own default direction; books (PDF) read left to right.
  let direction = data.series.direction ?? (kind === 'manga' ? s().manga_direction : kind === 'comic' ? s().comic_direction : 'ltr');
  if (touch() && data.webtoon && !data.series.direction) direction = 'vertical';
  let page = 0;
  let zoom = 1;
  let observer = null;
  let closed = false;
  let wheelAt = 0;
  const pdf = data.item.format === 'pdf';
  let found = null; // the search hit shown on its page: { page, boxes }

  const online = data.online === true; // a chapter of an online source: no bookmarks, nothing saved
  const url = (n) => (online ? data.pageUrls[n] ?? '' : `page/${itemId}/${n}`);
  const strip = () => direction === 'vertical';
  const double = () => !strip() && s().manga_layout === 'double';
  const spreadStart = (n) => (!double() || n === 0 ? n : n % 2 === 1 ? n : n - 1);
  const spreadPages = (start) => (double() && start > 0 && start + 1 < count ? [start, start + 1] : [start]);
  const lastShown = () => (strip() ? page : spreadPages(spreadStart(page)).at(-1));

  const view = h('div', { class: 'comic' });
  const stage = h('div', { class: 'r-stage' }, view);
  const zones = [h('div', { class: 'zone left', onclick: () => (direction === 'rtl' ? next() : previous()) }),
    h('div', { class: 'zone right', onclick: () => (direction === 'rtl' ? previous() : next()) })];
  const marksRefresh = {};
  const left = h('div', { class: 'r-panel', hidden: true });
  const right = h('div', { class: 'r-panel right', hidden: true });
  const where = h('span', { class: 'mono soft where-now' });
  const slider = h('input', { type: 'range', min: 1, max: count, value: 1, 'aria-label': 'Page', style: 'max-width: 420px',
    oninput: (event) => go(Number(event.target.value) - 1) });

  function report() {
    const shown = lastShown();
    where.textContent = `Page ${page + 1}${shown !== page ? `–${shown + 1}` : ''} of ${count}`;
    slider.value = String(page + 1);
    slider.style.direction = direction === 'rtl' ? 'rtl' : 'ltr';
    shell.report({ page }, count ? (shown + 1) / count : 0, shown >= count - 1);
  }

  function sizeImages() {
    const fit = s().manga_fit;
    view.className = `comic ${strip() ? 'strip' : `fit-${fit}`} ${double() ? 'double' : ''} ${zoom > 1 ? 'zoomed' : ''}`;
    view.style.setProperty('--zoom', String(zoom));
    shell.background(s().manga_background);
    view.style.setProperty('--gap', `${double() || strip() ? s().manga_gap : 0}px`);
    stage.style.background = s().manga_background;
    for (const img of view.querySelectorAll('img')) {
      img.style.flex = img.style.height = img.style.width = img.style.maxHeight = img.style.maxWidth = '';
      if (zoom === 1 || strip()) continue;
      if (fit === 'width') img.style.width = `${(double() ? 50 : 100) * zoom}%`;
      else if (fit === 'height' && img.naturalWidth) { // the fitted size, enlarged: a narrow window fits to the width
        const fitted = Math.min(stage.clientWidth / (double() ? 2 : 1) / img.naturalWidth, stage.clientHeight / img.naturalHeight);
        img.style.maxHeight = 'none'; img.style.maxWidth = 'none'; img.style.flex = 'none';
        img.style.width = `${img.naturalWidth * fitted * zoom}px`;
      } else { img.style.maxHeight = 'none'; img.style.maxWidth = 'none'; img.style.height = `${stage.clientHeight * zoom}px`; }
    }
    if (strip()) view.style.setProperty('--strip', `${Math.round(900 * zoom)}px`);
    requestAnimationFrame(paintHits);
  }

  /** Outline the current search hit on its page (boxes are fractions of the page). */
  function paintHits() {
    view.querySelectorAll('.pdf-hit').forEach((mark) => mark.remove());
    if (!found) return;
    const img = view.querySelector(`img[data-page="${found.page}"]`);
    if (!img) return;
    if (!img.complete || !img.naturalWidth) { img.addEventListener('load', paintHits, { once: true }); return; }
    for (const [x, y, w, height] of found.boxes) {
      view.append(h('div', { class: 'pdf-hit', style: `left: ${img.offsetLeft + x * img.offsetWidth - 2}px; top: ${img.offsetTop + y * img.offsetHeight - 2}px; `
        + `width: ${w * img.offsetWidth + 4}px; height: ${height * img.offsetHeight + 4}px` }));
    }
  }

  function preload(from) {
    for (let n = from; n < Math.min(count, from + 4); n++) {
      const img = new Image();
      if (touch()) img.addEventListener('load', () => looksLikeStrip(img), { once: true });
      img.src = url(n);
    }
  }

  function drawPaged() {
    observer?.disconnect();
    const start = spreadStart(page);
    page = start;
    const shown = spreadPages(start).map((n) => h('img', { src: url(n), alt: `Page ${n + 1}`, draggable: 'false', 'data-page': n }));
    if (direction === 'rtl') shown.reverse();
    view.replaceChildren(...shown);
    view.style.flexDirection = '';
    stage.replaceChildren(...(touch() ? [view] : [view, ...zones]));
    sizeImages();
    view.scrollTo(0, 0);
    if (touch()) for (const img of shown) img.addEventListener('load', () => looksLikeStrip(img), { once: true });
    preload(start + shown.length);
  }

  /** Webtoons come as very tall pictures: without a chosen direction, they are shown as a strip. */
  function looksLikeStrip(img) {
    if (closed || pdf || data.series.direction || strip() || img.naturalHeight < img.naturalWidth * 1.8) return;
    direction = 'vertical';
    draw();
    optionsDraw();
  }

  function drawStrip() {
    observer?.disconnect();
    const images = Array.from({ length: count }, (_, n) => h('img', { src: url(n), alt: `Page ${n + 1}`, loading: n < page + 3 && n >= page - 1 ? 'eager' : 'lazy',
      'data-page': n, draggable: 'false', onload: (event) => event.target.setAttribute('data-loaded', '') }));
    view.replaceChildren(...images, h('div', { class: 'strip-end' },
      data.previous && button('Previous', () => shell.go(data.previous), { symbol: 'skip_previous' }),
      data.next ? button('Next', () => shell.go(data.next), { style: 'primary', symbol: 'skip_next' }) : h('span', { class: 'soft' }, 'No newer one yet')));
    stage.replaceChildren(view);
    sizeImages();
    images[page]?.scrollIntoView();
    const visible = new Map();
    observer = new IntersectionObserver((records) => {
      for (const record of records) visible.set(Number(record.target.dataset.page), record.intersectionRatio);
      const seen = [...visible.entries()].filter(([, ratio]) => ratio > 0).map(([n]) => n);
      if (!seen.length) return;
      const top = Math.min(...seen);
      const bottom = Math.max(...seen);
      const reachedEnd = bottom === count - 1 && (visible.get(count - 1) ?? 0) > 0.6;
      const now = reachedEnd ? count - 1 : top;
      if (now !== page) { page = now; report(); }
    }, { root: view, threshold: [0, 0.6, 1] });
    images.forEach((img) => observer.observe(img));
  }

  function draw() {
    if (strip()) drawStrip(); else drawPaged();
    report();
  }

  function go(n) {
    page = Math.max(0, Math.min(count - 1, n));
    if (strip()) view.querySelector(`img[data-page="${page}"]`)?.scrollIntoView();
    else drawPaged();
    report();
  }

  function next() {
    shell.touch();
    if (strip()) { view.scrollBy({ top: view.clientHeight * 0.85, behavior: 'smooth' }); return; }
    if (zoom > 1 && !touch() && view.scrollHeight > view.clientHeight + view.scrollTop + 4) { view.scrollBy({ top: view.clientHeight * 0.85, behavior: 'smooth' }); return; }
    const after = spreadStart(page) + spreadPages(spreadStart(page)).length;
    if (after < count) go(after);
    else { report(); if (data.next) toast(online ? 'End of this chapter' : 'End of this file', { action: 'Next', run: () => shell.go(data.next) }); }
  }

  function previous() {
    shell.touch();
    if (strip()) { view.scrollBy({ top: -view.clientHeight * 0.85, behavior: 'smooth' }); return; }
    if (page === 0) return;
    const target = double() ? spreadStart(Math.max(0, spreadStart(page) - 1)) : page - 1;
    go(target);
  }

  function setZoom(value) {
    zoom = Math.max(1, Math.min(4, Math.round(value * 4) / 4));
    sizeImages();
  }

  /** Zoom so that the place under (x, y) of the window stays there. */
  function zoomAt(value, x, y) {
    const box = view.getBoundingClientRect();
    const target = document.elementFromPoint(x, y)?.closest?.('.comic img') ?? view.querySelector('img');
    if (!target) return;
    const was = target.getBoundingClientRect();
    const across = (x - was.left) / Math.max(1, was.width);
    const down = (y - was.top) / Math.max(1, was.height);
    zoom = Math.max(1, Math.min(4, value));
    sizeImages();
    const now = target.getBoundingClientRect();
    view.scrollBy({ left: now.left + across * now.width - Math.max(box.left, Math.min(box.right, x)),
      top: now.top + down * now.height - Math.max(box.top, Math.min(box.bottom, y)), behavior: 'instant' });
  }

  if (touch()) {
    let start = null;
    let queued = 0;
    gestures(stage, {
      width: () => stage.clientWidth,
      tap: (x) => {
        shell.touch();
        if (strip() || (x >= 0.3 && x <= 0.7)) shell.controls();
        else if ((x > 0.7) === (direction !== 'rtl')) next(); else previous();
      },
      double: (x, y) => { zoomAt(zoom > 1 ? 1 : 2, x, y); optionsDraw(); },
      swipes: () => !strip() && zoom === 1,
      swipe: (way) => ((way > 0) === (direction !== 'rtl') ? next() : previous()),
      pinch: {
        start: (x, y) => { start = { x, y, zoom }; },
        move: (factor) => {
          cancelAnimationFrame(queued);
          queued = requestAnimationFrame(() => zoomAt(start.zoom * factor, start.x, start.y));
        },
        end: () => { if (zoom < 1.08) { cancelAnimationFrame(queued); zoom = 1; sizeImages(); } optionsDraw(); },
      },
    });
  }

  async function addMark() {
    const mark = await attempt(() => call('add_mark', { item_id: itemId, kind: 'bookmark', position: { page }, label: `p. ${page + 1}` }));
    if (mark) { data.marks.push(mark); marksRefresh.draw?.(); toast('Bookmark added'); }
  }

  function options() {
    const set = s();
    const change = async (key, value) => { await attempt(() => setSetting(key, value)); draw(); optionsDraw(); };
    const setDirection = async (value) => {
      direction = value;
      if (online) data.remember?.(value);
      else await attempt(() => call('update_series', { series_id: data.series.id, changes: { direction: value } }));
      draw();
      optionsDraw();
    };
    return [
      h('strong', {}, kind === 'manga' ? 'Manga Reader' : kind === 'comic' ? 'Comic Reader' : 'Page Reader'),
      h('span', { class: 'mono soft upper' }, online ? 'Direction (this title)' : 'Direction (this series)'),
      h('div', { class: 'row wrap' }, [['rtl', 'RTL (Japanese)'], ['ltr', 'LTR (Western)'], ['vertical', 'Webtoon Strip']]
        .map(([key, label]) => chip(label, direction === key, () => setDirection(key)))),
      h('span', { class: 'mono soft upper' }, 'Pages'),
      h('div', { class: 'row wrap' }, chip('Single', set.manga_layout === 'single', () => change('manga_layout', 'single')),
        chip('Double', set.manga_layout === 'double', () => change('manga_layout', 'double'))),
      h('span', { class: 'mono soft upper' }, 'Fit'),
      h('div', { class: 'row wrap' }, [['height', 'Height'], ['width', 'Width'], ['original', 'Original']]
        .map(([key, label]) => chip(label, set.manga_fit === key, () => change('manga_fit', key)))),
      h('span', { class: 'mono soft upper' }, 'Zoom'),
      h('div', { class: 'row' }, iconButton('zoom_out', 'Zoom out (-)', () => { setZoom(zoom - 0.25); optionsDraw(); }, 'small'),
        h('span', { class: 'mono grow', style: 'text-align: center' }, `${Math.round(zoom * 100)}%`),
        iconButton('zoom_in', 'Zoom in (+)', () => { setZoom(zoom + 0.25); optionsDraw(); }, 'small')),
      h('span', { class: 'mono soft upper' }, 'Background'),
      h('div', { class: 'row wrap' }, [['#000000', 'Black'], ['#151D1E', 'Dark'], ['#FFFFFF', 'White']]
        .map(([key, label]) => chip(label, set.manga_background.toUpperCase() === key, () => change('manga_background', key)))),
    ];
  }
  const optionsDraw = () => { if (!right.hidden && right.dataset.mode === 'look') right.replaceChildren(...options()); };

  function searchPanel() {
    const input = h('input', { class: 'field', type: 'search', placeholder: 'Search inside the PDF' });
    const results = h('div', { class: 'stack' });
    const run = async () => {
      const query = input.value.trim();
      if (query.length < 2) return;
      results.replaceChildren(h('div', { class: 'loading' }));
      const hits = await attempt(() => call('pdf_search', { item_id: itemId, query }));
      if (!hits) { results.replaceChildren(); return; }
      results.replaceChildren(h('span', { class: 'mono soft' }, hits.length ? `${hits.length}${hits.length === 200 ? '+' : ''} matches` : 'No matches. A scanned PDF has no text to search.'),
        ...hits.map((hit) => h('button', { type: 'button', class: 'searchhit small', onclick: () => { found = hit; go(hit.page); paintHits(); } },
          h('span', { class: 'mono accent' }, `p. ${hit.page + 1} `), '…', hit.before, h('mark', {}, hit.match), hit.after, '…')));
    };
    input.addEventListener('keydown', (event) => { if (event.key === 'Enter') run(); });
    setTimeout(() => input.focus(), 0);
    return [h('strong', {}, 'Search Inside PDF'), h('div', { class: 'row' }, input, iconButton('search', 'Search', run, 'small')), results];
  }

  function showRight(mode) {
    if (!right.hidden && right.dataset.mode === mode) { right.hidden = true; return; }
    right.dataset.mode = mode;
    right.replaceChildren(...(mode === 'look' ? options() : searchPanel()));
    right.hidden = false;
    left.hidden = true;
  }

  async function copyText() {
    const text = await attempt(() => call('pdf_text', { item_id: itemId, page }));
    if (text === undefined) return;
    const pages = spreadPages(spreadStart(page));
    let all = text;
    if (!strip() && pages.length > 1) all += `\n\n${await attempt(() => call('pdf_text', { item_id: itemId, page: pages[1] })) ?? ''}`;
    if (!all.trim()) { toast('This page has no text (it may be a scan)', { failed: true }); return; }
    if (!await copy(all.trim())) { toast('The text could not be copied', { failed: true }); return; }
    toast(pages.length > 1 && !strip() ? 'Text of both pages copied' : 'Text of the page copied');
  }

  if (data.toc?.length) {
    left.append(h('strong', {}, 'Contents'), h('nav', { class: 'toc', 'aria-label': 'Table of contents', style: 'margin-bottom: 18px' },
      ...data.toc.map((entry) => h('button', { type: 'button', style: `padding-left: ${8 + entry.level * 14}px`, onclick: () => go(entry.page) },
        entry.label, h('span', { class: 'mono faint', style: 'float: right' }, String(entry.page + 1))))));
  }
  if (!online) left.append(marksList(data, (position) => go(position.page ?? 0), marksRefresh));
  stage.addEventListener('wheel', (event) => {
    shell.touch();
    if (event.ctrlKey) { event.preventDefault(); setZoom(zoom - Math.sign(event.deltaY) * 0.25); return; }
    if (strip() || (zoom > 1)) return;
    event.preventDefault();
    const now = Date.now();
    if (now - wheelAt < 250 || Math.abs(event.deltaY) < 4) return;
    wheelAt = now;
    (event.deltaY > 0 ? next : previous)();
  }, { passive: false });
  stage.addEventListener('scroll', shell.touch, true);

  shell.box.replaceChildren(
    shell.top(
      !online && button(data.toc?.length ? 'Contents' : 'Marks', () => { left.hidden = !left.hidden; right.hidden = true; }, { style: 'ghost small', symbol: data.toc?.length ? 'toc' : 'bookmarks' }),
      !online && button('Bookmark', addMark, { style: 'ghost small', symbol: 'bookmark_add' }),
      pdf && !android() && button('Find', () => showRight('search'), { style: 'ghost small', symbol: 'search' }),
      pdf && !android() && button('Copy text', copyText, { style: 'ghost small', symbol: 'content_copy' }),
      button('Options', () => showRight('look'), { style: 'ghost small', symbol: 'tune' })),
    h('div', { class: 'r-body' }, left, stage, right),
    h('div', { class: 'r-bottom' },
      shell.skip(data.previous, 'skip_previous', 'Previous'),
      button('Previous', () => (direction === 'rtl' ? next() : previous()), { style: 'ghost small phone-hide', symbol: 'chevron_left' }),
      h('div', { class: 'row grow', style: 'justify-content: center; gap: 16px' }, where, slider),
      button('Next', () => (direction === 'rtl' ? previous() : next()), { style: 'ghost small phone-hide', symbol: 'chevron_right' }),
      shell.skip(data.next, 'skip_next', 'Next')));

  return {
    async start(position) {
      page = Math.max(0, Math.min(count - 1, position?.page ?? 0));
      draw();
    },
    key(event) {
      const keys = { ArrowRight: direction === 'rtl' ? -1 : 1, ArrowLeft: direction === 'rtl' ? 1 : -1, PageDown: 1, PageUp: -1, ' ': 1 };
      if (strip()) { keys.ArrowDown = 1; keys.ArrowUp = -1; }
      if (event.key === '+' || event.key === '=') { setZoom(zoom + 0.25); return; }
      if (event.key === '-') { setZoom(zoom - 0.25); return; }
      if (event.key === 'b' && !online) { addMark(); return; }
      if (event.key === 'Home') { go(0); return; }
      if (event.key === 'End') { go(count - 1); return; }
      const step = keys[event.key];
      if (!step) return;
      event.preventDefault();
      (step > 0 ? next : previous)();
    },
    resize: () => sizeImages(),
    close: () => { closed = true; observer?.disconnect(); },
  };
}
