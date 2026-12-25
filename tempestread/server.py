"""Serves the pages, the pictures and the calls of the user interface, only to this program.

The address contains a random key. Other programs and websites do not know it, and requests with a
foreign host name are refused.
"""

from __future__ import annotations

import inspect
import json
import logging
import secrets
import sys
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from tempestread.core.errors import AppError

THEME_FILES = ("web", "fonts", "motifs")  # parts of the tempest-themes package the pages may load

log = logging.getLogger(__name__)
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
         ".woff2": "font/woff2", ".ico": "image/x-icon", ".svg": "image/svg+xml", ".jpg": "image/jpeg", ".png": "image/png",
         ".webp": "image/webp", ".gif": "image/gif", ".ttf": "font/ttf"}
POLICY = ("default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; font-src 'self'; "
          "img-src 'self' https: data:; connect-src 'self'; frame-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
# Pages of books: no scripts at all, shown only inside TempestRead's own reader.
BOOK_POLICY = ("default-src 'none'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self' data:; "
               "media-src 'self'; base-uri 'self'; form-action 'none'; frame-ancestors 'self'")
# The frame that runs one online source: its own scripts and eval, nothing else, and sandboxed even if opened alone.
RUNNER_POLICY = ("default-src 'none'; script-src 'self' 'unsafe-eval'; base-uri 'none'; form-action 'none'; "
                 "frame-ancestors 'self'; sandbox allow-scripts")
# Pictures of online sources, passed through: never anything that could run.
PICTURE_POLICY = "default-src 'none'; sandbox"
LARGEST = 150_000_000


def call(api: Any, name: str, values: Any) -> dict[str, Any]:
    """Run one method of the API and turn every problem into an answer."""
    method = getattr(api, name, None) if not name.startswith("_") else None
    if not inspect.ismethod(method) or not isinstance(values, dict):
        return {"ok": False, "error": "Unknown call"}
    try:
        inspect.signature(method).bind(**values)
    except TypeError:
        return {"ok": False, "error": "Wrong values for this call"}
    try:
        return {"ok": True, "data": method(**values)}
    except AppError as problem:
        return {"ok": False, "error": str(problem)}
    except Exception:
        log.exception("%s failed", name)
        return {"ok": False, "error": "Something went wrong. The log file in the data folder has the details."}


class Server:
    def __init__(self, api: Any, pages: Path, covers: Path, port: int = 0, key: str | None = None) -> None:
        """api also answers book_file(item_id, path), comic_page(item_id, number) and remote_picture(token)
        with (bytes, media type)."""
        from tempest_themes import data_dir

        self.key = key or secrets.token_urlsafe(24)
        self.themes = data_dir()
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def _path(self) -> str | None:
                """The part after the key, or None if the request does not come from the program itself."""
                hosts = (f"127.0.0.1:{outer.port}", f"localhost:{outer.port}")
                start = f"/{outer.key}/"
                path = self.path.split("?")[0]
                if self.headers.get("Host") not in hosts or not secrets.compare_digest(path[:len(start)].encode(), start.encode()):
                    return None
                return path[len(start):]

            def _send(self, data: bytes, kind: str, status: int = 200, keep: bool = False, policy: str = POLICY) -> None:
                self.send_response(status)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "max-age=31536000, immutable" if keep else "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("Content-Security-Policy", policy)
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self) -> None:
                path = self._path()
                # Font files of the themes have brackets in their names, like Inter[opsz,wght].ttf.
                path = path and path.replace("%5B", "[").replace("%5D", "]").replace("%2C", ",")
                parts = path.split("/") if path else []
                safe = path and all(part and not part.startswith(".") and not set(part) & set('\\:%') for part in parts)
                if len(parts) > 2 and parts[0] in ("book", "page") and path:
                    self._book(parts)
                    return
                if len(parts) == 2 and parts[0] == "remote" and parts[1].isalnum():
                    self._remote(parts[1])
                    return
                if parts and parts[0] == "covers":
                    root, rest = covers, parts[1:]
                elif len(parts) > 2 and parts[0] == "tt" and parts[1] in THEME_FILES:
                    root, rest = outer.themes, parts[1:]
                else:
                    root, rest = pages, parts
                file = root.joinpath(*rest) if safe and rest else None
                if file and file.suffix in TYPES and file.is_file():
                    runner = root is pages and rest[0] == "sources"
                    self._send(file.read_bytes(), TYPES[file.suffix], keep=root is covers or file.suffix in (".woff2", ".ttf"),
                               policy=RUNNER_POLICY if runner else POLICY)
                else:
                    self._send(b"Not found", "text/plain", 404)

            def _book(self, parts: list[str]) -> None:
                """book/<item>/<path inside the EPUB> or page/<item>/<number> of a comic."""
                try:
                    if parts[0] == "book":
                        inner = urllib.parse.unquote("/".join(parts[2:]))
                        data, kind = api.book_file(parts[1], inner)
                    else:
                        data, kind = api.comic_page(parts[1], int(parts[2]))
                except (KeyError, ValueError, AppError):
                    self._send(b"Not found", "text/plain", 404)
                    return
                except Exception:
                    log.exception("A part of a book could not be read")
                    self._send(b"Not found", "text/plain", 404)
                    return
                self._send(data, kind, keep=parts[0] == "page", policy=BOOK_POLICY)

            def _remote(self, token: str) -> None:
                """A picture of an online source (cover or page), fetched by the program for the page."""
                try:
                    data, kind = api.remote_picture(token)
                except (KeyError, AppError) as problem:
                    log.info("A picture of a source is missing: %s", problem if isinstance(problem, AppError) else "no picture")
                    self._send(b"Not found", "text/plain", 404)
                    return
                except Exception:
                    log.exception("A picture of a source could not be fetched")
                    self._send(b"Not found", "text/plain", 404)
                    return
                self.send_response(200)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "private, max-age=86400")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Content-Security-Policy", PICTURE_POLICY)
                self.end_headers()
                self.wfile.write(data)

            def do_POST(self) -> None:
                path = self._path()
                length = int(self.headers.get("Content-Length") or 0)
                # Calls come only from TempestRead's own page. A sandboxed frame (an online source) has another
                # origin ("null"), so it cannot call anything, even if it knows the address.
                origins = (f"http://127.0.0.1:{outer.port}", f"http://localhost:{outer.port}")
                if path is None or not path.startswith("api/") or length > LARGEST or self.headers.get("Origin") not in origins:
                    self.close_connection = True
                    self._send(b"Not found", "text/plain", 404)
                    return
                body = self.rfile.read(length)
                try:
                    values = json.loads(body or b"{}")
                except ValueError:
                    values = None
                reply = call(api, path[4:], values)
                self._send(json.dumps(reply, ensure_ascii=False).encode(), "application/json; charset=utf-8")

            def log_message(self, *args: object) -> None:
                pass

        class Quiet(ThreadingHTTPServer):
            daemon_threads = True
            # On Windows this would let another program take the port; elsewhere it only allows a quick restart on the same one.
            allow_reuse_address = sys.platform != "win32"

            def handle_error(self, request: Any, client_address: Any) -> None:
                log.debug("A connection ended early", exc_info=True)

        self._server = Quiet(("127.0.0.1", port), Handler)
        self.port = self._server.server_address[1]

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/{self.key}/index.html"

    def start(self) -> None:
        threading.Thread(target=self._server.serve_forever, daemon=True, name="server").start()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()
