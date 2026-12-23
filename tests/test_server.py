import json
import time
import urllib.error
import urllib.parse
import urllib.request

import pytest

from tempestread.api import Api
from tempestread.core import paths
from tempestread.server import Server

from .conftest import PNG, make_cbz, make_epub


@pytest.fixture
def api(tmp_path):
    api = Api(tmp_path / "data", open_url=lambda url: None)
    yield api
    api._close()


@pytest.fixture
def server(api, tmp_path):
    server = Server(api, paths.resource("ui"), tmp_path / "data" / "covers")
    server.start()
    yield server
    server.close()


def ask(url, body=None, **headers):
    data = None if body is None else json.dumps(body).encode()
    if data is not None and "Origin" not in headers:
        parts = urllib.parse.urlsplit(url)
        headers["Origin"] = f"{parts.scheme}://{parts.netloc}"
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data, headers)) as reply:
            return reply.status, reply.read(), reply.headers
    except urllib.error.HTTPError as problem:
        return problem.code, problem.read(), problem.headers


def call(root, name, values=None):
    return json.loads(ask(f"{root}/api/{name}", values or {})[1])


def wait_import(root):
    for _ in range(100):
        state = call(root, "import_state")["data"]
        if not state["running"]:
            return state
        time.sleep(0.05)
    raise AssertionError("import did not finish")


def test_import_read_and_serve_book(server, tmp_path):
    root = server.url.rsplit("/", 1)[0]
    make_epub(tmp_path / "slime1.epub", title="Slime, Vol. 1", publisher="Yen On")
    make_cbz(tmp_path / "Frieren - c001.cbz", pages=2)
    assert call(root, "import_paths", {"paths": [str(tmp_path)]})["ok"]
    assert wait_import(root)["result"]["added"] == 2
    cards = call(root, "library")["data"]
    epub = next(c for c in cards if c["kind"] == "lightnovel")
    opened = call(root, "open_item", {"item_id": epub["items"][0]["id"]})["data"]
    assert opened["type"] == "epub" and len(opened["chapters"]) == 3 and opened["toc"][0]["label"] == "Chapter 1"
    href = opened["chapters"][0]["href"].replace(" ", "%20")
    status, body, headers = ask(f"{root}/book/{epub['items'][0]['id']}/{href}")
    assert status == 200 and b"Chapter 1" in body
    assert "script-src" not in headers["Content-Security-Policy"] and "default-src 'none'" in headers["Content-Security-Policy"]
    assert ask(f"{root}/book/{epub['items'][0]['id']}/../../library.db")[0] == 404
    assert ask(f"{root}/book/nothing/OEBPS/content.opf")[0] == 404
    comic = next(c for c in cards if c["kind"] == "manga")
    status, body, headers = ask(f"{root}/page/{comic['items'][0]['id']}/0")
    assert status == 200 and body == PNG + b"\x01" and headers["Content-Type"] == "image/png"
    assert ask(f"{root}/page/{comic['items'][0]['id']}/9")[0] == 404
    assert ask(f"{root}/page/{epub['items'][0]['id']}/0")[0] == 404  # an EPUB has no comic pages
    saved = call(root, "save_progress", {"item_id": comic["items"][0]["id"], "position": {"page": 1}, "progress": 1.0, "seconds": 20})
    assert saved["data"]["finished"]
    assert ask(f"{root}/{epub['cover']}")[0] == 200


def test_strangers_are_refused(server):
    root = server.url.rsplit("/", 1)[0]
    base = f"http://127.0.0.1:{server.port}"
    assert ask(f"{base}/index.html")[0] == 404
    assert ask(f"{root}/api/library", {}, Host="evil.example")[0] == 404
    assert call(root, "_close")["ok"] is False
    assert call(root, "library", {"x": 1})["ok"] is False
    assert ask(f"{root}/index.html")[0] == 200
    # only TempestRead's own page may call: not a sandboxed frame ("null"), not another website, not without origin
    assert ask(f"{root}/api/library", {}, Origin="null")[0] == 404
    assert ask(f"{root}/api/library", {}, Origin="https://evil.example")[0] == 404
    request = urllib.request.Request(f"{root}/api/library", b"{}")
    try:
        urllib.request.urlopen(request)
        raise AssertionError("a call without origin was answered")
    except urllib.error.HTTPError as problem:
        assert problem.code == 404


def test_settings_and_themes(server):
    root = server.url.rsplit("/", 1)[0]
    assert call(root, "set_setting", {"key": "reader_size", "value": 20})["data"]["reader_size"] == 20
    assert not call(root, "set_setting", {"key": "reader_size", "value": 99})["ok"]
    assert not call(root, "set_setting", {"key": "nope", "value": 1})["ok"]
    themes = call(root, "tempest_themes")["data"]
    assert any(t["id"] == "default" for t in themes["themes"]) and themes["own"] is None
    chosen = call(root, "set_tempest_theme", {"theme": themes["themes"][-1]["id"]})["data"]
    assert chosen["own"] == themes["themes"][-1]["id"]
    assert call(root, "theme_current")["data"]["theme"]["id"] == chosen["own"]
    assert call(root, "set_tempest_theme", {"theme": None})["data"]["own"] is None
    assert not call(root, "open_link", {"url": "file:///c:/windows"})["ok"]


def test_login_without_client_id_uses_watch_registration(api):
    opened = []
    api._open_url = opened.append
    api.start_login()
    try:
        assert opened[0] == "https://anilist.co/api/v2/oauth/authorize?client_id=60871&response_type=token"
        assert api.anilist()["login"]["waiting"]
    finally:
        api.cancel_login()


def test_source_runner_is_sandboxed(server):
    root = server.url.rsplit("/", 1)[0]
    status, body, headers = ask(f"{root}/sources/runner.html")
    policy = headers["Content-Security-Policy"]
    assert status == 200 and b"runner.js" in body
    assert "sandbox allow-scripts" in policy and "allow-same-origin" not in policy and "default-src 'none'" in policy
    status, _, headers = ask(f"{root}/sources/runner.js")
    assert status == 200 and "sandbox allow-scripts" in headers["Content-Security-Policy"]
    # the main page is not sandboxed, and only the runner may use eval
    assert "unsafe-eval" not in ask(f"{root}/index.html")[2]["Content-Security-Policy"]
    assert ask(f"{root}/remote/unknown0token")[0] == 404
    assert ask(f"{root}/remote/../index.html")[0] == 404
