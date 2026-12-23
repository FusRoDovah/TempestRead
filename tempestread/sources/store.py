"""Repositories and installed extensions, kept as files in a folder (as in TempestPlayer).

For each extension: <id>.json (the repository's entry), <id>.js (the script) and <id>.settings.json (what the user
chose, and what the script stored itself). The repositories are a list in repositories.json.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import tempfile
import threading
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from tempestread.core.errors import AppError
from tempestread.sources.fetch import Fetcher, Rules

log = logging.getLogger(__name__)
LARGEST_INDEX = 16_000_000
LARGEST_SCRIPT = 4_000_000
JAVASCRIPT = 1                # Mangayomi's numbers
MANGA, ANIME, NOVEL = 0, 1, 2
SUPPORTED = (MANGA, NOVEL)
KIND_NAMES = {MANGA: "manga", NOVEL: "novel"}


def item_type(entry: dict[str, Any]) -> int:
    if isinstance(entry.get("itemType"), int):
        return entry["itemType"]
    return MANGA if entry.get("isManga", True) else ANIME


def _source(entry: dict[str, Any]) -> str:
    """Where the script is: sourceCodeUrl, or (in newer repositories) pkgPath, relative to the repository."""
    return str(entry.get("sourceCodeUrl") or entry.get("pkgPath") or "")


def code_language(entry: dict[str, Any]) -> int | None:
    """Mangayomi's number for the script's language; newer repositories leave it out, then the file ending tells."""
    if isinstance(entry.get("sourceCodeLanguage"), int):
        return entry["sourceCodeLanguage"]
    ending = urllib.parse.urlsplit(_source(entry)).path.lower().rsplit(".", 1)[-1]
    return {"js": JAVASCRIPT, "dart": 0}.get(ending)


def _write(path: Path, data: bytes) -> None:
    """All or nothing: a half written file never replaces a good one."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temp = tempfile.mkstemp(dir=path.parent, prefix=".part-")
    try:
        with os.fdopen(handle, "wb") as out:
            out.write(data)
        os.replace(temp, path)
    except BaseException:
        Path(temp).unlink(missing_ok=True)
        raise


def _is_safe_address(url: str) -> bool:
    """Scripts must not be changed on their way here: https, or a server on this computer for developing."""
    parts = urllib.parse.urlsplit(url)
    return parts.scheme == "https" or (parts.scheme == "http" and (parts.hostname or "") in ("localhost", "127.0.0.1", "::1"))


