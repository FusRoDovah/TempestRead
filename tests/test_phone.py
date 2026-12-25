"""What the Android app adds to the shared parts: own copies of files, another cipher, the device's screen."""

import pytest

from tempestread.core.errors import AppError
from tempestread.services.library import Library
from tempestread.sources.service import _comic_info
from tempestread.system.secrets import Secrets

from .conftest import make_cbz, make_epub


class FakeDevice:
    cipher = (lambda data: data[::-1], lambda data: data[::-1])

    def __init__(self):
        self.screens, self.restarts = [], 0

    def screen(self, reading, background):
        self.screens.append((reading, background))

    def restart(self):
        self.restarts += 1

    def deliver(self, file):
        return file.name


def test_only_own_copies_are_deleted(db, tmp_path):
    own, foreign = tmp_path / "Books", tmp_path / "elsewhere"
    (own / "Set" / "Deep").mkdir(parents=True)
    foreign.mkdir()
    mine, theirs = make_epub(own / "Set" / "Deep" / "a.epub", title="A"), make_epub(foreign / "b.epub", title="B")
    library = Library(db, tmp_path / "covers", owned=own)
    library.import_paths([str(mine), str(theirs)])
    for card in library.library():
        library.remove_series(card["id"])
    assert theirs.exists() and not mine.exists()
    assert not (own / "Set" / "Deep").exists() and own.exists()
    library.files.close()


def test_a_path_that_leaves_the_folder_is_not_deleted(db, tmp_path):
    own = tmp_path / "Books"
    own.mkdir()
    outside = tmp_path / "keep.txt"
    outside.write_text("x")
    library = Library(db, tmp_path / "covers", owned=own)
    library._delete_owned(own / ".." / "keep.txt")
    library._delete_owned(own)
    assert outside.exists() and own.exists()


def test_unused_copies_are_dropped(db, tmp_path):
    own = tmp_path / "Books"
    (own / "Set").mkdir(parents=True)
    good = make_cbz(own / "Set" / "Rain c001.cbz")
    bad = own / "Set" / "broken.epub"
    bad.write_bytes(b"no zip")
    library = Library(db, tmp_path / "covers", owned=own)
    library.import_paths([str(own / "Set")])
    library.drop_unused([str(own / "Set")])
    assert good.exists() and not bad.exists()
    library.files.close()


def test_without_own_folder_nothing_is_deleted(library, tmp_path):
    book = make_epub(tmp_path / "a.epub")
    bad = tmp_path / "bad.epub"
    bad.write_bytes(b"no zip")
    library.import_paths([str(book), str(bad)])
    library.drop_unused([str(book), str(bad)])
    library.remove_series(library.library()[0]["id"])
    assert book.exists() and bad.exists()


def test_secrets_with_another_cipher(tmp_path):
    file = tmp_path / "keys.dat"
    Secrets(file, FakeDevice.cipher).set("anilist", "token")
    assert Secrets(file, FakeDevice.cipher).get("anilist") == "token"
    assert b"token" not in file.read_bytes()

    def refuse(data):
        raise OSError("no key")
    assert not Secrets(file, (refuse, refuse)).get("anilist")  # another phone: sign in again


def test_device(tmp_path):
    from tempestread.api import Api
    from tempestread.services.watch import Watch

    device = FakeDevice()
    api = Api(tmp_path / "data", open_url=lambda url: None, watch=Watch(tmp_path / "none"), device=device, books=tmp_path / "Books")
    try:
        assert api.app()["platform"] == "android"
        api.device_screen(True, "#080F11")
        assert device.screens == [(True, "#080F11")]
        with pytest.raises(AppError):
            api.device_screen(True, "red; x")
        with pytest.raises(AppError):
            api.open_backups()
        assert api._download_folder() == tmp_path / "Books" / "Saved"
        api.restart()
        assert device.restarts == 1
    finally:
        api.close() if hasattr(api, "close") else None


@pytest.mark.parametrize(("source", "genres", "expected"), [
    ("Webtoons", ["Fantasy"], "Fantasy, Webtoon"), ("Webtoons", ["webtoon"], "webtoon"), ("Weeb Central", ["Drama"], "Drama")])
def test_chapters_of_webtoon_sources_are_marked(source, genres, expected):
    job = {"series": "S", "chapter": "1", "series_info": {"genre": genres}, "source_name": source, "pages": []}
    assert f"<Genre>{expected}</Genre>" in _comic_info(job, 1, None)
