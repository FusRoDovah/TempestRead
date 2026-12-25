// Small screens and fingers: what the pages and readers need to know, gestures, and the back key of Android.

import { call } from './api.js';
import { currentTheme } from './tempest.js';

const small = matchMedia('(max-width: 760px), (max-height: 500px)'); // the same as in css/phone.css
const coarse = matchMedia('(pointer: coarse)');

/** The layout of css/phone.css is in use. */
export const phone = () => small.matches;
/** The main pointer is a finger. */
export const touch = () => coarse.matches;

let stateNow = '';
/** Tell the Android app what is shown, so the bars of the system fit. Does nothing on a PC. */
export function screen(app, reading, background = null) {
  if (app?.platform !== 'android') return;
  const plain = /^#[0-9a-f]{6}/i.exec(background ?? currentTheme()?.colors?.background ?? '')?.[0] ?? '#080F11';
  const next = `${reading} ${plain}`;
  if (next === stateNow) return;
  stateNow = next;
  call('device_screen', { reading, background: plain }).catch(() => {});
}

/**
 * Finger gestures on an element or a chapter's document.
 * tap(x, event): x is the place from 0 (left) to 1; swipe(direction): 1 towards the left, -1 towards the right;
 * swipes(): whether swipes count now; pinch: { start(x, y), move(factor), end() }; double(x, y): a double tap in the middle.
 */
export function gestures(target, { tap = null, swipe = null, swipes = () => true, pinch = null, double = null, width = () => innerWidth } = {}) {
  let from = null;
  let pinching = 0;
  let waiting = 0;
  let lastTap = 0;
  const spread = (touches) => Math.hypot(touches[0].clientX - touches[1].clientX, touches[0].clientY - touches[1].clientY);
  target.addEventListener('touchstart', (event) => {
    if (event.touches.length === 2 && pinch) {
      from = null;
      pinching = spread(event.touches);
      pinch.start((event.touches[0].clientX + event.touches[1].clientX) / 2, (event.touches[0].clientY + event.touches[1].clientY) / 2);
    } else if (event.touches.length === 1) {
      from = { x: event.touches[0].clientX, y: event.touches[0].clientY, time: Date.now() };
    } else {
      from = null;
    }
  }, { passive: true });
  target.addEventListener('touchmove', (event) => {
    if (!pinching || event.touches.length !== 2) return;
    if (event.cancelable) event.preventDefault();
    pinch.move(spread(event.touches) / pinching);
  }, { passive: false });
  const finish = (event) => {
    if (pinching) {
      if (event.touches.length < 2) { pinching = 0; pinch.end(); }
      return;
    }
    if (!from || event.type === 'touchcancel') { from = null; return; }
    const x = event.changedTouches[0].clientX - from.x;
    const y = event.changedTouches[0].clientY - from.y;
    const quick = Date.now() - from.time < 700;
    from = null;
    if (swipe && quick && swipes() && Math.abs(x) > 45 && Math.abs(x) > Math.abs(y) * 1.5) swipe(x < 0 ? 1 : -1);
  };
  target.addEventListener('touchend', finish, { passive: true });
  target.addEventListener('touchcancel', finish, { passive: true });
  if (!tap) return;
  target.addEventListener('click', (event) => {
    if (event.defaultPrevented || event.target.closest?.('a, button, input, select')) return;
    const x = event.clientX / Math.max(1, width());
    if (!double || x < 0.3 || x > 0.7) { tap(x, event); return; }
    if (event.timeStamp - lastTap < 280) {
      clearTimeout(waiting);
      lastTap = 0;
      double(event.clientX, event.clientY);
      return;
    }
    lastTap = event.timeStamp;
    waiting = setTimeout(() => tap(x, event), 280); // it may become a double tap
  });
}

/** The back key: true if something was closed, false if the app should go back a page. */
window.appBack = () => {
  const open = [...document.querySelectorAll('dialog[open]')].at(-1);
  if (open) { open.close(); return true; }
  const menu = document.querySelector('.menu');
  if (menu) { menu.remove(); return true; }
  const panel = document.querySelector('#reader:not([hidden]) .r-panel:not([hidden])');
  if (panel) { panel.hidden = true; return true; }
  return false;
};
