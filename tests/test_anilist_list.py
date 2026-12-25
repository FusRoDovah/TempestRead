import pytest

from tempestread.anilist.service import AniList
from tempestread.api import Api
from tempestread.core.errors import AppError, OfflineError
from tempestread.system.secrets import Secrets

from .conftest import make_cbz
from .test_anilist import TOKEN, FakeApi, media


class ListApi(FakeApi):
    """AniList with a list. Answers in chunks of two, and repeats an entry in a list of the user's own."""

    def __init__(self):
        super().__init__()
        self.works = {}
        self.scores = "POINT_10_DECIMAL"
        self.during = None

    def put(self, work, **entry):
        self.works[work["id"]] = work
        self.results.setdefault(work["title"]["english"], [work])
        self.entries[work["id"]] = {"status": "CURRENT", "progress": 0, "progressVolumes": 0, "score": 0, "updatedAt": 1, **entry}

    def ask(self, query, variables, token=None, patience=8):
        if self.offline:
            raise OfflineError("offline")
        if "scoreFormat" in query:
            return {"Viewer": {"id": 1, "name": "reader", "mediaListOptions": {"scoreFormat": self.scores}}}
        if "MediaListCollection" in query:
            assert variables["user"] == 1
            at = (variables["chunk"] - 1) * 2
            found = [{**dict(self.entries[i]), "media": self.works[i]} for i in list(self.works)[at:at + 2]]
            if self.during:
                self.during()
            return {"MediaListCollection": {"hasNextChunk": at + 2 < len(self.works), "lists": [{"entries": found}, {"entries": found[:1]}]}}
        reply = super().ask(query, variables, token, patience)
        if "SaveMediaListEntry" in reply:
            work = self.works.get(variables["mediaId"]) or next(m for ms in self.results.values() for m in ms if m["id"] == variables["mediaId"])
            reply = {"SaveMediaListEntry": {**reply["SaveMediaListEntry"], "media": work}}
        return reply


@pytest.fixture
def fake():
    fake = ListApi()
    fake.put({**media(1, "Storm Lord", fmt="MANGA", chapters=20, volumes=3), "countryOfOrigin": "KR"}, progress=7, score=8.5, updatedAt=30)
    fake.put(media(2, "Quiet Sea"), status="PLANNING", updatedAt=20)
    fake.put(media(3, "Old Tale", fmt="MANGA"), status="COMPLETED", progress=5, updatedAt=10)
    return fake


@pytest.fixture
def service(db, tmp_path, fake):
    told = []
    service = AniList(db, Secrets(tmp_path / "keys.dat"), fake, changed=lambda: told.append(1))
    service.connect(TOKEN)
    service.told = told
    return service


@pytest.fixture
def api(tmp_path, fake):
    api = Api(tmp_path / "data", open_url=lambda url: None, anilist_api=fake)
    api.finish_login(TOKEN)
    yield api
    api._close()


def test_refresh_keeps_a_local_copy(service, fake):
    assert service.overview()["stale"] and service.overview()["entries"] == []
    assert service.refresh() and service.told == [1]
    found = service.overview()
    assert [(e["media_id"], e["kind"], e["status"]) for e in found["entries"]] == [
        (1, "manhwa", "CURRENT"), (2, "lightnovel", "PLANNING"), (3, "manga", "COMPLETED")]
    assert found["scores"] == "POINT_10_DECIMAL" and found["loaded"] and not found["stale"]
    assert not service.refresh() and service.told == [1]  # nothing new: the page is not drawn again
    fake.offline = True
    with pytest.raises(OfflineError):
        service.refresh()
    assert len(service.overview()["entries"]) == 3 and service.overview()["problem"]
    fake.offline = False
    del fake.works[2]
    assert service.refresh() and len(service.overview()["entries"]) == 2 and not service.overview()["problem"]
    service.disconnect()
    assert service.overview()["entries"] == [] and service._db.value("SELECT count(*) FROM anilist_entries") == 0


