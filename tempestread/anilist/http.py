"""Requests to services: one at a time per service, with pauses, and with problems the user can understand."""

from __future__ import annotations

import gzip
import json
import logging
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from tempestread.core.errors import AppError, OfflineError, RateLimited

log = logging.getLogger(__name__)
AGENT = "TempestRead/1.0"
TIMEOUT = 20
PATIENCE = 8  # seconds to wait for a service that limits requests, unless the caller has more time


class ServiceError(AppError):
    def __init__(self, service: str, status: int, text: str = "") -> None:
        super().__init__(f"{service} answered with an error ({status})" + (f": {text}" if text else ""))
        self.status = status


class Client:
    """Talks to one service. `interval` is the least time between two requests in seconds."""

    def __init__(self, service: str, interval: float) -> None:
        self.service = service
        self._interval = interval
        self._lock = threading.Lock()
        self._next = 0.0

    def fetch(self, url: str, *, params: dict[str, Any] | None = None, headers: dict[str, str] | None = None,
              body: Any = None, patience: float = PATIENCE, limit: int = 30_000_000) -> bytes:
        if params:
            url += "?" + urllib.parse.urlencode(params, doseq=True, safe="[],")
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(url, data, {
            "User-Agent": AGENT, "Accept-Encoding": "gzip", **({"Content-Type": "application/json"} if data else {}),
            **(headers or {})})
        waited = 0.0
        while True:
            with self._lock:
                pause = self._next - time.monotonic()
                if pause > patience - waited and pause > self._interval:
                    raise RateLimited(self.service, int(pause) + 1)
                if pause > 0:
                    time.sleep(pause)
                    waited += pause
                try:
                    return self._read(request, limit)
                except urllib.error.HTTPError as problem:
                    if problem.code != 429:
                        raise ServiceError(self.service, problem.code, self._reason(problem)) from None
                    self._next = time.monotonic() + self._pause(problem)
                except (urllib.error.URLError, OSError) as problem:
                    log.info("%s: %s", self.service, problem)
                    raise OfflineError(f"{self.service} could not be reached. Check your internet connection.") from None
                finally:
                    self._next = max(self._next, time.monotonic() + self._interval)

    @staticmethod
    def _read(request: urllib.request.Request, limit: int) -> bytes:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as reply:
            data = reply.read(limit + 1)
            if len(data) > limit:
                raise OSError("The answer is too large")
            return gzip.decompress(data) if reply.headers.get("Content-Encoding") == "gzip" else data

    @staticmethod
    def _pause(problem: urllib.error.HTTPError) -> float:
        try:
            return max(1.0, min(600.0, float(problem.headers.get("Retry-After", ""))))
        except ValueError:
            return 5.0

    @staticmethod
    def _reason(problem: urllib.error.HTTPError) -> str:
        """The explanation of the service, if it sent one."""
        try:
            data = json.loads(problem.read(20_000))
            if isinstance(data.get("errors"), list) and data["errors"]:
                first = data["errors"][0]
                return str(first.get("message") or first.get("detail") or first.get("title") or "")[:200]
            return str(data.get("status_message") or data.get("message") or "")[:200]
        except (ValueError, AttributeError, OSError):
            return ""

    def json(self, url: str, **options: Any) -> Any:
        try:
            return json.loads(self.fetch(url, **options))
        except ValueError:
            raise AppError(f"{self.service} sent an answer that cannot be read") from None
