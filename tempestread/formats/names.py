"""Series, volume and chapter from titles and file names, such as "Frieren, Vol. 13" or "[Group] Title - c068 (Digital)"."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

_LABELS = r"light[\s_-]*novels?|ln|web[\s_-]*novel|wn|novel|manga|manhwa|manhua|webtoon|comics?|e-?pub|premium|complete|english|en|official"
_TAGS = re.compile(r"\[[^\]]*\]|\{[^}]*\}|\((?:digital|f|v\d|\d{4}|" + _LABELS + r"|[^)]*(?:scans?|rip|edition|ed\.)[^)]*)\)", re.I)
_NUMBER = r"(\d+(?:\.\d+)?)"
_VOLUME = re.compile(rf"(?:^|[\s,._\-(])(?:volume|vol\.?|v\.?|tome|band)\s*{_NUMBER}(?=$|[\s,:._\-)])", re.I)
_CHAPTER = re.compile(rf"(?:^|[\s,._\-(])(?:chapter|chap\.?|ch\.?|c|ep\.?|episode|#)\s*{_NUMBER}(?=$|[\s,:._\-)])", re.I)
_TRAILING = re.compile(rf"[\s_\-]+{_NUMBER}\s*$")
_JOIN = re.compile(r"(?:[\s,:;._]|\s[-–—])+$")


@dataclass
class Parsed:
    series: str
    volume: float | None = None
    chapter: float | None = None


def _number(text: str) -> float:
    value = float(text)
    return int(value) if value.is_integer() else value


def parse(name: str, trailing_is: str | None = None) -> Parsed:
    """Split a title or file name. trailing_is: what a bare number at the end means ("volume", "chapter" or None)."""
    text = _TAGS.sub(" ", name.replace("_", " ")).strip()
    volume = chapter = None
    cut = len(text)
    if found := _VOLUME.search(text):
        volume = _number(found.group(1))
        cut = min(cut, found.start())
    if found := _CHAPTER.search(text):
        chapter = _number(found.group(1))
        cut = min(cut, found.start())
    series = text[:cut]
    if volume is None and chapter is None and trailing_is and (found := _TRAILING.search(text)):
        series = text[:found.start()]
        if trailing_is == "volume":
            volume = _number(found.group(1))
        else:
            chapter = _number(found.group(1))
    series = _JOIN.sub("", series).strip()
    return Parsed(series or name.strip(), volume, chapter)


def clean(name: str) -> str:
    """A name without labels like "[Group]" or "(Light Novel)"."""
    return " ".join(_TAGS.sub(" ", name).split()) or name.strip()


def group_key(name: str) -> str:
    """The same for the ways one series is written: case, accents, punctuation and spaces do not count."""
    text = unicodedata.normalize("NFKD", name).casefold()
    text = "".join(c for c in text if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^\w]+", " ", text).split())


def natural(text: str) -> list[object]:
    """Sort key that puts page2 before page10."""
    return [int(part) if part.isdigit() else part.casefold() for part in re.split(r"(\d+)", text)]
