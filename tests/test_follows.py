import json

import pytest

from tempestread.anilist.service import AniList
from tempestread.core.errors import AppError
from tempestread.services.follows import Follows, chapter_number, watch_kind
from tempestread.services.watch import Watch, title_key
from tempestread.system.secrets import Secrets

from .test_anilist import TOKEN, FakeApi, media

CHAPTERS = [{"url": f"/c/{n}", "name": f"Chapter {n}"} for n in range(10, 0, -1)]  # newest first


def test_helpers():
    assert chapter_number("Chapter 12.5: The Lake") == 12.5 and chapter_number("7") == 7 and chapter_number("Prologue") is None
    assert watch_kind("novel", []) == "lightnovel" and watch_kind("manga", ["Action", "Manhwa"]) == "manhwa"
    assert watch_kind("manga", ["Webtoons"]) == "webtoon" and watch_kind("manga", ["Full Color"]) == "manhwa"
    assert watch_kind("manga", ["Action"]) == "manga"


def test_follow_read_and_check(db):
    follows = Follows(db)
    with pytest.raises(AppError):
        follows.follow("1", "", {}, "manga")
    follow = follows.follow("1", "/t/storm", {"name": "  Storm  Lord ", "genres": ["Action", 5, "Manhwa"]}, "manga")
    assert follow["name"] == "Storm Lord" and follow["genres"] == ["Action", "Manhwa"] and follow["watch_kind"] == "manhwa"
    assert follows.follow("1", "/t/storm", {"name": "Storm Lord"}, "manga")["id"] == follow["id"]  # once only
    assert follows.read("1", "/t/other", "/c/1", "Chapter 1") is None

    checked = follows.checked(follow["id"], CHAPTERS, {"name": "Storm Lord"})
    assert checked["chapters"] == 10 and checked["unread"] == 10 and checked["latest_name"] == "Chapter 10" and checked["new"] == 0
    read = follows.read("1", "/t/storm", "/c/4", "Chapter 4")
    assert read["reached"] == 4 and read["last_number"] == 4 and read["unread"] == 9
    assert follows.read("1", "/t/storm", "/c/2", "Chapter 2")["reached"] is None  # going back does not lower it
    checked = follows.checked(follow["id"], [{"url": "/c/11", "name": "Chapter 11"}, *CHAPTERS])
    assert checked["new"] == 1 and checked["unread"] == 7  # 11 … 5, after chapter 4
    marked = follows.set_read(follow["id"], [{"url": f"/c/{n}", "name": f"Chapter {n}"} for n in (5, 6, 7)], True)
    assert marked["reached"] == 7 and marked["unread"] == 4
    assert set(follows.set_read(follow["id"], [{"url": "/c/7"}], False)["read"]) == {"/c/4", "/c/2", "/c/5", "/c/6"}
    assert follows.all()[0]["read_count"] == 4 and follows.unread_total() == 4
    follows.unfollow(follow["id"])
    assert follows.all() == []


def test_follows_and_anilist(db, tmp_path):
    api = FakeApi()
    missing = []
    anilist = AniList(db, Secrets(tmp_path / "keys.dat"), api, follow_missing=missing.append)
    anilist.connect(TOKEN)
    follows = Follows(db)
    api.results["Storm Lord"] = [media(5, "Storm Lord", fmt="MANGA")]
    known = follows.follow("1", "/t/storm", {"name": "Storm Lord"}, "manga")
    follows.read("1", "/t/storm", "/c/3", "Chapter 3")
    unknown = follows.follow("1", "/t/quiet", {"name": "Quiet Sea"}, "manga")
    assert anilist.match_all() == 1 and missing == [unknown["id"]]
    assert follows.get(known["id"])["anilist_state"] == "linked" and follows.get(unknown["id"])["anilist_state"] == "missing"
    assert anilist.flush() == 1 and api.saved[-1] == {"mediaId": 5, "progress": 3, "status": "CURRENT", "startedAt": api.saved[-1]["startedAt"]}
    assert anilist.record_follow(known["id"], 9) and not anilist.record_follow(unknown["id"], 9)
    assert anilist.waiting()[0]["title"] == "Storm Lord"
    assert anilist.flush() == 1 and api.saved[-1]["progress"] == 9
    anilist.unlink_follow(known["id"], never=True)
    assert follows.get(known["id"])["anilist_state"] == "off"


def test_watch_notes(tmp_path):
    watch = Watch(tmp_path / "TempestWatch")
    follow = {"source_id": "1", "link": "/t/storm", "name": "Storm Lord", "watch_kind": "manhwa", "last_number": 12.5,
              "chapters": 40, "latest_name": "Chapter 40", "genres": ["Action"], "website": "https://site.example/t/storm"}
    assert watch.tell(follow) is False and not (tmp_path / "TempestWatch").exists()  # TempestWatch is not installed
    (tmp_path / "TempestWatch").mkdir()
    (tmp_path / "TempestWatch" / "library.db").write_bytes(b"")
    assert watch.tell(follow, "Fake Storms") is True
    [note] = (tmp_path / "TempestWatch" / "TempestRead" / "notes").glob("*.json")
    content = json.loads(note.read_text(encoding="utf-8"))
    title = content["titles"][0]
    assert content["format"] == 1 and title["key"] == title_key("1", "/t/storm") and title["chapter"] == 12
    assert title["kind"] == "manhwa" and title["source"] == "Fake Storms" and title["following"] is True
    assert "/t/storm" not in json.dumps(title["key"]) and watch.state() == {"installed": True, "waiting": 1}


def test_api_sends_unknown_titles_to_watch(tmp_path):
    from tempestread.api import Api

    home = tmp_path / "TempestWatch"
    home.mkdir()
    (home / "library.db").write_bytes(b"")
    api = Api(tmp_path / "data", open_url=lambda url: None, watch=Watch(home))
    api._sources.store.info = lambda ident: {"id": ident, "name": "Fake Storms", "kind": "manga"}
    follow = api.follow_title("1", "/t/storm", {"name": "Storm Lord", "genres": ["Webtoon"]})
    notes = lambda: sorted((home / "TempestRead" / "notes").glob("*.json"))  # noqa: E731
    assert len(notes()) == 1  # AniList is not connected: TempestWatch gets the title
    api.follow_checked(follow["id"], CHAPTERS)
    api.follow_read("1", "/t/storm", "/c/3", "Chapter 3")
    assert len(notes()) == 2 and json.loads(notes()[-1].read_text(encoding="utf-8"))["titles"][0]["chapter"] == 3
    api.follow_read("1", "/t/storm", "/c/1", "Chapter 1")
    assert len(notes()) == 2  # not further: nothing to tell
    api._settings.set("watch_sync", False)
    api.follow_read("1", "/t/storm", "/c/5", "Chapter 5")
    assert len(notes()) == 2
    api._settings.set("watch_sync", True)
    api.unfollow(follow["id"])
    assert json.loads(notes()[-1].read_text(encoding="utf-8"))["titles"][0]["following"] is False
