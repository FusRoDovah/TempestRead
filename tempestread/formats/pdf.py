"""PDF files, shown page by page as pictures (PDFium through pypdfium2).

PDFium is not safe to use from several threads at once, so every call into it holds one lock for the whole program.
Pages are written as PNG with zlib, which keeps Pillow out of the program.
"""

from __future__ import annotations

import struct
import threading
import zlib
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path

from tempestread.core.errors import AppError
from tempestread.core.paths import ANDROID

PDFIUM = threading.Lock()
PAGE_HEIGHT = 2000      # pixels of a rendered page, enough for a sharp full-screen page
LARGEST_SIDE = 4000
KEEP_PAGES = 6


@dataclass
class PdfInfo:
    title: str = ""
    author: str = ""
    subject: str = ""
    keywords: str = ""
    outline: list[tuple[str, int, int]] = field(default_factory=list)  # label, level, page


def png(width: int, height: int, stride: int, data, channels: int = 3) -> bytes:  # noqa: ANN001 (any buffer)
    """A PNG file from rows of 8-bit RGB (or grey) pixels."""
    data = memoryview(data).cast("B")
    row = width * channels
    raw = b"".join(b"\0" + data[y * stride:y * stride + row] for y in range(height))

    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
    colour = 2 if channels == 3 else 0
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, colour, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 1)) + chunk(b"IEND", b""))


class Pdf:
    """One PDF file. Has the same reading interface as Comic: pages, page(n), close()."""

    def __init__(self, path: Path) -> None:
        import pypdfium2 as pdfium

        self.path = path
        self._pdfium = pdfium
        self._cache: OrderedDict[tuple[int, int], bytes] = OrderedDict()
        with PDFIUM:
            try:
                self._doc = pdfium.PdfDocument(str(path))
            except pdfium.PdfiumError as problem:
                message = "it is protected by a password" if "password" in str(problem).lower() else problem
                raise AppError(f"{path.name} cannot be read ({message})") from None
            self.pages = list(range(len(self._doc)))
        if not self.pages:
            self.close()
            raise AppError(f"{path.name} has no pages")

    def page(self, number: int, height: int = PAGE_HEIGHT) -> tuple[bytes, str]:
        if not 0 <= number < len(self.pages):
            raise KeyError(number)
        key = (number, height)
        with PDFIUM:
            if key in self._cache:
                self._cache.move_to_end(key)
                return self._cache[key], "image/png"
            page = self._doc[number]
            try:
                width_pt, height_pt = page.get_size()
                scale = height / max(height_pt, 1)
                scale = min(scale, LARGEST_SIDE / max(width_pt, 1))
                bitmap = page.render(scale=scale, rev_byteorder=True, may_draw_forms=True,
                                     force_bitmap_format=self._pdfium.raw.FPDFBitmap_BGR)
                data = png(bitmap.width, bitmap.height, bitmap.stride, bitmap.buffer)
            finally:
                page.close()
            self._cache[key] = data
            while len(self._cache) > KEEP_PAGES:
                self._cache.popitem(last=False)
        return data, "image/png"

    def text(self, number: int) -> str:
        """The text of one page, as far as the PDF has text (a scan has none)."""
        if not 0 <= number < len(self.pages):
            raise KeyError(number)
        with PDFIUM:
            page = self._doc[number]
            try:
                textpage = page.get_textpage()
                try:
                    return textpage.get_text_range().replace("\r\n", "\n").replace("\r", "\n")
                finally:
                    textpage.close()
            finally:
                page.close()

    def search(self, query: str, limit: int = 200) -> list[dict]:
        """Places where text occurs: page, the words around it, and boxes on the page (fractions, top left origin)."""
        query = " ".join(query.split())
        if len(query) < 2:
            return []
        hits: list[dict] = []
        with PDFIUM:
            for number in self.pages:
                page = self._doc[number]
                try:
                    width, height = page.get_size()
                    upright = page.get_rotation() == 0
                    textpage = page.get_textpage()
                    try:
                        searcher = textpage.search(query, match_case=False)
                        while len(hits) < limit:
                            found = searcher.get_next()
                            if not found:
                                break
                            index, count = found
                            before = textpage.get_text_range(max(0, index - 50), min(index, 50))
                            after = textpage.get_text_range(index + count, 50)
                            boxes = []
                            if upright:
                                for at in range(textpage.count_rects(index, count)):
                                    left, bottom, right, top = textpage.get_rect(at)
                                    boxes.append(_box(left, bottom, right, top, width, height))
                            hits.append({"page": number, "before": _squash(before, end=True),
                                         "match": " ".join(textpage.get_text_range(index, count).split()),
                                         "after": _squash(after, start=True), "boxes": _merge(boxes)})
                        searcher.close()
                    finally:
                        textpage.close()
                finally:
                    page.close()
                if len(hits) >= limit:
                    break
        return hits

    def size(self, number: int) -> tuple[float, float]:
        with PDFIUM:
            page = self._doc[number]
            try:
                return page.get_size()
            finally:
                page.close()

    def info(self) -> PdfInfo:
        with PDFIUM:
            meta = self._doc.get_metadata_dict(skip_empty=True)
            outline: list[tuple[str, int, int]] = []
            try:
                for entry in self._doc.get_toc(max_depth=4):
                    destination = entry.get_dest()
                    index = destination.get_index() if destination else None
                    if index is not None and entry.get_title().strip():
                        outline.append((" ".join(entry.get_title().split()), entry.level, index))
                    if len(outline) >= 1000:
                        break
            except Exception:  # a broken outline must not stop the book from opening
                outline = []
        title = " ".join(meta.get("Title", "").split())
        if title.lower().startswith(("microsoft word - ", "untitled")) or title.lower().endswith((".doc", ".docx", ".pdf")):
            title = ""
        return PdfInfo(title, " ".join(meta.get("Author", "").split()), meta.get("Subject", ""), meta.get("Keywords", ""),
                       outline)

    def close(self) -> None:
        with PDFIUM:
            doc = getattr(self, "_doc", None)
            if doc is not None:
                doc.close()
                self._doc = None
            self._cache.clear()


def _squash(text: str, start: bool = False, end: bool = False) -> str:
    """Whitespace as single spaces, keeping one space next to the match if there was any."""
    squashed = " ".join(text.split())
    if end and text[-1:].isspace() and squashed:
        squashed += " "
    if start and text[:1].isspace() and squashed:
        squashed = " " + squashed
    return squashed


def _box(left: float, bottom: float, right: float, top: float, width: float, height: float) -> list[float]:
    """A rectangle in PDF points (origin bottom left) as fractions of the page (origin top left): x, y, w, h."""
    w, h = max(width, 1), max(height, 1)
    return [round(left / w, 5), round(1 - top / h, 5), round((right - left) / w, 5), round((top - bottom) / h, 5)]


def _merge(boxes: list[list[float]]) -> list[list[float]]:
    """Join the boxes of one line into one box, so a match is one mark per line."""
    merged: list[list[float]] = []
    for box in boxes:
        last = merged[-1] if merged else None
        if last and abs(last[1] - box[1]) < 0.004 and abs(last[3] - box[3]) < 0.006 and box[0] >= last[0] - 0.001:
            right = max(last[0] + last[2], box[0] + box[2])
            last[2] = round(right - last[0], 5)
        else:
            merged.append(list(box))
    return merged


if ANDROID:  # PDFium for Python does not exist there; the system brings its own
    from tempestread.formats.pdf_android import Pdf  # noqa: F811
