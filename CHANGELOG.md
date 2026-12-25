# Changelog

## 0.5.0

- Related titles: the page of a title linked to AniList shows its sequels, spin-offs, the light novel or manga it comes from
  and the anime made from it. Titles you have open right away, other manga and light novels are looked for in your sources,
  and anime opens on AniList

## 0.4.2

- Reading right to left, the buttons “Next” and “Previous” at the bottom went the wrong way

## 0.4.1

- “Look in your sources”: search all your online sources at once for any title. The button is at the top of the window, in
  the search, in Browse (“All sources”), on the page of a manga or light novel and on your AniList list
- TempestWatch is now called TempestTrack, here too

## 0.4.0

- Discord can show what you read: title, volume or chapter, the time, and the cover of titles linked to AniList. Off until
  you switch it on in Settings → Discord; titles can be hidden, and adult titles are never named (Windows only)
- Your AniList list in TempestRead: a page with everything you read, plan, paused, finished or dropped, kept on the device
  so it also shows without internet. Change status, score, chapters and volumes there, or on the page of a linked title
- “Find in sources” looks for a title of your list in your online sources; following it there links it right away
- When AniList is further than TempestRead, for example because you read on another device, “Mark as read” catches up
- Searching a source also works when the website stumbles over an apostrophe or colon in the name (Weeb Central)
- TempestRead for Android: the same library, readers, online sources, AniList and themes, laid out for a phone. Tap the
  sides or swipe to turn pages, tap the middle for the controls, pinch or double tap to zoom. Webtoons open as one long
  strip by themselves, with the next chapter at the end. Chapters keep downloading while the app is in the background
- A book is no longer marked as finished when the window changes its size while its last chapter is still loading
- Entries without a cover and with a single file no longer show the word “null”

## 0.3.2

- Settings no longer redraw again and again while chapters download or followed titles are checked; what you type or
  where you scrolled stays

## 0.3.1

- Source repositories in the newer Mangayomi format work (scripts named by `pkgPath`, like
  just-for-death/mangayomi-extensions). Their checksums are checked when installing
- Extensions that use browser names for finding parts of a page (`querySelector`, `closest`, …) run now

## 0.3.0

- TempestHome shows what you read: its “Continue reading” widget and its Reading page list the books you are reading,
  with their progress, and followed titles with new chapters. Its play button continues the book here. Switch it off
  with “Share with TempestHome” in Settings → Tempest Apps
- Open files with TempestRead from Explorer (“Open with”) or from TempestHome. New files are added to the library first
- Settings → Tempest Apps: what is shared with TempestHome and sent to TempestWatch, in one place
- TempestHome's Theme Manager now knows that TempestRead shows every part of a theme

## 0.2.0

- Follow online titles: read chapters are marked, new chapters are looked for every few hours, “Following” and the Reading
  Overview show them. Progress goes to AniList when the title is linked there, otherwise to TempestWatch (as manga, manhwa,
  manhua, webtoon or light novel)
- Downloads page: saved chapters with progress and size; pause, cancel, retry, read and show in folder
- Search filters of online sources (genres, status, sort and the others an extension offers)
- Genres and tags from EPUB subjects and ComicInfo, editable per series; library filter, search, favourite genres in Statistics
- Notes and highlights export as a Markdown file, for one series or all, saved where you choose
- TXT files, with chapters found by their headings
- Webtoon strip: pages are no longer squeezed together, the strip scrolls and counts pages correctly
- Online sources: Mangayomi JavaScript extensions for manga and novels, run sandboxed; repositories, options, browse, read online, save chapters as CBZ into the library
  (searches get the source's default filters, search text is encoded, saved chapters no longer redraw the page)
- Search inside PDFs with the match marked on the page; copy the text of PDF pages
- One search for library, files, collections, bookmarks, notes and highlights
- Endless scrolling in the EPUB reader: chapters follow each other and load while you scroll
- Highlights in four colours, drawn in the text; notes on a selection are underlined
- PDF files, shown page by page with their table of contents
- CBR and CB7 comic archives
- Collections with description, cover and your own order
- Statistics page: reading time, last 30 days, months, years, streaks, history; for all, books or manga
- Backup export and restore

## 0.1.0

First version.

- Library for EPUB, CBZ/ZIP and folders of pictures, with light novel volumes and manga chapters grouped into series
- EPUB reader with pages or scrolling, table of contents, search, bookmarks, notes and reading preferences
- Manga reader: right to left, left to right, vertical strip, single or double pages, zoom
- AniList: automatic matching, progress sent when a chapter or volume is finished
- Shared Tempest themes
