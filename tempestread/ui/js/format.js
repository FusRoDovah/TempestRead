// Words and numbers for the page.

export const KINDS = {
  lightnovel: { name: 'Light Novel', plural: 'Light Novels', icon: 'auto_stories', unit: 'Vol.' },
  book: { name: 'Book', plural: 'Books', icon: 'menu_book', unit: 'Vol.' },
  manga: { name: 'Manga', plural: 'Manga', icon: 'view_carousel', unit: 'Ch.' },
  comic: { name: 'Comic', plural: 'Comics', icon: 'view_carousel', unit: 'Ch.' },
};

export const STATUSES = { unread: 'Unread', reading: 'Reading', finished: 'Finished', on_hold: 'On Hold', abandoned: 'Abandoned' };
export const STATUS_STYLE = { unread: 'faint', reading: 'accent', finished: 'good', on_hold: 'warm', abandoned: 'bad' };
export const MARK_KINDS = { bookmark: 'Bookmark', note: 'Note', highlight: 'Highlight' };
export const MARK_ICONS = { bookmark: 'bookmark', note: 'edit_note', highlight: 'format_ink_highlighter' };
export const MARK_COLORS = { yellow: '#FFD54F', green: '#81C784', blue: '#4FC3F7', pink: '#F48FB1' };
export const FORMATS = { epub: 'EPUB', txt: 'TXT', pdf: 'PDF', cbz: 'CBZ', cbr: 'CBR', cb7: 'CB7', folder: 'Images' };

export const percent = (fraction) => `${Math.round((fraction ?? 0) * 100)}%`;
export const plural = (count, word, many = `${word}s`) => `${count} ${count === 1 ? word : many}`;

export function ago(iso) {
  if (!iso) return 'Never opened';
  const seconds = (Date.now() - new Date(iso).getTime()) / 1000;
  if (seconds < 90) return 'just now';
  if (seconds < 3600) return `${Math.round(seconds / 60)} min ago`;
  if (seconds < 86400) return `${Math.round(seconds / 3600)}h ago`;
  if (seconds < 86400 * 30) return `${Math.round(seconds / 86400)}d ago`;
  return new Date(iso).toLocaleDateString();
}

export function duration(seconds) {
  if (!seconds) return '0 min';
  const hours = Math.floor(seconds / 3600);
  const minutes = Math.round((seconds % 3600) / 60);
  return hours ? `${hours}h ${minutes}m` : `${minutes} min`;
}

const number = (value) => (Number.isInteger(value) ? String(value) : String(value));

/** "Vol. 3", "Ch. 68", "Vol. 12 · Ch. 68", or the title. */
export function unitName(item, short = false) {
  const parts = [];
  if (item.volume !== null && item.volume !== undefined) parts.push(`Vol. ${number(item.volume)}`);
  if (item.chapter !== null && item.chapter !== undefined) parts.push(`Ch. ${number(item.chapter)}`);
  if (parts.length) return parts.join(' · ');
  return short ? '' : item.title;
}

export function size(bytes) {
  if (bytes > 1e9) return `${(bytes / 1e9).toFixed(1)} GB`;
  if (bytes > 1e6) return `${(bytes / 1e6).toFixed(1)} MB`;
  return `${Math.max(1, Math.round(bytes / 1e3))} KB`;
}
