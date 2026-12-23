import pytest

from tempestread.core.errors import AppError

from .conftest import make_cbz, make_epub


def test_light_novel_volumes_become_one_series(library, tmp_path):
    folder = tmp_path / "books"
    folder.mkdir()
    for n in (1, 2, 3):
        make_epub(folder / f"slime{n}.epub", title=f"That Time I Got Reincarnated as a Slime, Vol. {n}", publisher="Yen On")
    make_epub(folder / "dune.epub", title="Dune Messiah", author="Frank Herbert")
    result = library.import_paths([str(folder)])
    assert len(result.added) == 4 and len(result.series) == 2 and not result.failed
    cards = {c["title"]: c for c in library.library()}
    slime = cards["That Time I Got Reincarnated as a Slime"]
    assert slime["kind"] == "lightnovel" and slime["count"] == 3
    assert [i["volume"] for i in slime["items"]] == [1, 2, 3]
    assert slime["cover"].startswith("covers/")
    assert cards["Dune Messiah"]["kind"] == "book" and cards["Dune Messiah"]["count"] == 1


def test_series_metadata_wins_and_later_imports_join(library, tmp_path):
    make_epub(tmp_path / "a.epub", title="The Rising of the Shield Hero", series="Shield Hero", index=1, subjects=["Light Novel"])
    library.import_paths([str(tmp_path / "a.epub")])
    make_epub(tmp_path / "b.epub", title="Another subtitle", series="shield hero", index=2)
    result = library.import_paths([str(tmp_path / "b.epub")])
    assert not result.series
    (card,) = library.library()
    assert card["count"] == 2 and card["kind"] == "lightnovel"


def test_labels_do_not_split_series(library, tmp_path):
    make_epub(tmp_path / "a.epub", title="Overlord, Vol. 1", subjects=["Light Novel"])
    make_epub(tmp_path / "b.epub", title="Overlord Vol. 2 (Lightnovel)", subjects=["Light Novel"])
    make_epub(tmp_path / "c.epub", title="Something", series="Overlord (Light Novel)", index=3, subjects=["Light Novel"])
    library.import_paths([str(tmp_path)])
    (card,) = library.library()
    assert card["title"] == "Overlord" and [i["volume"] for i in card["items"]] == [1, 2, 3]


def test_duplicates_and_known_files(library, tmp_path):
    make_epub(tmp_path / "a.epub", title="A")
    library.import_paths([str(tmp_path / "a.epub")])
    (tmp_path / "copy").mkdir()
    (tmp_path / "copy" / "a.epub").write_bytes((tmp_path / "a.epub").read_bytes())
    again = library.import_paths([str(tmp_path / "a.epub"), str(tmp_path / "copy" / "a.epub")])
    assert again.known == 1 and again.duplicates == ["a.epub"] and not again.added


def test_broken_files_are_reported(library, tmp_path):
    (tmp_path / "bad.epub").write_bytes(b"nope")
    result = library.import_paths([str(tmp_path / "bad.epub")])
    assert result.failed and result.failed[0]["name"] == "bad.epub"


def test_manga_chapters(library, tmp_path):
    folder = tmp_path / "Witch Hat Atelier"
    folder.mkdir()
    for n in (2, 10, 1):
        make_cbz(folder / f"Witch Hat Atelier - c{n:03}.cbz")
    pictures = folder / "011"
    pictures.mkdir()
    (pictures / "1.png").write_bytes(b"\x89PNG....")
    result = library.import_paths([str(folder)])
    assert len(result.added) == 4 and len(result.series) == 1, result.failed
    (card,) = library.library()
    assert card["kind"] == "manga" and [i["chapter"] for i in card["items"]] == [1, 2, 10, 11]


def test_progress_status_and_finish(library, tmp_path):
    make_epub(tmp_path / "a.epub", title="Slime, Vol. 1", publisher="Yen On")
    library.import_paths([str(tmp_path / "a.epub")])
    item = library.library()[0]["items"][0]
    finished = []
    library.on_finished.append(finished.append)
    library.save_progress(item["id"], {"chapter": 1, "fraction": 0.5}, 0.4, seconds=30)
    assert library.item(item["id"])["status"] == "reading"
    assert library.library()[0]["state"] == "reading"
    result = library.save_progress(item["id"], {"chapter": 2, "fraction": 1}, 1.0, seconds=30)
    assert result["finished"] and len(finished) == 1
    library.save_progress(item["id"], {"chapter": 0, "fraction": 0}, 0.0)  # reading it again
    found = library.item(item["id"])
    assert found["status"] == "finished" and found["progress"] == 1.0 and found["seconds"] == 60 and len(finished) == 1
    assert library.stats()["seconds"] == 60
    with pytest.raises(AppError):
        library.save_progress(item["id"], "nonsense", 0.5)


