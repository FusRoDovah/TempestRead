import json
import zipfile

import pytest

from tempestread.api import Api
from tempestread.core.errors import AppError
from tempestread.services import backup

from .conftest import PNG, make_epub


def test_export_stage_and_restore(tmp_path):
    folder = tmp_path / "data"
    books = tmp_path / "books"
    books.mkdir()
    make_epub(books / "a.epub", title="Alpha")
    target = tmp_path / "out" / "backup"
    target.parent.mkdir()
    api = Api(folder, choose=lambda what: [str(target)])
    api.import_paths([str(books)])
    for _ in range(100):
        if not api.import_state()["running"]:
            break
        import time
        time.sleep(0.05)
    card = api.library()[0]
    api.set_series_cover(card["id"], __import__("base64").b64encode(PNG).decode())
    api.create_collection("Shelf", series_ids=[card["id"]])
    made = api.export_backup()
    assert made["path"].endswith("backup.zip") and made["items"] == 1
    with zipfile.ZipFile(made["path"]) as archive:
        names = archive.namelist()
        assert "library.db" in names and any(n.startswith("covers/series-") for n in names)
        assert json.loads(archive.read("manifest.json"))["app"] == "TempestRead"
        assert not any("keys" in n for n in names)

    # the library changes after the backup …
    api.delete_collection(api.collections()[0]["id"])
    api.remove_series(card["id"])
    assert api.library() == []
    # … and the backup comes back at the next start
    api._choose = lambda what: [made["path"]]
    staged = api.restore_backup()
    assert staged["items"] == 1 and api.backup_state()["waiting"]["series"] == 1
    api._close()
    again = Api(folder)
    try:
        assert again.backup_state()["restored"] and again.backup_state()["waiting"] is None
        assert [c["title"] for c in again.library()] == ["Alpha"]
        assert [c["name"] for c in again.collections()] == ["Shelf"]
        assert again.library()[0]["cover"].startswith("covers/series-")
        assert list((folder / "backups").glob("library-*-before-restore.db"))
    finally:
        again._close()


def test_bad_backups_are_refused(tmp_path):
    folder = tmp_path / "data"
    folder.mkdir()
    not_zip = tmp_path / "x.zip"
    not_zip.write_bytes(b"nope")
    with pytest.raises(AppError):
        backup.stage(not_zip, folder)
    other = tmp_path / "other.zip"
    with zipfile.ZipFile(other, "w") as archive:
        archive.writestr("manifest.json", json.dumps({"app": "Something"}))
        archive.writestr("library.db", b"")
    with pytest.raises(AppError, match="not a TempestRead backup"):
        backup.stage(other, folder)
    broken = tmp_path / "broken.zip"
    with zipfile.ZipFile(broken, "w") as archive:
        archive.writestr("manifest.json", json.dumps({"app": "TempestRead"}))
        archive.writestr("library.db", b"SQLite format 3\0" + b"\0" * 200)
        archive.writestr("covers/../../evil.png", PNG)
    with pytest.raises(AppError):
        backup.stage(broken, folder)
    assert backup.waiting(folder) is None and not (folder / "restore").exists()
    assert not (tmp_path / "evil.png").exists()


def test_cover_names_cannot_escape(tmp_path, db):
    covers = tmp_path / "covers"
    covers.mkdir()
    (covers / "good.png").write_bytes(PNG)
    made = backup.export(db, covers, tmp_path / "b.zip")
    with zipfile.ZipFile(made["path"], "a") as archive:
        archive.writestr("covers/../evil.png", PNG)
        archive.writestr("covers/sub/deeper.png", PNG)
        archive.writestr("covers/script.js", b"alert(1)")
    folder = tmp_path / "data2"
    folder.mkdir()
    backup.stage(tmp_path / "b.zip", folder)
    assert sorted(p.name for p in (folder / "restore" / "covers").iterdir()) == ["good.png"]
    assert not (folder / "restore" / "evil.png").exists() and not (folder / "evil.png").exists()
    backup.cancel(folder)
    assert backup.waiting(folder) is None
