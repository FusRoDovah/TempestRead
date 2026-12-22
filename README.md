# TempestRead

Windows app to read and organize EPUB and PDF books, light novels, manga and comics. Your library lives on your own computer and
works without internet. Part of the Tempest apps; it wears the shared Tempest themes.

## Start

From source, with Python 3.12 or newer: start `TempestRead.bat`. The first start installs what it needs.

## What works

- Import EPUB and PDF files, comic archives (CBZ/ZIP, CBR, CB7) and folders of pictures, one by one or a whole folder at
  once. Files stay where they are. CBR and CB7 are unpacked with the `tar` that comes with Windows 10 and 11 (or 7-Zip);
  plain `.rar` and `.7z` files are only read when you choose them one by one, not when a folder is imported.
- Volumes of a light novel and chapters of a manga are grouped into one series. Grouping uses the series information in
  the file (Calibre series, EPUB 3 collections, ComicInfo.xml) and otherwise names like “Title, Vol. 3” or “Title - c068”.
  “Group series” in the library shows every file on its own instead. Single series can be split, merged or corrected by hand.
- Kinds: light novel, book, manga, comic. EPUBs from light novel publishers or tagged “Light Novel” count as light novels;
  change the kind on the series page.
- Covers and metadata from the files, your own covers, duplicate detection, missing files are marked.
- EPUB reader: pages or endless scrolling (chapters follow each other), table of contents, chapter links, search inside
  the book, bookmarks, notes and highlights in four colours (select text, pick a colour; click a highlight to change it,
  add a note or remove it), font, size, line height, paragraph spacing, margins, text width, alignment, and the reader themes
  Tempest, Obsidian, Sepia and Paper. Scripts inside books never run.
- Manga reader: right to left, left to right or vertical strip (webtoon), single or double pages, fit height, width or
  original size, zoom, page slider, preloading. The direction can be set per series.
- PDF files open page by page in the same reader (left to right, with the PDF's table of contents). Text in PDFs can
  not be selected or searched yet.
- Progress is saved while you read and restored when you come back. Reading time, statuses (Unread, Reading, Finished,
  On Hold, Abandoned), favorites.
- Reading Overview with what you are reading, new additions, statistics and recent notes. All bookmarks, notes and
  highlights can be searched and exported as Markdown.
- Collections: your own lists (“To Read”, “Favorite Manga”, …) with a description, a cover and your own order.
- Statistics for everything, books or manga: reading time, the last 30 days, months, years, streaks, finished files and
  reading history. Only what TempestRead recorded is counted.
- Backups: export everything into one ZIP file and restore it later (Settings → Data & Backup).
- [AniList](#anilist) is updated when you finish a chapter or a volume.
- Shared [Tempest themes](#themes).

## AniList

1. Open Settings → AniList, choose “Connect AniList”, log in at AniList in your browser and allow the access.
2. New light novel and manga series are matched to their AniList entry. A clear match is linked by itself; otherwise
   the series shows the possible entries on its page (and on the Reading Overview), and you choose. You can always
   search, change or remove the link.
3. When you finish a manga chapter, its number becomes your chapter progress on AniList. When you finish a light novel
   volume, its number becomes your volume progress. A manga volume without chapter numbers counts as a volume.

- Progress on AniList is never lowered, and an entry that is Completed there stays as it is.
- The status becomes Reading, and Completed when the last chapter or volume of a finished work is done. The start date
  is set when it was empty.
- Without internet the updates wait and are sent later. “Send progress now” on a series sends its furthest finished
  chapter or volume.
- Books (kind “Book”) are never sent.
- The login uses TempestWatch’s registration at AniList, so AniList names TempestWatch when you allow the access. If the
  normal login does not work, you can use your own client ID (redirect URL `http://localhost:48127/anilist`).
- TempestWatch, if you use it, sees the new progress at its next sync with AniList.

## Themes

TempestRead uses the [Tempest theme system](https://github.com/FusRoDovah/TempestThemes): “Follow Tempest” shows the theme
chosen for all Tempest apps, or pick a theme for TempestRead alone in Settings → Appearance. Themes made in TempestHome
appear here too. TempestHome is not needed; without it the bundled themes and your last choice still work.

## Your data

Library, progress, notes, highlights, collections and settings: `%LOCALAPPDATA%\TempestRead\library.db`, with daily
safety copies in `backups`. A backup ZIP holds the library and the covers, not the books and not the AniList login.
The AniList access is stored encrypted for your Windows user (`keys.dat`).

## Not there yet

Text selection and search in PDFs, TXT and MOBI/AZW3, online sources and extensions (Mangayomi compatibility), downloads,
sync between devices, a mobile version. See [docs/architecture.md](docs/architecture.md).

## Development

```
.venv\Scripts\python -m pytest
.venv\Scripts\python tools\dev.py <data folder> [port]    # the interface in a normal browser
.venv\Scripts\python tools\build.py                        # TempestRead.exe as a ZIP file
```

## License

GNU General Public License, version 3. Fonts: SIL Open Font License 1.1, Ubuntu Font Licence 1.0, Material Symbols
under Apache 2.0 (see `tempestread/ui/fonts/licenses`).
