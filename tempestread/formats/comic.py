"""Comics and manga: CBZ/ZIP archives, CBR/CB7 archives and folders of pictures, with ComicInfo.xml where there is one.

RAR and 7z archives are unpacked into a temporary folder with the tar of Windows (bsdtar, which reads both), or with
7-Zip if that is installed. bsdtar refuses absolute paths and ".." in archives by default.
"""

from __future__ import annotations

import os
import posixpath
import shutil
import subprocess
import tempfile
import threading
import time
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from tempestread.core.errors import AppError
from tempestread.core.paths import ANDROID
from tempestread.formats.names import natural

PICTURES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".gif": "image/gif",
            ".webp": "image/webp", ".avif": "image/avif", ".bmp": "image/bmp"}
LARGEST_PAGE = 80_000_000
UNPACKED = {".cbr", ".rar", ".cb7", ".7z"}
TEMP_PREFIX = "tempestread-unpacked-"


@dataclass
class ComicInfo:
    """The parts of ComicInfo.xml (the format of ComicRack, used by most tools) that TempestRead uses."""
    series: str = ""
    title: str = ""
    number: float | None = None
    volume: float | None = None
    writer: str = ""
    summary: str = ""
    publisher: str = ""
    language: str = ""
    rtl: bool | None = None
    genres: list[str] = field(default_factory=list)


def picture_type(name: str) -> str | None:
    return PICTURES.get(posixpath.splitext(name)[1].lower())


def _hidden(name: str) -> bool:
    return any(part.startswith(".") or part == "__MACOSX" for part in name.replace("\\", "/").split("/"))


def unpacker() -> list[str] | None:
    """The command that unpacks RAR and 7z archives, without the archive and target."""
    tar = Path(os.environ.get("SystemRoot") or r"C:\Windows") / "System32" / "tar.exe"
    if tar.is_file():
        return [str(tar), "-x", "-f"]
    seven = shutil.which("7z") or next((str(p) for p in (Path(os.environ.get("ProgramFiles", "")) / "7-Zip" / "7z.exe",)
                                       if p.is_file()), None)
    return [seven, "x", "-y", "-bd"] if seven else None


def unpack(path: Path) -> Path:
    """Unpack an archive into a new temporary folder and return the folder."""
    if ANDROID:
        raise AppError("RAR and 7z archives cannot be read on Android. Convert them to CBZ")
    command = unpacker()
    if command is None:
        raise AppError("RAR and 7z archives need the tar of Windows 10 or newer, or 7-Zip")
    target = Path(tempfile.mkdtemp(prefix=TEMP_PREFIX))
    if command[1] == "-x":
        command = command + [str(path), "-C", str(target)]
    else:
        command = command + [f"-o{target}", str(path)]
    try:
        done = subprocess.run(command, capture_output=True, timeout=600,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired) as problem:
        shutil.rmtree(target, ignore_errors=True)
        raise AppError(f"{path.name} cannot be unpacked ({problem})") from None
    if done.returncode != 0 and not any(target.iterdir()):
        shutil.rmtree(target, ignore_errors=True)
        message = done.stderr.decode("utf-8", "replace").strip().splitlines()
        raise AppError(f"{path.name} cannot be unpacked ({message[-1] if message else done.returncode})")
    return target


def clear_leftovers(older_than: float = 3600) -> None:
    """Remove unpacked archives that a previous run left behind (for example after a crash)."""
    for folder in Path(tempfile.gettempdir()).glob(TEMP_PREFIX + "*"):
        try:
            if time.time() - folder.stat().st_mtime > older_than:
                shutil.rmtree(folder, ignore_errors=True)
        except OSError:
            pass


class Comic:
    """The pages of one archive or folder, in reading order. Safe to use from several threads."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.Lock()
        self._zip: zipfile.ZipFile | None = None
        self._info_xml: bytes | None = None
        self._unpacked: Path | None = None
        self._folder = path
        try:
            if path.is_file() and path.suffix.lower() in UNPACKED:
                self._unpacked = self._folder = unpack(path)
            if self._folder.is_dir():
                folder = self._folder
                files = [file for file in folder.rglob("*") if file.is_file() and not _hidden(str(file.relative_to(folder)))]
                self.pages = sorted((str(file.relative_to(folder)).replace("\\", "/") for file in files
                                     if picture_type(file.name)), key=natural)
                info = next((file for file in files if file.name.lower() == "comicinfo.xml"), None)
                self._info_xml = info.read_bytes() if info and info.stat().st_size < 1_000_000 else None
            else:
                self._zip = zipfile.ZipFile(path)
                names = [i.filename for i in self._zip.infolist() if not i.is_dir() and not _hidden(i.filename)]
                self.pages = sorted((name for name in names if picture_type(name)), key=natural)
                info_name = next((name for name in names if posixpath.basename(name).lower() == "comicinfo.xml"), None)
                if info_name and self._zip.getinfo(info_name).file_size < 1_000_000:
                    self._info_xml = self._zip.read(info_name)
        except (zipfile.BadZipFile, OSError) as problem:
            self.close()
            raise AppError(f"{path.name} cannot be read ({problem})") from None
        if not self.pages:
            self.close()
            raise AppError(f"{path.name} contains no pictures")

    def page(self, number: int) -> tuple[bytes, str]:
        if not 0 <= number < len(self.pages):
            raise KeyError(number)
        name = self.pages[number]
        kind = picture_type(name) or "application/octet-stream"
        if self._zip is None:
            file = self._folder / name
            if file.stat().st_size > LARGEST_PAGE:
                raise AppError("This page is too large")
            return file.read_bytes(), kind
        with self._lock:
            info = self._zip.getinfo(name)
            if info.file_size > LARGEST_PAGE:
                raise AppError("This page is too large")
            return self._zip.read(info), kind

    def info(self) -> ComicInfo:
        found = ComicInfo()
        if not self._info_xml:
            return found
        try:
            root = ET.fromstring(self._info_xml)
        except ET.ParseError:
            return found

        def text(tag: str) -> str:
            element = root.find(tag)
            return " ".join((element.text or "").split()) if element is not None else ""
        found.series, found.title, found.writer = text("Series"), text("Title"), text("Writer")
        found.summary, found.publisher, found.language = text("Summary"), text("Publisher"), text("LanguageISO")
        found.number, found.volume = _float(text("Number")), _float(text("Volume"))
        found.genres = [g.strip() for g in (text("Genre") + "," + text("Tags")).split(",") if g.strip()]
        manga = text("Manga").lower()
        found.rtl = True if manga == "yesandrighttoleft" else None
        return found

    def close(self) -> None:
        with self._lock:
            if self._zip:
                self._zip.close()
            if self._unpacked:
                shutil.rmtree(self._unpacked, ignore_errors=True)
                self._unpacked = None


def _float(text: str) -> float | None:
    try:
        value = float(text)
    except ValueError:
        return None
    if value < 0:
        return None
    return int(value) if value.is_integer() else value
