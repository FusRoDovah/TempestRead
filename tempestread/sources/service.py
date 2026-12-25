"""Online sources for the rest of the program: requests of the scripts, pictures, and chapters saved for the library.

Pictures (covers, pages) are shown through TempestRead's own server: the page gets an address like remote/<token>,
and the token stands for the picture's address and the headers the source needs (a Referer, mostly). The same
picture always gets the same token, so the browser can keep it.

A downloaded manga chapter becomes a CBZ file with ComicInfo.xml in the download folder, and is then imported like
any other file: it joins its series, keeps progress and goes to AniList as usual.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import re
import secrets
import threading
import time
import zipfile
from collections import OrderedDict
from collections.abc import Callable
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

from tempestread.core.errors import AppError
from tempestread.formats.names import parse
from tempestread.sources.fetch import Fetcher
from tempestread.sources.store import Store

log = logging.getLogger(__name__)
LARGEST_PICTURE = 25_000_000
KEEP_PICTURES = 400
KEEP_PICTURE_BYTES = 200_000_000
MOST_TOKENS = 20_000
MOST_PAGES = 2_000
PICTURE_TYPES = {b"\xff\xd8": ("image/jpeg", ".jpg"), b"\x89PNG": ("image/png", ".png"), b"GIF8": ("image/gif", ".gif")}


def sniff(data: bytes) -> tuple[str, str] | None:
    """The kind of picture, from its first bytes. Anything else is not served (no HTML from strangers)."""
    for start, kind in PICTURE_TYPES.items():
        if data.startswith(start):
            return kind
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp", ".webp"
    if data[4:12] in (b"ftypavif", b"ftypavis"):
        return "image/avif", ".avif"
    if data[:2] == b"BM":
        return "image/bmp", ".bmp"
    return None


def safe_name(text: str, longest: int = 120) -> str:
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", text)
    name = " ".join(name.split()).strip(" .")
    return name[:longest].rstrip(" .") or "Untitled"


class Sources:
    def __init__(self, folder: Path, downloads: Callable[[], Path], imported: Callable[[list[str]], list[str] | None]) -> None:
        """downloads: the folder chapters are saved in. imported: called with the paths of new files, gives the new item ids."""
        self.store = Store(folder)
        self._downloads = downloads
        self._imported = imported
        self._lock = threading.Lock()
        self._fetchers: dict[str, Fetcher] = {}
        self._secret = secrets.token_bytes(32)
        self._tokens: OrderedDict[str, tuple[str, str, dict[str, str]]] = OrderedDict()
        self._pictures: OrderedDict[str, tuple[bytes, str]] = OrderedDict()
        self._picture_bytes = 0
        self._queue: list[dict[str, Any]] = []
        self._worker: threading.Thread | None = None
        self._going = threading.Event()  # cleared while downloads are paused
        self._going.set()

    # Requests of scripts

    def fetcher(self, ident: str) -> Fetcher:
        with self._lock:
            found = self._fetchers.get(ident)
        if found is None:
            found = Fetcher(self.store.rules(ident))
            with self._lock:
                self._fetchers.setdefault(ident, found)
        return found

    def forget(self, ident: str) -> None:
        """After a change of settings or removal: the next request starts with new rules and no cookies."""
        with self._lock:
            self._fetchers.pop(ident, None)

    def request(self, ident: str, method: str, url: str, headers: dict[str, str] | None, body: Any, follow: bool) -> dict[str, Any]:
        if headers is not None and not isinstance(headers, dict):
            raise AppError("Unsupported request")
        return self.fetcher(ident).request(method, str(url), headers, body, bool(follow))

    # Pictures

    def picture_tokens(self, ident: str, pictures: list[Any]) -> list[str | None]:
        """Addresses on TempestRead's server for pictures of a source: {url, headers} or plain addresses."""
        self.store.info(ident)
        if not isinstance(pictures, list) or len(pictures) > 5000:
            raise AppError("Unsupported list of pictures")
        found: list[str | None] = []
        for picture in pictures:
            url, headers = (picture, {}) if isinstance(picture, str) else (
                (picture.get("url"), picture.get("headers") or {}) if isinstance(picture, dict) else (None, {}))
            if not isinstance(url, str) or not url.startswith(("http://", "https://")) or not isinstance(headers, dict):
                found.append(None)
                continue
            headers = {str(k): str(v) for k, v in headers.items()}
            text = json.dumps([ident, url, sorted(headers.items())], ensure_ascii=False)
            token = hmac.new(self._secret, text.encode(), hashlib.sha256).hexdigest()[:32]
            with self._lock:
                self._tokens[token] = (ident, url, headers)
                self._tokens.move_to_end(token)
                while len(self._tokens) > MOST_TOKENS:
                    self._tokens.popitem(last=False)
            found.append(f"remote/{token}")
        return found

    def picture(self, token: str) -> tuple[bytes, str]:
        """The picture behind a token, fetched with the source's rules. KeyError if unknown or no picture."""
        with self._lock:
            if token in self._pictures:
                self._pictures.move_to_end(token)
                return self._pictures[token]
            ident, url, headers = self._tokens[token]
        data = self._fetch_picture(ident, url, headers)
        kind = sniff(data)
        if kind is None:
            raise KeyError(token)
        with self._lock:
            self._pictures[token] = (data, kind[0])
            self._picture_bytes += len(data)
            while len(self._pictures) > KEEP_PICTURES or self._picture_bytes > KEEP_PICTURE_BYTES:
                _, (old, _) = self._pictures.popitem(last=False)
                self._picture_bytes -= len(old)
        return data, kind[0]

    def _fetch_picture(self, ident: str, url: str, headers: dict[str, str]) -> bytes:
        status, _, _, data, _ = self.fetcher(ident).raw("GET", url, headers, largest=LARGEST_PICTURE)
        if status != 200:
            raise AppError(f"The picture is not there (the server answered {status})")
        return data

    # Downloads

    def download(self, ident: str, series: dict[str, Any], chapter: dict[str, Any], pages: list[Any]) -> dict[str, Any]:
        """Queue one chapter: its pages are fetched, put into a CBZ file, and the file is imported."""
        info = self.store.info(ident)
        if info["kind"] != "manga":
            raise AppError("Only manga chapters can be saved for now")
        if not isinstance(pages, list) or not pages or len(pages) > MOST_PAGES:
            raise AppError("This chapter has no pages")
        title = safe_name(str(series.get("name") or "Untitled"))
        chapter_name = " ".join(str(chapter.get("name") or "Chapter").split())[:200]
        job = {"id": secrets.token_hex(6), "source": ident, "source_name": info["name"], "series": title,
               "series_info": {k: series.get(k) for k in ("name", "author", "artist", "description", "genre", "link")},
               "chapter": chapter_name, "url": str(chapter.get("url") or ""), "pages": pages, "done": 0,
               "total": len(pages), "state": "waiting", "error": None, "file": None,
               "link": str(series.get("link") or ""), "bytes": 0, "item_id": None, "added": time.time()}
        with self._lock:
            if any(j["source"] == ident and j["url"] == job["url"] and j["state"] in ("waiting", "running") for j in self._queue):
                raise AppError("This chapter is being saved already")
            self._queue.append(job)
            self._queue = [j for j in self._queue if j["state"] in ("waiting", "running")] + \
                [j for j in self._queue if j["state"] not in ("waiting", "running")][-50:]
            self._start()
        return self._public(job)

    def _start(self) -> None:
        """Start the worker if it is not running. Call with the lock held."""
        if not self._worker or not self._worker.is_alive():
            self._worker = threading.Thread(target=self._work, daemon=True, name="downloads")
            self._worker.start()

    @staticmethod
    def _public(job: dict[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in job.items() if k not in ("pages", "series_info")}

    def downloads(self) -> list[dict[str, Any]]:
        with self._lock:
            return [self._public(j) for j in self._queue]

    def download_state(self) -> dict[str, Any]:
        with self._lock:
            return {"jobs": [self._public(j) for j in self._queue], "paused": not self._going.is_set()}

    def cancel_download(self, job_id: str) -> None:
        with self._lock:
            for job in self._queue:
                if job["id"] == job_id and job["state"] in ("waiting", "running"):
                    job["state"] = "cancelled"

    def retry_download(self, job_id: str) -> dict[str, Any]:
        """Queue a failed or cancelled chapter again, with the pages it had."""
        with self._lock:
            job = next((j for j in self._queue if j["id"] == job_id), None)
            if job is None:
                raise AppError("This download is not in the list any more")
            if job["state"] not in ("failed", "cancelled"):
                raise AppError("Only failed or cancelled downloads can be tried again")
            if any(j is not job and j["source"] == job["source"] and j["url"] == job["url"] and j["state"] in ("waiting", "running")
                   for j in self._queue):
                raise AppError("This chapter is being saved already")
            job.update(state="waiting", error=None, done=0, bytes=0)
            self._queue.remove(job)
            self._queue.insert(sum(1 for j in self._queue if j["state"] in ("waiting", "running")), job)
            self._start()
            return self._public(job)

    def pause_downloads(self, paused: bool) -> None:
        """Paused: the running chapter stops after its current page and nothing new starts."""
        if paused:
            self._going.clear()
        else:
            self._going.set()

    def clear_downloads(self) -> None:
        """Forget the finished, failed and cancelled downloads."""
        with self._lock:
            self._queue = [j for j in self._queue if j["state"] in ("waiting", "running")]

    def _work(self) -> None:
        while True:
            self._going.wait()
            with self._lock:
                job = next((j for j in self._queue if j["state"] == "waiting"), None)
                if job is None:
                    self._worker = None  # under the lock, so a new job starts a new worker
                    return
                job["state"] = "running"
            try:
                path = self._save_chapter(job)
                if path is None:
                    continue
                job["file"] = str(path)
                added = self._imported([str(path)])
                job["item_id"] = added[0] if added else None
                job["state"] = "done"
            except AppError as problem:
                job["state"], job["error"] = "failed", str(problem)
            except Exception as problem:  # one broken chapter must not stop the others
                log.exception("A chapter could not be saved")
                job["state"], job["error"] = "failed", f"Something went wrong ({problem.__class__.__name__})"

    def _save_chapter(self, job: dict[str, Any]) -> Path | None:
        folder = self._downloads() / safe_name(job["series"])
        folder.mkdir(parents=True, exist_ok=True)
        parsed = parse(job["chapter"], trailing_is="chapter")
        number = parsed.chapter
        if number is None and re.fullmatch(r"\d+(?:\.\d+)?", job["chapter"].strip()):
            number = float(job["chapter"])  # the name is only the number
        name = f"{job['series']} - c{_number(number)} - {job['chapter']}" if number is not None else f"{job['series']} - {job['chapter']}"
        target = folder / f"{safe_name(name, 150)}.cbz"
        if target.exists():
            raise AppError(f"“{target.name}” is there already")
        part = target.with_name(target.name + ".part")
        try:
            with zipfile.ZipFile(part, "w", zipfile.ZIP_STORED) as archive:
                archive.writestr("ComicInfo.xml", _comic_info(job, number, parsed.volume))
                width = max(3, len(str(len(job["pages"]))))
                for index, page in enumerate(job["pages"]):
                    while not self._going.wait(0.5):  # paused
                        if job["state"] == "cancelled":
                            raise _Cancelled
                    if job["state"] == "cancelled":
                        raise _Cancelled
                    url, headers = (page, {}) if isinstance(page, str) else (page.get("url"), page.get("headers") or {})
                    if not isinstance(url, str):
                        raise AppError(f"Page {index + 1} has no address")
                    data = self._fetch_picture(job["source"], url, {str(k): str(v) for k, v in headers.items()})
                    kind = sniff(data)
                    if kind is None:
                        raise AppError(f"Page {index + 1} is not a picture")
                    archive.writestr(f"{index + 1:0{width}d}{kind[1]}", data)
                    job["done"], job["bytes"] = index + 1, job["bytes"] + len(data)
            part.replace(target)
            return target
        except _Cancelled:
            part.unlink(missing_ok=True)
            return None
        except BaseException:
            part.unlink(missing_ok=True)
            raise


class _Cancelled(Exception):
    pass


def _number(value: float | None) -> str:
    if value is None:
        return ""
    whole = int(value)
    return f"{whole:03d}" if value == whole else f"{whole:03d}{str(value)[len(str(whole)):]}"


def _comic_info(job: dict[str, Any], number: float | None, volume: float | None) -> str:
    info = job["series_info"]
    genres = [g for g in info.get("genre") or [] if isinstance(g, str)] if isinstance(info.get("genre"), list) else []
    if "webtoon" in job["source_name"].casefold() and "webtoon" not in (g.casefold() for g in genres):
        genres.append("Webtoon")  # the reader shows it as one strip
    fields = [("Series", job["series"]), ("Title", job["chapter"]),
              ("Number", "" if number is None else (str(int(number)) if number == int(number) else str(number))),
              ("Volume", "" if volume is None else str(int(volume)) if volume == int(volume) else str(volume)),
              ("Writer", info.get("author") or ""), ("Penciller", info.get("artist") or ""),
              ("Summary", info.get("description") or ""),
              ("Genre", ", ".join(genres)),
              ("Web", info.get("link") or ""), ("Notes", f"Saved by TempestRead from {job['source_name']}"),
              ("PageCount", str(len(job["pages"])))]
    body = "".join(f"<{k}>{escape(str(v))}</{k}>" for k, v in fields if v)
    return f'<?xml version="1.0" encoding="utf-8"?><ComicInfo>{body}</ComicInfo>'
