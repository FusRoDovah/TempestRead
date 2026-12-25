import json
import struct
import sys
import time

import pytest

from tempestread.api import Api
from tempestread.services.presence import Presence, _fitted
from tempestread.system import discord as discord_module
from tempestread.system.discord import CLOSE, FRAME, HANDSHAKE, PING, PONG, Discord, PipeLine

from .conftest import make_cbz


def frame(code, message):
    data = json.dumps(message).encode()
    return struct.pack("<II", code, len(data)) + data


class FakeLine:
    """Discord's side of the pipe."""

    def __init__(self, greet=True):
        self.got, self.answers, self.gone, self.closed, self.greet = [], b"", False, False, greet

    def write(self, data):
        if self.gone:
            raise OSError("gone")
        code, length = struct.unpack("<II", data[:8])
        assert len(data) == 8 + length
        self.got.append((code, json.loads(data[8:]), time.monotonic()))
        if code == HANDSHAKE and self.greet:
            self.answers += frame(FRAME, {"cmd": "DISPATCH", "evt": "READY"})

    def read(self):
        if self.gone:
            raise OSError("gone")
        found, self.answers = self.answers[:5], self.answers[5:]  # in pieces
        return found

    def close(self):
        self.closed = True

    def shown(self):
        return [m["args"].get("activity") for code, m, _ in self.got if code == FRAME]


def until(check, seconds=5):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if check():
            return
        time.sleep(0.005)
    raise AssertionError("did not happen")


@pytest.fixture
def make():
    made = []

    def build(lines, between=0.0):
        waiting = list(lines)
        client = Discord("42", lambda: waiting.pop(0) if waiting else None, retry=0.02, fewest_between=between, look=0.01)
        made.append(client)
        return client
    yield build
    for client in made:
        client.close()


def test_shows_and_takes_away(make):
    line = FakeLine()
    client = make([line])
    client.show({"details": "A"})
    client.set_enabled(True)
    until(lambda: line.shown() == [{"details": "A"}])
    assert line.got[0][:2] == (HANDSHAKE, {"v": 1, "client_id": "42"})
    assert client.connected
    client.set_enabled(False)
    until(lambda: line.closed)
    assert line.shown() == [{"details": "A"}, None]
    assert not client.connected


def test_connects_again_and_tells_again(make):
    first, second = FakeLine(), FakeLine()
    client = make([None, first, second])  # Discord is started later
    client.show({"details": "A"})
    client.set_enabled(True)
    until(lambda: first.shown())
    first.gone = True
    until(lambda: second.shown() == [{"details": "A"}])


def test_not_too_often_but_the_newest(make):
    line = FakeLine()
    client = make([line], between=0.3)
    client.show({"details": "0"})
    client.set_enabled(True)
    until(lambda: line.shown())
    for number in range(1, 6):
        client.show({"details": str(number)})
        time.sleep(0.01)
    until(lambda: len(line.shown()) == 2)
    assert line.shown()[-1] == {"details": "5"}
    times = [at for code, _, at in line.got if code == FRAME]
    assert times[1] - times[0] >= 0.28


def test_ping_and_end(make):
    line, next_line = FakeLine(), FakeLine()
    client = make([line, next_line])
    client.set_enabled(True)
    until(lambda: client.connected)
    line.answers += frame(PING, {"a": 1})
    until(lambda: any(code == PONG and m == {"a": 1} for code, m, _ in line.got))
    line.answers += frame(CLOSE, {"message": "bye"})
    until(lambda: line.closed and client.connected)


def test_no_greeting(make, monkeypatch):
    monkeypatch.setattr(discord_module, "ANSWER", 0.5)
    silent, good = FakeLine(greet=False), FakeLine()
    client = make([silent, good])
    client.show({"details": "A"})
    client.set_enabled(True)
    until(lambda: good.shown())
    assert silent.closed and not silent.shown()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows pipes")
def test_real_pipe():
    import _winapi
    name = rf"\\.\pipe\tempestread-test-{time.time_ns()}"
    handle = _winapi.CreateNamedPipe(name, _winapi.PIPE_ACCESS_DUPLEX, 0, 1, 4096, 4096, 0, 0)
    line = PipeLine(name)
    try:
        assert line.read() == b""  # does not wait
        line.write(b"hello")
        assert _winapi.ReadFile(handle, 5)[0] == b"hello"
        _winapi.WriteFile(handle, b"answer")
        assert line.read() == b"answer"
        _winapi.CloseHandle(handle)
        with pytest.raises(OSError):
            line.read()
    finally:
        line.close()


