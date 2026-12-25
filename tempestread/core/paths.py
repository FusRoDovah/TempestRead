"""Where the application keeps its files."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from tempestread import APP_NAME

ANDROID = hasattr(sys, "getandroidapilevel")  # the phone app (folder android/) runs the same program


def data_dir() -> Path:
    override = os.environ.get("TEMPESTREAD_HOME")
    if override:
        return Path(override)
    return Path(os.environ.get("LOCALAPPDATA") or Path.home()) / APP_NAME


def resource(*parts: str) -> Path:
    """Path of a file shipped with the application."""
    base = Path(getattr(sys, "_MEIPASS", "")) / "tempestread" if getattr(sys, "frozen", False) \
        else Path(__file__).resolve().parent.parent
    return base.joinpath(*parts)