def test_edit(service, fake):
    service.refresh()
    entry = service.edit(1, {"status": "PAUSED", "score": 9.5, "progress": 3})  # by hand, also lower
    assert (entry["status"], entry["score"], entry["progress"]) == ("PAUSED", 9.5, 3)
    assert fake.saved[-1] == {"mediaId": 1, "status": "PAUSED", "score": 9.5, "progress": 3}
    entry = service.edit(1, {"status": "COMPLETED"})
    assert entry["progress"] == 20 and entry["progress_volumes"] == 3 and entry["completed"]
    for wrong in ({}, {"score": 11}, {"score": True}, {"status": "NO"}, {"progress": -1}, {"notes": "x"}, {"progress": 1.5}):
        with pytest.raises(AppError):
            service.edit(1, wrong)
    fake.results["New"] = [media(9, "New", fmt="MANGA")]
    assert service.edit(9, {"status": "CURRENT"})["title"] == "New" and fake.saved[-1]["startedAt"]["year"]
    fake.offline = True
    with pytest.raises(OfflineError):
        service.edit(1, {"score": 1})
    assert service.entries.get(1)["score"] == 9.5


def test_an_edit_during_a_refresh_stays(service, fake):
    service.refresh()
    done = []

    def during():
        if not done:
            done.append(1)
            service.edit(1, {"score": 2})
    fake.during = during
    service.refresh()
    assert service.entries.get(1)["score"] == 2


def test_catch_up_series(api, fake, tmp_path):
    for n in (5, 7, 9):
        make_cbz(tmp_path / f"Storm Lord - c{n:03}.cbz")
    api._library.import_paths([str(tmp_path)])
    api._anilist.match_all()
    api.anilist_refresh()
    entry = api.anilist_entry(1)["entry"]
    assert entry["series"]["behind"] == 2 and entry["follow"] is None
    assert api.series_catch_up(entry["series"]["id"]) == 2
    items = api.series(entry["series"]["id"])["items"]
    assert [i["status"] for i in items] == ["finished", "finished", "unread"]
    assert api.anilist_entry(1)["entry"]["series"]["behind"] == 0 and api._anilist.waiting() == []


def test_follow_from_the_list_and_catch_up(api, fake, monkeypatch):
    monkeypatch.setattr(api._sources.store, "info", lambda source: {"kind": "manga", "name": "Source"})
    api.anilist_refresh()
    follow = api.follow_title("s", "/t", {"name": "The Lord of Storms"}, 1)  # another name: linked by the entry
    assert follow["anilist_state"] == "linked" and follow["anilist_id"] == 1
    assert api.anilist_entry(1)["entry"]["follow"]["behind"]
    chapters = [{"url": f"/c/{n}", "name": f"Chapter {n}"} for n in range(9, 0, -1)] + [{"url": "/x", "name": "Notice"}]
    done = api.follow_catch_up(follow["id"], chapters)
    assert done["marked"] == 7 and done["unread"] == 2 and done["last_url"] == "/c/7" and "/x" not in done["read"]
    assert not api.anilist_entry(1)["entry"]["follow"]["behind"] and api._anilist.waiting() == []


def edge(relation, ident, title, kind="MANGA", fmt="MANGA", **more):
    return {"relationType": relation, "node": {**media(ident, title, fmt=fmt), "type": kind, "isAdult": False, **more}}


def test_related_titles(api, fake, tmp_path):
    fake.works[1]["relations"] = {"edges": [
        edge("CHARACTER", 7, "Party"), edge("ADAPTATION", 50, "Storm Lord", kind="ANIME", fmt="TV"), edge("SEQUEL", 3, "Old Tale"),
        edge("SOURCE", 9, "Storm Lord", fmt="NOVEL"), edge("SEQUEL", 8, "Late Night", isAdult=True), {}]}
    found = api.anilist_related(1)
    assert [(one["relation"], one["id"], one["kind"]) for one in found] == [
        ("SEQUEL", 3, "manga"), ("SOURCE", 9, "lightnovel"), ("ADAPTATION", 50, "anime"), ("CHARACTER", 7, "manga")]
    assert found[0]["series"] is None and found[0]["follow"] is None

    fake.offline = True  # the answer is kept, also when it is old
    assert api.anilist_related(1) == found
    api._db.run("UPDATE anilist_relations SET at = 0")
    assert api.anilist_related(1) == found
    with pytest.raises(AppError):
        api.anilist_related(2)

    fake.offline = False
    make_cbz(tmp_path / "Old Tale - c001.cbz")
    api._library.import_paths([str(tmp_path)])
    api._anilist.match_all()
    here = api.anilist_related(1)[0]["series"]
    assert api.series(here)["title"] == "Old Tale"
