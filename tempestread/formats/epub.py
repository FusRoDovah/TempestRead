"""EPUB 2 and 3: metadata, cover, reading order, table of contents and the files inside.

An EPUB is a ZIP file. META-INF/container.xml names the package file (OPF), which lists the
metadata, every file (manifest) and the reading order (spine). Nothing in the book is executed:
the reader shows its pages without scripts.
"""

from __future__ import annotations

import posixpath
import re
import threading
import urllib.parse
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from tempestread.core.errors import AppError

NS = {"c": "urn:oasis:names:tc:opendocument:xmlns:container", "opf": "http://www.idpf.org/2007/opf",
      "dc": "http://purl.org/dc/elements/1.1/", "ncx": "http://www.daisy.org/z3986/2005/ncx/",
      "x": "http://www.w3.org/1999/xhtml", "epub": "http://www.idpf.org/2007/ops"}
LARGEST_XML = 8_000_000
LARGEST_FILE = 200_000_000
MEDIA = {".xhtml": "application/xhtml+xml", ".html": "text/html", ".htm": "text/html", ".css": "text/css",
         ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".gif": "image/gif", ".webp": "image/webp",
         ".svg": "image/svg+xml", ".avif": "image/avif", ".ttf": "font/ttf", ".otf": "font/otf", ".woff": "font/woff",
         ".woff2": "font/woff2", ".xml": "application/xml", ".ncx": "application/xml"}


@dataclass
class Chapter:
    href: str          # path inside the ZIP file
    size: int          # bytes, to estimate how much of the book is read
    linear: bool = True


@dataclass
class TocEntry:
    label: str
    href: str          # path inside the ZIP file, maybe with #fragment
    level: int = 0


@dataclass
class EpubInfo:
    title: str = ""
    authors: list[str] = field(default_factory=list)
    publisher: str = ""
    description: str = ""
    language: str = ""
    subjects: list[str] = field(default_factory=list)
    series: str = ""
    series_index: float | None = None
    rtl: bool = False
    cover: bytes | None = None
    cover_type: str = ""


def _text(element: ET.Element | None) -> str:
    return " ".join("".join(element.itertext()).split()) if element is not None else ""


def _plain(html: str) -> str:
    """Descriptions are often HTML."""
    text = re.sub(r"<(br|/p|/div)[^>]*>", "\n", html, flags=re.I)
    text = re.sub(r"<[^>]+>", "", text)
    for entity, char in (("&nbsp;", " "), ("&amp;", "&"), ("&lt;", "<"), ("&gt;", ">"), ("&quot;", '"'), ("&#39;", "'")):
        text = text.replace(entity, char)
    return "\n".join(line.strip() for line in text.splitlines() if line.strip())


