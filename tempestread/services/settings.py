"""User settings, stored in the library database."""

from __future__ import annotations

import json
from typing import Any

from tempestread.core.errors import AppError
from tempestread.storage.database import Database

FONTS = ("theme", "ubuntu", "space-grotesk", "atkinson-hyperlegible", "alegreya-sans", "serif", "sans")
DEFAULTS: dict[str, Any] = {
    "start_page": "home",
    "group_series": True,           # library: one entry per series, or every file on its own
    "library_sort": "opened",
    "library_kind": "all",
    "theme_art": True,              # the theme's background art
    # Ebook reader
    "reader_font": "theme",
    "reader_size": 18,
    "reader_line": 1.65,
    "reader_paragraph": 0.6,
    "reader_margin": 48,
    "reader_width": 720,
    "reader_align": "start",
    "reader_theme": "tempest",
    "reader_layout": "paged",
    # Manga reader
    "manga_direction": "rtl",
    "manga_layout": "single",
    "manga_fit": "height",
    "manga_gap": 8,
    "manga_background": "#000000",
    "comic_direction": "ltr",
    # AniList
    "anilist_push": True,
    "anilist_match": True,
    # Online sources
    "sources_adult": False,         # show extensions that a repository marks as adult
    "download_folder": "",          # empty: Documents\TempestRead
    "follow_check": True,           # look for new chapters of followed titles while TempestRead runs
    # Other Tempest apps
    "watch_sync": True,             # followed titles that AniList does not know go to TempestTrack
    "home_share": True,             # TempestHome may show what is being read (services/shared.py)
    # Discord (services/presence.py)
    "discord": False,               # show there what is being read
    "discord_hide_titles": False,
}
CHOICES: dict[str, tuple[Any, ...]] = {
    "start_page": ("home", "library", "manga", "books"),
    "library_sort": ("opened", "added", "title", "progress"),
    "library_kind": ("all", "lightnovel", "book", "manga", "comic"),
    "reader_font": FONTS,
    "reader_align": ("start", "justify"),
    "reader_theme": ("tempest", "obsidian", "sepia", "paper"),
    "reader_layout": ("paged", "scroll"),
    "manga_direction": ("rtl", "ltr", "vertical"),
    "comic_direction": ("rtl", "ltr", "vertical"),
    "manga_layout": ("single", "double"),
    "manga_fit": ("height", "width", "original"),
}
RANGES: dict[str, tuple[float, float]] = {
    "reader_size": (12, 36), "reader_line": (1.0, 2.4), "reader_paragraph": (0, 2), "reader_margin": (0, 160),
    "reader_width": (420, 1400), "manga_gap": (0, 64),
}


def validate(key: str, value: Any) -> Any:
    if key not in DEFAULTS:
        raise AppError(f"Unknown setting: {key}")
    default = DEFAULTS[key]
    good = True
    if isinstance(default, bool):
        good = isinstance(value, bool)
    elif key in CHOICES:
        good = value in CHOICES[key]
    elif key in RANGES:
        low, high = RANGES[key]
        good = isinstance(value, (int, float)) and not isinstance(value, bool) and low <= value <= high
        value = type(default)(value) if good and isinstance(default, int) else value
    elif key == "download_folder":
        good = isinstance(value, str) and len(value) < 1000 and (value == "" or (len(value) > 3 and value[1:3] == ":\\"))
    elif key == "manga_background":
        good = isinstance(value, str) and len(value) == 7 and value[0] == "#" and all(c in "0123456789abcdefABCDEF" for c in value[1:])
    if not good:
        raise AppError(f"Unsupported value for {key}")
    return value


class Settings:
    def __init__(self, db: Database) -> None:
        self._db = db

    def all(self) -> dict[str, Any]:
        found = dict(DEFAULTS)
        for row in self._db.rows("SELECT key, value FROM settings WHERE key NOT LIKE 'note.%'"):
            try:
                found[row["key"]] = validate(row["key"], json.loads(row["value"]))
            except (AppError, ValueError):
                continue
        return found

    def get(self, key: str) -> Any:
        return self.all()[key]

    def set(self, key: str, value: Any) -> dict[str, Any]:
        self._db.run("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", key, json.dumps(validate(key, value)))
        return self.all()

    def note(self, key: str) -> Any:
        found = self._db.value("SELECT value FROM settings WHERE key = ?", f"note.{key}")
        return json.loads(found) if found else None

    def set_note(self, key: str, value: Any) -> None:
        if value is None:
            self._db.run("DELETE FROM settings WHERE key = ?", f"note.{key}")
        else:
            self._db.run("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", f"note.{key}", json.dumps(value))
