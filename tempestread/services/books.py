"""Open files, shared by the reader and the server. Opening an EPUB or archive is done once, not per page."""

from __future__ import annotations

import threading
from collections import OrderedDict
from pathlib import Path

from tempestread.core.errors import AppError
from tempestread.formats.comic import Comic
from tempestread.formats.epub import Epub
from tempestread.formats.pdf import Pdf
from tempestread.formats.txt import Txt

Opened = Epub | Comic | Pdf | Txt

KEEP_OPEN = 6


class OpenFiles:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._open: OrderedDict[str, Opened] = OrderedDict()

    def get(self, path: str, format_: str) -> Opened:
        key = f"{format_}:{path}"
        with self._lock:
            found = self._open.get(key)
            if found is not None:
                self._open.move_to_end(key)
                return found
        file = Path(path)
        if not file.exists():
            raise AppError(f"The file is missing: {path}")
        opened: Opened = Epub(file) if format_ == "epub" else Pdf(file) if format_ == "pdf" else Txt(file) if format_ == "txt" else Comic(file)
        with self._lock:
            if key in self._open:  # opened twice at the same time: keep the first
                opened.close()
                return self._open[key]
            self._open[key] = opened
            while len(self._open) > KEEP_OPEN:
                _, old = self._open.popitem(last=False)
                old.close()
        return opened

    def forget(self, path: str) -> None:
        with self._lock:
            for key in [key for key in self._open if key.split(":", 1)[1] == path]:
                self._open.pop(key).close()

    def close(self) -> None:
        with self._lock:
            for opened in self._open.values():
                opened.close()
            self._open.clear()
