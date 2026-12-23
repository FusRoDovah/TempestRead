# TempestRead — architecture and plan

## Decisions

- **Stack**: Python 3.12+ and pywebview (WebView2), like TempestWatch, TempestHome, TempestDL and TempestEdit. A local
  HTTP server with a random key in the address serves the interface and answers its calls (`server.py`, `api.py`).
  Windows desktop first. A mobile version is a later, separate step; the interface is plain HTML/JS so it can be reused.
- **Themes**: always the shared Tempest theme (`tempest-themes`, pinned tag in `requirements.txt`). `services/themes.py`
  wraps `ThemeStore("tempestread")`; the page draws it with the package's web adapter (`tt/web/tempest-theme.js`) and
  maps its `--t-*` variables onto TempestRead's own (`ui/css/app.css`). `ConfigWatcher` repaints when any Tempest app
  changes the shared settings. TempestHome is never needed.
  `TempestThemes/schema/apps.json` lists every capability for TempestRead (colours, shape, fonts, motif and its
  animation, translucency), from tempest-themes 0.2.7.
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
- `series.tags`: genres and tags as a JSON list.
- `follows`: followed online titles (source, link, name, genres, addresses of read chapters, furthest chapter, chapters and
  unread at the last check, AniList link and state: none, linked, unsure, missing, off). `anilist_follow_queue`: their
  progress that still has to reach AniList.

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
| 2 Ebook library | done: import, metadata, covers, series, search, sort, status, duplicates, collections, genres and tags. Missing: metadata editing beyond title/author/description/numbers/tags |
| 3 Ebook reader | EPUB done (pages/endless scroll, TOC, bookmarks, notes, highlights, search, typography, reader themes). PDF as pages (PDFium). PDF search and copying page text done. TXT (chapters from headings) done |
| 4 Manga reader | CBZ/ZIP/CBR/CB7/folders done (RTL/LTR/strip, single/double, fit, zoom). CBR/CB7 are unpacked to a temporary folder by Windows' bsdtar (or 7-Zip) |
| AniList | done: login, auto matching with choice, push on finished chapter/volume, offline queue |
| 5–7 Extensions, Mangayomi, online discovery, downloads | done for JavaScript manga/novel extensions: repositories, options, browse, read online, save manga chapters as CBZ, downloads page, source filters, following with new-chapter checks. Missing: saving novel chapters |
| 8 Sync, statistics page, backup/export | statistics page and backup export/restore done; sync not started |
| 9 Ecosystem | done: themes (apps.json), followed titles unknown to AniList go to TempestWatch, TempestHome reads what is being read |
| 10 Polish, mobile | pending |

## Online sources (Mangayomi)

Follows TempestPlayer's bridge (`Infrastructure/Extensions/Prelude.js`, `ScriptRuntime.cpp`, `MangayomiExtensions.cpp`),
but the extensions run in the WebView instead of QuickJS:

- `ui/sources/runner.html` + `runner.js` (+ `crypto.js`): one frame per source with `sandbox="allow-scripts"` (origin
  "null", its own process in WebView2) and a CSP of `default-src 'none'; script-src 'self' 'unsafe-eval'`, so it can
  reach nothing at all. It provides `MProvider`, `Client`, `Document`/`Element` (DOMParser, plus jsoup's `:contains`,
  `:containsOwn`, `:containsData`, `:matches`, `:eq/:lt/:gt`, `[a!=b]`), `SharedPreferences`, `cryptoHandler`,
  `encrypt/decryptAESCryptoJS` (own synchronous AES-CBC and MD5), `parseDates`, `unpackJs`. Classic scripts only: a
  sandboxed frame cannot load modules from the server without CORS.
- `ui/js/sources/host.js`: starts frames lazily, talks to them with `postMessage` (checking `event.source`), relays
  `Client` requests to `api.source_request`, stores `setString` values, enforces 3 minutes per call and stops a frame
  that does not answer a ping for 10 seconds.
- `sources/fetch.py`: every request of an extension; http(s) only, private and local addresses only for the hosts of the
  extension's own `baseUrl` and options, each redirect checked, cookies per source, 30 s, 32 MB.
- `sources/store.py`: repositories (https or a local file), installed extensions as `<id>.json`, `<id>.js`,
  `<id>.settings.json` in `%LOCALAPPDATA%\TempestRead\sources`.
- `sources/service.py`: pictures behind `remote/<token>` (HMAC of source, address and headers; served only if they sniff
  as an image, with a sandbox CSP), and the download queue that writes CBZ files and imports them.
- Dart extensions (`dart_eval`) and anime extensions are not supported; repositories list them as "not shown".

## Following and TempestWatch

- `services/follows.py`: follows, read chapters, the counts of a check. The checks run in the window (`pages/follows.js`),
  because only the extensions can read the websites: every 6 hours while TempestRead is open, one title after another,
  `getDetail` through the source's frame, then `follow_checked`. The online reader reports a chapter read to its end
  (last page, or the end of a novel chapter) with `follow_read`.
- AniList (`anilist/service.py`): `match_follow` (novel sources search NOVEL, manga sources MANGA and ONE_SHOT), the
  same never-lower `plan()` for the chapter count, and the follow queue in `flush()`. Unmatched follows are looked for in
  the background pass, like series.
- `services/watch.py`: a follow that AniList cannot take (not connected, "missing", or "off") is written as a note into
  `<TempestWatch data>\TempestRead\notes\<time>-<random>.json` (written as `.part`, then renamed), only when
  TempestWatch is installed (`library.db` exists). The title is identified by a hash of source and link. TempestWatch
  reads and deletes the notes (`tempestwatch/services/reading.py`) and keeps the link in its `read_links` table.

## TempestHome

- `services/shared.py` writes `%APPDATA%\Tempest\activity\tempestread.json` in TempestHome's activity format: books
  being read (kind `book`, the volume or chapter to go on with, its progress, the file's path) and followed titles with
  unread chapters (no path). A thread in `api.py` refreshes it every 30 seconds and only writes when it changed; the
  setting `home_share` off removes the file. Times are UTC (`…Z`).
- TempestHome's "Continue reading" widget opens a book with `TempestRead.exe <path>`. `app.py` takes files from the
  command line; a second start leaves them in `<data>\opening\` and wakes the running copy, which reads them. The page
  takes them with `take_open` (`window.openGiven`), which finds the item by path or content (`Library.find_file`) or
  imports the file first.
