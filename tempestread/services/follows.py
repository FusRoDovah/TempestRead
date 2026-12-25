"""Followed titles of online sources: which chapters were read, and how many new ones the last check found.

The checks themselves run in the window, because only the extensions there can read the websites. They hand
the chapter list here (checked()), and reading a chapter online marks it read (read()).

Progress goes to AniList when the title is linked there; titles that AniList does not know go to TempestWatch
instead (see services/watch.py).
"""

from __future__ import annotations

import json
import math
import re
import secrets
from datetime import datetime, timezone
from typing import Any

from tempestread.core.errors import AppError
from tempestread.formats.names import parse
from tempestread.storage.database import Database

MOST_READ = 5000  # addresses of read chapters kept per title
_TEXT = {"name": 300, "cover_url": 2000, "website": 2000, "link": 2000}


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def chapter_number(name: str) -> float | None:
    """The number of a chapter from its name, as the sources write it ("Chapter 12.5", "Ch. 3: Title", "12")."""
    name = " ".join(str(name or "").split())
    if re.fullmatch(r"\d+(?:\.\d+)?", name):
        return float(name)
    return parse(name, trailing_is="chapter").chapter


def _text(value: Any, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit] if not isinstance(value, (dict, list)) else ""


def watch_kind(kind: str, genres: list[str]) -> str:
    """The category in TempestWatch: light novel, manhwa, manhua, webtoon or manga."""
    if kind == "novel":
        return "lightnovel"
    words = {g.casefold().strip() for g in genres}
    for name in ("webtoon", "manhwa", "manhua"):
        if name in words or f"{name}s" in words:
            return name
    if words & {"korean", "full color", "full colour", "long strip"}:
        return "manhwa"
    if "chinese" in words:
        return "manhua"
    return "manga"


