"""Shows on Discord what is being read, if the user wants that.

Only the title, the volume or chapter and AniList's public cover are ever sent; file names, the user's own covers and the
source of an online title are not. Adult titles are never named.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

from tempestread.system.discord import Discord

# Public; it only names the application to Discord. Registered for TempestPlayer: the name below is shown instead.
APPLICATION_ID = "1582917569340506174"
NAME = "TempestRead"
KINDS = {"lightnovel": "a light novel", "book": "a book", "manga": "manga", "comic": "a comic", "manhwa": "manhwa",
         "manhua": "manhua", "webtoon": "a webtoon"}
ADULT = {"adult", "hentai", "erotica", "smut", "pornographic", "18+", "r18", "r-18", "nsfw"}
SAME_SITTING = 10 * 60  # seconds without reading after which the time starts again
MOST = 128


def is_adult(tags: list[Any]) -> bool:
    return any(str(tag).strip().casefold() in ADULT for tag in tags)


def _fitted(text: str) -> str:
    """Discord wants 2 to 128 characters."""
    text = " ".join(str(text or "").split())
    if len(text) > MOST:
        text = text[:MOST - 1] + "…"
    return text + "\u200b" if len(text) == 1 else text


class Presence:
    def __init__(self, setting: Callable[[str], Any], discord: Discord | None = None,
                 clock: Callable[[], float] = time.time) -> None:
        self._setting = setting
        self._discord = discord or Discord(APPLICATION_ID)
        self._clock = clock
        self._now: dict[str, Any] | None = None
        self._key = ""
        self._started = 0.0
        self._stopped: float | None = None

    def apply(self) -> None:
        """Follow the settings."""
        self._discord.show(self.activity())
        self._discord.set_enabled(bool(self._setting("discord")))

    def state(self) -> dict[str, bool]:
        return {"connected": self._discord.connected}

    def reading(self, key: str, title: str, unit: str, kind: str, cover: str = "", adult: bool = False) -> None:
        """key: tells titles apart. unit: "Vol. 3 · Ch. 12"."""
        now = self._clock()
        if key != self._key or (self._stopped is not None and now - self._stopped > SAME_SITTING):
            self._started = now
        self._key, self._stopped = key, None
        self._now = {"title": title, "unit": unit, "kind": kind, "cover": cover, "adult": adult}
        self._discord.show(self.activity())

    def stop(self) -> None:
        if self._now:
            self._now, self._stopped = None, self._clock()
        self._discord.show(None)

    def close(self) -> None:
        self._discord.close()

    def activity(self) -> dict[str, Any] | None:
        now = self._now
        if not now or not self._setting("discord"):
            return None
        shown: dict[str, Any] = {"name": NAME, "type": 0,  # "Playing": Discord has no "Reading"
                                 "status_display_type": 2,  # the member list names the title, not the program
                                 "timestamps": {"start": int(self._started * 1000)}}
        if now["adult"] or self._setting("discord_hide_titles"):
            return shown | {"details": f"Reading {KINDS.get(now['kind'], 'a book')}"}
        shown["details"] = _fitted(now["title"]) or f"Reading {KINDS.get(now['kind'], 'a book')}"
        if now["unit"]:
            shown["state"] = _fitted(now["unit"])
        if now["cover"].startswith("https://"):
            shown["assets"] = {"large_image": now["cover"], "large_text": shown["details"]}
        return shown
