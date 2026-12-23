import hashlib
import json
import threading
import time
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from tempestread.core.errors import AppError
from tempestread.sources.fetch import Fetcher, Rules, decode, is_private_name
from tempestread.sources.service import Sources, safe_name, sniff
from tempestread.sources.store import Store

from .conftest import PNG

SCRIPT = "const mangayomiSources = [];\nclass DefaultExtension extends MProvider {}\n"


@pytest.fixture
def site():
    """A small website on this computer: pages, pictures, a redirect into the own network."""
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append((self.path, dict(self.headers)))
            if self.path == "/page":
                body, kind = "<html><body><h1>Grüße</h1></body></html>".encode(), "text/html; charset=utf-8"
            elif self.path.startswith("/img/"):
                if self.headers.get("Referer") != "https://site.example/":
                    self.send_response(403)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                body, kind = PNG + self.path.encode(), "image/png"
            elif self.path == "/html-not-picture":
                body, kind = b"<script>alert(1)</script>", "image/png"
            elif self.path == "/away":
                self.send_response(302)
                self.send_header("Location", "http://10.0.0.1/secret")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            elif self.path == "/cookie":
                self.send_response(200)
                self.send_header("Set-Cookie", "session=abc; Path=/")
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"ok")
                return
            elif self.path == "/echo-cookie":
                body, kind = (self.headers.get("Cookie") or "").encode(), "text/plain"
            else:
                self.send_response(404)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length)
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            answer = json.dumps({"got": body.decode("latin-1"), "type": self.headers.get("Content-Type")}).encode()
            self.send_header("Content-Length", str(len(answer)))
            self.end_headers()
            self.wfile.write(answer)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    server.seen = seen
    server.base = f"http://127.0.0.1:{server.server_address[1]}"
    yield server
    server.shutdown()


def test_private_names():
    for host in ("localhost", "127.0.0.1", "10.1.2.3", "192.168.0.5", "169.254.1.1", "::1", "fd00::1", "nas", "box.local",
                 "::ffff:127.0.0.1", "0.0.0.0"):
        assert is_private_name(host), host
    for host in ("8.8.8.8", "example.com", "2606:4700::1111"):
        assert not is_private_name(host), host


def test_rules():
    rules = Rules.for_source("http://192.168.1.20:8080", ["https://my.server.example", 5, "not an address"])
    assert rules.check("http://192.168.1.20:8080/api") == "http://192.168.1.20:8080/api"  # the extension's own server
    for bad in ("http://127.0.0.1/", "http://192.168.1.21/", "file:///c:/windows/win.ini", "ftp://example.com/",
                "javascript:alert(1)", "http://localhost:48127/anilist"):
        with pytest.raises(AppError):
            rules.check(bad)
    assert "my.server.example" in rules.own_hosts


def test_fetch_follows_the_rules(site):
    fetcher = Fetcher(Rules.for_source(site.base))
    answer = fetcher.request("GET", f"{site.base}/page", {"X-Test": "1"}, None, True)
    assert answer["statusCode"] == 200 and "Grüße" in answer["body"] and answer["headers"]["content-type"].startswith("text/html")
    assert site.seen[-1][1]["X-Test"] == "1" and "Chrome" in site.seen[-1][1]["User-Agent"]
    assert fetcher.request("GET", f"{site.base}/missing", None, None, True)["statusCode"] == 404  # an answer, not an error
    with pytest.raises(AppError, match="not allowed"):
        fetcher.request("GET", f"{site.base}/away", None, None, True)  # the redirect points into the own network
    assert fetcher.request("GET", f"{site.base}/away", None, None, False)["statusCode"] == 302
    posted = json.loads(fetcher.request("POST", f"{site.base}/x", {"Content-Type": "application/json"}, '{"a":1}', True)["body"])
    assert posted == {"got": '{"a":1}', "type": "application/json"}
    raw = json.loads(fetcher.request("POST", f"{site.base}/x", None, [0, 255, 65], True)["body"])
    assert raw["got"] == "\x00\xffA"
    fetcher.request("GET", f"{site.base}/cookie", None, None, True)
    assert fetcher.request("GET", f"{site.base}/echo-cookie", None, None, True)["body"] == "session=abc"
    with pytest.raises(AppError):
        Fetcher(Rules()).request("GET", f"{site.base}/page", None, None, True)  # not this extension's server
    with pytest.raises(AppError):
        fetcher.request("TRACE", f"{site.base}/page", None, None, True)


def test_decode():
    assert decode("é".encode("latin-1"), "text/html; charset=ISO-8859-1") == "é"
    assert decode("é".encode(), "text/html") == "é"
    assert decode(b"\xff\x00", "application/octet-stream") == "\xff\x00"  # one character per byte


