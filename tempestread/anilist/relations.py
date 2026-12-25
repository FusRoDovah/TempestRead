"""Titles that belong together on AniList: sequels, the light novel of a manga, the anime made from it.

Answers are kept for a week, and an older one is still shown when AniList cannot be reached.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from typing import Any

from tempestread.anilist.entries import kind_of
from tempestread.core.errors import AppError
from tempestread.storage.database import Database

KEEP = 7 * 24 * 3600
QUERY = """query ($id: Int) { Media(id: $id, type: MANGA) { relations { edges { relationType(version: 2) node {
    id type format countryOfOrigin isAdult siteUrl title { romaji english native } coverImage { large } startDate { year } } } } } }"""
# What a reader wants to know first. Other kinds follow in the order AniList has them.
_ORDER = ("PREQUEL", "SEQUEL", "SOURCE", "ADAPTATION", "PARENT", "ALTERNATIVE", "SIDE_STORY", "SPIN_OFF")
_LAST = ("CHARACTER", "OTHER")
_MAIN = ("TV", "MANGA", "NOVEL")  # before films, specials and one-shots of the same relation


def _rank(relation: str) -> int:
    return _ORDER.index(relation) if relation in _ORDER else len(_ORDER) + (relation in _LAST)


def understand(media: dict[str, Any]) -> list[dict[str, Any]]:
    found = []
    for edge in (media.get("relations") or {}).get("edges") or []:
        node = (edge or {}).get("node") or {}
        title = node.get("title") or {}
        name = title.get("english") or title.get("romaji") or title.get("native")
        if not name or node.get("type") not in ("ANIME", "MANGA"):
            continue
        found.append({"id": node["id"], "kind": "anime" if node["type"] == "ANIME" else kind_of(node), "title": name,
                      "relation": edge.get("relationType") or "OTHER", "year": (node.get("startDate") or {}).get("year"),
                      "format": node.get("format"), "cover": (node.get("coverImage") or {}).get("large") or "",
                      "url": node.get("siteUrl") or "", "adult": bool(node.get("isAdult"))})
    return sorted(found, key=lambda one: (_rank(one["relation"]), one["format"] not in _MAIN, one["year"] or 9999))


class Relations:
    def __init__(self, db: Database, ask: Callable[[str, dict[str, Any]], dict[str, Any]]) -> None:
        self._db = db
        self._ask = ask

    def of(self, media_id: int) -> list[dict[str, Any]]:
        row = self._db.row("SELECT found, at FROM anilist_relations WHERE media_id = ?", media_id)
        if row and 0 <= time.time() - row["at"] < KEEP:
            return json.loads(row["found"])
        try:
            found = understand(self._ask(QUERY, {"id": media_id})["Media"])
        except AppError:
            if row:
                return json.loads(row["found"])
            raise
        self._db.insert("anilist_relations", {"media_id": media_id, "at": time.time(), "found": json.dumps(found)}, "INSERT OR REPLACE")
        return found