def test_edit_move_merge_and_remove(library, tmp_path):
    make_epub(tmp_path / "a.epub", title="Overlord, Vol. 1", subjects=["Light Novel"])
    make_epub(tmp_path / "b.epub", title="Overlord Volume 2", subjects=["Light Novel"])
    make_epub(tmp_path / "c.epub", title="Wrong Name, Vol. 3", subjects=["Light Novel"])
    library.import_paths([str(tmp_path)])
    cards = {c["title"]: c for c in library.library()}
    overlord, wrong = cards["Overlord"], cards["Wrong Name"]
    merged = library.merge_series(wrong["id"], overlord["id"])
    assert merged["count"] == 3 and len(library.library()) == 1
    first = merged["items"][0]
    new_series = library.move_item(first["id"], None, "Overlord Side Stories")
    assert library.series(new_series)["count"] == 1
    library.update_series(overlord["id"], {"split": True, "favorite": True, "status": "on_hold", "kind": "book"})
    card = library.series(overlord["id"])
    assert card["split"] and card["favorite"] and card["state"] == "on_hold" and card["kind"] == "book"
    with pytest.raises(AppError):
        library.update_series(overlord["id"], {"anilist_id": 5})
    library.remove_series(new_series)
    assert (tmp_path / "a.epub").exists() and len(library.library()) == 1


def test_marks(library, tmp_path):
    make_epub(tmp_path / "a.epub", title="A")
    library.import_paths([str(tmp_path / "a.epub")])
    item = library.library()[0]["items"][0]
    mark = library.add_mark(item["id"], "note", {"chapter": 1, "fraction": 0.2}, "Chapter 2", "quoted", "my note")
    library.update_mark(mark["id"], "changed")
    assert library.marks(item["id"])[0]["note"] == "changed"
    assert library.series(item["series_id"])["items"][0]["marks"] == 1
    library.remove_mark(mark["id"])
    assert library.marks(item["id"]) == []


def test_highlights(library, tmp_path):
    make_epub(tmp_path / "a.epub", title="A")
    library.import_paths([str(tmp_path / "a.epub")])
    item = library.library()[0]["items"][0]
    place = {"chapter": 0, "fraction": 0.1, "start": 10, "end": 22}
    mark = library.add_mark(item["id"], "highlight", place, "Chapter 1", "Chapter 1 A", color="yellow")
    assert mark["color"] == "yellow" and mark["position"]["start"] == 10
    assert library.update_mark(mark["id"], color="blue")["color"] == "blue"
    assert library.update_mark(mark["id"], note="why")["note"] == "why"
    with pytest.raises(AppError):
        library.update_mark(mark["id"], color="")  # a highlight keeps a colour
    with pytest.raises(AppError):
        library.add_mark(item["id"], "highlight", place, quote="x", color="purple")
    with pytest.raises(AppError):
        library.add_mark(item["id"], "highlight", place, color="pink")  # no text
    with pytest.raises(AppError):
        library.update_mark("nope", note="x")


def test_missing_files(library, tmp_path):
    make_epub(tmp_path / "a.epub", title="A")
    library.import_paths([str(tmp_path / "a.epub")])
    (tmp_path / "a.epub").unlink()
    assert library.check_files() == 1 and library.library()[0]["missing"] == 1


def test_statistics(library, db, tmp_path):
    from datetime import date

    make_epub(tmp_path / "a.epub", title="A")
    make_cbz(tmp_path / "Gamma 001.cbz")
    library.import_paths([str(tmp_path)])
    book = next(c for c in library.library() if c["kind"] == "book")["items"][0]
    manga = next(c for c in library.library() if c["kind"] == "manga")["items"][0]
    for day, item, seconds in [("2026-12-20", book, 600), ("2026-12-21", book, 300), ("2026-12-22", manga, 120),
                               ("2026-12-10", book, 60), ("2025-03-01", book, 30)]:
        db.run("INSERT INTO sessions (item_id, day, seconds) VALUES (?, ?, ?)", item["id"], day, seconds)
    db.run("UPDATE items SET status = 'finished', finished = '2026-12-21T20:00:00' WHERE id = ?", book["id"])
    today = date(2026, 12, 22)
    every = library.statistics("all", today)
    assert every["seconds"] == 1110 and every["week"] == 1020 and every["streak"] == 3 and every["longest_streak"] == 3
    assert every["days_read"] == 5 and every["finished"] == 1 and every["items"] == 2
    assert every["last_30"][-1] == {"day": "2026-12-22", "seconds": 120} and len(every["last_30"]) == 30
    assert every["months"][-1] == {"month": "2026-12", "seconds": 1080, "finished": 1} and len(every["months"]) == 12
    assert every["years"] == [{"year": "2026", "seconds": 1080, "finished": 1}, {"year": "2025", "seconds": 30, "finished": 0}]
    text = library.statistics("text", today)
    assert text["seconds"] == 990 and text["streak"] == 2 and text["longest_streak"] == 2  # read yesterday: still going
    pictures = library.statistics("pictures", today)
    assert pictures["seconds"] == 120 and pictures["finished"] == 0 and pictures["streak"] == 1
    assert pictures["history"] == []  # never opened in the reader
    with pytest.raises(AppError):
        library.statistics("everything")