class Follows:
    def __init__(self, db: Database) -> None:
        self._db = db

    @staticmethod
    def _public(row: dict[str, Any]) -> dict[str, Any]:
        row = dict(row)
        row["genres"] = json.loads(row.get("genres") or "[]")
        row["read"] = json.loads(row.get("read") or "[]")
        row["anilist_candidates"] = json.loads(row["anilist_candidates"]) if row.get("anilist_candidates") else None
        row["watch_kind"] = watch_kind(row["kind"], row["genres"])
        return row

    def all(self) -> list[dict[str, Any]]:
        rows = self._db.rows("SELECT * FROM follows ORDER BY unread > 0 DESC, coalesce(last_read, added) DESC")
        # read lists can be long; the list page needs only their size
        return [{**self._public(r), "read": None, "read_count": len(json.loads(r["read"] or "[]"))} for r in rows]

    def get(self, follow_id: str) -> dict[str, Any]:
        row = self._db.row("SELECT * FROM follows WHERE id = ?", follow_id)
        if not row:
            raise AppError("This title is not followed any more")
        return self._public(row)

    def find(self, source_id: str, link: str) -> dict[str, Any] | None:
        row = self._db.row("SELECT * FROM follows WHERE source_id = ? AND link = ?", str(source_id), str(link))
        return self._public(row) if row else None

    def follow(self, source_id: str, link: str, info: dict[str, Any], kind: str) -> dict[str, Any]:
        """Follow a title. info: name, cover_url, website and genres as the extension gave them."""
        if kind not in ("manga", "novel"):
            raise AppError("Unknown kind of title")
        link = str(link or "").strip()
        if not link or len(link) > _TEXT["link"]:
            raise AppError("This title has no address")
        name = _text(info.get("name"), _TEXT["name"]) or "Untitled"
        genres = [_text(g, 60) for g in info.get("genres") or [] if isinstance(g, str) and g.strip()][:40]
        known = self.find(source_id, link)
        values = {"name": name, "cover_url": _text(info.get("cover_url"), _TEXT["cover_url"]),
                  "website": _text(info.get("website"), _TEXT["website"]), "genres": json.dumps(genres)}
        if known:
            self._db.update("follows", "id", known["id"], values)
            return self.get(known["id"])
        follow_id = secrets.token_hex(8)
        self._db.insert("follows", {"id": follow_id, "source_id": str(source_id), "link": link, "kind": kind,
                                    "added": _now(), **values})
        return self.get(follow_id)

    def unfollow(self, follow_id: str) -> None:
        self._db.run("DELETE FROM follows WHERE id = ?", follow_id)

    def read(self, source_id: str, link: str, chapter_url: str, chapter_name: str) -> dict[str, Any] | None:
        """A chapter was read online. Returns the follow with the number newly reached (key "reached"), or None
        if the title is not followed. reached is None when the furthest chapter did not grow."""
        known = self.find(source_id, link)
        if not known:
            return None
        return self.set_read(known["id"], [{"url": chapter_url, "name": chapter_name}], True)

    def set_read(self, follow_id: str, chapters: list[dict[str, Any]], read: bool) -> dict[str, Any]:
        """Mark chapters read or not read. chapters: {url, name}."""
        row = self.get(follow_id)
        done = list(row["read"])
        given = [c for c in chapters if isinstance(c, dict) and str(c.get("url") or "")][:5000]
        urls = {str(c["url"]) for c in given}
        if read:
            done = [u for u in done if u not in urls] + [str(c["url"]) for c in given]
        else:
            done = [u for u in done if u not in urls]
        changes: dict[str, Any] = {"read": json.dumps(done[-MOST_READ:])}
        reached = None
        if read and given:
            numbered = [(chapter_number(c.get("name")), c) for c in given]
            best_number, best = max(((n, c) for n, c in numbered if n is not None), default=(None, given[-1]), key=lambda x: x[0] or 0)
            changes["last_read"] = _now()
            if best_number is None or best_number >= (row["last_number"] or 0):  # reading an older one again keeps the place
                changes.update(last_url=str(best["url"]), last_name=_text(best.get("name"), 300))
            if best_number is not None and best_number > (row["last_number"] or 0):
                changes["last_number"] = best_number
                reached = math.floor(best_number)
        if read:  # the next check counts again; until then, fewer are new
            changes["unread"] = max(0, row["unread"] - len(urls - set(row["read"])))
        self._db.update("follows", "id", follow_id, changes)
        updated = self.get(follow_id)
        updated["reached"] = reached
        return updated

    def catch_up(self, follow_id: str, chapters: list[dict[str, Any]], reached: int) -> dict[str, Any]:
        """Mark every chapter up to a number read, because they were read elsewhere. Returns the follow with "marked"."""
        done = set(self.get(follow_id)["read"])
        listed = [c for c in chapters if isinstance(c, dict) and str(c.get("url") or "")]
        wanted = [c for c in listed if 0 <= (n if (n := chapter_number(c.get("name"))) is not None else -1) <= reached]
        fresh = [c for c in wanted if str(c["url"]) not in done]
        if wanted:
            self.set_read(follow_id, wanted, True)
        return {**self.checked(follow_id, listed), "marked": len(fresh)}

    def checked(self, follow_id: str, chapters: list[dict[str, Any]], info: dict[str, Any] | None = None) -> dict[str, Any]:
        """The chapter list of a check, newest first as the sources give it. Counts the chapters not read yet
        that come after the last one read. Returns the follow with "new": how many more than before."""
        row = self.get(follow_id)
        listed = [c for c in chapters if isinstance(c, dict) and str(c.get("url") or "")]
        done = set(row["read"])
        if row["last_url"] and any(str(c["url"]) == row["last_url"] for c in listed):
            # newer than the last chapter read: those above it in the list
            index = next(i for i, c in enumerate(listed) if str(c["url"]) == row["last_url"])
            unread = sum(1 for c in listed[:index] if str(c["url"]) not in done)
        elif row["last_number"] is not None:
            unread = sum(1 for c in listed if (chapter_number(c.get("name")) or 0) > row["last_number"] and str(c["url"]) not in done)
        else:
            unread = sum(1 for c in listed if str(c["url"]) not in done)
        changes: dict[str, Any] = {"chapters": len(listed), "unread": unread, "checked": _now(),
                                   "latest_name": _text(listed[0].get("name"), 300) if listed else ""}
        if info:
            if _text(info.get("name"), 300):
                changes["name"] = _text(info["name"], 300)
            if _text(info.get("cover_url"), 2000):
                changes["cover_url"] = _text(info["cover_url"], 2000)
            genres = [_text(g, 60) for g in info.get("genres") or [] if isinstance(g, str) and g.strip()][:40]
            if genres:
                changes["genres"] = json.dumps(genres)
        self._db.update("follows", "id", follow_id, changes)
        updated = self.get(follow_id)
        updated["new"] = max(0, len(listed) - row["chapters"]) if row["checked"] else 0
        return updated

    def unread_total(self) -> int:
        return self._db.value("SELECT coalesce(sum(unread), 0) FROM follows") or 0
