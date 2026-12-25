"""Runs TempestRead inside the Android app: what app.py is on the PC. Host is the Java side (Host.java)."""

from __future__ import annotations

import logging
import os
import threading
import time
from datetime import date
from logging.handlers import RotatingFileHandler
from pathlib import Path

from com.fusrodovah.tempestread import Host
from java import jarray, jbyte

PORT = 48131  # always the same if it is free, so the page keeps its own small notes (localStorage)
log = logging.getLogger("tempestread")
_api = None
_books: Path


class Device:
    """The phone, as api.py uses it."""

    def __init__(self) -> None:
        self.cipher = (self._seal, self._open)
        self._targets: dict[Path, tuple[str, str]] = {}  # finished files on their way to where the reader wants them

    @staticmethod
    def _seal(data: bytes) -> bytes:
        return Device._crypt(Host.seal, data)

    @staticmethod
    def _open(data: bytes) -> bytes:
        return Device._crypt(Host.unseal, data)

    @staticmethod
    def _crypt(work, data: bytes) -> bytes:
        from java.lang import Exception as JavaException
        try:
            return bytes(work(jarray(jbyte)(data)))
        except JavaException as problem:
            raise OSError("The phone could not process the stored keys") from problem

    def choose(self, what: str) -> list[str]:
        if what in ("files", "folder"):
            return [str(p) for p in Host.choose(what, str(_books))]
        temp = Path(os.environ["TEMPESTREAD_HOME"]) / "exchange"
        if what == "open-backup":
            for old in temp.glob("*"):
                old.unlink(missing_ok=True)
            return [str(p) for p in Host.choose("file", str(temp))]
        if what == "save-backup":
            name, kind = f"TempestRead backup {date.today()}.zip", "application/zip"
        else:
            title = "".join(c for c in what.split(":", 1)[1] if c not in '<>:"/\\|?*').strip()[:100] or "TempestRead"
            name, kind = f"{title} notes.md", "text/markdown"
        target = Host.chooseTarget(name, kind)
        if not target:
            return []
        temp.mkdir(parents=True, exist_ok=True)
        self._targets[temp / name] = (str(target), name)
        return [str(temp / name)]

    def deliver(self, file: Path) -> str:
        from java.lang import Exception as JavaException
        from tempestread.core.errors import AppError
        target, name = self._targets.pop(file)
        try:
            Host.deliver(str(file), target)
        except JavaException as problem:
            raise AppError(f"The file could not be written: {problem}") from None
        finally:
            file.unlink(missing_ok=True)
        return name

    def screen(self, reading: bool, background: str) -> None:
        Host.screen(reading, background)

    def restart(self) -> None:
        threading.Timer(0.3, lambda: (_api._close(), Host.restart())).start()  # after the answer to the page


def _keep_awake() -> None:
    """The phone stops apps in the background; saving chapters and the login have to go on."""
    now = None
    while True:
        time.sleep(1.5)
        try:
            state = _api.download_state()
            busy = not state["paused"] and any(job["state"] in ("waiting", "running") for job in state["jobs"])
            wanted = "Saving chapters" if busy else "Waiting for the AniList login" if _api.anilist()["login"]["waiting"] else None
            if wanted != now:
                Host.keepAlive(wanted)
                now = wanted
        except Exception:
            log.exception("Looking for background work failed")
            time.sleep(30)


def start(files: str, books: str) -> str:
    """Open the library and start the server. Returns the address of the page."""
    global _api, _books
    home = Path(files) / "data"
    home.mkdir(parents=True, exist_ok=True)
    os.environ["TEMPESTREAD_HOME"] = str(home)
    os.environ["TEMPEST_DIR"] = str(Path(files) / "tempest")
    os.environ["TEMPESTWATCH_HOME"] = str(Path(files) / "none")  # there is no TempestTrack on the phone
    _books = Path(books) / "Books"
    _books.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(home / "tempestread.log", maxBytes=1_000_000, backupCount=1, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logging.getLogger().addHandler(handler)
    log.setLevel(logging.INFO)

    from tempestread import __version__
    from tempestread.api import Api
    from tempestread.core import paths
    from tempestread.server import Server

    device = Device()
    _api = Api(home, open_url=Host.openUrl, choose=device.choose, device=device, books=_books,
               on_change=lambda: Host.tell("window.libraryChanged && window.libraryChanged()"),
               on_theme=lambda: Host.tell("window.tempestThemeChanged && window.tempestThemeChanged()"))
    if not _api._settings.note("phone"):  # a first start: margins and sizes that fit a small screen
        for key, value in {"reader_margin": 20, "reader_size": 17, "manga_gap": 0}.items():
            _api._settings.set(key, value)
        _api._settings.set_note("phone", True)
    make = lambda port: Server(_api, paths.resource("ui"), home / "covers", port)  # noqa: E731
    try:
        server = make(PORT)
    except OSError:
        server = make(0)
    server.start()
    _api._start()
    threading.Thread(target=_keep_awake, daemon=True, name="awake").start()
    log.info("Started %s", __version__)
    return server.url


def books() -> str:
    return str(_books)


def open_file(path: str) -> None:
    _api._ask_open(path)
    Host.tell("window.openGiven && window.openGiven()")
