// One entry of the user's AniList list: its words, the dialog to change it, and the line on the pages of a title.

import { call } from './api.js';
import { attempt, button, confirm, dialog, h, labelled, select, toast } from './dom.js';
import { plural } from './format.js';

export const LIST = { CURRENT: 'Reading', REPEATING: 'Rereading', PLANNING: 'Planning', PAUSED: 'Paused', COMPLETED: 'Completed', DROPPED: 'Dropped' };
export const LIST_STYLE = { CURRENT: 'accent', REPEATING: 'accent', PLANNING: 'soft', PAUSED: 'warm', COMPLETED: 'good', DROPPED: 'bad' };
export const LIST_KINDS = { manga: 'Manga', manhwa: 'Manhwa', manhua: 'Manhua', lightnovel: 'Light Novel' };
const FACES = ['', '🙁', '😐', '🙂'];

export const scoreText = (score, scores) => (!score ? '' : scores === 'POINT_3' ? FACES[Math.round(score)] : `★ ${score}`);

export function progressText(entry) {
  const volumes = entry.kind === 'lightnovel' && (entry.progress_volumes || !entry.progress);
  const [now, total, unit] = volumes ? [entry.progress_volumes, entry.volumes, 'vol.'] : [entry.progress, entry.chapters, 'ch.'];
  return `${now}${total ? ` / ${total}` : ''} ${unit}`;
}

/** Change status, score and progress on AniList. entry: from the list, or { media_id, title } for a title that is not on it. */
export function editEntry(entry, scores, done) {
  const listed = Boolean(entry.status);
  const count = (value, label, total) => h('input', { type: 'number', class: 'field', min: 0, max: 99999, step: 1, inputmode: 'numeric', value: String(value ?? 0), 'aria-label': label,
    placeholder: total ? `of ${total}` : '' });
  dialog(listed ? 'Edit AniList entry' : 'Add to your AniList list', (close) => {
    const status = select(Object.entries(LIST), entry.status ?? 'PLANNING', null);
    const small = { POINT_10: 10, POINT_5: 5, POINT_3: 3 }[scores];
    const score = small
      ? select([['0', 'No score'], ...Array.from({ length: small }, (_, i) => [String(i + 1), scoreText(i + 1, scores)])], String(Math.round(entry.score ?? 0)), null)
      : h('input', { type: 'number', class: 'field', min: 0, max: scores === 'POINT_10_DECIMAL' ? 10 : 100, step: scores === 'POINT_10_DECIMAL' ? 0.1 : 1, inputmode: 'decimal', value: String(entry.score ?? 0) });
    const chapters = count(entry.progress, 'Chapters read', entry.chapters);
    const volumes = count(entry.progress_volumes, 'Volumes read', entry.volumes);
    // Finished means everything read, as on AniList's own page
    status.addEventListener('change', () => {
      if (status.value !== 'COMPLETED') return;
      if (entry.chapters) chapters.value = entry.chapters;
      if (entry.volumes) volumes.value = entry.volumes;
    });
    const save = button(listed ? 'Save' : 'Add', async () => {
      const wanted = { status: status.value, score: Number(score.value), progress: Number(chapters.value), progressVolumes: Number(volumes.value) };
      const before = listed ? { status: entry.status, score: entry.score, progress: entry.progress, progressVolumes: entry.progress_volumes } : { score: 0, progress: 0, progressVolumes: 0 };
      const changes = Object.fromEntries(Object.entries(wanted).filter(([key, value]) => value !== before[key]));
      if (!Object.keys(changes).length) { close(); return; }
      save.disabled = true;
      const saved = await attempt(() => call('anilist_edit', { media_id: entry.media_id, changes }));
      save.disabled = false;
      if (saved === undefined) return;
      close();
      toast('Saved on AniList');
      done?.(saved);
    }, { style: 'primary' });
    return {
      content: [h('strong', {}, entry.title),
        h('div', { class: 'entry-fields' }, labelled('Status', status),
          labelled(scores === 'POINT_100' ? 'Score (0–100)' : scores === 'POINT_10_DECIMAL' ? 'Score (0–10)' : 'Score', score),
          labelled(`Chapters read${entry.chapters ? ` (of ${entry.chapters})` : ''}`, chapters), labelled(`Volumes read${entry.volumes ? ` (of ${entry.volumes})` : ''}`, volumes))],
      end: [button('Cancel', close), save],
    };
  });
}

/** Mark here what AniList already counts as read. Resolves to true if something was marked. */
export async function catchUp(entry, target) {
  if (target === 'series') {
    if (!await confirm('Mark as read', `${plural(entry.series.behind, 'file')} of “${entry.title}” that AniList counts as read ${entry.series.behind === 1 ? 'is' : 'are'} marked as finished here.`, 'Mark as read', false)) return false;
    const marked = await attempt(() => call('series_catch_up', { series_id: entry.series.id }));
    if (marked) toast(`${plural(marked, 'file')} marked as finished`);
    return Boolean(marked);
  }
  if (!await confirm('Mark as read', `The chapters of “${entry.title}” up to ${entry.progress} are marked as read here, as on AniList.`, 'Mark as read', false)) return false;
  const done = await attempt(async () => {
    const { sourceDetail } = await import('./pages/browse.js');
    const { chapterList } = await import('./pages/follows.js');
    const detail = await sourceDetail(entry.follow.source_id, entry.follow.link);
    return call('follow_catch_up', { follow_id: entry.follow.id, chapters: chapterList(detail.chapters) });
  });
  if (done) toast(done.marked ? `${plural(done.marked, 'chapter')} marked as read` : 'The source has no chapter with these numbers', { failed: !done.marked });
  return Boolean(done?.marked);
}

/** The line on a title's page: what the user's list says about it. own: { series: id } or { follow: id } of that page. */
export function entryLine(mediaId, title, own, redraw) {
  const box = h('div', { class: 'row wrap entry-line' });
  const draw = async () => {
    const info = await call('anilist_entry', { media_id: mediaId }).catch(() => null);
    if (!info) return;
    const { entry, scores } = info;
    const target = own.series ? 'series' : 'follow';
    const offer = entry?.[target]?.behind && entry[target].id === own[target];
    box.replaceChildren(...[
      h('span', { class: 'small grow' }, 'On your list: ', entry ? h('strong', { class: LIST_STYLE[entry.status] }, LIST[entry.status]) : h('span', { class: 'soft' }, 'not yet'),
        entry && ` · ${progressText(entry)}`, entry?.score ? ` · ${scoreText(entry.score, scores)}` : ''),
      offer && button(target === 'series' ? 'Mark as read here' : `Mark as read up to ${entry.progress}`, async () => { if (await catchUp(entry, target)) redraw(); }, { style: 'small primary', symbol: 'done_all' }),
      button(entry ? 'Status & score' : 'Add to list', () => editEntry(entry ?? { media_id: mediaId, title }, scores, draw), { style: 'small', symbol: 'edit' })].filter(Boolean));
  };
  draw();
  return box;
}
