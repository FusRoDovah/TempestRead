import pytest

from tempestread.core.errors import AppError
from tempestread.formats.comic import Comic
from tempestread.formats.epub import Epub
from tempestread.formats.names import group_key, natural, parse

from .conftest import PNG, make_cbz, make_epub


@pytest.mark.parametrize("name, series, volume, chapter", [
    ("That Time I Got Reincarnated as a Slime, Vol. 15", "That Time I Got Reincarnated as a Slime", 15, None),
    ("Re:ZERO -Starting Life in Another World-, Vol. 1", "Re:ZERO -Starting Life in Another World-", 1, None),
    ("Frieren v13", "Frieren", 13, None),
    ("[Group] Witch Hat Atelier - c068 (Digital)", "Witch Hat Atelier", None, 68),
    ("Witch Hat Atelier Vol. 12 Ch. 68.5", "Witch Hat Atelier", 12, 68.5),
    ("Mushoku Tensei Volume 03", "Mushoku Tensei", 3, None),
    ("Dune Messiah", "Dune Messiah", None, None),
    ("Blame! Master Edition", "Blame! Master Edition", None, None),
    ("Youjo Senki (2020) (Digital)", "Youjo Senki", None, None),
    ("Overlord Vol. 3 (Lightnovel)", "Overlord", 3, None),
    ("Overlord (Light Novel) Vol. 4", "Overlord", 4, None),
    ("Mushoku Tensei, Vol. 2 (LN) (Premium)", "Mushoku Tensei", 2, None),
    ("Solo Leveling (Webtoon) c012", "Solo Leveling", None, 12),
    ("Spy x Family (Manga)", "Spy x Family", None, None),
])
def test_parse(name, series, volume, chapter):
    found = parse(name)
    assert (found.series, found.volume, found.chapter) == (series, volume, chapter)


def test_trailing_numbers():
    assert parse("Frieren 013", trailing_is="chapter").chapter == 13
    assert parse("Frieren 013", trailing_is="volume").volume == 13
    assert parse("Frieren 013").volume is None
    assert parse("Chapter 5: The Calm").chapter == 5  # chapter names of online sources
    assert parse("Vol. 2: Spring").volume == 2


def test_group_key_ignores_case_and_punctuation():
    assert group_key("Re:ZERO -Starting Life-") == group_key("re zero starting life")
    assert group_key("Pokémon") == group_key("Pokemon")
    assert sorted(["p10", "p2", "P1"], key=natural) == ["P1", "p2", "p10"]


@pytest.mark.parametrize("epub3", [True, False])
def test_epub(tmp_path, epub3):
    book = Epub(make_epub(tmp_path / "b.epub", title="Slime, Vol. 2", series="Slime", index=2, epub3=epub3, rtl=True,
                          subjects=["Light Novel"]))
    info = book.info()
    assert info.title == "Slime, Vol. 2" and info.authors == ["Author"] and info.series == "Slime" and info.series_index == 2
    assert info.description == "A story." and info.cover == PNG and info.cover_type == "image/png" and info.rtl
    assert [c.href for c in book.chapters] == ["OEBPS/text/ch 1.xhtml", "OEBPS/text/ch 2.xhtml", "OEBPS/text/ch 3.xhtml"]
    toc = book.toc()
    assert [t.label for t in toc] == (["Chapter 1", "Chapter 2", "Chapter 3"] if epub3 else ["NCX 1", "NCX 2", "NCX 3"])
    assert toc[0].href == "OEBPS/text/ch 1.xhtml"
    assert book.media_type("OEBPS/text/ch 1.xhtml") == "application/xhtml+xml"
    with pytest.raises(KeyError):
        book.read("../etc/passwd")
    book.close()


def test_broken_epub(tmp_path):
    bad = tmp_path / "bad.epub"
    bad.write_bytes(b"not a zip")
    with pytest.raises(AppError):
        Epub(bad)


def test_comic_order_and_info(tmp_path):
    info = "<ComicInfo><Series>Witch Hat Atelier</Series><Number>68</Number><Volume>12</Volume><Manga>YesAndRightToLeft</Manga></ComicInfo>"
    comic = Comic(make_cbz(tmp_path / "c.cbz", pages=12, comicinfo=info))
    assert comic.pages[:3] == ["page1.png", "page2.png", "page3.png"] and len(comic.pages) == 12
    assert comic.page(0) == (PNG + b"\x01", "image/png")
    found = comic.info()
    assert (found.series, found.number, found.volume, found.rtl) == ("Witch Hat Atelier", 68, 12, True)
    with pytest.raises(KeyError):
        comic.page(12)
    comic.close()


def test_comic_folder(tmp_path):
    folder = tmp_path / "Ch 3"
    folder.mkdir()
    (folder / "10.jpg").write_bytes(b"\xff\xd8x")
    (folder / "2.jpg").write_bytes(b"\xff\xd8y")
    (folder / ".hidden.jpg").write_bytes(b"z")
    assert Comic(folder).pages == ["2.jpg", "10.jpg"]
    (tmp_path / "empty").mkdir()
    with pytest.raises(AppError):
        Comic(tmp_path / "empty")
