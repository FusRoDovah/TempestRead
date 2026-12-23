"""Builds the parts of TempestRead, connects them and opens the window."""

from __future__ import annotations

import ctypes
import logging
import sys
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path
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


def _given_files() -> list[str]:
    """Files TempestRead was started with ("Open with", or a book TempestHome lists)."""
    return [arg for arg in sys.argv[1:] if not arg.startswith("-") and Path(arg).exists()][:20]


def _hand_over(files: list[str]) -> None:
    """Leaves the files for the copy that runs already, which takes them when it is called."""
    folder = paths.data_dir() / "opening"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        for number, file in enumerate(files):
            name = folder / f"{time.time_ns():020d}-{number}.txt"
            name.with_suffix(".part").write_text(str(Path(file).resolve()), encoding="utf-8")
            name.with_suffix(".part").replace(name)
    except OSError:
        pass  # the window still comes to the front


def _taken_over() -> list[str]:
    folder = paths.data_dir() / "opening"
    files = []
    for note in sorted(folder.glob("*.txt")) if folder.is_dir() else []:
        try:
            files.append(note.read_text(encoding="utf-8").strip())
            note.unlink()
        except OSError:
            continue
    return [f for f in files if f]


def main() -> None:
    given = _given_files()
    if not single_instance.acquire():
        _hand_over(given)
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
    _taken_over()  # left over from a start that found no window any more
    for file in given:
        api._ask_open(str(Path(file).resolve()))
    server = Server(api, paths.resource("ui"), paths.data_dir() / "covers")
    server.start()
    api._start()
    window = webview.create_window(APP_NAME, server.url, width=1440, height=960, min_size=(900, 620),
                                   background_color="#080F11", text_select=True)
    def called() -> None:
        """Another start: show the window, and open the files it was given."""
        window.restore()
        window.show()
        files = _taken_over()
        for file in files:
            api._ask_open(file)
        if files:
            tell("window.openGiven && window.openGiven()")
    single_instance.on_call(called)
    log.info("Started %s", __version__)
    webview.start(icon=str(paths.resource("ui", "icon.ico")), private_mode=True)
    server.close()
    api._close()
    log.info("Closed")
    single_instance.release()
