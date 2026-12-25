// Downloads: chapters being saved from online sources, with pause, cancel, retry and open.

import { call } from '../api.js';
import { attempt, bar, button, empty, h, icon, iconButton } from '../dom.js';
import { plural, size } from '../format.js';
import { android } from '../state.js';
import { titleHref } from './browse.js';

const STATE = {
  waiting: ['schedule', 'soft', 'Waiting'], running: ['downloading', 'accent', 'Saving'], done: ['check_circle', 'good', 'Saved'],
  failed: ['error', 'bad', 'Failed'], cancelled: ['block', 'faint', 'Cancelled'],
};
let timer = 0;

export async function downloads(view) {
  const draw = async () => {
    clearTimeout(timer);
    const data = await call('download_state').catch(() => ({ jobs: [], paused: false }));
    if (!view.current()) return;
    const active = data.jobs.filter((j) => j.state === 'waiting' || j.state === 'running');
    const ended = data.jobs.length - active.length;
    const act = async (method, args) => { await attempt(() => call(method, args)); draw(); };
    const row = (job) => {
      const [symbol, tone, label] = STATE[job.state] ?? STATE.waiting;
      return h('div', { class: 'card line' },
        icon(symbol, `${tone} big`),
        h('div', { class: 'grow stack', style: 'gap: 4px; min-width: 0' },
          h('div', { class: 'row between' },
            h('a', { class: 'clip', href: job.link ? titleHref(job.source, job.link) : null }, h('strong', {}, job.series), h('span', { class: 'soft' }, ` · ${job.chapter}`)),
            h('span', { class: `mono small ${tone}` }, job.state === 'running' && data.paused ? 'Paused' : label)),
          job.state === 'running' && bar(job.total ? job.done / job.total : 0),
          h('span', { class: `mono small ${job.state === 'failed' ? 'bad' : 'faint'}` },
            job.state === 'failed' ? job.error : [job.source_name, `${job.done} / ${plural(job.total, 'page')}`, job.bytes ? size(job.bytes) : ''].filter(Boolean).join(' · '))),
        active.includes(job) && iconButton('close', 'Cancel', () => act('cancel_download', { job_id: job.id }), 'ghost small'),
        (job.state === 'failed' || job.state === 'cancelled') && button('Retry', () => act('retry_download', { job_id: job.id }), { style: 'small', symbol: 'refresh' }),
        job.state === 'done' && job.item_id && button('Read', () => { location.hash = `#/read/${job.item_id}`; }, { style: 'small primary' }),
        !android() && job.state === 'done' && job.item_id && iconButton('folder_open', 'Show in folder', () => attempt(() => call('reveal', { item_id: job.item_id })), 'ghost small'));
    };
    view.show(h('section', { class: 'stack loose' },
      h('div', { class: 'heading' }, h('h1', {}, 'Downloads'),
        h('div', { class: 'row wrap' },
          button(data.paused ? 'Resume' : 'Pause', () => act('pause_downloads', { paused: !data.paused }), { symbol: data.paused ? 'play_arrow' : 'pause', disabled: !data.paused && !active.length }),
          button('Clear finished', () => act('clear_downloads'), { style: 'ghost', symbol: 'clear_all', disabled: !ended }),
          !android() && button('Folder', () => attempt(() => call('open_download_folder')), { style: 'ghost', symbol: 'folder_open' }))),
      data.paused && h('div', { class: 'notice' }, icon('pause_circle', 'accent'), h('span', { class: 'grow' }, 'Downloads are paused. The running chapter waits after its current page.')),
      data.jobs.length ? h('div', { class: 'list' }, data.jobs.map(row))
        : empty('download', 'Nothing is being saved. Save chapters from a title page in Browse Online; they are added to the library as CBZ files.')));
    if (active.length) timer = setTimeout(draw, 1000);
  };
  await draw();
  return draw;
}
