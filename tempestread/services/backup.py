"""Backups the reader makes and restores: one ZIP file with the library database and the covers.

The AniList login (keys.dat) is not part of a backup: it is encrypted for this Windows account only, and a backup
file should not carry a login. The books themselves are not copied either; the library remembers where they are.

Restoring happens in two steps, because the database is open while TempestRead runs: the chosen backup is checked and
unpacked into a waiting folder, and the next start puts it in place (after a safety copy of the current library).
"""

from __future__ import annotations

import json
import logging
import shutil
import sqlite3
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any

from tempestread import APP_NAME, __version__
from tempestread.core.errors import AppError
from tempestread.storage.database import Database
from tempestread.storage.migrations import STEPS

log = logging.getLogger(__name__)
COVER_SUFFIXES = {".jpg", ".png", ".gif", ".webp", ".avif"}
LARGEST_DATABASE = 2_000_000_000
LARGEST_COVER = 20_000_000
WAITING = "restore"


def export(db: Database, covers: Path, target: Path) -> dict[str, Any]:
    """Write a backup to target (a .zip file)."""
    part = target.with_name(target.name + ".part")
    with tempfile.TemporaryDirectory(prefix="tempestread-backup-") as temp:
        copy = Path(temp) / "library.db"
        db.copy_to(copy)
        manifest = {"app": APP_NAME, "version": __version__, "schema": len(STEPS), "created": datetime.now().isoformat(timespec="seconds"),
                    "items": _count(copy, "items"), "series": _count(copy, "series"), "marks": _count(copy, "marks")}
        try:
            with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED) as archive:
                archive.writestr("manifest.json", json.dumps(manifest, indent=2))
                archive.write(copy, "library.db")
                if covers.is_dir():
                    for cover in sorted(covers.iterdir()):
                        if cover.is_file() and cover.suffix.lower() in COVER_SUFFIXES:
                            archive.write(cover, f"covers/{cover.name}", compress_type=zipfile.ZIP_STORED)
            part.replace(target)
        except OSError as problem:
            part.unlink(missing_ok=True)
            raise AppError(f"The backup could not be written ({problem.strerror or problem})") from None
    return manifest | {"path": str(target), "size": target.stat().st_size}


def stage(source: Path, folder: Path) -> dict[str, Any]:
    """Check a backup and unpack it into the waiting folder; the next start uses it."""
    waiting = folder / WAITING
    shutil.rmtree(waiting, ignore_errors=True)
    try:
        with zipfile.ZipFile(source) as archive:
            names = set(archive.namelist())
            if "manifest.json" not in names or "library.db" not in names:
                raise AppError("This is not a TempestRead backup")
            manifest = json.loads(archive.read("manifest.json"))
            if not isinstance(manifest, dict) or manifest.get("app") != APP_NAME:
                raise AppError("This is not a TempestRead backup")
            if archive.getinfo("library.db").file_size > LARGEST_DATABASE:
                raise AppError("The library in this backup is too large")
            (waiting / "covers").mkdir(parents=True)
            with archive.open("library.db") as data, open(waiting / "library.db", "wb") as out:
                shutil.copyfileobj(data, out)
            for info in archive.infolist():
                name = info.filename
                # only plain file names in covers/, nothing that could point elsewhere
                if not name.startswith("covers/") or info.is_dir():
                    continue
                base = name[len("covers/"):]
                if not base or "/" in base or "\\" in base or base.startswith(".") or Path(base).suffix.lower() not in COVER_SUFFIXES:
                    continue
                if info.file_size > LARGEST_COVER:
                    continue
                with archive.open(info) as data, open(waiting / "covers" / base, "wb") as out:
                    shutil.copyfileobj(data, out)
    except (zipfile.BadZipFile, json.JSONDecodeError, UnicodeDecodeError):
        shutil.rmtree(waiting, ignore_errors=True)
        raise AppError("This file is not a TempestRead backup") from None
    except OSError as problem:
        shutil.rmtree(waiting, ignore_errors=True)
        raise AppError(f"The backup could not be read ({problem.strerror or problem})") from None
    except AppError:
        shutil.rmtree(waiting, ignore_errors=True)
        raise
    problem = _check(waiting / "library.db")
    if problem:
        shutil.rmtree(waiting, ignore_errors=True)
        raise AppError(problem)
    (waiting / "ready.json").write_text(json.dumps(manifest), encoding="utf-8")
    return manifest


def waiting(folder: Path) -> dict[str, Any] | None:
    """The backup that the next start will restore, if any."""
    ready = folder / WAITING / "ready.json"
    try:
        return json.loads(ready.read_text(encoding="utf-8")) if ready.is_file() else None
    except (OSError, json.JSONDecodeError):
        return None


def cancel(folder: Path) -> None:
    shutil.rmtree(folder / WAITING, ignore_errors=True)


def apply_waiting(folder: Path) -> bool:
    """At start, before the database is opened: put a waiting backup in place. Returns True if one was restored."""
    if waiting(folder) is None:
        return False
    source = folder / WAITING
    library = folder / "library.db"
    copies = folder / "backups"
    copies.mkdir(parents=True, exist_ok=True)
    stamp = f"{datetime.now():%Y%m%d-%H%M%S}"
    if library.exists():
        # a safety copy of the library that is about to be replaced (through SQLite, so the WAL is included)
        current = sqlite3.connect(library)
        try:
            copy = sqlite3.connect(copies / f"library-{stamp}-before-restore.db")
            try:
                current.backup(copy)
            finally:
                copy.close()
        finally:
            current.close()
    for extra in ("library.db-wal", "library.db-shm"):
        (folder / extra).unlink(missing_ok=True)
    shutil.copyfile(source / "library.db", library)
    covers = folder / "covers"
    if covers.exists():
        shutil.move(str(covers), str(copies / f"covers-{stamp}-before-restore"))
    shutil.copytree(source / "covers", covers)
    shutil.rmtree(source, ignore_errors=True)
    for old in sorted(copies.glob("covers-*-before-restore"))[:-2]:
        shutil.rmtree(old, ignore_errors=True)
    log.info("A backup was restored")
    return True


def _check(file: Path) -> str | None:
    try:
        connection = sqlite3.connect(f"file:{file.as_posix()}?mode=ro", uri=True)
        try:
            version = connection.execute("PRAGMA user_version").fetchone()[0]
            if version > len(STEPS):
                return "This backup was made by a newer version of TempestRead. Please update the program first."
            if version < 1:
                return "The library in this backup is empty or damaged"
            found = [row[0] for row in connection.execute("PRAGMA integrity_check")]
            if found != ["ok"]:
                return "The library in this backup is damaged"
        finally:
            connection.close()
    except sqlite3.DatabaseError:
        return "The library in this backup is damaged"
    return None


def _count(file: Path, table: str) -> int:
    connection = sqlite3.connect(file)
    try:
        return connection.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
    finally:
        connection.close()
