"""Everything the user interface can ask for. Each public method is one call, see server.py."""

from __future__ import annotations

import base64
import binascii
import logging
import subprocess
import threading
import webbrowser
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from tempestread import __version__
from tempestread.anilist.login import CLIENT_ID, Login
from tempestread.anilist.service import TRACKED, AniList, AniListApi
from tempestread.core.errors import AppError
from tempestread.formats.comic import Comic
from tempestread.formats.epub import Epub
from tempestread.formats.pdf import Pdf
from tempestread.services import backup
from tempestread.services.collections import Collections
from tempestread.services.library import Library
from tempestread.services.settings import Settings
from tempestread.services.themes import Themes
from tempestread.storage.database import Database
from tempestread.system.secrets import Secrets

log = logging.getLogger(__name__)
LARGEST_COVER = 15_000_000


class Api:
    def __init__(self, folder: Path, open_url: Callable[[str], Any] = webbrowser.open,
                 choose: Callable[[str], list[str]] | None = None,
                 on_change: Callable[[], None] | None = None,
                 on_theme: Callable[[], None] | None = None, themes_root: Path | None = None,
                 anilist_api: AniListApi | None = None) -> None:
        self._folder = folder
        self._restored = backup.apply_waiting(folder)
        self._db = Database(folder / "library.db")
        self._settings = Settings(self._db)
        self._secrets = Secrets(folder / "keys.dat")
        self._library = Library(self._db, folder / "covers")
        self._collections = Collections(self._db, self._library)
        self._themes = Themes(themes_root)
        self._on_change = on_change or (lambda: None)
        self._on_theme = on_theme
        self._anilist = AniList(self._db, self._secrets, anilist_api, changed=self._changed)
        self._login = Login(self._anilist.connect)
        self._open_url = open_url
        self._choose = choose
        self._version = 0
        self._job: dict[str, Any] = {"running": False, "done": 0, "total": 0, "result": None, "error": None}
        self._job_lock = threading.Lock()
        self._library.on_finished.append(self._finished)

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

    def _close(self) -> None:
        self._anilist.close()
        self._login.cancel()
        self._themes.close()
        self._library.files.close()
        self._db.close()

    # The program

    def app(self) -> dict[str, Any]:
        return {"version": __version__, "settings": self._settings.all(), "anilist": self._anilist.user(),
                "changes": self._version, "stats": self._library.stats()}

    def changes(self) -> int:
        """Grows whenever background work changed the library, so the page knows when to load it again."""
        return self._version

    def set_setting(self, key: str, value: Any) -> dict[str, Any]:
        settings = self._settings.set(key, value)
        if key == "anilist_match" and value:
            self._anilist.wake()
        return settings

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
        return backup.export(self._db, self._library.covers, target)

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
        subprocess.Popen(["explorer", str(self._db.copies_dir)])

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
        subprocess.Popen(["explorer", "/select,", str(path)])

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
        siblings = self._library.series(item["series_id"])["items"]
        index = next((i for i, s in enumerate(siblings) if s["id"] == item_id), 0)
        neighbour = lambda at: ({"id": siblings[at]["id"], "title": siblings[at]["title"]}  # noqa: E731
                                if 0 <= at < len(siblings) else None)
        base = {"item": item, "series": {"id": series["id"], "title": series["title"], "kind": series["kind"],
                                         "direction": series["direction"], "anilist": series["anilist_state"]},
                "previous": neighbour(index - 1), "next": neighbour(index + 1), "marks": self._library.marks(item_id)}
        if isinstance(opened, Epub):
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
        if item["format"] != "epub":
            raise KeyError(path)
        book = self._library.files.get(item["path"], "epub")
        assert isinstance(book, Epub)
        return book.read(path), book.media_type(path)

    def comic_page(self, item_id: str, number: int) -> tuple[bytes, str]:
        item = self._library.item(item_id)
        if item["format"] == "epub":
            raise KeyError(number)
        comic = self._library.files.get(item["path"], item["format"])
        assert isinstance(comic, (Comic, Pdf))
        return comic.page(number)

    def save_progress(self, item_id: str, position: dict[str, Any], progress: float, seconds: int = 0,
                      finished: bool = False) -> dict[str, Any]:
        return self._library.save_progress(item_id, position, progress, seconds, finished)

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
        """Open AniList in the browser. Without a client ID, the one of TempestWatch is used."""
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
        return self._anilist.flush()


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
