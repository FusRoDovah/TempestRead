"""Receives the access token after the user allowed the access in the browser.

AniList puts the token behind the # of the address, which browsers do not send. The page served here
reads it and passes it on. The server runs only while a login is open, and only on this computer.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from tempestread.core.errors import AppError

log = logging.getLogger(__name__)
PORT = 48127
# TempestTrack's registration at AniList, shared by TempestRead, with the address below. This is public. The secret that belongs to it
# is not needed for this kind of login and must never be part of the program.
CLIENT_ID = "60871"
OPEN_FOR = 600
_PAGE = """<!DOCTYPE html><html lang="en"><meta charset="utf-8"><title>TempestRead</title>
<style>body{background:#080F11;color:#DCE4E5;font:18px sans-serif;display:grid;place-items:center;height:90vh}</style>
<p id="text">Connecting…</p><script>
const token = new URLSearchParams(location.hash.slice(1)).get('access_token');
history.replaceState(null, '', location.pathname);
const say = (text) => { document.getElementById('text').textContent = text; };
if (!token) say('AniList sent no access. Please try again in TempestRead.');
else fetch('/token', { method: 'POST', body: token, headers: { 'X-TempestRead': '1' } })
  .then(async (reply) => say(await reply.text()))
  .catch(() => say('TempestRead is not waiting any more. Please try again there.'));
</script></html>"""


class Login:
    def __init__(self, connect: Callable[[str], str], port: int = PORT) -> None:
        self._connect = connect
        self._port = port
        self._server: ThreadingHTTPServer | None = None
        self._timer: threading.Timer | None = None
        self._lock = threading.Lock()
        self._user: str | None = None
        self._error: str | None = None

    @property
    def address(self) -> str:
        return f"http://localhost:{self._port}/anilist"

    def state(self) -> dict[str, object]:
        return {"waiting": self._server is not None, "user": self._user, "error": self._error}

    def start(self) -> None:
        self.cancel()
        self._user = self._error = None
        login = self

        class Handler(BaseHTTPRequestHandler):
            def _own(self) -> bool:
                """Refuse requests that another website makes."""
                return self.headers.get("Host") in (f"localhost:{login._port}", f"127.0.0.1:{login._port}")

            def _answer(self, text: str, kind: str = "text/plain", status: int = 200) -> None:
                data = text.encode()
                self.send_response(status)
                self.send_header("Content-Type", f"{kind}; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("Referrer-Policy", "no-referrer")
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self) -> None:
                if self._own() and self.path.split("?")[0] == "/anilist":
                    self._answer(_PAGE, "text/html")
                else:
                    self._answer("Not found", status=404)

            def do_POST(self) -> None:
                # Other websites cannot send this header without a permission that is never given.
                length = int(self.headers.get("Content-Length") or 0)
                if not self._own() or self.path != "/token" or self.headers.get("X-TempestRead") != "1" or length > 10_000:
                    self._answer("Not allowed", status=403)
                    return
                try:
                    login._user = login._connect(self.rfile.read(length).decode("ascii", "replace"))
                    self._answer(f"Connected as {login._user}. You can close this tab and go back to TempestRead.")
                except AppError as problem:
                    login._error = str(problem)
                    self._answer(f"That did not work: {problem}")
                threading.Thread(target=login.cancel, daemon=True).start()

            def log_message(self, *args: object) -> None:
                pass

        try:
            server = ThreadingHTTPServer(("127.0.0.1", self._port), Handler)
        except OSError:
            raise AppError(f"Port {self._port} is used by another program, so the login cannot come back") from None
        server.daemon_threads = True
        with self._lock:
            self._server = server
            self._timer = threading.Timer(OPEN_FOR, self.cancel)
            self._timer.daemon = True
            self._timer.start()
        threading.Thread(target=server.serve_forever, daemon=True, name="login").start()

    def cancel(self) -> None:
        with self._lock:
            server, self._server = self._server, None
            if self._timer:
                self._timer.cancel()
        if server:
            server.shutdown()
            server.server_close()
