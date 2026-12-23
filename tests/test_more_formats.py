import subprocess
import tempfile
from pathlib import Path

import pytest

from tempestread.formats import comic as comic_format
from tempestread.formats.comic import Comic
from tempestread.formats.pdf import Pdf, png
from tempestread.services.library import candidates

from .conftest import PNG, make_pdf


def make_cb7(path, folder):
    folder.mkdir()
    for n in (2, 10, 1):
        (folder / f"page{n}.png").write_bytes(PNG + bytes([n]))
    (folder / "ComicInfo.xml").write_text("<ComicInfo><Series>Storm Riders</Series><Number>4</Number></ComicInfo>")
    command = comic_format.unpacker()
    tar = command[0] if command and command[1] == "-x" else None
    if not tar:
        pytest.skip("no bsdtar to write 7z")
    subprocess.run([tar, "-a", "--format", "7zip", "-cf", str(path), "-C", str(folder), "."], check=True)
    return path


def test_seven_zip_comic(tmp_path):
    archive = make_cb7(tmp_path / "Storm Riders 004.cb7", tmp_path / "pages")
    comic = Comic(archive)
    unpacked = comic._unpacked
    assert unpacked and unpacked.is_dir()
    assert comic.pages == ["page1.png", "page2.png", "page10.png"]
    assert comic.page(2) == (PNG + bytes([10]), "image/png")
    assert comic.info().series == "Storm Riders"
    comic.close()
    assert not unpacked.exists()


def test_seven_zip_in_library(library, tmp_path):
    archive = make_cb7(tmp_path / "Storm Riders 004.cb7", tmp_path / "pages")
    unpacked = lambda: set(Path(tempfile.gettempdir()).glob(comic_format.TEMP_PREFIX + "*"))  # noqa: E731
    before = unpacked()
    result = library.import_paths([str(archive)])
    assert not result.failed
    card = library.library()[0]
    assert card["title"] == "Storm Riders" and card["kind"] == "manga"
    item = library.series(card["id"])["items"][0]
    assert item["format"] == "cb7" and item["chapter"] == 4
    assert unpacked() <= before  # the archive was closed and its folder removed after the import


def test_broken_archive(tmp_path):
    bad = tmp_path / "bad.cbr"
    bad.write_bytes(b"not a rar file at all")
    with pytest.raises(Exception):
        Comic(bad)


def test_folders_skip_plain_rar_and_7z(tmp_path):
    for name in ("a.cbr", "b.rar", "c.7z", "d.pdf", "e.cb7"):
        (tmp_path / name).write_bytes(b"x")
    assert sorted(p.name for p in candidates([str(tmp_path)])) == ["a.cbr", "d.pdf", "e.cb7"]
    assert [p.name for p in candidates([str(tmp_path / "b.rar")])] == ["b.rar"]


def test_png_writer():
    data = png(2, 2, 6, memoryview(bytes(range(12))))
    assert data.startswith(b"\x89PNG\r\n\x1a\n") and b"IHDR" in data and data.endswith(b"IEND\xaeB`\x82")


def test_pdf(tmp_path):
    book = Pdf(make_pdf(tmp_path / "Storm Guide.pdf", pages=4))
    assert len(book.pages) == 4
    data, kind = book.page(1, height=200)
    assert kind == "image/png" and data.startswith(b"\x89PNG")
    assert book.page(1, height=200)[0] is data  # cached
    with pytest.raises(KeyError):
        book.page(4)
    book.close()


def test_pdf_in_library(library, tmp_path):
    make_pdf(tmp_path / "Storm Guide Vol. 1.pdf")
    make_pdf(tmp_path / "Storm Guide Vol. 2.pdf", pages=5)
    result = library.import_paths([str(tmp_path)])
    assert not result.failed and len(result.added) == 2
    card = library.library()[0]
    assert card["title"] == "Storm Guide" and card["kind"] == "book"
    items = library.series(card["id"])["items"]
    assert [(i["format"], i["volume"], i["pages"]) for i in items] == [("pdf", 1, 3), ("pdf", 2, 5)]


def test_broken_pdf(tmp_path):
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"%PDF-1.4 nothing")
    with pytest.raises(Exception, match="cannot be read"):
        Pdf(bad)


def test_pdf_text_and_search(tmp_path):
    from .conftest import make_text_pdf

    book = Pdf(make_text_pdf(tmp_path / "t.pdf"))
    assert book.text(1).strip() == "Lightning talks to the ground."
    hits = book.search("THE")
    assert [h["page"] for h in hits] == [0, 0, 1]  # "gather" has it too
    first = hits[1]
    assert first["match"] == "the" and first["before"].endswith("gather over ") and first["after"].startswith(" sea")
    x, y, w, h = first["boxes"][0]
    assert 0 < x < 1 and 0.2 < y < 0.45 and 0 < w < 0.2 and 0 < h < 0.1  # text sits 100pt from the top of 300
    assert book.search("x") == [] and book.search("nowhere") == []
    with pytest.raises(KeyError):
        book.text(5)
    book.close()
