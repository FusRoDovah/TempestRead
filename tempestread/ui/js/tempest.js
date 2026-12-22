// The shared Tempest theme, drawn with the web adapter of the tempest-themes package.
// TempestRead always uses it. Without TempestHome the bundled themes and the last choice still work.

import { call } from './api.js';

let art = true;
let current = null;

/** The theme TempestRead shows now (its JSON), for the reader pages. */
export const currentTheme = () => current;

export async function paintTheme(showArt = art) {
  art = showArt;
  const host = document.getElementById('motif');
  try {
    const found = await call('theme_current');
    current = found.theme;
    const svg = art ? found.motif : null;
    const result = window.TempestTheme.apply(found.theme, { motifSvg: svg, motifHost: host });
    if (result.problems.length) console.warn('Theme problems', result.problems);
    host.hidden = !(art && svg && host.childElementCount > 0);
    window.dispatchEvent(new CustomEvent('tempest-theme'));
  } catch (problem) {
    console.warn(problem);
  }
}

// Python calls this when the shared theme settings changed, in TempestRead or in any other Tempest app.
window.tempestThemeChanged = () => paintTheme();
