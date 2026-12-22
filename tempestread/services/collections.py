"""Collections: lists of series the reader puts together ("To Read", "Favorite Manga", …), in their own order."""

from __future__ import annotations

import secrets
from pathlib import Path
from typing import Any

from tempestread.core.errors import AppError
from tempestread.services.library import COVER_TYPES, Library, _sniff, new_id, now
from tempestread.storage.database import Database

LONGEST_NAME = 120
LONGEST_DESCRIPTION = 5000
MOST_COLLECTIONS = 500


class Collections:
    def __init__(self, db: Database, library: Library) -> None:
        self._db = db
        self._library = library

    @property
    def _covers(self) -> Path:
        return self._library.covers

    def _row(self, collection_id: str) -> dict[str, Any]:
        row = self._db.row("SELECT * FROM collections WHERE id = ?", collection_id)
        if row is None:
            raise AppError("This collection no longer exists")
        return row

    def _members(self, collection_id: str) -> list[str]:
        return [r["series_id"] for r in self._db.rows(
            "SELECT series_id FROM collection_series WHERE collection_id = ? ORDER BY position, added", collection_id)]

    def overview(self) -> list[dict[str, Any]]:
        """Every collection with its size and up to four covers, for lists and menus."""
        cards = {card["id"]: card for card in self._library.library()}
        found = []
        for row in self._db.rows("SELECT * FROM collections ORDER BY position, name COLLATE NOCASE"):
            members = [cards[s] for s in self._members(row["id"]) if s in cards]
            found.append({"id": row["id"], "name": row["name"], "description": row["description"],
                          "cover": f"covers/{row['cover']}" if row["cover"] else None,
                          "covers": [card["cover"] for card in members if card["cover"]][:4],
                          "count": len(members), "series": [card["id"] for card in members]})
        return found

    def get(self, collection_id: str) -> dict[str, Any]:
        row = self._row(collection_id)
        cards = {card["id"]: card for card in self._library.library()}
        members = [cards[s] for s in self._members(collection_id) if s in cards]
        return {"id": row["id"], "name": row["name"], "description": row["description"],
                "cover": f"covers/{row['cover']}" if row["cover"] else None, "created": row["created"], "cards": members}

    def create(self, name: str, description: str = "") -> dict[str, Any]:
        name = _name(name)
        if self._db.value("SELECT count(*) FROM collections") >= MOST_COLLECTIONS:
            raise AppError("That is a lot of collections. Delete some first.")
        if self._db.row("SELECT id FROM collections WHERE name = ? COLLATE NOCASE", name):
            raise AppError(f"There already is a collection called “{name}”")
        collection_id = new_id()
        position = self._db.value("SELECT coalesce(max(position), 0) + 1 FROM collections")
        self._db.insert("collections", {"id": collection_id, "name": name, "description": _description(description),
                                        "position": position, "created": now()})
        return self.get(collection_id)

    def update(self, collection_id: str, changes: dict[str, Any]) -> dict[str, Any]:
        self._row(collection_id)
        clean: dict[str, Any] = {}
        for key, value in changes.items():
            if key == "name":
                clean["name"] = _name(value)
                taken = self._db.row("SELECT id FROM collections WHERE name = ? COLLATE NOCASE AND id != ?", clean["name"], collection_id)
                if taken:
                    raise AppError(f"There already is a collection called “{clean['name']}”")
            elif key == "description":
                clean["description"] = _description(value)
            else:
                raise AppError(f"Collections have no field “{key}”")
        if clean:
            self._db.update("collections", "id", collection_id, clean)
        return self.get(collection_id)

    def delete(self, collection_id: str) -> None:
        row = self._row(collection_id)
        if row["cover"]:
            (self._covers / row["cover"]).unlink(missing_ok=True)
        self._db.run("DELETE FROM collections WHERE id = ?", collection_id)

    def add(self, collection_id: str, series_ids: list[str]) -> dict[str, Any]:
        self._row(collection_id)
        if not isinstance(series_ids, list) or len(series_ids) > 10000:
            raise AppError("Unsupported list of series")
        known = {r["id"] for r in self._db.rows("SELECT id FROM series")}
        present = set(self._members(collection_id))
        position = self._db.value("SELECT coalesce(max(position), 0) FROM collection_series WHERE collection_id = ?", collection_id)
        for series_id in series_ids:
            if series_id in known and series_id not in present:
                position += 1
                present.add(series_id)
                self._db.insert("collection_series", {"collection_id": collection_id, "series_id": series_id,
                                                      "position": position, "added": now()})
        return self.get(collection_id)

    def remove(self, collection_id: str, series_id: str) -> dict[str, Any]:
        self._row(collection_id)
        self._db.run("DELETE FROM collection_series WHERE collection_id = ? AND series_id = ?", collection_id, series_id)
        return self.get(collection_id)

    def reorder(self, collection_id: str, series_ids: list[str]) -> dict[str, Any]:
        """Put the series in this order. Series that are left out keep their place after the given ones."""
        self._row(collection_id)
        members = self._members(collection_id)
        if not isinstance(series_ids, list):
            raise AppError("Unsupported list of series")
        ordered = [s for s in dict.fromkeys(series_ids) if s in members]
        ordered += [s for s in members if s not in ordered]
        for position, series_id in enumerate(ordered, 1):
            self._db.run("UPDATE collection_series SET position = ? WHERE collection_id = ? AND series_id = ?",
                         position, collection_id, series_id)
        return self.get(collection_id)

    def move(self, collection_ids: list[str]) -> list[dict[str, Any]]:
        """Put the collections themselves in this order."""
        known = {r["id"] for r in self._db.rows("SELECT id FROM collections")}
        for position, collection_id in enumerate((c for c in dict.fromkeys(collection_ids) if c in known), 1):
            self._db.run("UPDATE collections SET position = ? WHERE id = ?", position, collection_id)
        return self.overview()

    def of_series(self, series_id: str) -> list[str]:
        return [r["collection_id"] for r in self._db.rows(
            "SELECT collection_id FROM collection_series WHERE series_id = ?", series_id)]

    def set_cover(self, collection_id: str, data: bytes | None, kind: str = "") -> dict[str, Any]:
        row = self._row(collection_id)
        if row["cover"]:
            (self._covers / row["cover"]).unlink(missing_ok=True)
        name = None
        if data is not None:
            kind = kind or _sniff(data)
            suffix = COVER_TYPES.get(kind)
            if not suffix:
                raise AppError("Covers can be JPEG, PNG, GIF, WEBP or AVIF pictures")
            self._covers.mkdir(parents=True, exist_ok=True)
            name = f"collection-{collection_id}-{secrets.token_hex(3)}{suffix}"
            (self._covers / name).write_bytes(data)
        self._db.update("collections", "id", collection_id, {"cover": name})
        return self.get(collection_id)


def _name(value: Any) -> str:
    name = " ".join(str(value or "").split())
    if not name:
        raise AppError("A collection needs a name")
    if len(name) > LONGEST_NAME:
        raise AppError("That name is too long")
    return name


def _description(value: Any) -> str:
    text = str(value or "").strip()
    if len(text) > LONGEST_DESCRIPTION:
        raise AppError("That description is too long")
    return text
