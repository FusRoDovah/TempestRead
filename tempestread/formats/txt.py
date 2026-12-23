"""Plain text books. The text is split into chapters at headings ("Chapter 3", "Prologue", ...) or, without any,
into parts of similar length, and each chapter is given to the EPUB reader as a small XHTML file."""

from __future__ import annotations

import html
import re
from dataclasses import dataclass, field
from pathlib import Path

from tempestread.core.errors import AppError
from tempestread.formats.epub import Chapter, TocEntry

LARGEST = 64_000_000
PART = 40_000  # characters per part when the text has no headings
_HEADING = re.compile(
    r"^(?:(?:chapter|chap\.?|kapitel|chapitre|cap[ií]tulo|capitolo|hoofdstuk|rozdzia[łl]|глава|part|teil|book|buch|volume|band)"
    r"\s+[\w.\-IVXLCDM]+.*|prologue?|prolog|epilogue?|epilog|interlude|afterword|nachwort|vorwort|preface|foreword|"
    r"intermission|side story.*|extra.*|第[\d一二三四五六七八九十百千零]+[章話话回].*)$", re.I)


@dataclass
class TxtInfo:
    title: str
    authors: list[str] = field(default_factory=list)
    publisher: str = ""
    description: str = ""
    language: str = ""
    series: str = ""
    series_index: float | None = None
    subjects: list[str] = field(default_factory=list)
    rtl: bool | None = None
    cover: bytes | None = None
    cover_type: str = ""


def decode(data: bytes) -> str:
    """UTF-8 or UTF-16 (with their marks), else UTF-8, else Windows-1252, which reads anything."""
    if data.startswith(b"\xef\xbb\xbf"):
        return data[3:].decode("utf-8", errors="replace")
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", errors="replace")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def _is_heading(line: str, before: str, after: str) -> bool:
    text = line.strip()
    return 0 < len(text) <= 80 and not before.strip() and _HEADING.match(text) is not None and not text.endswith((",", ";"))


class Txt:
    def __init__(self, path: Path) -> None:
        self.path = path
        try:
            if path.stat().st_size > LARGEST:
                raise AppError("This text file is too large")
            text = decode(path.read_bytes())
        except OSError as problem:
            raise AppError(f"The file could not be read: {path.name}") from problem
        text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")
        self.rtl = None
        self._parts = self._split(text)
        self.chapters = [Chapter(f"part{index + 1:04d}.xhtml", max(1, len(body)), True)
                         for index, (_, body) in enumerate(self._parts)]

    @staticmethod
    def _split(text: str) -> list[tuple[str, str]]:
        lines = text.split("\n")
        starts = [i for i, line in enumerate(lines)
                  if _is_heading(line, lines[i - 1] if i else "", lines[i + 1] if i + 1 < len(lines) else "")]
        if len(starts) >= 2:
            parts = []
            if "".join(lines[:starts[0]]).strip():
                parts.append(("Beginning", "\n".join(lines[:starts[0]])))
            for at, start in enumerate(starts):
                end = starts[at + 1] if at + 1 < len(starts) else len(lines)
                parts.append((lines[start].strip(), "\n".join(lines[start + 1:end])))
            return parts
        # no headings: parts of about PART characters, cut between paragraphs
        parts, current, size = [], [], 0
        for paragraph in re.split(r"\n\s*\n", text):
            current.append(paragraph)
            size += len(paragraph)
            if size >= PART:
                parts.append((f"Part {len(parts) + 1}", "\n\n".join(current)))
                current, size = [], 0
        if current or not parts:
            parts.append((f"Part {len(parts) + 1}", "\n\n".join(current)))
        return parts if len(parts) > 1 else [(parts[0][0] if starts else "Text", parts[0][1])]

    def info(self) -> TxtInfo:
        return TxtInfo(title=self.path.stem)

    def toc(self) -> list[TocEntry]:
        return [TocEntry(title, chapter.href, 0) for (title, _), chapter in zip(self._parts, self.chapters)]

    def has(self, name: str) -> bool:
        return any(c.href == name for c in self.chapters)

    def media_type(self, name: str) -> str:
        return "application/xhtml+xml"

    def read(self, name: str, limit: int = LARGEST) -> bytes:
        index = next((i for i, c in enumerate(self.chapters) if c.href == name), None)
        if index is None:
            raise KeyError(name)
        title, body = self._parts[index]
        paragraphs = [p for p in re.split(r"\n\s*\n", body) if p.strip()]
        if len(paragraphs) <= 1 and body.count("\n") > 3:
            paragraphs = [p for p in body.split("\n") if p.strip()]  # one line per paragraph
        rendered = "\n".join(f"<p>{html.escape(' '.join(p.split()))}</p>" for p in paragraphs)
        heading = f"<h2>{html.escape(title)}</h2>\n" if title not in ("Text",) else ""
        page = (f'<?xml version="1.0" encoding="utf-8"?>\n<html xmlns="http://www.w3.org/1999/xhtml"><head>'
                f"<title>{html.escape(title)}</title></head><body>\n{heading}{rendered}\n</body></html>")
        return page.encode("utf-8")

    def close(self) -> None:
        pass
