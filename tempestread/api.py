"""Everything the user interface can ask for. Each public method is one call, see server.py."""

from __future__ import annotations

import base64
import binascii
import json
import logging
import re
import subprocess
import threading
import webbrowser
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from tempestread import __version__
from tempestread.anilist.entries import behind
from tempestread.anilist.login import CLIENT_ID, Login
from tempestread.anilist.service import TRACKED, AniList, AniListApi
from tempestread.core.errors import AppError
from tempestread.formats.comic import Comic
from tempestread.formats.epub import Epub
from tempestread.formats.txt import Txt
from tempestread.formats.pdf import Pdf
from tempestread.services import backup
from tempestread.sources.service import Sources
from tempestread.services.collections import Collections
from tempestread.services.library import Library
from tempestread.services.presence import Presence, is_adult
from tempestread.services.settings import Settings
from tempestread.services.shared import Shared
from tempestread.services.themes import Themes
from tempestread.services.follows import Follows, watch_kind
from tempestread.services.watch import Watch
from tempestread.storage.database import Database
from tempestread.system.secrets import Secrets

log = logging.getLogger(__name__)
LARGEST_COVER = 15_000_000
SHARE_EVERY = 30  # seconds between looks whether what TempestHome is shown changed


class Api:
    def __init__(self, folder: Path, open_url: Callable[[str], Any] = webbrowser.open,
                 choose: Callable[[str], list[str]] | None = None,
                 on_change: Callable[[], None] | None = None,
                 on_theme: Callable[[], None] | None = None, themes_root: Path | None = None,
                 anilist_api: AniListApi | None = None, watch: Watch | None = None,
                 device: Any = None, books: Path | None = None, presence: Presence | None = None) -> None:
        """device: the phone the program runs on (android/app/src/main/python/tempest_android.py), None on a PC.
        books: the folder for the program's own copies of files, where it cannot use files in place."""
        self._folder = folder
        self._device = device
        self._books = books
        self._restored = backup.apply_waiting(folder)
        self._db = Database(folder / "library.db")
        self._settings = Settings(self._db)
        self._secrets = Secrets(folder / "keys.dat", device.cipher if device else None)
        self._library = Library(self._db, folder / "covers", owned=books)
        self._collections = Collections(self._db, self._library)
        self._sources = Sources(folder / "sources", self._download_folder, self._import_downloaded)
        self._themes = Themes(themes_root)
        self._on_change = on_change or (lambda: None)
        self._on_theme = on_theme
        self._anilist = AniList(self._db, self._secrets, anilist_api, changed=self._changed,
                                follow_missing=lambda follow_id: self._tell_watch(self._follows.get(follow_id)))
        self._follows = Follows(self._db)
        self._watch = watch or Watch()
        self._login = Login(self._anilist.connect)
        self._open_url = open_url
        self._choose = choose
        self._version = 0
        self._job: dict[str, Any] = {"running": False, "done": 0, "total": 0, "result": None, "error": None}
        self._job_lock = threading.Lock()
        self._library.on_finished.append(self._finished)
        self._shared = Shared(self._library, self._follows, self._settings, self._themes.store.root)
        self._presence = presence or Presence(self._settings.get)
        self._stop = threading.Event()
        self._opening: list[str] = []   # files given from outside (Explorer, TempestHome) still to open
        self._opening_lock = threading.Lock()

    def _changed(self) -> None:
        self._version += 1
        self._on_change()

    def _finished(self, item: dict[str, Any]) -> None:
        """A chapter or volume was read to the end: AniList gets to know, if the user wants that."""
        if not self._settings.get("anilist_push"):
            return
        kind = self._library.series_row(item["series_id"])["kind"]
        self._anilist.record(item, kind)

    # Start and end

    def _start(self) -> None:
        self._db.daily_snapshot()
        threading.Thread(target=self._library.check_files, daemon=True, name="files").start()
        self._anilist.start(lambda: self._settings.get("anilist_match"))
        if self._on_theme:
            self._themes.watch(self._on_theme)
        if not self._device:
            threading.Thread(target=self._share, daemon=True, name="share").start()
            self._presence.apply()

    def _share(self) -> None:
        """Keeps the file TempestHome reads up to date while TempestRead runs."""
        while not self._stop.is_set():
            try:
                self._shared.write()
            except Exception:
                if self._stop.is_set():
                    return  # the library was closed in the middle of it
                log.exception("Sharing with TempestHome failed")
            self._stop.wait(SHARE_EVERY)

    def _close(self) -> None:
        self._stop.set()
        self._presence.close()
        self._anilist.close()
        self._login.cancel()
        self._themes.close()
        self._library.files.close()
        self._db.close()

    # The program

    def app(self) -> dict[str, Any]:
        if not getattr(self, "_loaded", False):
            self._loaded = True
            log.info("Interface loaded")  # tools/check_build.py waits for this line
        return {"version": __version__, "platform": "android" if self._device else "windows", "settings": self._settings.all(), "anilist": self._anilist.user(),
                "changes": self._version, "stats": self._library.stats(), "follows_unread": self._follows.unread_total()}

    def changes(self) -> int:
        """Grows whenever background work changed the library, so the page knows when to load it again."""
        return self._version

    def set_setting(self, key: str, value: Any) -> dict[str, Any]:
        settings = self._settings.set(key, value)
        if key == "anilist_match" and value:
            self._anilist.wake()
        if key.startswith("discord") and not self._device:
            self._presence.apply()
        if key == "home_share":
            try:
                self._shared.write()  # switching off removes the shared file at once
            except OSError:
                log.warning("The file shared with TempestHome could not be changed", exc_info=True)
        return settings

    # Files given from outside: "Open with TempestRead", or a book TempestHome lists

    def _ask_open(self, path: str) -> None:
        """Remembers a file to open; the page takes it with take_open."""
        with self._opening_lock:
            self._opening.append(str(path))

    def take_open(self) -> dict[str, Any] | None:
        """The next file given from outside, imported if it is new: {"item": id} or {"error": text}; None when there is none."""
        with self._opening_lock:
            if not self._opening:
                return None
            path = self._opening.pop(0)
        try:
            return {"item": self._open_file(path)}
        except AppError as problem:
            return {"error": str(problem)}

    def _open_file(self, path: str) -> str:
        """The item of a file, which is added to the library first when it is not in it yet."""
        file = Path(path)
        if not file.exists():
            raise AppError(f"{file.name or path} was not found")
        found = self._library.find_file(file)
        if found:
            self._library.drop_unused([str(file)])
            return found
        result = self._library.import_paths([str(file)])
        self._library.drop_unused([str(file)])
        if not result.added:
            reason = result.failed[0]["reason"] if result.failed else "TempestRead cannot read this kind of file"
            raise AppError(f"{file.name} could not be opened: {reason}")
        if result.series and self._anilist.user() and self._settings.get("anilist_match"):
            self._anilist.wake()
        self._changed()
        return result.added[0]

    def theme_current(self) -> dict[str, Any]:
        return self._themes.current()

    def tempest_themes(self) -> dict[str, Any]:
        return self._themes.overview()

    def set_tempest_theme(self, theme: str | None) -> dict[str, Any]:
        """TempestRead's own theme, or None to follow the global Tempest theme."""
        return self._themes.choose(theme)

    def open_link(self, url: str) -> None:
        parts = urlsplit(url)
        if parts.scheme not in ("https", "http") or not parts.hostname:
            raise AppError("This address cannot be opened")
        self._open_url(url)

    # Library

    def library(self) -> list[dict[str, Any]]:
        return self._library.library()

    def home(self) -> dict[str, Any]:
        cards = self._library.library()
        reading = sorted((c for c in cards if c["opened"] and c["state"] == "reading"), key=lambda c: c["opened"], reverse=True)
        return {"reading": reading[:8], "added": sorted(cards, key=lambda c: c["added"], reverse=True)[:12],
                "marks": self._library.recent_marks(), "stats": self._library.stats(),
                "unsure": [c for c in cards if c["anilist"] == "unsure"][:6], "count": len(cards)}

    def series(self, series_id: str) -> dict[str, Any]:
        return self._library.series(series_id) | {"collections": self._collections.of_series(series_id)}

    def update_series(self, series_id: str, changes: dict[str, Any]) -> dict[str, Any]:
        before = self._library.series_row(series_id)
        found = self._library.update_series(series_id, changes)
        if ("kind" in changes or "title" in changes) and before["anilist_state"] in ("none", "unsure"):
            if found["kind"] in TRACKED:
                self._db.update("series", "id", series_id, {"anilist_state": "none"})
                self._anilist.wake()
        return self._library.series(series_id)

    def update_item(self, item_id: str, changes: dict[str, Any]) -> dict[str, Any]:
        return self._library.update_item(item_id, changes)

    def move_item(self, item_id: str, series_id: str | None = None, title: str | None = None) -> str:
        return self._library.move_item(item_id, series_id, title)

    def merge_series(self, source_id: str, target_id: str) -> dict[str, Any]:
        return self._library.merge_series(source_id, target_id)

    def remove_item(self, item_id: str) -> None:
        self._library.remove_item(item_id)

    def remove_series(self, series_id: str) -> None:
        self._library.remove_series(series_id)

    def set_series_cover(self, series_id: str, data: str | None) -> dict[str, Any]:
        return self._library.set_series_cover(series_id, _picture(data))

    # Online sources

    def _download_folder(self) -> Path:
        if self._books:
            return self._books / "Saved"
        chosen = self._settings.get("download_folder")
        if chosen:
            return Path(chosen)
        documents = Path.home() / "Documents"
        return (documents if documents.is_dir() else Path.home()) / "TempestRead"

    def _import_downloaded(self, paths: list[str]) -> list[str]:
        result = self._library.import_paths(paths)
        self._changed()
        return result.added

    def sources(self) -> dict[str, Any]:
        installed = self._sources.store.installed()
        for info in installed:
            info.update(self._sources.store.settings(info["id"]))
            info.pop("entry", None)
        return {"installed": installed, "repositories": self._sources.store.repositories(),
                "download_folder": str(self._download_folder()), "adult": self._settings.get("sources_adult")}

    def source_repository(self, address: str) -> dict[str, Any]:
        found = self._sources.store.index(address)
        installed = {e["id"]: e["version"] for e in self._sources.store.installed()}
        for extension in found["extensions"]:
            extension.pop("entry", None)
            extension["installed"] = installed.get(extension["id"])
        return found

    def add_source_repository(self, address: str) -> list[str]:
        return self._sources.store.add_repository(address)

    def remove_source_repository(self, address: str) -> list[str]:
        return self._sources.store.remove_repository(address)

    def install_source(self, address: str, source_id: str) -> dict[str, Any]:
        found = self._sources.store.install(address, source_id)
        self._sources.forget(source_id)
        found.pop("entry", None)
        return found

    def remove_source(self, source_id: str) -> None:
        self._sources.store.remove(source_id)
        self._sources.forget(source_id)

    def source_runtime(self, source_id: str) -> dict[str, Any]:
        """What the frame of a source needs to start it: the script, the repository's entry, settings."""
        info = self._sources.store.info(source_id)
        return {"id": source_id, "name": info["name"], "kind": info["kind"], "code": self._sources.store.script(source_id),
                "entry": info["entry"], **self._sources.store.settings(source_id)}

    def set_source_option(self, source_id: str, key: str, value: Any) -> dict[str, Any]:
        found = self._sources.store.set_option(source_id, key, value)
        self._sources.forget(source_id)
        return found

    def source_store(self, source_id: str, key: str, value: str) -> None:
        self._sources.store.store_value(source_id, key, value)

    def source_request(self, source_id: str, method: str, url: str, headers: dict[str, str] | None = None,
                       body: Any = None, follow: bool = True) -> dict[str, Any]:
        return self._sources.request(source_id, method, url, headers, body, follow)

    def source_pictures(self, source_id: str, pictures: list[Any]) -> list[str | None]:
        return self._sources.picture_tokens(source_id, pictures)

    def remote_picture(self, token: str) -> tuple[bytes, str]:
        """For the server: a picture of a source behind a token."""
        return self._sources.picture(token)

    def download_chapter(self, source_id: str, series: dict[str, Any], chapter: dict[str, Any], pages: list[Any]) -> dict[str, Any]:
        if not isinstance(series, dict) or not isinstance(chapter, dict):
            raise AppError("Unsupported chapter")
        return self._sources.download(source_id, series, chapter, pages)

    def downloads(self) -> list[dict[str, Any]]:
        return self._sources.downloads()

    def cancel_download(self, job_id: str) -> None:
        self._sources.cancel_download(job_id)

    def download_state(self) -> dict[str, Any]:
        return self._sources.download_state()

    def retry_download(self, job_id: str) -> dict[str, Any]:
        return self._sources.retry_download(job_id)

    def pause_downloads(self, paused: bool) -> None:
        self._sources.pause_downloads(bool(paused))

    def clear_downloads(self) -> None:
        self._sources.clear_downloads()

    def open_download_folder(self) -> None:
        """Show the folder saved chapters go to in Explorer."""
        folder = self._download_folder()
        folder.mkdir(parents=True, exist_ok=True)
        self._explore(str(folder))

    def choose_download_folder(self) -> str | None:
        if not self._choose:
            raise AppError("Choosing a folder is not possible here")
        chosen = self._choose("folder")
        if not chosen:
            return None
        self._settings.set("download_folder", str(Path(chosen[0]).resolve()))
        return str(self._download_folder())

    # Backups

    def backup_state(self) -> dict[str, Any]:
        return {"waiting": backup.waiting(self._folder), "restored": self._restored, "folder": str(self._folder),
                "copies": len(list(self._db.copies_dir.glob("library-*.db"))) if self._db.copies_dir.exists() else 0}

    def export_backup(self) -> dict[str, Any] | None:
        """Ask where to save, then write a backup ZIP there. None if the reader cancelled."""
        if not self._choose:
            raise AppError("Saving files is not possible here")
        chosen = self._choose("save-backup")
        if not chosen:
            return None
        target = Path(chosen[0])
        if target.suffix.lower() != ".zip":
            target = target.with_name(target.name + ".zip")
        made = backup.export(self._db, self._library.covers, target)
        return made | {"path": self._written(target)}

    def export_marks(self, series_id: str | None = None) -> dict[str, Any] | None:
        """Ask where to save, then write the marks of a series (or all) as Markdown. None if the reader cancelled."""
        text, count = self._library.marks_markdown(series_id)
        if not count:
            raise AppError("There are no bookmarks, notes or highlights to export yet")
        if not self._choose:
            raise AppError("Saving files is not possible here")
        name = self._library.series_row(series_id)["title"] if series_id else "TempestRead"
        chosen = self._choose(f"save-notes:{name}")
        if not chosen:
            return None
        target = Path(chosen[0])
        if target.suffix.lower() not in (".md", ".txt"):
            target = target.with_name(target.name + ".md")
        try:
            target.write_text(text, encoding="utf-8")
        except OSError as problem:
            raise AppError(f"The file could not be written: {problem.strerror or problem}") from None
        return {"path": self._written(target), "count": count}

    def _written(self, target: Path) -> str:
        """A file is complete. On Android it still has to go where the reader wanted it. Returns the place to show."""
        return self._device.deliver(target) if self._device else str(target)

    def restore_backup(self) -> dict[str, Any] | None:
        """Ask for a backup ZIP, check it and keep it for the next start. None if the reader cancelled."""
        if not self._choose:
            raise AppError("Opening files is not possible here")
        chosen = self._choose("open-backup")
        if not chosen:
            return None
        return backup.stage(Path(chosen[0]), self._folder)

    def cancel_restore(self) -> None:
        backup.cancel(self._folder)

    def open_backups(self) -> None:
        """Show the folder with the safety copies in Explorer."""
        self._db.copies_dir.mkdir(parents=True, exist_ok=True)
        self._explore(str(self._db.copies_dir))

    def statistics(self, group: str = "all") -> dict[str, Any]:
        return self._library.statistics(group)

    # Collections

    def collections(self) -> list[dict[str, Any]]:
        return self._collections.overview()

    def collection(self, collection_id: str) -> dict[str, Any]:
        return self._collections.get(collection_id)

    def create_collection(self, name: str, description: str = "", series_ids: list[str] | None = None) -> dict[str, Any]:
        found = self._collections.create(name, description)
        return self._collections.add(found["id"], series_ids) if series_ids else found

    def update_collection(self, collection_id: str, changes: dict[str, Any]) -> dict[str, Any]:
        return self._collections.update(collection_id, changes)

    def delete_collection(self, collection_id: str) -> None:
        self._collections.delete(collection_id)

    def add_to_collection(self, collection_id: str, series_ids: list[str]) -> dict[str, Any]:
        return self._collections.add(collection_id, series_ids)

    def remove_from_collection(self, collection_id: str, series_id: str) -> dict[str, Any]:
        return self._collections.remove(collection_id, series_id)

    def reorder_collection(self, collection_id: str, series_ids: list[str]) -> dict[str, Any]:
        return self._collections.reorder(collection_id, series_ids)

    def move_collections(self, collection_ids: list[str]) -> list[dict[str, Any]]:
        return self._collections.move(collection_ids)

    def set_collection_cover(self, collection_id: str, data: str | None) -> dict[str, Any]:
        return self._collections.set_cover(collection_id, _picture(data))

    def reveal(self, item_id: str) -> None:
        """Show the file in Explorer."""
        path = Path(self._library.item(item_id)["path"])
        if not path.exists():
            raise AppError("The file is missing")
        self._explore("/select,", str(path))

    def _explore(self, *what: str) -> None:
        if self._device:
            raise AppError("Folders cannot be shown on this device")
        subprocess.Popen(["explorer", *what])

    # The device (Android)

    def device_screen(self, reading: bool, background: str) -> None:
        """What the page shows, so the bars of the system fit: hidden while reading, else in the theme's colour."""
        if self._device:
            if not re.fullmatch(r"#[0-9a-fA-F]{6}", str(background)):
                raise AppError("Unsupported colour")
            self._device.screen(bool(reading), background)

    def restart(self) -> None:
        if not self._device:
            raise AppError("Please close and start TempestRead yourself")
        self._device.restart()

    # Import

    def choose_import(self, what: str) -> dict[str, Any]:
        """Ask for files or a folder, then import them in the background."""
        if what not in ("files", "folder") or not self._choose:
            raise AppError("Unknown choice")
        chosen = self._choose(what)
        if not chosen:
            return self.import_state()
        return self.import_paths(chosen)

    def import_paths(self, paths: list[str]) -> dict[str, Any]:
        if not isinstance(paths, list) or not all(isinstance(p, str) for p in paths):
            raise AppError("Unsupported paths")
        with self._job_lock:
            if self._job["running"]:
                raise AppError("An import is running already")
            self._job = {"running": True, "done": 0, "total": 0, "result": None, "error": None}

        def progress(done: int, total: int) -> None:
            self._job.update(done=done, total=total)

        def run() -> None:
            try:
                result = self._library.import_paths(paths, progress)
                self._job["result"] = result.summary()
                self._library.drop_unused(paths)
                if result.series and self._anilist.user() and self._settings.get("anilist_match"):
                    self._anilist.wake()
            except Exception as problem:
                log.exception("Import failed")
                self._job["error"] = str(problem) if isinstance(problem, AppError) else "The import failed. The log file has the details."
            finally:
                self._job["running"] = False
                self._changed()
        threading.Thread(target=run, daemon=True, name="import").start()
        return self.import_state()

    def import_state(self) -> dict[str, Any]:
        return dict(self._job)

    # Reading

    def open_item(self, item_id: str) -> dict[str, Any]:
        item = self._library.item(item_id)
        series = self._library.series_row(item["series_id"])
        opened = self._library.files.get(item["path"], item["format"])
        self._library.opened(item_id)
        card = self._library.series(item["series_id"])
        siblings = card["items"]
        index = next((i for i, s in enumerate(siblings) if s["id"] == item_id), 0)
        neighbour = lambda at: ({"id": siblings[at]["id"], "title": siblings[at]["title"]}  # noqa: E731
                                if 0 <= at < len(siblings) else None)
        base = {"item": item, "series": {"id": series["id"], "title": series["title"], "kind": series["kind"],
                                         "direction": series["direction"], "anilist": series["anilist_state"], "tags": card["tags"]},
                "previous": neighbour(index - 1), "next": neighbour(index + 1), "marks": self._library.marks(item_id)}
        if isinstance(opened, (Epub, Txt)):
            return base | {"type": "epub", "rtl": opened.rtl,
                           "chapters": [{"href": c.href, "size": c.size, "linear": c.linear} for c in opened.chapters],
                           "toc": [{"label": t.label, "href": t.href, "level": t.level} for t in opened.toc()]}
        if isinstance(opened, Pdf):
            return base | {"type": "comic", "pages": len(opened.pages),
                           "toc": [{"label": label, "level": level, "page": page} for label, level, page in opened.info().outline]}
        assert isinstance(opened, Comic)
        return base | {"type": "comic", "pages": len(opened.pages)}

    def book_file(self, item_id: str, path: str) -> tuple[bytes, str]:
        """A file inside an EPUB, for the reader (asked by the server, not by the page)."""
        item = self._library.item(item_id)
        if item["format"] not in ("epub", "txt"):
            raise KeyError(path)
        book = self._library.files.get(item["path"], item["format"])
        assert isinstance(book, (Epub, Txt))
        return book.read(path), book.media_type(path)

    def comic_page(self, item_id: str, number: int) -> tuple[bytes, str]:
        item = self._library.item(item_id)
        if item["format"] in ("epub", "txt"):
            raise KeyError(number)
        comic = self._library.files.get(item["path"], item["format"])
        assert isinstance(comic, (Comic, Pdf))
        return comic.page(number)

    def _pdf(self, item_id: str) -> Pdf:
        item = self._library.item(item_id)
        if item["format"] != "pdf":
            raise AppError("This is not a PDF")
        found = self._library.files.get(item["path"], "pdf")
        assert isinstance(found, Pdf)
        return found

    def pdf_search(self, item_id: str, query: str) -> list[dict[str, Any]]:
        if not isinstance(query, str) or len(query) > 200:
            raise AppError("Unsupported search")
        return self._pdf(item_id).search(query)

    def pdf_text(self, item_id: str, page: int) -> str:
        try:
            return self._pdf(item_id).text(int(page))
        except KeyError:
            raise AppError("This page does not exist") from None

    def save_progress(self, item_id: str, position: dict[str, Any], progress: float, seconds: int = 0,
                      finished: bool = False) -> dict[str, Any]:
        return self._library.save_progress(item_id, position, progress, seconds, finished)

    # Discord

    def discord(self) -> dict[str, Any]:
        return self._presence.state()

    def reading_file(self, item_id: str, unit: str = "") -> None:
        """A file of the library is being read now: Discord may show it."""
        series = self._library.series_row(self._library.item(item_id)["series_id"])
        linked = series["anilist_state"] == "linked"
        tags = json.loads(series["tags"] or "[]")
        self._presence.reading(f"series:{series['id']}", series["title"], str(unit), series["kind"],
                               self._cover_address(series["anilist_id"], series["anilist_units"]) if linked else "", is_adult(tags))

    def reading_online(self, source_id: str, link: str, title: str, unit: str = "", genres: list[Any] | None = None) -> None:
        """A chapter of an online source is being read now."""
        source = self._sources.store.info(source_id)
        follow = self._follows.find(source_id, link)
        genres = genres if isinstance(genres, list) else []
        linked = follow and follow["anilist_state"] == "linked"
        self._presence.reading(f"online:{source_id}:{link}", str(title), str(unit), watch_kind(source["kind"], [str(g) for g in genres]),
                               self._cover_address(follow["anilist_id"]) if linked else "", bool(source.get("adult")) or is_adult(genres))

    def reading_stopped(self) -> None:
        self._presence.stop()

    def _cover_address(self, media_id: int | None, units: str | None = None) -> str:
        """AniList's public cover of a title, if it is known already."""
        entry = self._anilist.entries.get(media_id)
        return (entry or {}).get("cover") or (json.loads(units) if units else {}).get("cover") or ""

    def search_marks(self, text: str) -> list[dict[str, Any]]:
        if not isinstance(text, str) or len(text) > 300:
            raise AppError("Unsupported search")
        return self._library.search_marks(text)

    def all_marks(self) -> list[dict[str, Any]]:
        return self._library.recent_marks(1000)

    def marks(self, item_id: str) -> list[dict[str, Any]]:
        return self._library.marks(item_id)

    def add_mark(self, item_id: str, kind: str, position: dict[str, Any], label: str = "", quote: str = "",
                 note: str = "", color: str = "") -> dict[str, Any]:
        return self._library.add_mark(item_id, kind, position, label, quote, note, color)

    def update_mark(self, mark_id: str, note: str | None = None, color: str | None = None) -> dict[str, Any]:
        return self._library.update_mark(mark_id, note, color)

    def remove_mark(self, mark_id: str) -> None:
        self._library.remove_mark(mark_id)

    # AniList

    def anilist(self) -> dict[str, Any]:
        own = self._settings.note("anilist.client") or ""
        return {"user": self._anilist.user(), "client_id": "" if own == CLIENT_ID else own, "login": self._login.state(),
                "waiting": self._anilist.waiting(), "problem": self._anilist.last_problem, "address": self._login.address}

    def start_login(self, client_id: str = "") -> None:
        """Open AniList in the browser. Without a client ID, the one of TempestTrack is used."""
        client_id = client_id.strip()
        if client_id and (not client_id.isascii() or not client_id.isdigit() or len(client_id) > 12):
            raise AppError("The client ID is a number")
        self._settings.set_note("anilist.client", client_id or None)
        self._login.start()
        self._open_url(f"https://anilist.co/api/v2/oauth/authorize?client_id={client_id or CLIENT_ID}&response_type=token")

    def finish_login(self, token: str) -> str:
        """For the case that the browser could not hand over the token by itself."""
        user = self._anilist.connect(token)
        self._login.cancel()
        return user

    def cancel_login(self) -> None:
        self._login.cancel()

    def disconnect(self) -> None:
        self._anilist.disconnect()

    def anilist_search(self, series_id: str, text: str) -> list[dict[str, Any]]:
        row = self._library.series_row(series_id)
        return self._anilist.search(row["kind"], text)

    def anilist_link(self, series_id: str, media_id: int) -> dict[str, Any]:
        self._library.series_row(series_id)
        self._anilist.link(series_id, int(media_id))
        return self._library.series(series_id)

    def anilist_unlink(self, series_id: str, never: bool = False) -> dict[str, Any]:
        self._anilist.unlink(series_id, never)
        return self._library.series(series_id)

    def anilist_match(self, series_id: str) -> dict[str, Any]:
        row = self._library.series_row(series_id)
        if row["anilist_state"] == "off":
            self._db.update("series", "id", series_id, {"anilist_state": "none"})
        self._anilist.match(series_id)
        return self._library.series(series_id)

    def anilist_push(self, series_id: str) -> dict[str, Any]:
        return self._anilist.push_series(series_id)

    def anilist_retry(self) -> int:
        self._db.run("UPDATE anilist_queue SET attempts = 0")
        self._db.run("UPDATE anilist_follow_queue SET attempts = 0")
        return self._anilist.flush()

    def anilist_list(self) -> dict[str, Any]:
        """The user's AniList list as it was loaded last."""
        return self._anilist.overview()

    def anilist_refresh(self) -> dict[str, Any]:
        self._anilist.refresh()
        return self._anilist.overview()

    def anilist_entry(self, media_id: int) -> dict[str, Any]:
        """One entry of the list (None if the title is not on it) and the way the user scores."""
        return {"entry": self._anilist.entries.get(int(media_id)), "scores": self._anilist.score_format()}

    def anilist_edit(self, media_id: int, changes: dict[str, Any]) -> dict[str, Any]:
        return self._anilist.edit(int(media_id), changes)

    def anilist_related(self, media_id: int) -> list[dict[str, Any]]:
        """Sequels, adaptations and other titles that belong to this one."""
        adult = self._settings.get("sources_adult")
        return [one for one in self._anilist.related(int(media_id)) if adult or not one["adult"]]

    def series_catch_up(self, series_id: str) -> int:
        """Mark the files finished that AniList already counts as read. Returns how many."""
        row = self._library.series_row(series_id)
        entry = self._anilist.entries.get(row["anilist_id"]) if row["anilist_state"] == "linked" else None
        if not entry:
            raise AppError("This series is not on your AniList list")
        items = behind(row["kind"], self._library.series(series_id)["items"], entry)
        for item in items:  # no date: they were not finished here and now, so the statistics leave them out
            self._db.update("items", "id", item["id"], {"status": "finished", "progress": 1.0, "finished": None})
        if items:
            self._changed()
        return len(items)

    def follow_catch_up(self, follow_id: str, chapters: list[dict[str, Any]]) -> dict[str, Any]:
        """Mark the chapters of a followed title read that AniList already counts as read. chapters: all, {url, name}."""
        follow = self._follows.get(follow_id)
        entry = self._anilist.entries.get(follow["anilist_id"]) if follow["anilist_state"] == "linked" else None
        if not entry:
            raise AppError("This title is not on your AniList list")
        done = self._follows.catch_up(follow_id, chapters if isinstance(chapters, list) else [], entry["progress"])
        self._changed()
        return done

    # Followed online titles

    def follows(self) -> dict[str, Any]:
        return {"follows": self._follows.all(), "unread": self._follows.unread_total(),
                "watch": {**self._watch.state(), "sync": self._settings.get("watch_sync")}}

    def follow_get(self, source_id: str, link: str) -> dict[str, Any] | None:
        return self._follows.find(source_id, link)

    def follow_title(self, source_id: str, link: str, info: dict[str, Any], media_id: int | None = None) -> dict[str, Any]:
        """Follow a title of an online source; AniList is asked for its entry, and TempestTrack told if AniList has none.
        media_id: the AniList entry the user came from, linked without searching."""
        kind = self._sources.store.info(source_id)["kind"]
        follow = self._follows.follow(source_id, link, info if isinstance(info, dict) else {}, kind)
        if media_id and follow["anilist_state"] != "linked":
            try:
                self._anilist.link_follow(follow["id"], int(media_id))
            except AppError as problem:
                log.info("The AniList entry could not be linked: %s", problem)
                self._place(follow["id"])
        else:
            self._place(follow["id"])
        self._changed()
        return self._follows.get(follow["id"])

    def unfollow(self, follow_id: str) -> None:
        follow = self._follows.get(follow_id)
        if self._goes_to_watch(follow):
            self._tell_watch({**follow, "following": False})
        self._follows.unfollow(follow_id)
        self._changed()

    def follow_read(self, source_id: str, link: str, chapter_url: str, chapter_name: str) -> dict[str, Any] | None:
        """A chapter was read to the end online. None if the title is not followed."""
        follow = self._follows.read(source_id, link, str(chapter_url), str(chapter_name))
        if follow:
            self._progress(follow)
        return follow

    def follow_mark(self, follow_id: str, chapters: list[dict[str, Any]], read: bool) -> dict[str, Any]:
        follow = self._follows.set_read(follow_id, chapters if isinstance(chapters, list) else [], bool(read))
        self._progress(follow)
        return follow

    def follow_checked(self, follow_id: str, chapters: list[dict[str, Any]], info: dict[str, Any] | None = None) -> dict[str, Any]:
        follow = self._follows.checked(follow_id, chapters if isinstance(chapters, list) else [], info if isinstance(info, dict) else None)
        if follow["new"]:
            self._changed()
        return follow

    def follow_anilist_search(self, follow_id: str, text: str) -> list[dict[str, Any]]:
        follow = self._follows.get(follow_id)
        return self._anilist.search("lightnovel" if follow["kind"] == "novel" else "manga", text)

    def follow_link(self, follow_id: str, media_id: int) -> dict[str, Any]:
        self._follows.get(follow_id)
        self._anilist.link_follow(follow_id, int(media_id))
        return self._follows.get(follow_id)

    def follow_unlink(self, follow_id: str, never: bool = False) -> dict[str, Any]:
        """never: keep this title away from AniList; it goes to TempestTrack instead."""
        self._anilist.unlink_follow(follow_id, never)
        follow = self._follows.get(follow_id)
        if never:
            self._tell_watch(follow)
        return follow

    def follow_match(self, follow_id: str) -> dict[str, Any]:
        follow = self._follows.get(follow_id)
        if follow["anilist_state"] in ("off", "missing"):
            self._db.update("follows", "id", follow_id, {"anilist_state": "none"})
        self._place(follow_id)
        return self._follows.get(follow_id)

    def _place(self, follow_id: str) -> None:
        """Find where the progress of a followed title goes: AniList if it knows the title, TempestTrack if not."""
        if self._anilist.user() and self._settings.get("anilist_match"):
            try:
                self._anilist.match_follow(follow_id)
            except AppError as problem:  # offline: AniList is asked again later
                log.info("No AniList match for a followed title: %s", problem)
                return
        follow = self._follows.get(follow_id)
        if self._goes_to_watch(follow):
            self._tell_watch(follow)

    def _goes_to_watch(self, follow: dict[str, Any]) -> bool:
        """AniList cannot take it: not connected, AniList has no such title, or the user said so."""
        return follow["anilist_state"] in ("missing", "off") or (follow["anilist_state"] == "none" and not self._anilist.user())

    def _tell_watch(self, follow: dict[str, Any]) -> bool:
        if not self._settings.get("watch_sync"):
            return False
        try:
            source = self._sources.store.info(follow["source_id"])["name"]
        except AppError:
            source = ""
        return self._watch.tell(follow, source)

    def _progress(self, follow: dict[str, Any]) -> None:
        if not follow.get("reached"):
            return
        if follow["anilist_state"] == "linked":
            if self._settings.get("anilist_push"):
                self._anilist.record_follow(follow["id"], follow["reached"])
        elif self._goes_to_watch(follow):
            self._tell_watch(follow)


def _picture(data: str | None) -> bytes | None:
    """A picture sent by the page as base64, or None to remove one."""
    if data is None:
        return None
    try:
        raw = base64.b64decode(data, validate=True)
    except (binascii.Error, ValueError):
        raise AppError("The picture could not be read") from None
    if len(raw) > LARGEST_COVER:
        raise AppError("The picture is too large")
    return raw