class Store:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self._lock = threading.RLock()
        # Indexes and scripts come from addresses the user chose; they are not limited like the scripts' requests.
        self._fetcher = Fetcher(_Anywhere())

    # Repositories

    def repositories(self) -> list[str]:
        try:
            found = json.loads((self.folder / "repositories.json").read_text(encoding="utf-8"))
            return [r for r in found if isinstance(r, str)]
        except (OSError, ValueError):
            return []

    def add_repository(self, address: str) -> list[str]:
        address = str(address or "").strip()
        if not address:
            raise AppError("Enter the address of a repository (its index.json)")
        if not address.startswith(("https://", "http://")):
            path = Path(address.strip('"'))
            if not path.is_file():
                raise AppError("Repositories are https addresses or files on this computer")
            address = path.resolve().as_uri()
        elif not _is_safe_address(address):
            raise AppError("The address has to start with https://")
        self.index(address)  # it has to be a list of extensions
        with self._lock:
            found = self.repositories()
            if address not in found:
                found.append(address)
                _write(self.folder / "repositories.json", json.dumps(found, indent=2).encode())
        return found

    def remove_repository(self, address: str) -> list[str]:
        with self._lock:
            found = [r for r in self.repositories() if r != address]
            _write(self.folder / "repositories.json", json.dumps(found, indent=2).encode())
        return found

    def _download(self, address: str, largest: int) -> bytes:
        if address.startswith("file:"):
            path = Path(urllib.request.url2pathname(urllib.parse.urlsplit(address).path))
            try:
                if path.stat().st_size > largest:
                    raise AppError("The file is too large")
                return path.read_bytes()
            except OSError:
                raise AppError(f"The file could not be read: {path}") from None
        if not _is_safe_address(address):
            raise AppError("The address has to start with https://")
        status, _, _, data, _ = self._fetcher.raw("GET", address, {"User-Agent": "TempestRead"}, largest=largest)
        if status != 200:
            raise AppError(f"The download failed (the server answered {status})")
        if not data:
            raise AppError("The download is empty")
        return data

    def index(self, address: str) -> dict[str, Any]:
        """The extensions a repository offers that TempestRead can run, and how many it cannot."""
        try:
            document = json.loads(self._download(address, LARGEST_INDEX))
        except (ValueError, UnicodeDecodeError):
            raise AppError("This address has no list of extensions") from None
        if isinstance(document, dict) and _source(document):
            document = [document]
        if not isinstance(document, list):
            raise AppError("This address has no list of extensions")
        offered, unsupported = [], 0
        for entry in document:
            if not isinstance(entry, dict) or not str(entry.get("name", "")).strip():
                continue
            info = self._read_entry(entry, address)
            if code_language(entry) == JAVASCRIPT and item_type(entry) in SUPPORTED and info["code"] \
                    and self._may_load(info["code"], address):
                offered.append(info)
            else:
                unsupported += 1
        offered.sort(key=lambda e: (e["language"] != "all", e["language"], e["name"].lower()))
        return {"address": address, "extensions": offered, "unsupported": unsupported}

    @staticmethod
    def _may_load(code: str, index: str) -> bool:
        """A list from the internet may only name scripts on https; a list on this computer also local ones."""
        return _is_safe_address(code) or (index.startswith("file:") and code.startswith("file:"))

    @staticmethod
    def _read_entry(entry: dict[str, Any], index: str) -> dict[str, Any]:
        name = " ".join(str(entry.get("name", "")).split())
        language = str(entry.get("lang", ""))
        source = _source(entry)
        code = urllib.parse.urljoin(index, source) if source else ""
        raw_id = entry.get("id")
        # the id is part of file names, so it is a number or a hash, never text from the repository
        ident = str(int(raw_id)) if isinstance(raw_id, (int, float)) and int(raw_id) > 0 else \
            hashlib.sha1(f"{language}\n{name}\n{code}".encode()).hexdigest()[:16]
        return {"id": ident, "name": name, "language": language, "version": str(entry.get("version", "")),
                "website": str(entry.get("baseUrl", "")), "icon": str(entry.get("iconUrl", "")), "code": code,
                "kind": KIND_NAMES.get(item_type(entry), "other"), "adult": bool(entry.get("isNsfw")), "entry": entry}

    # Installed extensions

    def _path(self, ident: str, ending: str) -> Path:
        if not ident.isalnum():
            raise AppError("Unknown extension")
        return self.folder / f"{ident}{ending}"

    def installed(self) -> list[dict[str, Any]]:
        found = []
        for script in sorted(self.folder.glob("*.js")):
            ident = script.stem
            try:
                entry = json.loads(self._path(ident, ".json").read_text(encoding="utf-8"))
            except (OSError, ValueError, AppError):
                log.warning("Skipping a damaged extension: %s", script.name)
                continue
            info = self._read_entry(entry, entry.get("sourceCodeUrl", ""))
            info["id"] = ident
            found.append(info)
        found.sort(key=lambda e: e["name"].lower())
        return found

    def info(self, ident: str) -> dict[str, Any]:
        found = next((e for e in self.installed() if e["id"] == ident), None)
        if found is None:
            raise AppError("This extension is not installed")
        return found

    def install(self, address: str, ident: str) -> dict[str, Any]:
        """Install (or update) an extension that the repository at address offers."""
        offered = next((e for e in self.index(address)["extensions"] if e["id"] == ident), None)
        if offered is None:
            raise AppError("The repository does not offer this extension (any more)")
        code = self._download(offered["code"], LARGEST_SCRIPT)
        try:
            code.decode("utf-8")
        except UnicodeDecodeError:
            raise AppError("This is no script") from None
        expected = str(offered["entry"].get("sha256") or "").lower()
        if expected and hashlib.sha256(code).hexdigest() != expected:
            raise AppError("The script does not match the repository's checksum")
        entry = dict(offered["entry"], sourceCodeUrl=offered["code"])
        with self._lock:
            _write(self._path(offered["id"], ".js"), code)
            _write(self._path(offered["id"], ".json"), json.dumps(entry, indent=2, ensure_ascii=False).encode())
        return self.info(offered["id"])

    def remove(self, ident: str) -> None:
        with self._lock:
            for ending in (".js", ".json", ".settings.json"):
                self._path(ident, ending).unlink(missing_ok=True)

    def script(self, ident: str) -> str:
        try:
            return self._path(ident, ".js").read_text(encoding="utf-8")
        except OSError:
            raise AppError("This extension is not installed") from None

    def settings(self, ident: str) -> dict[str, Any]:
        try:
            found = json.loads(self._path(ident, ".settings.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            found = {}
        options = found.get("options") if isinstance(found.get("options"), dict) else {}
        stored = found.get("stored") if isinstance(found.get("stored"), dict) else {}
        return {"options": options, "stored": stored}

    def _save_settings(self, ident: str, settings: dict[str, Any]) -> None:
        data = json.dumps(settings, indent=2, ensure_ascii=False).encode()
        if len(data) > 2_000_000:
            raise AppError("The extension stored too much")
        _write(self._path(ident, ".settings.json"), data)

    def set_option(self, ident: str, key: str, value: Any) -> dict[str, Any]:
        self.info(ident)
        if not isinstance(key, str) or len(key) > 200:
            raise AppError("Unsupported setting")
        with self._lock:
            settings = self.settings(ident)
            settings["options"][key] = value
            self._save_settings(ident, settings)
        return settings

    def store_value(self, ident: str, key: str, value: str) -> None:
        """What a script keeps for itself (SharedPreferences.setString)."""
        if not isinstance(key, str) or not isinstance(value, str) or len(key) > 200:
            raise AppError("Unsupported value")
        with self._lock:
            settings = self.settings(ident)
            settings["stored"][key] = value
            self._save_settings(ident, settings)

    def rules(self, ident: str) -> Rules:
        info = self.info(ident)
        return Rules.for_source(info["website"], self.settings(ident)["options"].values())


class _Anywhere(Rules):
    """Repositories and scripts: any https address the user chose (checked by _is_safe_address before)."""

    def check(self, url: str) -> str:
        if not _is_safe_address(url):
            raise AppError("The address has to start with https://")
        return url

