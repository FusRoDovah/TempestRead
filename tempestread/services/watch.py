"""What TempestRead tells TempestTrack, through files in one folder.

TempestRead creates the folder "TempestRead" in TempestTrack's data folder when TempestTrack is installed and the
sync is switched on here. Each note is one JSON file in notes/; TempestTrack reads it, puts the titles into its
library (manga, manhwa, manhua, webtoons and light novels) and deletes it. Progress is never lowered there.

Only followed online titles that AniList does not know (or that the user keeps away from AniList) are sent:
AniList titles reach TempestTrack already through the user's AniList account.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import secrets
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)
FORMAT = 1


def watch_home() -> Path:
    override = os.environ.get("TEMPESTWATCH_HOME")
    if override:
        return Path(override)
    return Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "TempestWatch"  # TempestTrack keeps its former name here


def title_key(source_id: str, link: str) -> str:
    """The same title is the same key in every note, without its address."""
    return hashlib.sha256(f"{source_id}\n{link}".encode()).hexdigest()[:24]


class Watch:
    def __init__(self, home: Path | None = None) -> None:
        self._home = home

    @property
    def home(self) -> Path:
        return self._home or watch_home()

    @property
    def folder(self) -> Path:
        return self.home / "TempestRead"

    def installed(self) -> bool:
        return (self.home / "library.db").is_file()

    def state(self) -> dict[str, Any]:
        waiting = 0
        try:
            waiting = len(list((self.folder / "notes").glob("*.json")))
        except OSError:
            pass
        return {"installed": self.installed(), "waiting": waiting}

    def tell(self, follow: dict[str, Any], source_name: str = "") -> bool:
        """Write a note about one followed title. False if TempestTrack is not installed."""
        if not self.installed():
            return False
        title = {
            "key": title_key(follow["source_id"], follow["link"]), "name": follow["name"], "kind": follow["watch_kind"],
            "chapter": int(follow["last_number"]) if follow.get("last_number") else 0,
            "chapters_listed": follow.get("chapters") or 0, "latest": follow.get("latest_name") or "",
            "website": follow.get("website") or "", "cover_url": follow.get("cover_url") or "",
            "genres": follow.get("genres") or [], "source": source_name, "following": follow.get("following", True),
        }
        note = {"format": FORMAT, "from": "TempestRead", "at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "titles": [title]}
        notes = self.folder / "notes"
        try:
            notes.mkdir(parents=True, exist_ok=True)
            name = f"{time.time_ns():020d}-{secrets.token_hex(4)}.json"  # in the order they were written
            part = notes / f"{name}.part"
            part.write_text(json.dumps(note, ensure_ascii=False), encoding="utf-8")
            part.replace(notes / name)  # TempestTrack reads only *.json, so it never sees half a note
        except OSError as problem:
            log.warning("TempestTrack could not be told: %s", problem)
            return False
        return True
