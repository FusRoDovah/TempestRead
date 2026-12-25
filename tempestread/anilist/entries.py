"""The local copy of the user's AniList manga list, so it can be shown without internet.

AniList stays the original: the copy is replaced at every refresh, and one entry of it after every change sent.
What TempestRead has of a title (a series in the library, a followed online title) is found through their AniList link.
"""

from __future__ import annotations

import json
import math
import threading
from typing import Any

from tempestread.core.errors import AppError
from tempestread.storage.database import Database

STATUSES = ("CURRENT", "PLANNING", "COMPLETED", "PAUSED", "DROPPED", "REPEATING")
# Highest score and smallest step of each way AniList lets a user score. 0 means no score.
SCORES = {"POINT_100": (100, 1), "POINT_10_DECIMAL": (10, 0.1), "POINT_10": (10, 1), "POINT_5": (5, 1), "POINT_3": (3, 1)}
MOST = 99_999


def kind_of(media: dict[str, Any]) -> str:
    if media.get("format") == "NOVEL":
        return "lightnovel"
    return {"KR": "manhwa", "CN": "manhua", "TW": "manhua"}.get(media.get("countryOfOrigin") or "", "manga")


def check_changes(changes: Any, score_format: str) -> dict[str, Any]:
    """What the user wants to change, in AniList's words. Only the known fields, with sensible values."""
    if not isinstance(changes, dict) or not changes:
        raise AppError("Nothing to change")
    good: dict[str, Any] = {}
    for name, value in changes.items():
        if name == "status" and value in STATUSES:
            good[name] = value
        elif name in ("progress", "progressVolumes") and isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= MOST:
            good[name] = value
        elif name == "score" and isinstance(value, (int, float)) and not isinstance(value, bool):
            highest, step = SCORES.get(score_format, SCORES["POINT_100"])
            if not 0 <= value <= highest:
                raise AppError(f"The score goes from 0 to {highest}")
            good[name] = round(value, 1) if step < 1 else round(value)
        else:
            raise AppError(f"Unsupported value for {name}")
    return good


