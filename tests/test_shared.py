import json
import shutil

from tempestread.core.errors import AppError
from tempestread.services.shared import utc

from .conftest import make_cbz, make_epub
from .test_follows import CHAPTERS


def make_api(tmp_path):
    from tempestread.api import Api
    from tempestread.services.watch import Watch

    return Api(tmp_path / "data", open_url=lambda url: None, watch=Watch(tmp_path / "no-watch"))


def test_utc():
    assert utc(None) == "" and utc("not a time") == ""
    assert utc("2026-12-23T10:00:00+01:00") == "2026-12-23T09:00:00Z"
    assert utc("2026-12-23T10:00:00").endswith("Z")


def test_shared_with_home(tmp_path, shared_themes):
    api = make_api(tmp_path)
    try:
        books = tmp_path / "books"
        books.mkdir()
        make_epub(books / "Storm v1.epub", title="Storm Vol. 1", series="Storm", index=1, publisher="Yen Press")
        make_epub(books / "Storm v2.epub", title="Storm Vol. 2", series="Storm", index=2, publisher="Yen Press")
        make_cbz(books / "Lonely.cbz")
        api._library.import_paths([str(books)])
        cards = {c["title"]: c for c in api._library.library()}
        second = next(i for i in cards["Storm"]["items"] if i["volume"] == 2)
        api._library.save_progress(second["id"], {"chapter": 1}, 0.5)
        api._sources.store.info = lambda ident: {"id": ident, "name": "Fake Storms", "kind": "manga"}
        follow = api.follow_title("1", "/t/storm", {"name": "Storm Lord"})
        api.follow_checked(follow["id"], CHAPTERS)

        assert api._shared.write() is True
        file = shared_themes / "activity" / "tempestread.json"
        data = json.loads(file.read_text(encoding="utf-8"))
        assert data["activityFile"] == 1 and data["app"] == "tempestread" and data["updatedAt"].endswith("Z")
        by_title = {i["title"]: i for i in data["items"]}
        storm = by_title["Storm"]
        assert storm["kind"] == "book" and storm["subtitle"] == "Volume 2 · Light novel"
        assert storm["path"].endswith("Storm v2.epub") and storm["progress"] == 0.5 and storm["at"].endswith("Z")
        assert by_title["Storm Lord"]["subtitle"] == f"{len(CHAPTERS)} new chapters · up to Chapter {len(CHAPTERS)}" and "path" not in by_title["Storm Lord"]
        assert "Lonely" not in by_title  # never opened

        # TempestHome's own reader takes every item
        from importlib.util import find_spec
        if find_spec("tempesthome"):
            from tempesthome.services import activity
            assert len(activity.read(file.parent, "tempestread")["items"]) == 2

        assert api._shared.write() is False  # nothing changed
        api.set_setting("home_share", False)
        assert not file.exists()
        assert api._shared.write() is False
    finally:
        api._close()


def test_open_given_files(tmp_path):
    api = make_api(tmp_path)
    try:
        assert api.take_open() is None
        book = make_epub(tmp_path / "Given.epub", title="Given")
        api._ask_open(str(book))
        first = api.take_open()
        assert "item" in first and api._library.item(first["item"])["title"] == "Given"
        # the same file again, and a copy of it elsewhere, open the same book
        copy = tmp_path / "copy"
        copy.mkdir()
        shutil.copy(book, copy / "Given.epub")
        api._ask_open(str(book).upper())
        api._ask_open(str(copy / "Given.epub"))
        assert api.take_open() == first and api.take_open() == first
        assert len(api._library.library()) == 1

        (tmp_path / "notes.docx").write_bytes(b"x")
        api._ask_open(str(tmp_path / "notes.docx"))
        api._ask_open(str(tmp_path / "gone.epub"))
        assert "could not be opened" in api.take_open()["error"]
        assert "was not found" in api.take_open()["error"]
        assert api.take_open() is None
        try:
            api._open_file(str(tmp_path / "gone.epub"))
        except AppError:
            pass
        else:
            raise AssertionError("a missing file must not open")
    finally:
        api._close()