def write_repository(folder, entries, script=SCRIPT):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "one.js").write_text(script, encoding="utf-8")
    (folder / "index.json").write_text(json.dumps(entries), encoding="utf-8")
    return folder / "index.json"


ENTRIES = [
    {"id": 101, "name": "Manga Site", "lang": "en", "baseUrl": "https://site.example", "itemType": 0, "sourceCodeLanguage": 1,
     "sourceCodeUrl": "one.js", "version": "1.2.0", "isNsfw": False},
    {"id": 102, "name": "Novel Site", "lang": "en", "baseUrl": "https://novel.example", "itemType": 2, "sourceCodeLanguage": 1,
     "sourceCodeUrl": "one.js", "version": "0.1"},
    {"id": 103, "name": "Anime Site", "lang": "en", "baseUrl": "https://a.example", "itemType": 1, "sourceCodeLanguage": 1, "sourceCodeUrl": "one.js"},
    {"id": 104, "name": "Dart Site", "lang": "en", "baseUrl": "https://d.example", "itemType": 0, "sourceCodeLanguage": 0, "sourceCodeUrl": "one.dart"},
    {"id": 105, "name": "Elsewhere", "lang": "en", "baseUrl": "https://e.example", "itemType": 0, "sourceCodeLanguage": 1,
     "sourceCodeUrl": "http://evil.example/x.js"},
    {"name": ""},
]


def test_store(tmp_path):
    index = write_repository(tmp_path / "repo", ENTRIES)
    store = Store(tmp_path / "sources")
    with pytest.raises(AppError):
        store.add_repository("http://example.com/index.json")  # not https
    with pytest.raises(AppError):
        store.add_repository(str(tmp_path / "nothing.json"))
    (tmp_path / "notes.json").write_text('{"hello": 1}')
    with pytest.raises(AppError, match="no list"):
        store.add_repository(str(tmp_path / "notes.json"))
    repositories = store.add_repository(str(index))
    assert repositories == [index.resolve().as_uri()] and store.add_repository(str(index)) == repositories
    found = store.index(repositories[0])
    assert [e["name"] for e in found["extensions"]] == ["Manga Site", "Novel Site"] and found["unsupported"] == 3
    assert [e["kind"] for e in found["extensions"]] == ["manga", "novel"]
    installed = store.install(repositories[0], "101")
    assert installed["name"] == "Manga Site" and installed["version"] == "1.2.0" and store.script("101") == SCRIPT
    assert [e["id"] for e in store.installed()] == ["101"]
    with pytest.raises(AppError):
        store.install(repositories[0], "103")  # not offered: anime
    store.set_option("101", "baseUrl", "http://192.168.0.9")
    store.store_value("101", "token", "abc")
    assert store.settings("101") == {"options": {"baseUrl": "http://192.168.0.9"}, "stored": {"token": "abc"}}
    assert store.rules("101").own_hosts == {"site.example", "192.168.0.9"}
    with pytest.raises(AppError):
        store.script("../../keys")
    store.remove("101")
    assert store.installed() == [] and not list((tmp_path / "sources").glob("101*"))
    assert store.remove_repository(repositories[0]) == []


def test_store_newer_repositories(tmp_path):
    """Newer repositories name the script by pkgPath (relative to the repository), leave out the language and add a checksum."""
    index = write_repository(tmp_path / "repo", [])
    good = hashlib.sha256((tmp_path / "repo" / "one.js").read_bytes()).hexdigest()
    index = write_repository(tmp_path / "repo", [
        {"id": 201, "name": "Path Site", "lang": "en", "itemType": 0, "pkgPath": "one.js", "sha256": good},
        {"id": 202, "name": "Changed Site", "lang": "en", "itemType": 0, "pkgPath": "one.js", "sha256": "0" * 64},
        {"id": 203, "name": "Dart Path", "lang": "en", "itemType": 0, "pkgPath": "one.dart"},
    ])
    store = Store(tmp_path / "sources")
    address = store.add_repository(str(index))[0]
    found = store.index(address)
    assert [e["name"] for e in found["extensions"]] == ["Changed Site", "Path Site"] and found["unsupported"] == 1
    assert store.install(address, "201")["name"] == "Path Site" and store.script("201") == SCRIPT
    with pytest.raises(AppError, match="checksum"):
        store.install(address, "202")
    assert [e["id"] for e in store.installed()] == ["201"]


