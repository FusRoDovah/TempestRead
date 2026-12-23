// Statistics: what TempestRead recorded about reading, for everything, books or manga. Nothing is estimated.

import { call } from '../api.js';
import { chip, empty, h } from '../dom.js';
import { KINDS, ago, duration, percent, plural, unitName } from '../format.js';

const GROUPS = [['all', 'All'], ['text', 'Books & Light Novels'], ['pictures', 'Manga & Comics']];
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

const dayLabel = (iso, long = false) => {
  const d = new Date(`${iso}T12:00:00`);
  return long ? d.toLocaleDateString(undefined, { weekday: 'short', day: 'numeric', month: 'short' }) : String(d.getDate());
};
const monthLabel = (key, long = false) => {
  const [year, month] = key.split('-').map(Number);
  return long ? `${MONTHS[month - 1]} ${year}` : MONTHS[month - 1];
};

/** A round top for the axis: 1, 2 or 5 times a power of ten, at least the largest value. */
function niceTop(value) {
  if (value <= 0) return 1;
  const power = 10 ** Math.floor(Math.log10(value));
  return [1, 2, 5, 10].map((step) => step * power).find((top) => top >= value);
}

/**
 * A column chart of one series. rows: [{ key, label, value, tip }]. value is in minutes.
 * Columns are focusable, so the tooltip also works with the keyboard; a table view shows the same numbers.
 */
function columns(rows, { unit = 'min', caption }) {
  const top = niceTop(Math.max(...rows.map((r) => r.value)));
  const tooltip = h('div', { class: 'chart-tip', role: 'status', hidden: true });
  const plot = h('div', { class: 'chart-plot', role: 'list', 'aria-label': caption },
    ...[1, 0.5].map((at) => h('div', { class: 'chart-grid', style: `bottom: ${at * 100}%` }, h('span', { class: 'mono faint' }, `${Math.round(top * at)} ${unit}`))),
    ...rows.map((row) => {
      const column = h('button', { type: 'button', class: 'chart-col', role: 'listitem', 'aria-label': `${row.tipTitle}: ${row.tip}` },
        h('span', { class: 'chart-bar', style: `height: ${row.value ? Math.max(2, (row.value / top) * 100) : 0}%` }));
      const show = () => {
        tooltip.replaceChildren(h('strong', {}, row.tipTitle), h('span', { class: 'soft' }, row.tip));
        tooltip.hidden = false;
        const spot = column.getBoundingClientRect();
        const box = plot.getBoundingClientRect();
        const left = spot.left - box.left + spot.width / 2;
        tooltip.style.left = `${Math.max(60, Math.min(box.width - 60, left))}px`;
      };
      column.addEventListener('pointerenter', show);
      column.addEventListener('focus', show);
      column.addEventListener('pointerleave', () => { tooltip.hidden = true; });
      column.addEventListener('blur', () => { tooltip.hidden = true; });
      return column;
    }), tooltip);
  const axis = h('div', { class: 'chart-axis', 'aria-hidden': 'true' },
    rows.map((row) => h('span', { class: 'mono faint' }, row.showLabel ?? '')));
  return h('div', { class: 'chart' }, plot, axis);
}

function table(head, rows) {
  return h('table', { class: 'data-table' }, h('thead', {}, h('tr', {}, head.map((cell) => h('th', {}, cell)))),
    h('tbody', {}, rows.map((row) => h('tr', {}, row.map((cell) => h('td', {}, cell))))));
}

/** A card with a chart and a switch to its table view. */
function chartCard(title, note, chart, tableView) {
  let asTable = false;
  const body = h('div', {}, chart);
  const toggle = chip('Table', false, () => {
    asTable = !asTable;
    toggle.setAttribute('aria-pressed', String(asTable));
    body.replaceChildren(asTable ? tableView : chart);
  });
  return h('section', { class: 'card stack' }, h('div', { class: 'row between' }, h('div', { class: 'stack', style: 'gap: 2px' }, h('h3', {}, title),
    note && h('span', { class: 'small soft' }, note)), toggle), body);
}

