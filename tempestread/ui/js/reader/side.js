// The list of bookmarks and notes in the side panel of both readers.

import { call } from '../api.js';
import { attempt, h, iconButton } from '../dom.js';
import { MARK_KINDS, MARK_COLORS } from '../format.js';

/** The list of bookmarks, notes and highlights, for the side panel of both readers. changed: after a delete. */
export function marksList(data, jump, refresh, changed = () => {}) {
  const box = h('div', { class: 'stack' });
  const draw = () => {
    box.replaceChildren(h('div', { class: 'row between' }, h('strong', {}, 'Marks'), h('span', { class: 'mono faint' }, String(data.marks.length))),
      ...(data.marks.length ? data.marks.map((mark) => h('div', { class: 'mark', onclick: () => jump(mark.position) },
        h('div', { class: 'row between' }, h('span', { class: 'mono soft row', style: 'gap: 6px' },
          mark.color && h('span', { class: 'swatch-dot', style: `background: ${MARK_COLORS[mark.color]}` }), `${MARK_KINDS[mark.kind]} · ${mark.label}`),
          iconButton('close', 'Delete', async (event) => {
            event.stopPropagation();
            await attempt(() => call('remove_mark', { mark_id: mark.id }));
            data.marks = data.marks.filter((m) => m.id !== mark.id);
            draw();
            changed();
          }, 'ghost small')),
        mark.quote && h('span', { class: 'small quote' }, `“${mark.quote}”`),
        mark.note && h('span', { class: 'small' }, mark.note))) : [h('p', { class: 'small faint' }, 'None yet.')]));
  };
  draw();
  refresh.draw = draw;
  return box;
}
