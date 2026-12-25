// A chapter of an online novel. The source gives HTML; only its text is taken, into elements TempestRead makes
// itself, so nothing of the website (scripts, pictures, styles, links) ever reaches the page.

import { h } from '../dom.js';
import { gestures, touch } from '../phone.js';
import { state } from '../state.js';
import { FONTS, paper } from './epub.js';

const SKIP = new Set(['script', 'style', 'noscript', 'template', 'iframe', 'object', 'embed', 'svg', 'math', 'head', 'title', 'button', 'select', 'textarea']);
const BLOCKS = new Set(['p', 'div', 'section', 'article', 'li', 'blockquote', 'pre', 'tr', 'dd', 'dt', 'figcaption', 'center', 'main',
  'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'hr', 'ul', 'ol', 'table', 'header', 'footer']);

/** Paragraphs of an HTML text: [{ heading, text }]. DOMParser makes an inert document: nothing in it runs or loads. */
export function paragraphs(html) {
  const page = new DOMParser().parseFromString(String(html), 'text/html');
  const found = [];
  let words = '';
  let heading = false;
  const flush = () => {
    const text = words.replace(/\s+/g, ' ').trim();
    if (text) found.push({ heading, text });
    words = '';
    heading = false;
  };
  const walk = (node) => {
    for (const child of node.childNodes) {
      if (child.nodeType === Node.TEXT_NODE) { words += child.data; continue; }
      if (child.nodeType !== Node.ELEMENT_NODE) continue;
      const name = child.localName;
      if (SKIP.has(name)) continue;
      if (name === 'br') { flush(); continue; }
      const block = BLOCKS.has(name);
      if (block) flush();
      walk(child);
      if (block) { heading = /^h[1-6]$/.test(name); flush(); }
    }
  };
  walk(page.body ?? page);
  flush();
  return found;
}

export function novelReader(shell) {
  const { data } = shell;
  const set = () => state.app.settings;
  const text = h('article', { class: 'novel' });
  const stage = h('div', { class: 'r-stage novel-stage' }, text);

  function style() {
    const s = set();
    const colors = paper();
    stage.style.background = colors.background;
    shell.background(colors.background);
    Object.assign(text.style, {
      color: colors.text, fontSize: `${s.reader_size}px`, lineHeight: String(s.reader_line), textAlign: s.reader_align,
      maxWidth: `${s.reader_width}px`, padding: `32px ${s.reader_margin}px 64px`,
      fontFamily: s.reader_font === 'theme' ? getComputedStyle(document.body).fontFamily : FONTS[s.reader_font] ?? '',
    });
    text.style.setProperty('--paragraph', `${s.reader_paragraph}em`);
  }

  const parts = paragraphs(data.html);
  text.append(...(parts.length ? parts.map((part) => h(part.heading ? 'h2' : 'p', {}, part.text))
    : [h('p', { class: 'soft' }, 'This chapter has no text.')]));
  const end = h('div', { class: 'row', style: 'justify-content: center; gap: 12px; margin-top: 32px' },
    data.previous && h('button', { type: 'button', class: 'btn', onclick: () => shell.go(data.previous) }, 'Previous chapter'),
    data.next && h('button', { type: 'button', class: 'btn primary', onclick: () => shell.go(data.next) }, 'Next chapter'));
  text.append(end);

  shell.box.replaceChildren(shell.top(), h('div', { class: 'r-body' }, stage));
  style();
  // The end of the text counts as read, once.
  let finished = false;
  const atEnd = () => {
    if (finished || stage.scrollTop + stage.clientHeight < stage.scrollHeight - end.offsetHeight - 80) return;
    finished = true;
    shell.report({}, 1, true);
  };
  stage.addEventListener('scroll', atEnd, { passive: true });
  if (touch()) gestures(stage, { tap: () => { if (!getSelection()?.toString()) shell.controls(); } });

  return {
    async start() { stage.scrollTo(0, 0); requestAnimationFrame(atEnd); },
    key(event) {
      const page = stage.clientHeight * 0.85;
      const steps = { ArrowDown: 60, ArrowUp: -60, PageDown: page, PageUp: -page, ' ': page };
      if (event.key === 'ArrowRight' && data.next) { shell.go(data.next); return; }
      if (event.key === 'ArrowLeft' && data.previous) { shell.go(data.previous); return; }
      if (event.key === 'Home') { stage.scrollTo({ top: 0 }); return; }
      if (event.key === 'End') { stage.scrollTo({ top: stage.scrollHeight }); return; }
      if (!steps[event.key]) return;
      event.preventDefault();
      stage.scrollBy({ top: steps[event.key], behavior: 'smooth' });
    },
    resize: style,
  };
}
