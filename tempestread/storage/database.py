"""The SQLite file: one shared connection, transactions, migrations and safety copies."""

from __future__ import annotations

import logging
import sqlite3
import threading
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any

from tempestread.core.errors import AppError
from tempestread.storage.migrations import STEPS

log = logging.getLogger(__name__)
KEEP_COPIES = 12


class Database:
    def __init__(self, file: Path) -> None:
        self.file = file
        file.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._depth = 0
        self._connection = sqlite3.connect(file, check_same_thread=False, isolation_level=None)
        self._connection.row_factory = sqlite3.Row
        self._connection.execute("PRAGMA journal_mode = WAL")
        self._connection.execute("PRAGMA foreign_keys = ON")
        self._migrate()

    def _migrate(self) -> None:
        version = self.value("PRAGMA user_version")
        if version > len(STEPS):
            raise AppError("This library was saved by a newer version of TempestRead. Please update the program.")
        if 0 < version < len(STEPS):
            self.snapshot(f"before-update-{version}")
        for number, step in enumerate(STEPS[version:], version + 1):
            # executescript would commit first, so the transaction is part of the script
            try:
                self._connection.executescript(f"BEGIN IMMEDIATE;{step}; PRAGMA user_version = {number}; COMMIT;")
            except BaseException:
                if self._connection.in_transaction:
                    self._connection.execute("ROLLBACK")
                raise
            log.info("Database is now at version %d", number)

    @contextmanager
    def transaction(self) -> Iterator[None]:
        """All or nothing. Inner transactions belong to the outer one."""
        with self._lock:
            if self._depth == 0:
                self._connection.execute("BEGIN IMMEDIATE")
            self._depth += 1
            try:
                yield
            except BaseException:
                self._depth -= 1
                if self._depth == 0:
                    self._connection.execute("ROLLBACK")
                raise
            self._depth -= 1
            if self._depth == 0:
                self._connection.execute("COMMIT")

    def run(self, sql: str, *values: Any) -> int:
        with self._lock:
            return self._connection.execute(sql, values).rowcount

    def run_many(self, sql: str, rows: Iterable[tuple[Any, ...]]) -> None:
        with self._lock:
            self._connection.executemany(sql, rows)

    def rows(self, sql: str, *values: Any) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(row) for row in self._connection.execute(sql, values)]

    def row(self, sql: str, *values: Any) -> dict[str, Any] | None:
        with self._lock:
            found = self._connection.execute(sql, values).fetchone()
            return dict(found) if found else None

    def value(self, sql: str, *values: Any) -> Any:
        with self._lock:
            found = self._connection.execute(sql, values).fetchone()
            return found[0] if found else None

    def insert(self, table: str, row: dict[str, Any], mode: str = "INSERT") -> None:
        """Table and column names come from the program or were checked with columns()."""
        marks = ", ".join("?" * len(row))
        self.run(f"{mode} INTO {table} ({', '.join(row)}) VALUES ({marks})", *row.values())

    def update(self, table: str, key: str, ident: str, changes: dict[str, Any]) -> None:
        if changes:
            self.run(f"UPDATE {table} SET {', '.join(f'{name} = ?' for name in changes)} WHERE {key} = ?",
                     *changes.values(), ident)

    def columns(self, table: str) -> list[str]:
        return [row["name"] for row in self.rows(f"PRAGMA table_info({table})")]

    # Safety copies

    @property
    def copies_dir(self) -> Path:
        return self.file.parent / "backups"

    def snapshot(self, reason: str) -> Path:
        """Copy the whole database. Old copies are removed, the newest are kept."""
        self.copies_dir.mkdir(parents=True, exist_ok=True)
        target = self.copies_dir / f"library-{datetime.now():%Y%m%d-%H%M%S}-{reason}.db"
        self.copy_to(target)
        for old in sorted(self.copies_dir.glob("library-*.db"))[:-KEEP_COPIES]:
            old.unlink(missing_ok=True)
        return target

    def copy_to(self, target: Path) -> None:
        """A consistent copy of the whole database in another file."""
        with self._lock:
            copy = sqlite3.connect(target)
            try:
                self._connection.backup(copy)
            finally:
                copy.close()

    def daily_snapshot(self) -> None:
        if not self.value("SELECT count(*) FROM items"):
            return
        mark = f"library-{datetime.now():%Y%m%d}-"
        if not any(file.name.startswith(mark) for file in self.copies_dir.glob("library-*.db")):
            self.snapshot("daily")

    def verify(self) -> list[str]:
        """Problems of the file; empty if everything is fine."""
        found = [row["integrity_check"] for row in self.rows("PRAGMA integrity_check")]
        problems = [text for text in found if text != "ok"]
        return problems + [f"Missing link in {row['table']}" for row in self.rows("PRAGMA foreign_key_check")]

    def close(self) -> None:
        with self._lock:
            self._connection.close()
