import pytest

from tempestread.core.errors import AppError
from tempestread.services.collections import Collections

from .conftest import PNG, make_cbz, make_epub


@pytest.fixture
def setup(library, db, tmp_path):
    make_epub(tmp_path / "a.epub", title="Alpha")
    make_epub(tmp_path / "b.epub", title="Beta")
    make_cbz(tmp_path / "Gamma 001.cbz")
    library.import_paths([str(tmp_path)])
    ids = {card["title"]: card["id"] for card in library.library()}
    return Collections(db, library), ids


def test_create_add_reorder_remove(setup):
    collections, ids = setup
    to_read = collections.create("  To   Read ", "Later")
    assert to_read["name"] == "To Read" and to_read["cards"] == []
    with pytest.raises(AppError):
        collections.create("to read")
    with pytest.raises(AppError):
        collections.create("   ")
    found = collections.add(to_read["id"], [ids["Alpha"], ids["Gamma"], ids["Alpha"], "unknown"])
    assert [c["title"] for c in found["cards"]] == ["Alpha", "Gamma"]
    found = collections.add(to_read["id"], [ids["Beta"]])
    found = collections.reorder(to_read["id"], [ids["Beta"], ids["Alpha"]])
    assert [c["title"] for c in found["cards"]] == ["Beta", "Alpha", "Gamma"]
    found = collections.remove(to_read["id"], ids["Alpha"])
    assert [c["title"] for c in found["cards"]] == ["Beta", "Gamma"]
    assert collections.of_series(ids["Beta"]) == [to_read["id"]]
    overview = collections.overview()
    assert overview[0]["count"] == 2 and overview[0]["series"] == [ids["Beta"], ids["Gamma"]]


def test_rename_cover_delete_and_order(setup, library):
    collections, ids = setup
    first = collections.create("First")
    second = collections.create("Second")
    collections.create("Third")
    assert collections.update(first["id"], {"name": "Favourites", "description": "Best"})["name"] == "Favourites"
    with pytest.raises(AppError):
        collections.update(first["id"], {"name": "second"})
    with pytest.raises(AppError):
        collections.update(first["id"], {"owner": "x"})
    with_cover = collections.set_cover(first["id"], PNG)
    cover = library.covers / with_cover["cover"].removeprefix("covers/")
    assert cover.exists()
    with pytest.raises(AppError):
        collections.set_cover(first["id"], b"not a picture")
    assert [c["name"] for c in collections.move([second["id"], first["id"]])] == ["Second", "Favourites", "Third"]
    collections.delete(first["id"])
    assert not cover.exists() and [c["name"] for c in collections.overview()] == ["Second", "Third"]
    with pytest.raises(AppError):
        collections.get(first["id"])


def test_series_leave_with_removal_and_follow_merges(setup, library):
    collections, ids = setup
    shelf = collections.create("Shelf")
    collections.add(shelf["id"], [ids["Alpha"], ids["Gamma"]])
    library.merge_series(ids["Alpha"], ids["Beta"])
    assert [c["title"] for c in collections.get(shelf["id"])["cards"]] == ["Beta", "Gamma"]  # in Alpha's place
    library.remove_series(ids["Gamma"])
    assert [c["title"] for c in collections.get(shelf["id"])["cards"]] == ["Beta"]