def test_pictures_and_downloads(tmp_path, site):
    index = write_repository(tmp_path / "repo", [dict(ENTRIES[0], baseUrl=site.base)])
    imported = []
    sources = Sources(tmp_path / "sources", lambda: tmp_path / "downloads", imported.append)
    address = sources.store.add_repository(str(index))[0]
    sources.store.install(address, "101")
    referer = {"Referer": "https://site.example/"}
    tokens = sources.picture_tokens("101", [{"url": f"{site.base}/img/1", "headers": referer}, "not an address",
                                            {"url": f"{site.base}/img/1", "headers": referer}, f"{site.base}/html-not-picture"])
    assert tokens[0].startswith("remote/") and tokens[1] is None and tokens[0] == tokens[2]  # the same picture, the same address
    data, kind = sources.picture(tokens[0].split("/")[1])
    assert data == PNG + b"/img/1" and kind == "image/png"
    with pytest.raises(KeyError):
        sources.picture(tokens[3].split("/")[1])  # HTML is never served as a picture
    with pytest.raises(KeyError):
        sources.picture("unknown")
    with pytest.raises(AppError):
        sources.picture_tokens("999", [])

    pages = [{"url": f"{site.base}/img/{n}", "headers": referer} for n in range(1, 4)]
    job = sources.download("101", {"name": "Witch: Hat?", "author": "Kamome", "genre": ["Fantasy"]},
                           {"name": "Chapter 12.5 - The Lake", "url": "/c/12.5"}, pages)
    with pytest.raises(AppError):
        sources.download("101", {"name": "Witch: Hat?"}, {"name": "Chapter 12.5 - The Lake", "url": "/c/12.5"}, pages)
    for _ in range(100):
        if sources.downloads()[0]["state"] not in ("waiting", "running"):
            break
        time.sleep(0.05)
    state = sources.downloads()[0]
    assert state["state"] == "done", state
    assert state["id"] == job["id"] and state["done"] == 3
    path = tmp_path / "downloads" / "Witch Hat" / "Witch Hat - c012.5 - Chapter 12.5 - The Lake.cbz"
    assert imported == [[str(path)]]
    with zipfile.ZipFile(path) as archive:
        assert archive.namelist() == ["ComicInfo.xml", "001.png", "002.png", "003.png"]
        info = archive.read("ComicInfo.xml").decode()
        assert "<Series>Witch Hat</Series>" in info and "<Number>12.5</Number>" in info and "<Genre>Fantasy</Genre>" in info

    broken = sources.download("101", {"name": "Other"}, {"name": "Chapter 1", "url": "/c/1"}, [{"url": f"{site.base}/img/1"}])
    for _ in range(100):
        state = next(j for j in sources.downloads() if j["id"] == broken["id"])
        if state["state"] not in ("waiting", "running"):
            break
        time.sleep(0.05)
    assert state["state"] == "failed" and "403" in state["error"]  # no Referer: the site refuses
    assert not list((tmp_path / "downloads" / "Other").glob("*"))

    def settled(job_id):
        for _ in range(100):
            state = next(j for j in sources.download_state()["jobs"] if j["id"] == job_id)
            if state["state"] not in ("waiting", "running"):
                return state
            time.sleep(0.05)
        return state

    with pytest.raises(AppError):
        sources.retry_download(job["id"])  # finished downloads are not tried again
    assert sources.retry_download(broken["id"])["state"] == "waiting"
    assert settled(broken["id"])["state"] == "failed"

    sources.pause_downloads(True)
    assert sources.download_state()["paused"] is True
    later = sources.download("101", {"name": "Later"}, {"name": "Chapter 2", "url": "/c/2"}, pages[:1])
    time.sleep(0.3)
    assert next(j for j in sources.download_state()["jobs"] if j["id"] == later["id"])["state"] == "waiting"
    sources.pause_downloads(False)
    finished = settled(later["id"])
    assert finished["state"] == "done" and finished["bytes"] == len(PNG + b"/img/1")
    sources.clear_downloads()
    assert sources.download_state()["jobs"] == []


def test_helpers():
    assert safe_name('a<b>:c"/d\\e|f?g*  .') == "a b c d e f g"
    assert sniff(PNG) == ("image/png", ".png") and sniff(b"<html>") is None


def test_whole_address():
    from tempestread.sources.fetch import whole_address
    assert whole_address("https://a.com/search?text=one piece&x=1") == "https://a.com/search?text=one%20piece&x=1"
    assert whole_address("https://a.com/s?q=caf%C3%A9") == "https://a.com/s?q=caf%C3%A9"  # encoded stays as it is
    assert whole_address("https://a.com/s?q=café#top") == "https://a.com/s?q=caf%C3%A9#top"