export async function stats(view) {
  let group = view.query.get('group') ?? 'all';
  const draw = async () => {
    const data = await call('statistics', { group });
    if (!view.current()) return;
    const filters = h('div', { class: 'row wrap' }, GROUPS.map(([key, label]) => chip(label, group === key, () => { group = key; draw(); })));
    const tiles = [
      ['Reading time', duration(data.seconds), data.first_day ? `since ${new Date(`${data.first_day}T12:00:00`).toLocaleDateString()}` : 'nothing recorded yet'],
      ['Last 7 days', duration(data.week), plural(data.last_30.slice(-7).filter((d) => d.seconds).length, 'day') + ' with reading'],
      ['Streak', plural(data.streak, 'day'), `longest ${plural(data.longest_streak, 'day')}`],
      ['Finished', String(data.finished), `of ${plural(data.items, 'file')} · ${data.reading} in progress`],
      ['Entries', String(data.series), plural(data.days_read, 'reading day')],
    ];
    const head = h('div', { class: 'stats' }, tiles.map(([label, value, note]) => h('div', { class: 'card stat' },
      h('span', { class: 'mono soft upper' }, label), h('div', { class: 'value' }, value), h('span', { class: 'small faint' }, note))));
    if (!data.seconds && !data.finished) {
      view.show(h('section', {}, h('div', { class: 'heading' }, h('h1', {}, 'Statistics'), filters), head,
        empty('monitoring', 'No reading recorded here yet. Time spent in the reader and finished files show up as you read.')));
      return;
    }
    const days = data.last_30.map((d, i) => ({ label: dayLabel(d.day), value: d.seconds / 60, tipTitle: dayLabel(d.day, true),
      tip: d.seconds ? duration(d.seconds) : 'no reading', showLabel: i % 5 === 4 ? dayLabel(d.day) : '' }));
    const months = data.months.map((m) => ({ label: monthLabel(m.month), value: m.seconds / 3600, tipTitle: monthLabel(m.month, true),
      tip: `${duration(m.seconds)} · ${plural(m.finished, 'file')} finished`, showLabel: monthLabel(m.month) }));
    view.show(h('section', { class: 'stack loose' },
      h('div', { class: 'heading' }, h('h1', {}, 'Statistics'), filters),
      head,
      h('div', { class: 'charts' },
        chartCard('Reading time, last 30 days', 'Minutes per day', columns(days, { unit: 'min', caption: 'Reading time per day' }),
          table(['Day', 'Reading time'], data.last_30.slice().reverse().map((d) => [dayLabel(d.day, true), duration(d.seconds)]))),
        chartCard('Monthly activity', 'Hours per month; finished files in the tooltip and table', columns(months, { unit: 'h', caption: 'Reading time per month' }),
          table(['Month', 'Reading time', 'Finished'], data.months.slice().reverse().map((m) => [monthLabel(m.month, true), duration(m.seconds), String(m.finished)])))),
      h('div', { class: 'charts' },
        h('section', { class: 'card stack' }, h('h3', {}, 'By year'),
          data.years.length ? table(['Year', 'Reading time', 'Finished'], data.years.map((y) => [y.year, duration(y.seconds), String(y.finished)]))
            : h('p', { class: 'small faint' }, 'Nothing yet.')),
        h('section', { class: 'card stack' }, h('h3', {}, 'Favourite genres'),
          data.genres?.length ? h('div', { class: 'stack', style: 'gap: 6px' }, data.genres.map((g) => h('a', { class: 'row between history', href: `#/library?tag=${encodeURIComponent(g.genre)}` },
            h('span', { class: 'grow clip' }, g.genre), h('span', { class: 'mono faint' }, duration(g.seconds)))))
            : h('p', { class: 'small faint' }, 'Genres and tags come from the files, or add them on a series page.')),
        h('section', { class: 'card stack' }, h('h3', {}, 'Reading history'),
          data.history.length ? h('div', { class: 'stack', style: 'gap: 6px' }, data.history.map((item) => h('a', { class: 'row between history', href: `#/series/${item.series_id}` },
            h('span', { class: 'grow clip' }, item.series_title, h('span', { class: 'soft' }, unitName(item, true) ? ` · ${unitName(item, true)}` : '')),
            h('span', { class: 'mono faint' }, `${KINDS[item.kind]?.name ?? ''} · ${percent(item.progress)} · ${ago(item.opened)}`))))
            : h('p', { class: 'small faint' }, 'Nothing opened yet.')))));
  };
  await draw();
  return draw;
}