class Shown:
    connected = False

    def __init__(self):
        self.activity, self.enabled = None, False

    def show(self, activity):
        self.activity = activity

    def set_enabled(self, enabled):
        self.enabled = enabled

    def close(self):
        pass


@pytest.fixture
def presence():
    settings = {"discord": True, "discord_hide_titles": False}
    clock = [1000.0]
    presence = Presence(settings.get, Shown(), lambda: clock[0])
    presence.settings, presence.clock, presence.shown = settings, clock, presence._discord
    return presence


def test_what_is_shown(presence):
    presence.reading("a", "Storm Lord", "Vol. 1", "manga", "https://s4.anilist.co/x.jpg")
    assert presence.shown.activity == {
        "name": "TempestRead", "type": 0, "status_display_type": 2, "timestamps": {"start": 1_000_000}, "details": "Storm Lord",
        "state": "Vol. 1", "assets": {"large_image": "https://s4.anilist.co/x.jpg", "large_text": "Storm Lord"}}
    presence.settings["discord_hide_titles"] = True
    presence.apply()
    assert presence.shown.activity["details"] == "Reading manga"
    assert "Storm" not in json.dumps(presence.shown.activity) and "assets" not in presence.shown.activity
    presence.settings["discord"] = False
    presence.apply()
    assert presence.shown.activity is None and not presence.shown.enabled


def test_adult_titles_are_never_named(presence):
    presence.reading("a", "Secret", "Ch. 1", "lightnovel", "https://x/y.jpg", adult=True)
    assert "Secret" not in json.dumps(presence.shown.activity)
    assert presence.shown.activity["details"] == "Reading a light novel" and "state" not in presence.shown.activity


def test_time_goes_on_with_the_next_chapter(presence):
    start = lambda: presence.shown.activity["timestamps"]["start"]  # noqa: E731
    presence.reading("a", "A", "Ch. 1", "manga")
    presence.clock[0] = 1300
    presence.stop()
    assert presence.shown.activity is None
    presence.reading("a", "A", "Ch. 2", "manga")
    assert start() == 1_000_000
    presence.stop()
    presence.clock[0] = 9000
    presence.reading("a", "A", "Ch. 3", "manga")
    assert start() == 9_000_000
    presence.clock[0] = 9001
    presence.reading("b", "B", "", "book")
    assert start() == 9_001_000 and "state" not in presence.shown.activity


def test_lengths():
    assert len(_fitted("x" * 500)) == 128 and len(_fitted("x")) == 2 and _fitted(" a \n b ") == "a b"


def test_through_the_program(tmp_path):
    shown = Shown()
    api = Api(tmp_path / "data", open_url=lambda url: None)
    api._presence = Presence(api._settings.get, shown)
    try:
        api._library.import_paths([str(make_cbz(tmp_path / "Storm Lord v01.cbz"))])
        item = api.library()[0]["items"][0] if "items" in api.library()[0] else api.series(api.library()[0]["id"])["items"][0]
        api.reading_file(item["id"], "Vol. 1")
        assert shown.activity is None and not shown.enabled  # off until the user wants it
        api.set_setting("discord", True)
        assert shown.enabled and shown.activity["details"] == "Storm Lord" and shown.activity["state"] == "Vol. 1"
        assert "assets" not in shown.activity
        api._db.update("series", "id", item["series_id"], {"anilist_state": "linked", "anilist_id": 5,
                                                           "anilist_units": json.dumps({"cover": "https://c/5.jpg"})})
        api.reading_file(item["id"], "Vol. 1")
        assert shown.activity["assets"]["large_image"] == "https://c/5.jpg"
        api._db.update("series", "id", item["series_id"], {"tags": json.dumps(["Hentai"])})
        api.reading_file(item["id"], "Vol. 1")
        assert shown.activity["details"] == "Reading manga"
        api.reading_stopped()
        assert shown.activity is None

        source = tmp_path / "data" / "sources"
        source.mkdir(parents=True, exist_ok=True)
        for ident, adult in (("7", False), ("8", True)):
            (api._sources.store.folder / f"{ident}.js").write_text("", encoding="utf-8")
            (api._sources.store.folder / f"{ident}.json").write_text(json.dumps({"id": int(ident), "name": "Site", "isNsfw": adult}), encoding="utf-8")
        api.reading_online("7", "/t", "Quiet Sea", "Chapter 4", ["Manhwa"])
        assert (shown.activity["details"], shown.activity["state"]) == ("Quiet Sea", "Chapter 4")
        assert "Site" not in json.dumps(shown.activity)
        api.reading_online("8", "/t", "Quiet Sea", "Chapter 4", [])
        assert "Quiet" not in json.dumps(shown.activity)
    finally:
        api._close()