class Epub:
    """An open EPUB file. Safe to use from several threads."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.Lock()
        try:
            self._zip = zipfile.ZipFile(path)
            self._names = {info.filename: info for info in self._zip.infolist()}
            root = self._xml("META-INF/container.xml")
            rootfile = root.find(".//c:rootfile", NS)
            if rootfile is None or not rootfile.get("full-path"):
                raise AppError(f"{path.name} is not a valid EPUB: it names no package file")
            self.opf_path = rootfile.get("full-path", "")
            self._opf = self._xml(self.opf_path)
        except (zipfile.BadZipFile, OSError, ET.ParseError, KeyError) as problem:
            raise AppError(f"{path.name} cannot be read as an EPUB ({problem})") from None
        base = posixpath.dirname(self.opf_path)
        self.manifest: dict[str, tuple[str, str, str]] = {}  # id: (path, media type, properties)
        for item in self._opf.iterfind("opf:manifest/opf:item", NS):
            href = item.get("href")
            if item.get("id") and href:
                self.manifest[item.get("id", "")] = (self.resolve(base, href), item.get("media-type", ""), item.get("properties", ""))
        spine = self._opf.find("opf:spine", NS)
        self.rtl = spine is not None and spine.get("page-progression-direction") == "rtl"
        self.chapters: list[Chapter] = []
        for ref in spine.iterfind("opf:itemref", NS) if spine is not None else []:
            found = self.manifest.get(ref.get("idref", ""))
            if found and found[0] in self._names:
                self.chapters.append(Chapter(found[0], max(1, self._names[found[0]].file_size), ref.get("linear") != "no"))
        if not self.chapters:
            raise AppError(f"{path.name} has no readable pages")
        self._toc: list[TocEntry] | None = None

    @staticmethod
    def resolve(base: str, href: str) -> str:
        """A link relative to a file, as a path inside the ZIP file (fragment kept)."""
        link, _, fragment = href.partition("#")
        target = posixpath.normpath(posixpath.join(base, urllib.parse.unquote(link))) if link else base
        target = target.lstrip("/")
        return f"{target}#{fragment}" if fragment else target

    def _xml(self, name: str) -> ET.Element:
        return ET.fromstring(self.read(name, LARGEST_XML))

    def read(self, name: str, limit: int = LARGEST_FILE) -> bytes:
        info = self._names.get(name)
        if info is None:
            raise KeyError(name)
        if info.file_size > limit:
            raise AppError(f"A part of {self.path.name} is too large")
        with self._lock:
            return self._zip.read(info)

    def has(self, name: str) -> bool:
        return name in self._names

    def media_type(self, name: str) -> str:
        for path, kind, _ in self.manifest.values():
            if path == name and kind:
                return kind
        return MEDIA.get(posixpath.splitext(name)[1].lower(), "application/octet-stream")

    def info(self) -> EpubInfo:
        meta = self._opf.find("opf:metadata", NS)
        if meta is None:
            meta = ET.Element("metadata")
        found = EpubInfo(rtl=self.rtl)
        found.title = _text(meta.find("dc:title", NS))
        found.authors = [name for name in (_text(e) for e in meta.iterfind("dc:creator", NS)) if name]
        found.publisher = _text(meta.find("dc:publisher", NS))
        found.description = _plain("".join(meta.find("dc:description", NS).itertext())) if meta.find("dc:description", NS) is not None else ""
        found.language = _text(meta.find("dc:language", NS))
        found.subjects = [s for s in (_text(e) for e in meta.iterfind("dc:subject", NS)) if s]
        # Series: Calibre's meta (EPUB 2), or belongs-to-collection (EPUB 3).
        for element in meta.iterfind("opf:meta", NS):
            name, prop = element.get("name"), element.get("property")
            if name == "calibre:series":
                found.series = element.get("content", "").strip()
            elif name == "calibre:series_index":
                found.series_index = _float(element.get("content"))
            elif prop == "belongs-to-collection" and not found.series:
                found.series = _text(element)
                ident = element.get("id")
                for other in meta.iterfind("opf:meta", NS):
                    if ident and other.get("refines") == f"#{ident}" and other.get("property") == "group-position":
                        found.series_index = _float(_text(other))
        found.cover, found.cover_type = self._cover(meta)
        return found

    def _cover(self, meta: ET.Element) -> tuple[bytes | None, str]:
        candidates = [path for path, kind, props in self.manifest.values() if "cover-image" in props.split()]
        for element in meta.iterfind("opf:meta", NS):
            if element.get("name") == "cover" and element.get("content") in self.manifest:
                candidates.append(self.manifest[element.get("content", "")][0])
        candidates += [path for ident, (path, kind, _) in self.manifest.items()
                       if kind.startswith("image/") and "cover" in (ident + path).lower()]
        for path in candidates:
            kind = self.media_type(path)
            if kind in ("image/jpeg", "image/png", "image/gif", "image/webp") and self.has(path):
                return self.read(path, 30_000_000), kind
        return None, ""

    def toc(self) -> list[TocEntry]:
        if self._toc is None:
            try:
                self._toc = self._nav() or self._ncx()
            except (ET.ParseError, KeyError, AppError):
                self._toc = []
        return self._toc

    def _nav(self) -> list[TocEntry]:
        nav = next((path for path, _, props in self.manifest.values() if "nav" in props.split()), None)
        if not nav or not self.has(nav):
            return []
        root = self._xml(nav)
        base = posixpath.dirname(nav)
        for element in root.iter(f"{{{NS['x']}}}nav"):
            if element.get(f"{{{NS['epub']}}}type") == "toc":
                entries: list[TocEntry] = []

                def walk(listing: ET.Element, level: int) -> None:
                    for item in listing.iterfind("x:li", NS):
                        link = item.find("x:a", NS)
                        if link is not None and link.get("href"):
                            entries.append(TocEntry(_text(link) or "Untitled", self.resolve(base, link.get("href", "")), level))
                        for inner in item.iterfind("x:ol", NS):
                            walk(inner, level + 1)
                for listing in element.iterfind("x:ol", NS):
                    walk(listing, 0)
                return entries
        return []

    def _ncx(self) -> list[TocEntry]:
        ncx = next((path for path, kind, _ in self.manifest.values() if kind == "application/x-dtbncx+xml"), None)
        if not ncx or not self.has(ncx):
            return []
        root = self._xml(ncx)
        base = posixpath.dirname(ncx)
        entries: list[TocEntry] = []

        def walk(parent: ET.Element, level: int) -> None:
            for point in parent.iterfind("ncx:navPoint", NS):
                content = point.find("ncx:content", NS)
                if content is not None and content.get("src"):
                    entries.append(TocEntry(_text(point.find("ncx:navLabel", NS)) or "Untitled",
                                            self.resolve(base, content.get("src", "")), level))
                walk(point, level + 1)
        nav_map = root.find("ncx:navMap", NS)
        if nav_map is not None:
            walk(nav_map, 0)
        return entries

    def close(self) -> None:
        with self._lock:
            self._zip.close()


def _float(text: str | None) -> float | None:
    try:
        value = float(text or "")
    except ValueError:
        return None
    return int(value) if value.is_integer() else value
