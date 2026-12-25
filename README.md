# TempestRead

Windows and Android app to read and organize EPUB and PDF books, light novels, manga and comics. Your library lives on your own computer and
works without internet. Part of the Tempest apps; it wears the shared Tempest themes.

## Start

From source, with Python 3.12 or newer: start `TempestRead.bat`. The first start installs what it needs.

On Android: see [Android](#android).

## What works

- Import EPUB, PDF and TXT files, comic archives (CBZ/ZIP, CBR, CB7) and folders of pictures, one by one or a whole folder at
  once. Files stay where they are. CBR and CB7 are unpacked with the `tar` that comes with Windows 10 and 11 (or 7-Zip);
  plain `.rar` and `.7z` files are only read when you choose them one by one, not when a folder is imported.
- Volumes of a light novel and chapters of a manga are grouped into one series. Grouping uses the series information in
  the file (Calibre series, EPUB 3 collections, ComicInfo.xml) and otherwise names like “Title, Vol. 3” or “Title - c068”.
  “Group series” in the library shows every file on its own instead. Single series can be split, merged or corrected by hand.
- Kinds: light novel, book, manga, comic. EPUBs from light novel publishers or tagged “Light Novel” count as light novels;
  change the kind on the series page.
- Covers and metadata from the files, your own covers, duplicate detection, missing files are marked.
- Genres and tags: taken from the files (EPUB subjects, ComicInfo genres and tags) and editable on the series page.
  Filter the library by genre; the search finds them too, and Statistics shows your favourite genres by reading time.
- TXT files open in the ebook reader. Lines like “Chapter 3” or “Prologue” become chapters; without them the text is cut
  into parts. UTF-8 (with or without BOM), UTF-16 and Windows-1252 are recognised.
- EPUB reader: pages or endless scrolling (chapters follow each other), table of contents, chapter links, search inside
  the book, bookmarks, notes and highlights in four colours (select text, pick a colour; click a highlight to change it,
  add a note or remove it), font, size, line height, paragraph spacing, margins, text width, alignment, and the reader themes
  Tempest, Obsidian, Sepia and Paper. Scripts inside books never run.
- Manga reader: right to left, left to right or vertical strip (webtoon), single or double pages, fit height, width or
  original size, zoom, page slider, preloading. The direction can be set per series.
- PDF files open page by page in the same reader (left to right, with the PDF's table of contents). Search inside the
  PDF marks the match on its page; “Copy text” copies the text of the pages shown. Scanned PDFs have no text to search.
- Progress is saved while you read and restored when you come back. Reading time, statuses (Unread, Reading, Finished,
  On Hold, Abandoned), favorites.
- Reading Overview with what you are reading, new additions, statistics and recent notes. All bookmarks, notes and
  highlights can be searched and exported as a Markdown file: all of them (Bookmarks & Notes) or one series (its menu).
- One search for everything in the bar at the top: library entries, single files, collections, bookmarks, notes and
  highlights, filtered by kind. Accents do not matter (“shonen” finds “Shōnen”).
- Collections: your own lists (“To Read”, “Favorite Manga”, …) with a description, a cover and your own order.
- Statistics for everything, books or manga: reading time, the last 30 days, months, years, streaks, finished files and
  reading history. Only what TempestRead recorded is counted.
- Backups: export everything into one ZIP file and restore it later (Settings → Data & Backup).
- [Online sources](#online-sources): browse, read and save manga and light novels through Mangayomi extensions.
- [AniList](#anilist) is updated when you finish a chapter or a volume.
- Shared [Tempest themes](#themes).

## Android

The app is the same program with a layout for phones (Android 8 or newer, 64 bit). It has its own library on the phone;
nothing is synced with the PC yet. Progress meets on AniList when both are connected to it.

- Install: download the APK from the [releases](https://github.com/FusRoDovah/TempestRead/releases) on the phone and open it. Android asks once whether that app may install others.
- Turn pages with a tap on the sides or a swipe, tap the middle for the controls, pinch or double tap to zoom. Read
  online, a title with very tall pictures or from a webtoon source opens as a strip; Options changes it per title.
- Android gives apps no direct access to files, so imported files are copied into the app. Removing an entry deletes the
  copy, never your file. Removing the app deletes the library, too: make a backup first (it holds the library and your
  notes, not the books).
- Saved chapters go to the app's own folder. Downloads go on while the app is in the background.
- Not on Android: CBR and CB7, search, text and contents of PDF files, TempestTrack and TempestHome.

Build it: JDK 17, the Android SDK (platform 36) and Python 3.14, then `gradlew assembleDebug` in `android/`.
`assembleRelease` signs with the key named in `~/.tempest/android-signing/signing.properties` (`storeFile`,
`storePassword`, `keyAlias`) or in the file `TEMPESTREAD_SIGNING` points to. Updates need the same key.

## AniList

1. Open Settings → AniList, choose “Connect AniList”, log in at AniList in your browser and allow the access.
2. New light novel and manga series are matched to their AniList entry. A clear match is linked by itself; otherwise
   the series shows the possible entries on its page (and on the Reading Overview), and you choose. You can always
   search, change or remove the link.
3. When you finish a manga chapter, its number becomes your chapter progress on AniList. When you finish a light novel
   volume, its number becomes your volume progress. A manga volume without chapter numbers counts as a volume.

The page “AniList” shows your whole manga and light novel list, by status and kind, with search and sorting. It is a copy
on your device: it shows without internet and is loaded again when TempestRead starts, about every hour, when you open
the page, or with “Refresh”. Click a title to continue it, to find it in your online sources, or to change its status, score,
chapters and volumes (this needs internet; what you set by hand is sent as it is, also lower progress). If AniList is
further than TempestRead, “Mark as read” marks the chapters or files up to there. That way AniList also carries your
progress between the PC and the phone.

The page of a linked title also shows its related titles: sequels, spin-offs, the light novel or manga it comes from and the
anime made from it. Click one to open it here, to look for it in your online sources, or to see an anime on AniList.

- Reading never lowers progress on AniList, and an entry that is Completed there stays as it is.
- The status becomes Reading, and Completed when the last chapter or volume of a finished work is done. The start date
  is set when it was empty.
- Without internet the updates wait and are sent later. “Send progress now” on a series sends its furthest finished
  chapter or volume.
- Books (kind “Book”) are never sent.
- The login uses TempestTrack’s registration at AniList, so AniList names it (perhaps still as TempestWatch) when you allow the access. If the
  normal login does not work, you can use your own client ID (redirect URL `http://localhost:48127/anilist`).
- TempestTrack, if you use it, sees the new progress at its next sync with AniList.

## Online sources

“Look in your sources” searches all installed sources at once, for what is typed in the search bar or for the title you
are looking at.

TempestRead runs [Mangayomi](https://github.com/kodjodevf/mangayomi) extensions written in JavaScript, for manga and
novels (not anime, and not the Dart ones). It comes without any repository: in Settings → Online Sources, add the
`index.json` of a repository you trust (an https address, or a file on this computer), then install extensions from it.

- Browse Online: popular, latest and search for each source, the page of a title with its chapters.
- Search with the source's own filters (genres, status, sort, …): “Filters” next to the search field. A search with
  filters needs no text.
- Read a chapter online in the manga reader, or the text of a novel chapter in the reader's colours and font.
- Follow a title: its chapters are marked read as you finish them (or by hand; right click marks all before it),
  TempestRead looks for new chapters every few hours while it runs, and “Following” and the Reading Overview show what is
  new. Progress goes to [AniList](#anilist) when the title is linked there (found by itself, or chosen), and to
  [TempestTrack](#tempesttrack) when AniList does not know it.
- Save chapters (manga): each one becomes a CBZ file with ComicInfo.xml in the folder chosen in the settings
  (default `Documents\TempestRead`) and is added to the library like any other file, with progress and AniList.
- Downloads shows every saved chapter with its progress; pause and resume, cancel, retry what failed, open what is done.
- Options of an extension (its own settings) and the adult filter are in the settings.

How it is kept safe: every extension runs in its own sandboxed frame without an origin, without network access and
without access to TempestRead. Its requests go to TempestRead, which makes them itself: only http(s), never to this
computer or the local network (except the extension's own website, if that is local), with each redirect checked,
30 seconds and 32 MB at most. An extension that computes for 10 seconds without a break is stopped. Pictures are passed
through TempestRead and only shown if they really are pictures. Text from websites is only ever shown as text.

## TempestTrack

Followed online titles that AniList does not know (or that you keep away from AniList with “Not on AniList”) are added
to [TempestTrack](https://github.com/FusRoDovah/TempestTrack) as manga, manhwa, manhua, webtoon or light novel, with the
furthest chapter you read; without an AniList login every followed title goes there. TempestRead leaves small files in
the folder `TempestRead` inside TempestTrack's data folder, so neither program needs the other to run. Switch it off with
“Send to TempestTrack” in Settings → Tempest Apps (or in TempestTrack). Progress is never taken back there.

## TempestHome

[TempestHome](https://github.com/FusRoDovah/TempestHome) installs and updates TempestRead. Its dashboard widget
“Continue reading” and its Reading page show the books you are reading, with their progress, and followed titles with new
chapters; the play button there continues the book in TempestRead. TempestRead keeps a small file for this in the shared
Tempest folder (`%APPDATA%\Tempest\activity\tempestread.json`) and TempestHome only reads it. Switch it off with “Share
with TempestHome” in Settings → Tempest Apps; the file is removed then.

## Discord

Settings → Discord → “Show what I read on Discord” shows the title, the volume or chapter and how long you have been
reading in your Discord status, as “Playing TempestRead” (Discord has no “Reading”). It uses the Discord app on the same
PC and needs no login. Titles linked to AniList show AniList's cover. File names, your own covers and the online source
are never sent, adult titles are never named, and “Hide titles” names none at all.

## Opening files

Files given to `TempestRead.exe` (Explorer's “Open with”, or TempestHome) open in the reader. A file that is not in the
library yet is added first; a moved or copied file is recognised by its content.

## Themes

TempestRead uses the [Tempest theme system](https://github.com/FusRoDovah/TempestThemes): “Follow Tempest” shows the theme
chosen for all Tempest apps, or pick a theme for TempestRead alone in Settings → Appearance. Themes made in TempestHome
appear here too. TempestHome is not needed; without it the bundled themes and your last choice still work.

## Your data

Library, progress, notes, highlights, collections and settings: `%LOCALAPPDATA%\TempestRead\library.db`, with daily
safety copies in `backups`. A backup ZIP holds the library and the covers, not the books and not the AniList login.
The AniList access is stored encrypted for your Windows user (`keys.dat`).

## Not there yet

Highlights in PDFs, MOBI/AZW3, saving novel chapters, sync between devices. See [docs/architecture.md](docs/architecture.md).

## Development

```
.venv\Scripts\python -m pytest
.venv\Scripts\python tools\dev.py <data folder> [port]    # the interface in a normal browser
.venv\Scripts\python tools\build.py                        # TempestRead.exe as a ZIP file
.venv\Scripts\python tools\check_build.py                  # start the built program and wait for its interface
```

Releases: raise `__version__` in `tempestread/__init__.py`, add a section to `CHANGELOG.md`, commit, then push a tag such
as `v0.4.0`. The Release workflow tests, builds, starts the built program and publishes the ZIP with the changelog
section as notes. Do not create releases by hand.

## License

GNU General Public License, version 3. Fonts: SIL Open Font License 1.1, Ubuntu Font Licence 1.0, Material Symbols
under Apache 2.0 (see `tempestread/ui/fonts/licenses`).
