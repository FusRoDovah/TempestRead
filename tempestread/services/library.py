"""The library: importing files, grouping them into series, progress, statuses and marks.

Every file is an item of a series. Volumes of a light novel or chapters of a manga that belong
together end up in the same series, so the library can show one entry for the whole work.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import secrets
import shutil
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from tempestread.core.errors import AppError
from tempestread.formats.comic import Comic, picture_type
from tempestread.formats.epub import Epub
from tempestread.formats.pdf import Pdf
from tempestread.formats.txt import Txt
from tempestread.formats.names import clean, group_key, natural, parse
from tempestread.services.books import OpenFiles
from tempestread.storage.database import Database

log = logging.getLogger(__name__)
BOOK_FILES = {".epub"}
TEXT_FILES = {".txt"}
PDF_FILES = {".pdf"}
COMIC_FILES = {".cbz", ".zip", ".cbr", ".cb7"}
# Plain RAR and 7z archives are only read when chosen one by one: in a folder they are often not comics, and they
# would have to be unpacked to find out.
CHOSEN_ONLY = {".rar", ".7z"}
FORMATS = {".txt": "txt", ".epub": "epub", ".pdf": "pdf", ".cbz": "cbz", ".zip": "cbz", ".cbr": "cbr", ".rar": "cbr", ".cb7": "cb7", ".7z": "cb7"}
KINDS = ("lightnovel", "book", "manga", "comic")
TEXT_KINDS = ("lightnovel", "book")
STATUSES = ("unread", "reading", "finished", "on_hold", "abandoned")
# Publishers whose EPUBs are almost always light novels.
LN_PUBLISHERS = ("yen on", "yen press", "j-novel", "seven seas", "cross infinite", "hanashi", "airship", "one peace",
                 "vertical", "kodansha", "square enix", "sol press", "tentai", "dark horse", "denpa", "ize press",
                 "kadokawa", "media factory", "overlap", "hobby japan", "shueisha", "fujimi", "dengeki")
COVER_TYPES = {"image/jpeg": ".jpg", "image/png": ".png", "image/gif": ".gif", "image/webp": ".webp", "image/avif": ".avif"}
FINISHED_AT = 0.995
MARK_KINDS = ("bookmark", "note", "highlight")
MARK_COLORS = ("yellow", "green", "blue", "pink")


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def new_id() -> str:
    return secrets.token_hex(8)


def fingerprint(path: Path) -> str:
    """Size and a hash of the start and the end. The same file copied elsewhere gives the same value."""
    if path.is_dir():
        files = sorted((f for f in path.rglob("*") if f.is_file() and picture_type(f.name)), key=lambda f: natural(f.name))
        digest = hashlib.sha1()
        for file in files[:3]:
            digest.update(file.read_bytes()[:65536])
        return f"dir:{len(files)}:{digest.hexdigest()}"
    size = path.stat().st_size
    digest = hashlib.sha1()
    with path.open("rb") as handle:
        digest.update(handle.read(1_048_576))
        if size > 1_048_576:
            handle.seek(max(0, size - 65536))
            digest.update(handle.read())
    return f"{size}:{digest.hexdigest()}"


@dataclass
class Found:
    """What a file says about itself."""
    path: Path
    format: str
    title: str
    series: str
    kind: str
    author: str = ""
    publisher: str = ""
    description: str = ""
    language: str = ""
    volume: float | None = None
    chapter: float | None = None
    pages: int = 0
    rtl: bool | None = None
    cover: bytes | None = None
    cover_type: str = ""
    tags: list[str] = field(default_factory=list)


def clean_tags(given: Iterable[Any]) -> list[str]:
    """Genres and tags as the reader sees them: trimmed, no doubles (case does not count), at most 40."""
    found: dict[str, str] = {}
    for tag in given:
        if not isinstance(tag, str):
            continue
        text = " ".join(tag.split())[:60]
        if text and text.casefold() not in found:
            found[text.casefold()] = text
    return list(found.values())[:40]


@dataclass
class ImportResult:
    added: list[str] = field(default_factory=list)      # item ids
    series: list[str] = field(default_factory=list)     # series ids that were created
    duplicates: list[str] = field(default_factory=list)  # file names
    known: int = 0
    failed: list[dict[str, str]] = field(default_factory=list)

    def summary(self) -> dict[str, Any]:
        return {"added": len(self.added), "series": len(self.series), "duplicates": self.duplicates,
                "known": self.known, "failed": self.failed}


def candidates(paths: Iterable[str]) -> list[Path]:
    """The readable files in the chosen files and folders. A folder with pictures but no archives is one comic."""
    found: list[Path] = []
    for raw in paths:
        path = Path(raw)
        if path.is_file() and path.suffix.lower() in BOOK_FILES | TEXT_FILES | PDF_FILES | COMIC_FILES | CHOSEN_ONLY:
            found.append(path)
        elif path.is_dir():
            for folder, dirs, files in os.walk(path):
                dirs[:] = sorted((d for d in dirs if not d.startswith(".")), key=natural)
                here = Path(folder)
                readable = [here / f for f in sorted(files, key=natural)
                            if Path(f).suffix.lower() in BOOK_FILES | TEXT_FILES | PDF_FILES | COMIC_FILES]
                found += readable
                if not readable and any(picture_type(f) for f in files):
                    found.append(here)
                    dirs[:] = []  # its subfolders belong to it
    return found


def _ln_like(publisher: str, subjects: list[str], series: str) -> bool:
    text = " ".join(subjects).lower()
    if "light novel" in text or "ライトノベル" in text:
        return True
    return bool(series) and any(name in publisher.lower() for name in LN_PUBLISHERS)


def inspect(path: Path) -> Found:
    """Read the metadata of one file. Raises AppError if it cannot be read."""
    if path.is_file() and path.suffix.lower() in BOOK_FILES:
        book = Epub(path)
        try:
            info = book.info()
            title = info.title or path.stem
            parsed = parse(title)
            from_name = parse(path.stem, trailing_is="volume")
            series = clean(info.series) or (parsed.series if parsed.volume is not None else "") \
                or (from_name.series if from_name.volume is not None else "") or title
            volume = info.series_index if info.series_index is not None else (parsed.volume if parsed.volume is not None else from_name.volume)
            kind = "lightnovel" if _ln_like(info.publisher, info.subjects, series if series != title else "") else "book"
            # subjects are often whole classifications ("FICTION / Fantasy / General"); each part is a tag
            tags = clean_tags(part for subject in info.subjects for part in subject.replace(";", "/").split("/")
                              if part.strip().lower() not in ("general", "fiction", "light novel", "light novels"))
            return Found(path, "epub", title, series, kind, ", ".join(info.authors), info.publisher, info.description,
                         info.language, volume, None, len(book.chapters), info.rtl or None, info.cover, info.cover_type,
                         tags)
        finally:
            book.close()
    if path.is_file() and path.suffix.lower() in PDF_FILES:
        return _inspect_pdf(path)
    if path.is_file() and path.suffix.lower() in TEXT_FILES:
        book = Txt(path)
        parsed = parse(path.stem, trailing_is="volume")
        kind = "lightnovel" if parsed.volume is not None and "novel" in path.stem.lower() else "book"
        return Found(path, "txt", path.stem, parsed.series if parsed.volume is not None else path.stem, kind,
                     volume=parsed.volume, pages=len(book.chapters))
    comic = Comic(path)
    try:
        info = comic.info()
        name = path.name if path.is_dir() else path.stem
        parsed = parse(name, trailing_is="chapter")
        series = clean(info.series) if info.series else parsed.series
        chapter = info.number if info.number is not None else parsed.chapter
        volume = info.volume if info.volume is not None else parsed.volume
        if not info.series and (not parsed.series or parsed.series.replace(".", "").isdigit()):
            # "Witch Hat Atelier/012": the folder above names the series
            series, chapter = path.parent.name, chapter if chapter is not None else _number(parsed.series)
        title = info.title or name
        data, kind = comic.page(0)
        return Found(path, "folder" if path.is_dir() else FORMATS[path.suffix.lower()], title, series, "manga", info.writer, info.publisher,
                     info.summary, info.language, volume, chapter, len(comic.pages), info.rtl, data, kind, clean_tags(info.genres))
    finally:
        comic.close()


def _inspect_pdf(path: Path) -> Found:
    book = Pdf(path)
    try:
        info = book.info()
        title = info.title or path.stem
        parsed = parse(title)
        from_name = parse(path.stem, trailing_is="volume")
        if parsed.volume is not None:
            series, volume = parsed.series, parsed.volume
        elif from_name.volume is not None:
            series, volume = from_name.series, from_name.volume
        else:
            series, volume = title, None
        cover, _ = book.page(0, height=900)
        return Found(path, "pdf", title, series, "book", info.author, "", info.subject, "", volume, None,
                     len(book.pages), None, cover, "image/png")
    finally:
        book.close()


def _number(text: str) -> float | None:
    try:
        value = float(text)
    except ValueError:
        return None
    return int(value) if value.is_integer() else value


class Library:
    def __init__(self, db: Database, covers: Path, files: OpenFiles | None = None, owned: Path | None = None) -> None:
        """owned: a folder with copies made by the program (Android). Only files in there are ever deleted."""
        self._db = db
        self.owned = owned
        self.covers = covers
        covers.mkdir(parents=True, exist_ok=True)
        self.files = files or OpenFiles()
        self.on_finished: list[Callable[[dict[str, Any]], None]] = []

    # Import

    def import_paths(self, paths: Iterable[str], progress: Callable[[int, int], None] | None = None) -> ImportResult:
        result = ImportResult()
        found = candidates(paths)
        known_paths = {row["path"] for row in self._db.rows("SELECT path FROM items")}
        for number, path in enumerate(found, 1):
            if progress:
                progress(number, len(found))
            if str(path) in known_paths:
                result.known += 1
                continue
            try:
                print_ = fingerprint(path)
                if self._db.value("SELECT 1 FROM items WHERE fingerprint = ?", print_):
                    result.duplicates.append(path.name)
                    continue
                meta = inspect(path)
            except AppError as problem:
                result.failed.append({"name": path.name, "reason": str(problem)})
                continue
            except OSError as problem:
                result.failed.append({"name": path.name, "reason": problem.strerror or str(problem)})
                continue
            except Exception:
                log.exception("Import of %s failed", path)
                result.failed.append({"name": path.name, "reason": "The file could not be read"})
                continue
            item_id, series_id, created = self._add(meta, print_)
            known_paths.add(str(path))
            result.added.append(item_id)
            if created:
                result.series.append(series_id)
        return result

    def find_file(self, path: Path) -> str | None:
        """The item of this file: by its path, or by its content when it was moved or copied."""
        wanted = os.path.normcase(os.path.abspath(path))
        for row in self._db.rows("SELECT id, path FROM items"):
            if os.path.normcase(os.path.abspath(row["path"])) == wanted:
                return row["id"]
        try:
            print_ = fingerprint(path)
        except OSError:
            return None
        return self._db.value("SELECT id FROM items WHERE fingerprint = ?", print_)

    def _add(self, meta: Found, print_: str) -> tuple[str, str, bool]:
        item_id = new_id()
        cover = self._save_cover(item_id, meta.cover, meta.cover_type)
        with self._db.transaction():
            series_id, created = self._series_for(meta)
            self._db.insert("items", {
                "id": item_id, "series_id": series_id, "path": str(meta.path), "format": meta.format, "title": meta.title,
                "author": meta.author, "publisher": meta.publisher, "description": meta.description, "language": meta.language,
                "volume": meta.volume, "chapter": meta.chapter, "size": _size(meta.path), "fingerprint": print_,
                "cover": cover, "pages": meta.pages, "rtl": None if meta.rtl is None else int(meta.rtl), "added": now()})
        return item_id, series_id, created

    def _series_for(self, meta: Found) -> tuple[str, bool]:
        key = group_key(meta.series)
        family = TEXT_KINDS if meta.kind in TEXT_KINDS else ("manga", "comic")
        marks = ",".join("?" * len(family))
        existing = self._db.row(f"SELECT id, kind FROM series WHERE group_key = ? AND kind IN ({marks}) ORDER BY added LIMIT 1",
                                key, *family)
        if existing:
            if existing["kind"] == "book" and meta.kind == "lightnovel":
                self._db.update("series", "id", existing["id"], {"kind": "lightnovel"})
            if meta.description:
                self._db.run("UPDATE series SET description = ? WHERE id = ? AND description = ''", meta.description, existing["id"])
            if meta.tags:
                old = json.loads(self._db.value("SELECT tags FROM series WHERE id = ?", existing["id"]) or "[]")
                self._db.run("UPDATE series SET tags = ? WHERE id = ?", json.dumps(clean_tags(old + meta.tags)), existing["id"])
            self._db.run("UPDATE series SET updated = ? WHERE id = ?", now(), existing["id"])
            return existing["id"], False
        series_id = new_id()
        self._db.insert("series", {"id": series_id, "kind": meta.kind, "title": meta.series, "group_key": key,
                                   "author": meta.author, "description": meta.description, "tags": json.dumps(meta.tags),
                                   "added": now(), "updated": now()})
        return series_id, True

    def _save_cover(self, name: str, data: bytes | None, kind: str) -> str | None:
        suffix = COVER_TYPES.get(kind)
        if not data or not suffix:
            return None
        target = self.covers / f"{name}{suffix}"
        target.write_bytes(data)
        return target.name

    # Reading the library

    def _items(self, where: str = "", *values: Any) -> list[dict[str, Any]]:
        rows = self._db.rows(f"SELECT * FROM items {where}", *values)
        for row in rows:
            row["position"] = json.loads(row["position"]) if row["position"] else None
            row["cover"] = f"covers/{row['cover']}" if row["cover"] else None
        return rows

    @staticmethod
    def _order(item: dict[str, Any]) -> tuple[Any, ...]:
        none = float("inf")
        return (item["volume"] if item["volume"] is not None else none,
                item["chapter"] if item["chapter"] is not None else none, natural(item["title"]))

    def _card(self, series: dict[str, Any], items: list[dict[str, Any]]) -> dict[str, Any]:
        items = sorted(items, key=self._order)
        done = sum(1 for item in items if item["status"] == "finished")
        started = [item for item in items if item["opened"]]
        current = max(started, key=lambda item: item["opened"]) if started else None
        next_up = next((item for item in items if item["status"] != "finished"), None)
        if series["status"] != "auto":
            status = series["status"]
        elif items and done == len(items):
            status = "finished"
        elif started:
            status = "reading"
        else:
            status = "unread"
        cover = f"covers/{series['cover']}" if series["cover"] else next((item["cover"] for item in items if item["cover"]), None)
        resume = current if current and current["status"] != "finished" else next_up or current
        return {
            "id": series["id"], "kind": series["kind"], "title": series["title"], "author": series["author"] or
            next((i["author"] for i in items if i["author"]), ""), "cover": cover, "status": series["status"],
            "state": status, "favorite": bool(series["favorite"]), "split": bool(series["split"]),
            "count": len(items), "done": done, "progress": (sum(i["progress"] for i in items) / len(items)) if items else 0,
            "opened": current["opened"] if current else None, "added": series["added"],
            "resume": self._brief(resume) if resume else None, "anilist": series["anilist_state"],
            "anilist_id": series["anilist_id"], "missing": sum(1 for i in items if i["missing"]),
            "tags": json.loads(series.get("tags") or "[]"),
        }

    @staticmethod
    def _brief(item: dict[str, Any]) -> dict[str, Any]:
        return {name: item[name] for name in ("id", "title", "format", "volume", "chapter", "progress", "status", "opened",
                                              "cover", "pages", "series_id")}

    def library(self) -> list[dict[str, Any]]:
        """One card per series; a series that is split, or all with grouping off, as one card per item (in the UI)."""
        items_by_series: dict[str, list[dict[str, Any]]] = {}
        for item in self._items():
            items_by_series.setdefault(item["series_id"], []).append(item)
        cards = []
        for series in self._db.rows("SELECT * FROM series"):
            items = items_by_series.get(series["id"], [])
            if not items:
                continue
            card = self._card(series, items)
            card["items"] = [self._brief(item) | {"author": item["author"]} for item in sorted(items, key=self._order)]
            cards.append(card)
        return cards

    def series(self, series_id: str) -> dict[str, Any]:
        row = self._db.row("SELECT * FROM series WHERE id = ?", series_id)
        if not row:
            raise AppError("This series is not in the library any more")
        items = sorted(self._items("WHERE series_id = ?", series_id), key=self._order)
        card = self._card(row, items)
        marks = {r["item_id"]: r["n"] for r in self._db.rows(
            "SELECT item_id, count(*) AS n FROM marks WHERE item_id IN (SELECT id FROM items WHERE series_id = ?) GROUP BY item_id", series_id)}
        for item in items:
            item["marks"] = marks.get(item["id"], 0)
        card.update({"description": row["description"] or next((i["description"] for i in items if i["description"]), ""),
                     "direction": row["direction"], "items": items, "anilist_title": row["anilist_title"],
                     "anilist_units": json.loads(row["anilist_units"]) if row["anilist_units"] else None,
                     "anilist_candidates": json.loads(row["anilist_candidates"]) if row["anilist_candidates"] else [],
                     "own_cover": bool(row["cover"])})
        return card

    def item(self, item_id: str) -> dict[str, Any]:
        found = self._items("WHERE id = ?", item_id)
        if not found:
            raise AppError("This book is not in the library any more")
        return found[0]

    def series_row(self, series_id: str) -> dict[str, Any]:
        row = self._db.row("SELECT * FROM series WHERE id = ?", series_id)
        if not row:
            raise AppError("This series is not in the library any more")
        return row

    # Changes

    def update_series(self, series_id: str, changes: dict[str, Any]) -> dict[str, Any]:
        self.series_row(series_id)
        allowed: dict[str, Any] = {}
        for name, value in changes.items():
            if name in ("title", "author", "description"):
                if not isinstance(value, str) or (name == "title" and not value.strip()) or len(value) > 20000:
                    raise AppError(f"Unsupported value for {name}")
                allowed[name] = value.strip()
                if name == "title":
                    allowed["group_key"] = group_key(value)
            elif name == "kind" and value in KINDS:
                allowed[name] = value
            elif name == "status" and value in ("auto", *STATUSES):
                allowed[name] = value
            elif name in ("favorite", "split") and isinstance(value, bool):
                allowed[name] = int(value)
            elif name == "direction" and value in (None, "rtl", "ltr", "vertical"):
                allowed[name] = value
            elif name == "tags" and isinstance(value, list):
                allowed[name] = json.dumps(clean_tags(value))
            else:
                raise AppError(f"Unsupported change: {name}")
        allowed["updated"] = now()
        self._db.update("series", "id", series_id, allowed)
        return self.series(series_id)

    def update_item(self, item_id: str, changes: dict[str, Any]) -> dict[str, Any]:
        item = self.item(item_id)
        allowed: dict[str, Any] = {}
        for name, value in changes.items():
            if name in ("title", "author"):
                if not isinstance(value, str) or (name == "title" and not value.strip()):
                    raise AppError(f"Unsupported value for {name}")
                allowed[name] = value.strip()
            elif name in ("volume", "chapter"):
                if value is not None and (not isinstance(value, (int, float)) or isinstance(value, bool) or not 0 <= value < 100000):
                    raise AppError(f"Unsupported value for {name}")
                allowed[name] = value
            elif name == "status" and value in STATUSES:
                allowed[name] = value
                if value == "finished":
                    allowed["progress"], allowed["finished"] = 1.0, item["finished"] or now()
                elif value == "unread":
                    allowed.update(progress=0.0, position=None, finished=None)
            else:
                raise AppError(f"Unsupported change: {name}")
        self._db.update("items", "id", item_id, allowed)
        if changes.get("status") == "finished" and item["status"] != "finished":
            self._finished(item_id)
        return self.item(item_id)

    def move_item(self, item_id: str, series_id: str | None, title: str | None = None) -> str:
        """Put an item into another series, or into a new one called title."""
        item = self.item(item_id)
        old = self.series_row(item["series_id"])
        with self._db.transaction():
            if series_id is None:
                if not title or not title.strip():
                    raise AppError("The new series needs a name")
                series_id = new_id()
                self._db.insert("series", {"id": series_id, "kind": old["kind"], "title": title.strip(),
                                           "group_key": group_key(title), "author": item["author"], "added": now(), "updated": now()})
            else:
                self.series_row(series_id)
            self._db.update("items", "id", item_id, {"series_id": series_id})
            self._drop_empty(old["id"])
        return series_id

    def merge_series(self, source_id: str, target_id: str) -> dict[str, Any]:
        if source_id == target_id:
            raise AppError("A series cannot be merged into itself")
        self.series_row(source_id)
        self.series_row(target_id)
        with self._db.transaction():
            self._db.run("UPDATE items SET series_id = ? WHERE series_id = ?", target_id, source_id)
            self._db.run("INSERT OR IGNORE INTO collection_series (collection_id, series_id, position, added) "
                         "SELECT collection_id, ?, position, added FROM collection_series WHERE series_id = ?", target_id, source_id)
            self._db.run("DELETE FROM series WHERE id = ?", source_id)
        return self.series(target_id)

    def remove_item(self, item_id: str) -> None:
        """Remove from the library. The file itself stays where it is, unless it is the program's own copy."""
        item = self.item(item_id)
        self.files.forget(item["path"])
        with self._db.transaction():
            self._db.run("DELETE FROM items WHERE id = ?", item_id)
            self._drop_empty(item["series_id"])
        if item["cover"]:
            (self.covers / Path(item["cover"]).name).unlink(missing_ok=True)
        self._delete_owned(Path(item["path"]))

    def _delete_owned(self, path: Path) -> None:
        """Delete a file (or a folder of pictures) that is one of the program's own copies, and folders left empty."""
        if self.owned is None:
            return
        root, path = self.owned.resolve(), path.resolve()
        if root not in path.parents:
            return
        if path.is_dir():
            shutil.rmtree(path, ignore_errors=True)
        else:
            path.unlink(missing_ok=True)
        for folder in path.parents:
            if folder == root or folder.parent == root or not folder.is_dir() or any(folder.iterdir()):
                break
            folder.rmdir()

    def drop_unused(self, paths: Iterable[str]) -> None:
        """After an import: delete the program's copies that did not become entries (duplicates, unreadable files)."""
        used = {Path(row["path"]) for row in self._db.rows("SELECT path FROM items")}
        for given in map(Path, paths):
            files = [f for f in given.rglob("*") if f.is_file()] if given.is_dir() else [given]
            for file in files:
                if file not in used and not used.intersection(file.parents):
                    self._delete_owned(file)

    def remove_series(self, series_id: str) -> None:
        for item in self._items("WHERE series_id = ?", series_id):
            self.remove_item(item["id"])
        self._db.run("DELETE FROM series WHERE id = ?", series_id)

    def _drop_empty(self, series_id: str) -> None:
        if not self._db.value("SELECT 1 FROM items WHERE series_id = ?", series_id):
            self._db.run("DELETE FROM series WHERE id = ?", series_id)

    def set_series_cover(self, series_id: str, data: bytes | None, kind: str = "") -> dict[str, Any]:
        row = self.series_row(series_id)
        if row["cover"]:
            (self.covers / row["cover"]).unlink(missing_ok=True)
        name = None
        if data is not None:
            kind = kind or _sniff(data)
            if kind not in COVER_TYPES:
                raise AppError("Covers can be JPEG, PNG, GIF, WEBP or AVIF pictures")
            name = self._save_cover(f"series-{series_id}-{secrets.token_hex(3)}", data, kind)
        self._db.update("series", "id", series_id, {"cover": name})
        return self.series(series_id)

    def check_files(self) -> int:
        """Mark files that were moved or deleted. Returns how many are missing."""
        missing = 0
        for row in self._db.rows("SELECT id, path, missing FROM items"):
            gone = not Path(row["path"]).exists()
            missing += gone
            if gone != bool(row["missing"]):
                self._db.run("UPDATE items SET missing = ? WHERE id = ?", int(gone), row["id"])
        return missing

    # Progress and marks

    def save_progress(self, item_id: str, position: dict[str, Any], progress: float, seconds: int = 0,
                      finished: bool = False) -> dict[str, Any]:
        item = self.item(item_id)
        if not isinstance(position, dict) or len(json.dumps(position)) > 4000:
            raise AppError("Unsupported reading position")
        progress = max(0.0, min(1.0, float(progress)))
        seconds = max(0, min(int(seconds), 3600))
        done_now = (finished or progress >= FINISHED_AT) and item["status"] != "finished"
        changes: dict[str, Any] = {"position": json.dumps(position), "progress": max(progress, 1.0 if done_now else 0),
                                   "opened": now(), "seconds": item["seconds"] + seconds}
        if done_now:
            changes.update(status="finished", finished=now(), progress=1.0)
        elif item["status"] == "unread":
            changes["status"] = "reading"
        elif item["status"] == "finished":
            changes["progress"] = 1.0  # reading a finished book again does not undo it
        with self._db.transaction():
            self._db.update("items", "id", item_id, changes)
            if seconds:
                self._db.run("INSERT INTO sessions (item_id, day, seconds) VALUES (?, ?, ?) "
                             "ON CONFLICT (item_id, day) DO UPDATE SET seconds = seconds + excluded.seconds",
                             item_id, date.today().isoformat(), seconds)
        if done_now:
            self._finished(item_id)
        return {"finished": done_now, "status": changes.get("status", item["status"])}

    def opened(self, item_id: str) -> None:
        item = self.item(item_id)
        self._db.update("items", "id", item_id, {"opened": now(), **({"status": "reading"} if item["status"] == "unread" else {})})

    def _finished(self, item_id: str) -> None:
        item = self.item(item_id)
        for listener in self.on_finished:
            try:
                listener(item)
            except Exception:
                log.exception("A listener for finished books failed")

    def marks(self, item_id: str) -> list[dict[str, Any]]:
        rows = self._db.rows("SELECT * FROM marks WHERE item_id = ? ORDER BY created", item_id)
        for row in rows:
            row["position"] = json.loads(row["position"])
        return rows

    def add_mark(self, item_id: str, kind: str, position: dict[str, Any], label: str = "", quote: str = "", note: str = "",
                 color: str = "") -> dict[str, Any]:
        self.item(item_id)
        if kind not in MARK_KINDS or not isinstance(position, dict) or len(json.dumps(position)) > 4000:
            raise AppError("Unsupported mark")
        if color and color not in MARK_COLORS:
            raise AppError("Unsupported colour")
        if kind == "highlight" and not (quote and color):
            raise AppError("A highlight needs text and a colour")
        if len(quote) > 5000 or len(note) > 20000 or len(label) > 300:
            raise AppError("The text is too long")
        mark_id = new_id()
        self._db.insert("marks", {"id": mark_id, "item_id": item_id, "kind": kind, "position": json.dumps(position),
                                  "label": label, "quote": quote, "note": note, "color": color, "created": now()})
        return next(m for m in self.marks(item_id) if m["id"] == mark_id)

    def update_mark(self, mark_id: str, note: str | None = None, color: str | None = None) -> dict[str, Any]:
        row = self._db.row("SELECT * FROM marks WHERE id = ?", mark_id)
        if row is None:
            raise AppError("This mark no longer exists")
        changes: dict[str, Any] = {}
        if note is not None:
            if not isinstance(note, str) or len(note) > 20000:
                raise AppError("The note is too long")
            changes["note"] = note
        if color is not None:
            if color not in MARK_COLORS and not (color == "" and row["kind"] != "highlight"):
                raise AppError("Unsupported colour")
            changes["color"] = color
        if changes:
            self._db.update("marks", "id", mark_id, changes)
        return next(m for m in self.marks(row["item_id"]) if m["id"] == mark_id)

    def remove_mark(self, mark_id: str) -> None:
        self._db.run("DELETE FROM marks WHERE id = ?", mark_id)

    def marks_markdown(self, series_id: str | None = None) -> tuple[str, int]:
        """Bookmarks, notes and highlights as Markdown: of one series, or of everything. Returns the text and the count."""
        where, values = ("WHERE i.series_id = ?", (series_id,)) if series_id else ("", ())
        rows = self._db.rows(
            "SELECT m.*, i.title AS item_title, i.volume, i.chapter, i.series_id, s.title AS series_title "
            f"FROM marks m JOIN items i ON i.id = m.item_id JOIN series s ON s.id = i.series_id {where} "
            "ORDER BY s.title COLLATE NOCASE, i.volume, i.chapter, i.title, m.created", *values)
        if series_id and not rows:
            self.series_row(series_id)
        title = rows[0]["series_title"] if series_id and rows else "TempestRead"
        lines = [f"# Notes and highlights: {title}" if series_id else "# Notes and highlights", "",
                 f"Exported from TempestRead on {date.today().isoformat()}.", ""]
        series_now = item_now = None
        for row in rows:
            if not series_id and row["series_id"] != series_now:
                series_now, item_now = row["series_id"], None
                lines += [f"## {row['series_title']}", ""]
            if row["item_id"] != item_now:
                item_now = row["item_id"]
                if row["item_title"] != row["series_title"] or series_id:
                    lines += [f"{'###' if not series_id else '##'} {row['item_title']}", ""]
            kind = {"bookmark": "Bookmark", "note": "Note", "highlight": f"Highlight ({row['color']})" if row["color"] else "Highlight"}[row["kind"]]
            where_text = f" · {row['label']}" if row["label"] else ""
            lines.append(f"- **{kind}**{where_text} · {row['created'][:10]}")
            if row["quote"]:
                lines += ["", *(f"  > {line}" if line.strip() else "  >" for line in row["quote"].splitlines()), ""]
            if row["note"]:
                lines += [f"  {line}" for line in row["note"].splitlines()] + [""]
        if not rows:
            lines.append("No bookmarks, notes or highlights yet.")
        return "\n".join(lines).rstrip() + "\n", len(rows)

    def recent_marks(self, limit: int = 6) -> list[dict[str, Any]]:
        rows = self._db.rows("SELECT m.*, i.title AS item_title, i.series_id FROM marks m JOIN items i ON i.id = m.item_id "
                             "ORDER BY m.created DESC LIMIT ?", limit)
        for row in rows:
            row["position"] = json.loads(row["position"])
        return rows

    def search_marks(self, text: str, limit: int = 100) -> list[dict[str, Any]]:
        """Bookmarks, notes and highlights whose text, note, place or book contains the words (all of them)."""
        words = [w for w in str(text or "").lower().split() if w][:8]
        if not words:
            return []
        escape = lambda w: w.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")  # noqa: E731
        where = " AND ".join("lower(m.quote || ' ' || m.note || ' ' || m.label || ' ' || i.title) LIKE ? ESCAPE '\\'" for _ in words)
        rows = self._db.rows(f"SELECT m.*, i.title AS item_title, i.series_id FROM marks m JOIN items i ON i.id = m.item_id "
                             f"WHERE {where} ORDER BY m.created DESC LIMIT ?", *[f"%{escape(w)}%" for w in words], limit)
        for row in rows:
            row["position"] = json.loads(row["position"])
        return rows

    def stats(self) -> dict[str, Any]:
        return {
            "series": self._db.value("SELECT count(*) FROM series"),
            "items": self._db.value("SELECT count(*) FROM items"),
            "finished": self._db.value("SELECT count(*) FROM items WHERE status = 'finished'"),
            "seconds": self._db.value("SELECT coalesce(sum(seconds), 0) FROM sessions"),
            "week": self._db.value("SELECT coalesce(sum(seconds), 0) FROM sessions WHERE day >= date('now', '-6 days', 'localtime')"),
        }

    def statistics(self, group: str = "all", today: date | None = None) -> dict[str, Any]:
        """Reading statistics from what TempestRead recorded: sessions per day, finished files, statuses.

        group: all, text (books and light novels) or pictures (manga and comics). Nothing is estimated: what was not
        recorded (for example reading before TempestRead) is simply not there.
        """
        kinds = {"all": KINDS, "text": TEXT_KINDS, "pictures": ("manga", "comic")}.get(group)
        if kinds is None:
            raise AppError("Unknown group")
        today = today or date.today()
        marks = ",".join("?" * len(kinds))
        scope = f"JOIN series s ON s.id = i.series_id WHERE s.kind IN ({marks})"
        days = {r["day"]: r["seconds"] for r in self._db.rows(
            f"SELECT x.day, sum(x.seconds) AS seconds FROM sessions x JOIN items i ON i.id = x.item_id {scope} "
            "GROUP BY x.day HAVING sum(x.seconds) > 0", *kinds)}
        finished = [r["finished"][:10] for r in self._db.rows(
            f"SELECT i.finished FROM items i {scope} AND i.finished IS NOT NULL AND i.status = 'finished'", *kinds)]

        def streak(end: date) -> int:
            count = 0
            while (end - timedelta(days=count)).isoformat() in days:
                count += 1
            return count
        current = streak(today) or streak(today - timedelta(days=1))
        longest, run, previous = 0, 0, None
        for day in sorted(days):
            this = date.fromisoformat(day)
            run = run + 1 if previous and (this - previous).days == 1 else 1
            longest, previous = max(longest, run), this

        last_30 = [{"day": (today - timedelta(days=n)).isoformat(), "seconds": days.get((today - timedelta(days=n)).isoformat(), 0)}
                   for n in range(29, -1, -1)]
        months = []
        year, month = today.year, today.month
        for _ in range(12):
            key = f"{year:04d}-{month:02d}"
            months.append({"month": key, "seconds": sum(v for d, v in days.items() if d.startswith(key)),
                           "finished": sum(1 for d in finished if d.startswith(key))})
            year, month = (year, month - 1) if month > 1 else (year - 1, 12)
        months.reverse()
        years: dict[str, dict[str, int]] = {}
        for day, seconds in days.items():
            years.setdefault(day[:4], {"seconds": 0, "finished": 0})["seconds"] += seconds
        for day in finished:
            years.setdefault(day[:4], {"seconds": 0, "finished": 0})["finished"] += 1
        counts = self._db.row(
            f"SELECT count(*) AS items, count(DISTINCT i.series_id) AS series, "
            f"coalesce(sum(i.status = 'finished'), 0) AS finished, coalesce(sum(i.status = 'reading'), 0) AS reading "
            f"FROM items i {scope}", *kinds) or {}
        history = self._db.rows(
            f"SELECT i.id, i.title, i.series_id, i.opened, i.progress, i.status, i.volume, i.chapter, s.title AS series_title, s.kind "
            f"FROM items i {scope} AND i.opened IS NOT NULL ORDER BY i.opened DESC LIMIT 15", *kinds)
        week_start = (today - timedelta(days=6)).isoformat()
        # favourite genres: reading time per tag of the series read
        genre_time: dict[str, int] = {}
        names: dict[str, str] = {}
        for row in self._db.rows(f"SELECT s.tags, sum(x.seconds) AS seconds FROM sessions x JOIN items i ON i.id = x.item_id "
                                 f"{scope} GROUP BY s.id", *kinds):
            for tag in json.loads(row["tags"] or "[]"):
                names.setdefault(tag.casefold(), tag)
                genre_time[tag.casefold()] = genre_time.get(tag.casefold(), 0) + (row["seconds"] or 0)
        genres = [{"genre": names[k], "seconds": v} for k, v in sorted(genre_time.items(), key=lambda kv: -kv[1]) if v > 0][:10]
        return {
            "genres": genres,
            "group": group, "series": counts.get("series", 0), "items": counts.get("items", 0),
            "finished": counts.get("finished", 0), "reading": counts.get("reading", 0),
            "seconds": sum(days.values()), "week": sum(v for d, v in days.items() if d >= week_start),
            "days_read": len(days), "streak": current, "longest_streak": longest, "first_day": min(days) if days else None,
            "last_30": last_30, "months": months,
            "years": [{"year": y, **v} for y, v in sorted(years.items(), reverse=True)], "history": history,
        }


def _size(path: Path) -> int:
    if path.is_dir():
        return sum(f.stat().st_size for f in path.rglob("*") if f.is_file())
    return path.stat().st_size


def _sniff(data: bytes) -> str:
    if data.startswith(b"\xff\xd8"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG"):
        return "image/png"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[4:12] in (b"ftypavif", b"ftypavis"):
        return "image/avif"
    return ""
