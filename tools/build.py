"""Builds the release: a folder with TempestRead.exe that needs no Python, packed as a ZIP file.

    .venv\\Scripts\\python tools\\build.py
"""

from __future__ import annotations

import re
import shutil
import sys
from importlib import metadata
from pathlib import Path

import PyInstaller.__main__

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tempestread import APP_NAME, __version__  # noqa: E402


def copy_licenses(folder: Path) -> None:
    """The licence texts of Python, of all packages and of the fonts that the program contains."""
    shutil.copytree(ROOT / "tempestread" / "ui" / "fonts" / "licenses", folder / "fonts")
    waiting = re.findall(r"^[\w.-]+", (ROOT / "requirements.txt").read_text(encoding="utf-8"), re.MULTILINE)
    done = set()
    for name in waiting:  # grows while it is walked through
        plain = re.sub(r"[-_.]+", "-", name).lower()
        if plain in done:
            continue
        done.add(plain)
        try:
            package = metadata.distribution(name)
        except metadata.PackageNotFoundError:
            continue  # only needed on other systems
        waiting += [re.match(r"[\w.-]+", entry)[0] for entry in package.requires or [] if "extra ==" not in entry]
        for file in package.files or []:
            named = any(re.match(r"(.*licen[sc]es?|copying|notice|authors)", part, re.IGNORECASE) for part in file.parts)
            if named and file.suffix not in (".py", ".pyc"):
                target = folder / name / "-".join(file.parts[1:] or file.parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(file.locate(), target)
    texts = [file for file in Path(sys.base_prefix).glob("LICENSE*") if file.is_file()]
    shutil.copy2(texts[0], folder / "Python.txt")


def main() -> None:
    dist, build, ui = ROOT / "dist", ROOT / "build", ROOT / "tempestread" / "ui"
    build.mkdir(exist_ok=True)
    start = build / "start.py"
    start.write_text("from tempestread.app import main\n\nmain()\n", encoding="utf-8")
    PyInstaller.__main__.run([
        str(start), "--name", APP_NAME, "--windowed", "--noconfirm", "--clean", "--paths", str(ROOT),
        "--icon", str(ui / "icon.ico"), "--add-data", f"{ui};tempestread/ui", "--collect-submodules", "tempestread",
        "--collect-data", "tempest_themes", "--collect-data", "pypdfium2", "--collect-all", "pypdfium2_raw", "--exclude-module", "tkinter", "--exclude-module", "pytest",
        "--distpath", str(dist), "--workpath", str(build), "--specpath", str(build)])
    folder = dist / APP_NAME
    copy_licenses(folder / "licenses")
    for name in ("LICENSE", "README.md"):
        shutil.copy2(ROOT / name, folder / name)
    target = dist / f"{APP_NAME}-{__version__}-windows-x64"
    shutil.make_archive(str(target), "zip", dist, APP_NAME)
    print(f"{target}.zip: {target.with_name(target.name + '.zip').stat().st_size / 1e6:.0f} MB")


if __name__ == "__main__":
    main()
