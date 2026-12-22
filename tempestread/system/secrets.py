"""Keys and access tokens, encrypted by Windows for the current user. They are never part of a backup."""

from __future__ import annotations

import base64
import ctypes
import json
import logging
import os
import threading
from ctypes import wintypes
from pathlib import Path

log = logging.getLogger(__name__)


class _Blob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_char))]


def _crypt(name: str, data: bytes) -> bytes:
    source = _Blob(len(data), ctypes.create_string_buffer(data, len(data)))
    result = _Blob()
    call = getattr(ctypes.windll.crypt32, name)
    if not call(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(result)):  # 1: never show a window
        raise OSError("Windows could not process the stored keys")
    try:
        return ctypes.string_at(result.data, result.size)
    finally:
        ctypes.windll.kernel32.LocalFree(result.data)


class Secrets:
    def __init__(self, file: Path) -> None:
        self._file = file
        self._lock = threading.Lock()
        self._values: dict[str, str] = {}
        if file.exists():
            try:
                self._values = json.loads(_crypt("CryptUnprotectData", base64.b64decode(file.read_bytes())))
            except (OSError, ValueError):
                log.warning("The stored keys cannot be read, probably because they come from another computer")

    def get(self, name: str) -> str | None:
        return self._values.get(name)

    def set(self, name: str, value: str | None) -> None:
        with self._lock:
            values = {**self._values, name: value} if value else {k: v for k, v in self._values.items() if k != name}
            staged = self._file.with_suffix(".tmp")
            staged.write_bytes(base64.b64encode(_crypt("CryptProtectData", json.dumps(values).encode())))
            os.replace(staged, self._file)
            self._values = values
