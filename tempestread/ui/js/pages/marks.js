// Bookmarks & Notes of all books, searchable, with export.

import { call } from '../api.js';
import { attempt, button, confirm, empty, h, icon, iconButton } from '../dom.js';
import { MARK_COLORS, MARK_ICONS, MARK_KINDS } from '../format.js';

function exportText(marks) {
  const lines = ['# TempestRead — Bookmarks, Notes & Highlights', ''];
  let last = null;
  for (const mark of [...marks].sort((a, b) => a.item_title.localeCompare(b.item_title) || a.created.localeCompare(b.created))) {
    if (mark.item_title !== last) { lines.push(`## ${mark.item_title}`, ''); last = mark.item_title; }
    lines.push(`- ${MARK_KINDS[mark.kind] ?? mark.kind}${mark.color ? ` (${mark.color})` : ''} · ${mark.label} · ${mark.created.slice(0, 10)}`);
    if (mark.quote) lines.push(`  > ${mark.quote.replace(/\n/g, ' ')}`);
    if (mark.note) lines.push(`  ${mark.note.replace(/\n/g, '\n  ')}`);
  }
  return lines.join('\n') + '\n';
}

export async function marks(view) {
  let all = await call('all_marks');
  let text = '';
  const draw = () => {
    const shown = all.filter((m) => !text || [m.item_title, m.quote, m.note, m.label].some((v) => v?.toLowerCase().includes(text)));
    const search = h('input', { class: 'field', type: 'search', placeholder: 'Search marks…', value: text, oninput: (event) => {
      text = event.target.value.toLowerCase();
      const at = event.target.selectionStart;
      draw();
      const again = document.querySelector('main input[type=search]');
      again.focus();
      again.setSelectionRange(at, at);
    } });
    const download = () => {
      const link = h('a', { href: URL.createObjectURL(new Blob([exportText(shown)], { type: 'text/markdown' })), download: 'TempestRead notes.md' });
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 1000);
    };
    view.show(h('section', {},
      h('div', { class: 'heading' }, h('h1', {}, `Bookmarks, Notes & Highlights (${all.length})`),
        h('div', { class: 'row' }, search, button('Export', download, { symbol: 'download', disabled: !shown.length }))),
      shown.length ? h('div', { class: 'list' }, shown.map((mark) => h('div', { class: 'card line' },
        h('span', { style: mark.color ? `color: ${MARK_COLORS[mark.color]}` : '' }, icon(MARK_ICONS[mark.kind] ?? 'bookmark', mark.color ? 'big' : 'violet big')),
        h('a', { class: 'grow stack', style: 'gap: 4px', href: `#/read/${mark.item_id}?mark=${mark.id}` },
          h('span', { class: 'mono soft' }, `${mark.item_title} · ${mark.label} · ${mark.created.slice(0, 10)}`),
          mark.quote && h('p', { style: 'font-style: italic' }, `“${mark.quote}”`),
          mark.note && h('p', { class: 'soft pre' }, mark.note)),
        iconButton('delete', 'Delete', async () => {
          if (await confirm('Delete', 'Delete this mark?', 'Delete')) {
            await attempt(() => call('remove_mark', { mark_id: mark.id }));
            all = all.filter((m) => m.id !== mark.id);
            draw();
          }
        }, 'ghost small'))))
        : empty('bookmark', all.length ? 'No mark matches the search.' : 'No bookmarks, notes or highlights yet. Add them while reading.')));
  };
  draw();
  return async () => { all = await call('all_marks'); draw(); };
}