class Entries:
    def __init__(self, db: Database) -> None:
        self._db = db
        self._lock = threading.Lock()
        self._touched: set[int] = set()  # changed while a refresh was on its way; its answer may be older

    @staticmethod
    def _row(media: dict[str, Any], entry: dict[str, Any]) -> dict[str, Any]:
        title = media.get("title") or {}
        names = [n for n in (title.get("english"), title.get("romaji"), title.get("native")) if n]
        return {"media_id": media["id"], "status": entry.get("status") or "CURRENT", "progress": entry.get("progress") or 0,
                "progress_volumes": entry.get("progressVolumes") or 0, "score": entry.get("score") or 0,
                "started": int(bool((entry.get("startedAt") or {}).get("year"))),
                "completed": int(bool((entry.get("completedAt") or {}).get("year"))),
                "updated": entry.get("updatedAt") or 0, "title": names[0] if names else "?", "names": json.dumps(list(dict.fromkeys(names))),
                "kind": kind_of(media), "chapters": media.get("chapters"), "volumes": media.get("volumes"),
                "media_status": media.get("status") or "", "year": (media.get("startDate") or {}).get("year"),
                "cover": (media.get("coverImage") or {}).get("large") or "", "url": media.get("siteUrl") or ""}

    def begin(self) -> None:
        with self._lock:
            self._touched.clear()

    def replace(self, found: list[tuple[dict[str, Any], dict[str, Any]]]) -> bool:
        """Take over a freshly loaded list of (media, entry). True if anything is different now."""
        with self._lock, self._db.transaction():
            before = {r["media_id"]: r for r in self._db.rows("SELECT * FROM anilist_entries")}
            after = {row["media_id"]: row for row in (self._row(media, entry) for media, entry in found)}
            for media_id in self._touched:
                after.pop(media_id, None)
                if media_id in before:
                    after[media_id] = before[media_id]
            if before == after:
                return False
            self._db.run("DELETE FROM anilist_entries")
            for row in after.values():
                self._db.insert("anilist_entries", row)
            return True

    def remember(self, media: dict[str, Any], entry: dict[str, Any] | None) -> None:
        """One entry as AniList answered it."""
        if entry:
            with self._lock:
                self._touched.add(media["id"])
                self._db.insert("anilist_entries", self._row(media, entry), "INSERT OR REPLACE")

    def clear(self) -> None:
        with self._lock:
            self._db.run("DELETE FROM anilist_entries")

    def get(self, media_id: int | None) -> dict[str, Any] | None:
        row = self._db.row("SELECT * FROM anilist_entries WHERE media_id = ?", media_id) if media_id else None
        return self._public(row, self._series(media_id), self._follows(media_id)) if row else None

    def all(self) -> list[dict[str, Any]]:
        series, follows = self._series(), self._follows()
        return [self._public(row, series, follows) for row in
                self._db.rows("SELECT * FROM anilist_entries ORDER BY updated DESC, title")]

    def mark(self, titles: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Add to titles of AniList (by "id") what TempestRead has of them: the id of the series, the followed title."""
        series, follows = self._series(), self._follows()
        return [{**title, "series": series[title["id"]]["id"] if title["id"] in series else None,
                 "follow": {k: follows[title["id"]][k] for k in ("source_id", "link")} if title["id"] in follows else None}
                for title in titles]

    def _series(self, media_id: int | None = None) -> dict[int, dict[str, Any]]:
        where = "s.anilist_state = 'linked'" + (" AND s.anilist_id = ?" if media_id else "")
        found: dict[int, dict[str, Any]] = {}
        for row in self._db.rows(f"SELECT s.id, s.kind, s.anilist_id, i.id AS item, i.chapter, i.volume, i.status FROM series s "
                                 f"JOIN items i ON i.series_id = s.id WHERE {where} ORDER BY s.id", *([media_id] if media_id else [])):
            series = found.setdefault(row["anilist_id"], {"id": row["id"], "kind": row["kind"], "items": []})
            if series["id"] == row["id"]:
                series["items"].append(row)
        return found

    def _follows(self, media_id: int | None = None) -> dict[int, dict[str, Any]]:
        where = "anilist_state = 'linked'" + (" AND anilist_id = ?" if media_id else "")
        return {row["anilist_id"]: row for row in self._db.rows(
            f"SELECT id, source_id, link, last_url, last_number, unread, checked, anilist_id FROM follows WHERE {where} "
            "ORDER BY coalesce(last_read, added)", *([media_id] if media_id else []))}

    @staticmethod
    def _public(row: dict[str, Any], series: dict[int, Any], follows: dict[int, Any]) -> dict[str, Any]:
        mine, follow = series.get(row["media_id"]), follows.get(row["media_id"])
        return {**row, "names": json.loads(row["names"]),
                "series": {"id": mine["id"], "behind": len(behind(mine["kind"], mine["items"], row))} if mine else None,
                "follow": {**{k: follow[k] for k in ("id", "source_id", "link", "last_url", "last_number", "unread")},
                           "behind": row["progress"] > math.floor(follow["last_number"] or 0) and (follow["unread"] > 0 or not follow["checked"])}
                if follow else None}


def behind(kind: str, items: list[dict[str, Any]], entry: dict[str, Any]) -> list[dict[str, Any]]:
    """The files of a series that AniList already counts as read, but the library does not."""
    out = []
    for item in items:
        if item["status"] == "finished":
            continue
        by_chapter = kind in ("manga", "comic") and item["chapter"] is not None
        number, reached = (item["chapter"], entry["progress"]) if by_chapter else (item["volume"], entry["progress_volumes"])
        if number is not None and number <= reached:
            out.append(item)
    return out
