"""Keeps two copies from working with the same folders."""

from __future__ import annotations

import ctypes
import threading
from collections.abc import Callable

from tempestread import APP_NAME

_ALREADY_EXISTS = 183
_ANYONE = -1
_FOREVER = 0xFFFFFFFF
_kernel = ctypes.WinDLL("kernel32", use_last_error=True)
_kernel.CreateMutexW.restype = ctypes.c_void_p
_kernel.CreateEventW.restype = ctypes.c_void_p
_handle = None


def acquire() -> bool:
    """False if another copy runs already."""
    global _handle
    _handle = _kernel.CreateMutexW(None, False, f"Local\\{APP_NAME}")
    return ctypes.get_last_error() != _ALREADY_EXISTS


def release() -> None:
    global _handle
    if _handle:
        _kernel.CloseHandle(ctypes.c_void_p(_handle))
        _handle = None


def _signal() -> ctypes.c_void_p:
    return ctypes.c_void_p(_kernel.CreateEventW(None, False, False, f"Local\\{APP_NAME}-show"))


def bring_to_front() -> None:
    """Ask the other copy to show its window, and allow it to come to the front."""
    ctypes.windll.user32.AllowSetForegroundWindow(_ANYONE)
    _kernel.SetEvent(_signal())


def on_call(show: Callable[[], None]) -> None:
    """Run `show` whenever another copy was started."""
    signal = _signal()

    def wait() -> None:
        while _kernel.WaitForSingleObject(signal, _FOREVER) == 0:
            show()
    threading.Thread(target=wait, daemon=True, name="second start").start()
