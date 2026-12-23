"""What TempestRead shares with TempestHome: what is being read, and followed titles with new chapters.

TempestHome never opens TempestRead's database. Instead TempestRead keeps a small file in the shared
Tempest folder up to date, which Home only reads (the activity contract of TempestHome):

    %APPDATA%\\Tempest\\activity\\tempestread.json
    {
      "activityFile": 1, "app": "tempestread", "updatedAt": "2026-12-23T09:00:00Z",
      "items": [{"kind": "book", "title": "Frieren", "subtitle": "Volume 3 · Manga", "progress": 0.43,
                 "at": "…Z", "path": "D:\\\\Manga\\\\Frieren 03.cbz"}]
    }

Books being read carry the path of the file to go on with; TempestHome opens it with TempestRead.
Followed online titles with unread chapters come without a path. Nothing is written when the user
switches sharing off, and the file is removed then.
"""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)
APP_ID = "tempestread"
MOST_BOOKS = 20
MOST_FOLLOWS = 10
KIND_NAMES = {"book": "Book", "lightnovel": "Light novel", "manga": "Manga", "comic": "Comic"}


def utc(moment: str | None) -> str:
    """A local time as TempestRead stores it, as a UTC moment ("…Z"); empty when there is none."""
    if not moment:
        return ""
    try:
        return datetime.fromisoformat(moment).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return ""


def _part(item: dict[str, Any], kind: str) -> str:
    """Which file of a series: "Volume 3", "Chapter 12", or the file's own title."""
    volume, chapter = item.get("volume"), item.get("chapter")
    if chapter is not None and (kind == "manga" or volume is None):
        return f"Chapter {chapter:g}"
    if volume is not None:
        return f"Volume {volume:g}"
    return item.get("title") or ""


class Shared:
    def __init__(self, library: Any, follows: Any, settings: Any, root: Path) -> None:
        self._library = library
        self._follows = follows
        self._settings = settings
        self.file = Path(root) / "activity" / f"{APP_ID}.json"
        self._last: str | None = None

    def books(self) -> list[dict[str, Any]]:
        cards = [c for c in self._library.library() if c["opened"] and c["state"] == "reading" and c["resume"]]
        cards.sort(key=lambda c: c["opened"], reverse=True)
        found = []
        for card in cards[:MOST_BOOKS]:
            resume = card["resume"]
            path = self._library.item(resume["id"]).get("path") or ""
            part = _part(resume, card["kind"]) if card["count"] > 1 else ""
            subtitle = " · ".join(p for p in (part, KIND_NAMES.get(card["kind"], "")) if p and p != card["title"])
            progress = resume["progress"]  # of the volume or chapter the subtitle names
            found.append({"kind": "book", "title": card["title"][:300], "subtitle": subtitle[:300],
                          "progress": round(max(0.0, min(1.0, progress or 0)), 3), "at": utc(card["opened"]),
                          "path": path[:1000]})
        return found

    def followed(self) -> list[dict[str, Any]]:
        found = []
        for follow in self._follows.all():
            if follow["unread"] <= 0 or len(found) >= MOST_FOLLOWS:
                continue
            new = f"{follow['unread']} new chapter{'s' if follow['unread'] != 1 else ''}"
            latest = (follow.get("latest_name") or "").strip()
            found.append({"kind": "book", "title": follow["name"][:300],
                          "subtitle": (f"{new} · up to {latest}" if latest else new)[:300],
                          "progress": None, "at": utc(follow.get("checked") or follow.get("added"))})
        return found

    def items(self) -> list[dict[str, Any]]:
        items = [item for item in self.books() + self.followed() if item["title"]]
        items.sort(key=lambda item: item["at"], reverse=True)
        return items

    def write(self) -> bool:
        """Brings the shared file up to date. True when it was written or removed."""
        if not self._settings.get("home_share"):
            self._last = None
            if self.file.exists():
                self.file.unlink(missing_ok=True)
                return True
            return False
        content = {"items": self.items()}
        text = json.dumps(content, ensure_ascii=False, sort_keys=True)
        if text == self._last and self.file.exists():
            return False
        data = {"activityFile": 1, "app": APP_ID, "updatedAt": utc(datetime.now().isoformat()), **content}
        self.file.parent.mkdir(parents=True, exist_ok=True)
        part = self.file.with_name(f".{self.file.name}.{os.getpid()}.tmp")
        part.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(part, self.file)
        self._last = text
        return True
