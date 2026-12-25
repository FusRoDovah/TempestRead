"""Talks to the Discord app on this computer through its local pipe, as Discord's Rich Presence documentation describes.

Needs no login: Discord shows the activity for whoever is signed in there. While Discord is closed, it is tried again
now and then. Works like TempestPlayer's Infrastructure/Discord/DiscordIpc.cpp.
"""

from __future__ import annotations

import ctypes
import json
import logging
import os
import struct
import sys
import threading
import time
import uuid
from collections.abc import Callable
from typing import Any, Protocol

log = logging.getLogger(__name__)
HANDSHAKE, FRAME, CLOSE, PING, PONG = range(5)
PIPES = 10
LONGEST_FRAME = 64 * 1024
RETRY = 15.0
FEWEST_BETWEEN = 4.0   # seconds; Discord accepts about five changes in 20 seconds
LOOK = 1.0             # how often the pipe is looked at for messages, or for its end
ANSWER = 5.0           # how long Discord may take for the greeting


class Line(Protocol):
    """A connection to Discord."""
    def write(self, data: bytes) -> None: ...
    def read(self) -> bytes:
        """What has arrived, without waiting. OSError when the other side is gone."""
    def close(self) -> None: ...


class PipeLine:
    def __init__(self, path: str) -> None:
        import msvcrt
        self._file = open(path, "r+b", buffering=0)
        self._handle = ctypes.c_void_p(msvcrt.get_osfhandle(self._file.fileno()))
        self._peek = ctypes.WinDLL("kernel32", use_last_error=True).PeekNamedPipe

    def write(self, data: bytes) -> None:
        self._file.write(data)

    def read(self) -> bytes:
        waiting = ctypes.c_ulong(0)
        if not self._peek(self._handle, None, 0, None, ctypes.byref(waiting), None):
            raise OSError("Discord closed the connection")
        return self._file.read(waiting.value) if waiting.value else b""

    def close(self) -> None:
        self._file.close()


def open_line() -> Line | None:
    """The first Discord that answers (the normal, PTB and Canary versions each have a pipe), or None."""
    if sys.platform != "win32":
        return None
    for number in range(PIPES):
        try:
            return PipeLine(rf"\\.\pipe\discord-ipc-{number}")
        except OSError:
            continue
    return None


class Discord:
    """Everything that touches the pipe happens in one thread; the other methods only leave word for it."""

    def __init__(self, application_id: str, connect: Callable[[], Line | None] = open_line,
                 retry: float = RETRY, fewest_between: float = FEWEST_BETWEEN, look: float = LOOK) -> None:
        self._id = application_id
        self._connect = connect
        self._retry, self._between, self._look = retry, fewest_between, look
        self._wake = threading.Condition()
        self._activity: dict[str, Any] | None = None
        self._enabled = False
        self._thread: threading.Thread | None = None
        self.connected = False

    def set_enabled(self, enabled: bool) -> None:
        """While off nothing connects; switching off takes the activity away and closes the connection."""
        with self._wake:
            self._enabled = enabled
            if enabled and self._thread is None:
                self._thread = threading.Thread(target=self._run, daemon=True, name="discord")
                self._thread.start()
            self._wake.notify_all()

    def show(self, activity: dict[str, Any] | None) -> None:
        with self._wake:
            if activity != self._activity:
                self._activity = activity
                self._wake.notify_all()

    def close(self) -> None:
        self.set_enabled(False)
        thread = self._thread
        if thread:
            thread.join(2)

    # The thread

    def _run(self) -> None:
        while True:
            with self._wake:
                if not self._enabled:
                    self._thread = None
                    return
            line = None
            try:
                line = self._connect()
                if line:
                    self._talk(line)
            except (OSError, ValueError) as problem:
                log.info("Discord: %s", problem)
            except Exception:
                log.exception("Discord")
            finally:
                self.connected = False
                if line:
                    try:
                        line.close()
                    except OSError:
                        pass
            with self._wake:
                self._wake.wait_for(lambda: not self._enabled, self._retry)

    def _talk(self, line: Line) -> None:
        """One connection, until it ends or the user switches Discord off."""
        self._send(line, HANDSHAKE, {"v": 1, "client_id": self._id})
        greeted = time.monotonic()
        buffer = b""
        sent: dict[str, Any] | None = None   # Discord starts out showing nothing
        sent_at = float("-inf")
        while True:
            buffer = self._listen(line, buffer + line.read())
            now = time.monotonic()
            if not self.connected and now - greeted > ANSWER:
                raise OSError("no answer")
            with self._wake:
                enabled, activity = self._enabled, self._activity
            if not enabled:
                if sent is not None:
                    self._send_activity(line, None)
                return
            due = sent_at + self._between - now
            if self.connected and activity != sent and due <= 0:
                self._send_activity(line, activity)
                sent, sent_at = activity, now
            with self._wake:
                changed = self._activity != sent
                if self._enabled and self._activity == activity:
                    if not self.connected:
                        self._wake.wait(min(self._look, 0.1))
                    else:
                        self._wake.wait(min(self._look, max(due, 0.01)) if changed else self._look)
                elif self._enabled and due > 0:
                    self._wake.wait(min(self._look, due))

    def _listen(self, line: Line, buffer: bytes) -> bytes:
        while len(buffer) >= 8:
            code, length = struct.unpack("<II", buffer[:8])
            if length > LONGEST_FRAME:
                raise OSError("unexpected answer")
            if len(buffer) < 8 + length:
                break
            payload, buffer = buffer[8:8 + length], buffer[8 + length:]
            if code == PING:
                line.write(struct.pack("<II", PONG, length) + payload)
                continue
            message = json.loads(payload or b"{}")
            if not isinstance(message, dict):
                continue
            if code == CLOSE:
                raise OSError(f"ended the connection: {message.get('message')}")
            if code == FRAME and message.get("evt") == "READY":
                self.connected = True
                log.info("Connected to Discord")
            elif code == FRAME and message.get("evt") == "ERROR":
                log.warning("Discord refused: %s", (message.get("data") or {}).get("message"))
        return buffer

    def _send_activity(self, line: Line, activity: dict[str, Any] | None) -> None:
        arguments: dict[str, Any] = {"pid": os.getpid()}
        if activity:
            arguments["activity"] = activity
        self._send(line, FRAME, {"cmd": "SET_ACTIVITY", "args": arguments, "nonce": str(uuid.uuid4())})

    @staticmethod
    def _send(line: Line, code: int, message: dict[str, Any]) -> None:
        data = json.dumps(message).encode()
        line.write(struct.pack("<II", code, len(data)) + data)