def test_search_marks(library, tmp_path):
    make_epub(tmp_path / "a.epub", title="Storm Book")
    library.import_paths([str(tmp_path / "a.epub")])
    item = library.library()[0]["items"][0]
    library.add_mark(item["id"], "highlight", {"chapter": 0, "fraction": 0}, "Chapter 1", "Lightning over the sea", color="blue")
    library.add_mark(item["id"], "note", {"chapter": 1, "fraction": 0}, "Chapter 2", "", "100% sure about_this")
    assert [m["quote"] for m in library.search_marks("SEA lightning")] == ["Lightning over the sea"]
    assert len(library.search_marks("storm book")) == 2  # the book's title counts
    assert [m["note"] for m in library.search_marks("100%")] == ["100% sure about_this"]
    assert library.search_marks("_") and library.search_marks("10_%") == []
    assert library.search_marks("   ") == []


def test_marks_markdown(library, tmp_path):
    make_epub(tmp_path / "a.epub", title="Storm Book")
    library.import_paths([str(tmp_path / "a.epub")])
    series = library.library()[0]
    item = series["items"][0]
    with pytest.raises(AppError):
        library.marks_markdown("nope")
    assert library.marks_markdown(series["id"])[1] == 0
    library.add_mark(item["id"], "highlight", {"chapter": 0, "fraction": 0}, "Chapter 1", "Lightning\nover the sea", color="blue")
    library.add_mark(item["id"], "note", {"chapter": 1, "fraction": 0}, "Chapter 2", "", "my thought")
    text, count = library.marks_markdown(series["id"])
    assert count == 2 and text.startswith("# Notes and highlights: Storm Book")
    assert "**Highlight (blue)** · Chapter 1" in text and "  > Lightning\n  > over the sea" in text and "  my thought" in text
    everything, count = library.marks_markdown()
    assert count == 2 and "## Storm Book" in everything


def test_genres_and_tags(library, db, tmp_path):
    make_epub(tmp_path / "a.epub", title="Storm Book", subjects=("Fantasy / Adventure", "Fiction", "fantasy; Isekai"))
    make_cbz(tmp_path / "Gamma 001.cbz", comicinfo="<ComicInfo><Series>Gamma</Series><Genre>Action, Drama</Genre><Tags>Isekai</Tags></ComicInfo>")
    library.import_paths([str(tmp_path)])
    cards = {c["title"]: c for c in library.library()}
    assert cards["Storm Book"]["tags"] == ["Fantasy", "Adventure", "Isekai"]
    assert cards["Gamma"]["tags"] == ["Action", "Drama", "Isekai"]
    changed = library.update_series(cards["Gamma"]["id"], {"tags": [" Action ", "action", "Seinen", ""]})
    assert changed["tags"] == ["Action", "Seinen"]
    book = cards["Storm Book"]["items"][0]
    db.run("INSERT INTO sessions (item_id, day, seconds) VALUES (?, ?, ?)", book["id"], "2026-12-20", 600)
    assert library.statistics("all")["genres"][:1] == [{"genre": "Fantasy", "seconds": 600}]


def test_text_files(library, tmp_path):
    (tmp_path / "Plain Tale.txt").write_text("Chapter 1\n\nIt began.\n\nChapter 2\n\nIt <ended> & stopped.\n", encoding="utf-8-sig")
    (tmp_path / "Old.txt").write_bytes("Caf\xe9 au lait\n\n".encode("cp1252") * 3)
    added = library.import_paths([str(tmp_path)])
    assert len(added.added) == 2, added.failed
    cards = {c["title"]: c for c in library.library()}
    assert cards["Plain Tale"]["items"][0]["format"] == "txt" and cards["Plain Tale"]["kind"] == "book"

    from tempestread.formats.txt import Txt
    tale = Txt(tmp_path / "Plain Tale.txt")
    assert [t.label for t in tale.toc()] == ["Chapter 1", "Chapter 2"]
    page = tale.read(tale.chapters[1].href).decode()
    assert "It &lt;ended&gt; &amp; stopped." in page and "<h2>Chapter 2</h2>" in page
    assert "Café au lait" in Txt(tmp_path / "Old.txt").read(Txt(tmp_path / "Old.txt").chapters[0].href).decode()
