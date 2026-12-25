"""PDF files on Android, drawn by the system's PdfRenderer. It shows pages; it has no text, search or contents."""

from __future__ import annotations

from collections import OrderedDict
from pathlib import Path

from tempestread.core.errors import AppError
from tempestread.formats.pdf import KEEP_PAGES, LARGEST_SIDE, PAGE_HEIGHT, PDFIUM, PdfInfo


class Pdf:
    """The same interface as the Pdf of pdf.py. PdfRenderer is not safe to use from several threads either."""

    def __init__(self, path: Path) -> None:
        from android.graphics.pdf import PdfRenderer
        from android.os import ParcelFileDescriptor
        from java.io import File
        from java.lang import Exception as JavaException, SecurityException

        self.path = path
        self._cache: OrderedDict[tuple[int, int], bytes] = OrderedDict()
        self._doc = None
        file = None
        with PDFIUM:
            try:
                file = ParcelFileDescriptor.open(File(str(path)), ParcelFileDescriptor.MODE_READ_ONLY)
                self._doc = PdfRenderer(file)
                self.pages = list(range(self._doc.getPageCount()))
            except JavaException as problem:
                if file is not None:
                    file.close()
                reason = "it is protected by a password" if isinstance(problem, SecurityException) else "it is damaged or no PDF"
                raise AppError(f"{path.name} cannot be read ({reason})") from None
        if not self.pages:
            self.close()
            raise AppError(f"{path.name} has no pages")

    def page(self, number: int, height: int = PAGE_HEIGHT) -> tuple[bytes, str]:
        if not 0 <= number < len(self.pages):
            raise KeyError(number)
        from android.graphics import Bitmap, Color
        from java import jint
        from java.io import ByteArrayOutputStream

        key = (number, height)
        with PDFIUM:
            if key in self._cache:
                self._cache.move_to_end(key)
                return self._cache[key], "image/png"
            page = self._doc.openPage(number)
            try:
                scale = min(height / max(page.getHeight(), 1), LARGEST_SIDE / max(page.getWidth(), 1))
                bitmap = Bitmap.createBitmap(max(1, round(page.getWidth() * scale)), max(1, round(page.getHeight() * scale)), Bitmap.Config.ARGB_8888)
                bitmap.eraseColor(jint(Color.WHITE))  # the plain colour, not the variant with a colour space
                page.render(bitmap, None, None, 1)  # 1: RENDER_MODE_FOR_DISPLAY
            finally:
                page.close()
            out = ByteArrayOutputStream()
            bitmap.compress(Bitmap.CompressFormat.PNG, 100, out)
            bitmap.recycle()
            data = self._cache[key] = bytes(out.toByteArray())
            while len(self._cache) > KEEP_PAGES:
                self._cache.popitem(last=False)
        return data, "image/png"

    def text(self, number: int) -> str:
        raise AppError("The text of PDF pages cannot be read on Android")

    def search(self, query: str, limit: int = 200) -> list[dict]:
        raise AppError("PDF files cannot be searched on Android")

    def info(self) -> PdfInfo:
        return PdfInfo()

    def close(self) -> None:
        with PDFIUM:
            if self._doc is not None:
                self._doc.close()
                self._doc = None
            self._cache.clear()
