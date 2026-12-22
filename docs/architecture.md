# TempestRead — architecture and plan

## Decisions

- **Stack**: Python 3.12+ and pywebview (WebView2), like TempestWatch, TempestHome, TempestDL and TempestEdit. A local
  HTTP server with a random key in the address serves the interface and answers its calls (`server.py`, `api.py`).
  Windows desktop first. A mobile version is a later, separate step; the interface is plain HTML/JS so it can be reused.
- **Themes**: always the shared Tempest theme (`tempest-themes`, pinned tag in `requirements.txt`). `services/themes.py`
  wraps `ThemeStore("tempestread")`; the page draws it with the package's web adapter (`tt/web/tempest-theme.js`) and
  maps its `--t-*` variables onto TempestRead's own (`ui/css/app.css`). `ConfigWatcher` repaints when any Tempest app
  changes the shared settings. TempestHome is never needed.
  `TempestThemes/schema/apps.json` still lists TempestRead without capabilities; it gets updated via TempestHome once
  TempestRead is finished.
- **AniList**: modelled on TempestWatch (`sync/login.py`), implicit-grant login through `localhost:48127`, TempestWatch's
  public client ID. TempestRead only pushes progress; it does not pull lists (that is TempestWatch's job).

## Layout

| Part | Where |
|---|---|
| Window, start, single instance | `app.py`, `system/` |
| Server and calls | `server.py`, `api.py` |
| Database (SQLite, migrations, safety copies) | `storage/` |
| File formats: EPUB, PDF, CBZ/CBR/CB7/folders, names | `formats/` |
| Library, series grouping, progress, marks | `services/library.py` |
| Open files cache | `services/books.py` |
| Collections, backups | `services/collections.py`, `services/backup.py` |
| Settings, themes | `services/settings.py`, `services/themes.py` |
| AniList: login, matching, push queue | `anilist/` |
| Interface | `ui/` (`js/pages`, `js/reader`) |

## Data model

- `series`: one work (kind, title, normalized group key, AniList link and state, user status, split flag, direction).
- `items`: one file (format, volume/chapter numbers, fingerprint, cover, progress, JSON position, reading time).
- `marks`: bookmarks, notes and highlights with position, label, quoted text and colour.
- `collections`, `collection_series`: the reader's lists of series and their order.
- `sessions`: reading seconds per item and day.
- `anilist_queue`: progress that still has to reach AniList.

An EPUB position is `{chapter, fraction}` (spine index and how far into it), a comic or PDF position is `{page}`. Both
survive font and window changes. Highlights and notes on a selection add `{start, end}`: character offsets into the
chapter's text (the text nodes of `<body>` in order), checked against the quoted text when they are drawn, with a search
for the quote as the fallback. They are drawn with the CSS Custom Highlight API, so the chapter's DOM is never changed.

PDF pages are rendered by PDFium (pypdfium2) under one process-wide lock and written as PNG with zlib; Pillow is not
needed. CBR/CB7 archives are unpacked into `%TEMP%\tempestread-unpacked-*` while open; leftovers are removed at start.

A restore is staged: the backup is checked (manifest, SQLite integrity, schema version, cover names) and unpacked into
`restore/`, and the next start makes a safety copy of the current library and puts the backup in place before the
database is opened.

## Security

- Book pages are served with a CSP without `script-src` and shown in a sandboxed frame without `allow-scripts`.
- EPUB and archive paths are looked up as ZIP entry names, never as file system paths.
- The server only answers requests that carry its key and the local host name.
- The AniList token is encrypted with Windows DPAPI and never part of a backup.

## Roadmap (from the specification)

| Stage | State |
|---|---|
| 1 Foundation | done |
| 2 Ebook library | done: import, metadata, covers, series, search, sort, status, duplicates, collections. Missing: tags, metadata editing beyond title/author/description/numbers |
| 3 Ebook reader | EPUB done (pages/endless scroll, TOC, bookmarks, notes, highlights, search, typography, reader themes). PDF as pages (PDFium). Missing: PDF text selection/search, TXT |
| 4 Manga reader | CBZ/ZIP/CBR/CB7/folders done (RTL/LTR/strip, single/double, fit, zoom). CBR/CB7 are unpacked to a temporary folder by Windows' bsdtar (or 7-Zip) |
| AniList | done: login, auto matching with choice, push on finished chapter/volume, offline queue |
| 5–7 Extensions, Mangayomi, online discovery, downloads | not started |
| 8 Sync, statistics page, backup/export | statistics page and backup export/restore done; sync not started |
| 9 Ecosystem | themes done; TempestHome widgets and apps.json pending |
| 10 Polish, mobile | pending |

## Mangayomi compatibility (to verify before building)

Mangayomi extensions are mostly JavaScript sources run in a QuickJS runtime with a Dart-side bridge
(`MProvider` with `getPopular`, `getLatestUpdates`, `search`, `getDetail`, `getPageList`, …, plus `Client` for HTTP and
helpers for parsing and crypto), and some Dart sources run with `dart_eval`. Running the JS sources outside Flutter means
rebuilding that bridge in a sandboxed JS engine with network access limited to each source's domains. The Dart sources
are not realistic outside Flutter. This must be checked against the current Mangayomi and extension repositories before
any compatibility is claimed.

TempestPlayer already runs Mangayomi JavaScript sources (C++/Qt): `Infrastructure/Extensions/MangayomiExtensions.cpp`,
`ScriptRuntime.cpp` and `Prelude.js` (the bridge), with an example source in `Plugins/Mangayomi/`. Start from there.
