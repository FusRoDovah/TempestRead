"""Builds the parts of TempestRead, connects them and opens the window."""

from __future__ import annotations

import ctypes
import logging
import sys
from logging.handlers import RotatingFileHandler
from typing import Any

from tempestread import APP_NAME, __version__
from tempestread.core import paths
from tempestread.core.errors import AppError
from tempestread.system import single_instance

log = logging.getLogger("tempestread")
BOOK_TYPES = ("Books and comics (*.epub;*.pdf;*.txt;*.cbz;*.cbr;*.cb7;*.zip;*.rar;*.7z)", "EPUB (*.epub)", "PDF (*.pdf)", "Text (*.txt)",
              "Comic archives (*.cbz;*.cbr;*.cb7;*.zip;*.rar;*.7z)")


def _setup_logging() -> None:
    folder = paths.data_dir()
    folder.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(folder / "tempestread.log", maxBytes=1_000_000, backupCount=2, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logging.basicConfig(level=logging.WARNING, handlers=[handler])
    log.setLevel(logging.INFO)


def _message(text: str) -> None:
    ctypes.windll.user32.MessageBoxW(None, text, APP_NAME, 0x10)


def main() -> None:
    if not single_instance.acquire():
        single_instance.bring_to_front()
        return
    _setup_logging()
    for name in ("stdout", "stderr"):
        if getattr(sys, name) is None:
            setattr(sys, name, open("NUL", "w", encoding="utf-8"))
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_NAME)

    import webview

    from tempestread.api import Api
    from tempestread.server import Server

    window: Any = None

    def choose(what: str) -> list[str]:
        if what == "folder":
            chosen = window.create_file_dialog(webview.FileDialog.FOLDER)
        elif what == "save-backup":
            from datetime import date
            chosen = window.create_file_dialog(webview.FileDialog.SAVE, save_filename=f"TempestRead backup {date.today()}.zip",
                                               file_types=("Backup (*.zip)",))
            chosen = [chosen] if isinstance(chosen, str) else chosen
        elif what.startswith("save-notes:"):
            name = "".join(c for c in what.split(":", 1)[1] if c not in '<>:"/\\|?*').strip()[:100] or "TempestRead"
            chosen = window.create_file_dialog(webview.FileDialog.SAVE, save_filename=f"{name} notes.md",
                                               file_types=("Markdown (*.md)", "Text (*.txt)"))
            chosen = [chosen] if isinstance(chosen, str) else chosen
        elif what == "open-backup":
            chosen = window.create_file_dialog(webview.FileDialog.OPEN, file_types=("Backup (*.zip)",))
        else:
            chosen = window.create_file_dialog(webview.FileDialog.OPEN, allow_multiple=True, file_types=BOOK_TYPES)
        return list(chosen or [])

    def tell(script: str) -> None:
        if window:
            try:
                window.evaluate_js(script)
            except Exception:
                log.debug("The page could not be told", exc_info=True)

    from tempestread.formats.comic import clear_leftovers
    clear_leftovers()
    try:
        api = Api(paths.data_dir(), choose=choose,
                  on_change=lambda: tell("window.libraryChanged && window.libraryChanged()"),
                  on_theme=lambda: tell("window.tempestThemeChanged && window.tempestThemeChanged()"))
    except AppError as problem:
        _message(str(problem))
        return
    except Exception:
        log.exception("The library could not be opened")
        _message(f"The library could not be opened. Safety copies are in\n{paths.data_dir() / 'backups'}")
        return
    server = Server(api, paths.resource("ui"), paths.data_dir() / "covers")
    server.start()
    api._start()
    window = webview.create_window(APP_NAME, server.url, width=1440, height=960, min_size=(900, 620),
                                   background_color="#080F11", text_select=True)
    single_instance.on_call(lambda: window.restore() or window.show())
    log.info("Started %s", __version__)
    webview.start(icon=str(paths.resource("ui", "icon.ico")), private_mode=True)
    server.close()
    api._close()
    log.info("Closed")
    single_instance.release()
