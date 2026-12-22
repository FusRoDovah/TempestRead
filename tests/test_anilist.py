import pytest

from tempestread.anilist.service import AniList, best_match, plan
from tempestread.core.errors import OfflineError
from tempestread.system.secrets import Secrets

from .conftest import make_cbz, make_epub

TOKEN = "a.b.c"


def media(ident, english, romaji=None, fmt="NOVEL", chapters=None, volumes=None, status="RELEASING", synonyms=()):
    return {"id": ident, "format": fmt, "status": status, "chapters": chapters, "volumes": volumes, "siteUrl": f"https://anilist.co/manga/{ident}",
            "title": {"english": english, "romaji": romaji or english, "native": None}, "synonyms": list(synonyms),
            "coverImage": {"large": None}, "startDate": {"year": 2014}}


class FakeApi:
    def __init__(self):
        self.results = {}
        self.entries = {}
        self.saved = []
        self.offline = False

    def ask(self, query, variables, token=None, patience=8):
        if self.offline:
            raise OfflineError("offline")
        if "Viewer" in query:
            return {"Viewer": {"id": 1, "name": "reader"}}
        if "Page(" in query:
            return {"Page": {"media": self.results.get(variables["q"], [])}}
        if "SaveMediaListEntry" in query:
            self.saved.append(variables)
            entry = self.entries.setdefault(variables["mediaId"], {})
            entry.update({k: v for k, v in variables.items() if k != "mediaId"})
            return {"SaveMediaListEntry": entry}
        if "Media(" in query:
            found = next(m for ms in self.results.values() for m in ms if m["id"] == variables["id"])
            return {"Media": {**found, "mediaListEntry": self.entries.get(variables["id"])}}
        raise AssertionError(query)


@pytest.fixture
def anilist(db, tmp_path):
    secrets = Secrets(tmp_path / "keys.dat")
    api = FakeApi()
    service = AniList(db, secrets, api)
    service.connect(TOKEN)
    service.api = api
    return service


def test_best_match():
    found = [media(1, "Slime Diaries"), media(2, "That Time I Got Reincarnated as a Slime", synonyms=["Tensura"])]
    from tempestread.anilist.service import _candidate
    candidates = [_candidate(m) for m in found]
    assert best_match("That time I got reincarnated as a slime", candidates)["id"] == 2
    assert best_match("tensura", candidates)["id"] == 2
    assert best_match("Slime", candidates) is None


def test_plan_never_lowers_and_completes():
    work = {"status": "FINISHED", "chapters": 100, "volumes": 10, "format": "MANGA"}
    assert plan({"progress": 50, "status": "CURRENT", "startedAt": {"year": 2020}}, work, 40, None) == {}
    first = plan(None, work, 3, None)
    assert first["progress"] == 3 and first["status"] == "CURRENT" and first["startedAt"]["year"]
    assert plan({"progress": 99, "status": "CURRENT", "startedAt": {"year": 2020}}, work, 100, None)["status"] == "COMPLETED"
    assert plan({"progress": 10, "status": "COMPLETED"}, work, 20, None) == {}
    assert plan({"progressVolumes": 2, "status": "PAUSED", "startedAt": {"year": 1}}, work, None, 3) == {"progressVolumes": 3, "status": "CURRENT"}
    releasing = {**work, "status": "RELEASING"}
    assert "status" not in plan({"progress": 99, "status": "CURRENT", "startedAt": {"year": 1}}, releasing, 100, None)


def test_match_link_and_push_light_novel(anilist, library, tmp_path):
    anilist.api.results["That Time I Got Reincarnated as a Slime"] = [
        media(85, "That Time I Got Reincarnated as a Slime", volumes=None)]
    for n in (1, 2):
        make_epub(tmp_path / f"s{n}.epub", title=f"That Time I Got Reincarnated as a Slime, Vol. {n}", publisher="Yen On")
    library.import_paths([str(tmp_path)])
    library.on_finished.append(lambda item: anilist.record(item, "lightnovel"))
    assert anilist.match_all() == 1
    card = library.library()[0]
    assert card["anilist"] == "linked" and card["anilist_id"] == 85
    second = card["items"][1]
    library.save_progress(second["id"], {}, 1.0)
    assert anilist.flush() == 1
    assert anilist.api.saved[-1]["progressVolumes"] == 2 and anilist.api.saved[-1]["status"] == "CURRENT"
    first = card["items"][0]
    library.save_progress(first["id"], {}, 1.0)  # volume 1 after volume 2: nothing to lower
    anilist.flush()
    assert len(anilist.api.saved) == 1 and anilist.waiting() == []


def test_manga_chapter_push_and_offline_queue(anilist, library, tmp_path):
    anilist.api.results["Witch Hat Atelier"] = [media(7, "Witch Hat Atelier", fmt="MANGA"), media(8, "Witch Hat Atelier Kitchen", fmt="MANGA")]
    make_cbz(tmp_path / "Witch Hat Atelier - c068.cbz")
    library.import_paths([str(tmp_path)])
    library.on_finished.append(lambda item: anilist.record(item, "manga"))
    anilist.match_all()
    card = library.library()[0]
    assert card["anilist"] == "linked"
    anilist.api.offline = True
    library.save_progress(card["items"][0]["id"], {}, 1.0)
    assert anilist.flush() == 0 and anilist.waiting()[0]["chapters"] == 68
    anilist.api.offline = False
    assert anilist.flush() == 1 and anilist.api.saved[-1]["progress"] == 68 and anilist.waiting() == []


def test_unsure_match_and_manual_link(anilist, library, tmp_path):
    anilist.api.results["Overlord"] = [media(1, "Overlord: The Undead King"), media(2, "Overlord Side Story")]
    make_epub(tmp_path / "o.epub", title="Overlord, Vol. 1", subjects=["Light Novel"])
    library.import_paths([str(tmp_path)])
    series_id = library.library()[0]["id"]
    assert anilist.match(series_id) == "unsure"
    assert len(library.series(series_id)["anilist_candidates"]) == 2
    anilist.link(series_id, 1)
    assert library.series(series_id)["anilist"] == "linked"
    anilist.unlink(series_id, never=True)
    assert anilist.match(series_id) == "off"


def test_books_are_not_matched(anilist, library, tmp_path):
    make_epub(tmp_path / "d.epub", title="Dune Messiah")
    library.import_paths([str(tmp_path)])
    assert anilist.match_all() == 0 and library.library()[0]["anilist"] == "none"


def test_nothing_without_account(db, tmp_path):
    service = AniList(db, Secrets(tmp_path / "k.dat"), FakeApi())
    assert service.user() is None and service.flush() == 0
