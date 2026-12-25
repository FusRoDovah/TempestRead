// What every page shares: the program's state, the settings and the library.

import { call } from './api.js';

export const state = { app: null, library: [], collections: [] };

export async function loadLibrary() {
  const [app, library, collections] = await Promise.all([call('app'), call('library'), call('collections')]);
  state.app = app;
  state.library = library;
  state.collections = collections;
  return library;
}

export async function setSetting(key, value) {
  state.app.settings = await call('set_setting', { key, value });
  return state.app.settings;
}

export const settings = () => state.app.settings;
/** The Android app: no Explorer, no other Tempest apps, files are the app's own copies. */
export const android = () => state.app?.platform === 'android';
