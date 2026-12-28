import io
import json
import threading
import urllib.error
import urllib.request
import zipfile

import pytest

from common import features as mods
from common.config import load_config
from common.db import connect, get_or_create_course
from features.hub import backup
from web.server import App, Server, host_allowed, make_handler


@pytest.fixture
def example(monkeypatch):
    """The app with the _example module (quotes) switched on."""
    monkeypatch.setattr(mods, "_loaded", mods.discover(extra=("_example",)))


@pytest.fixture
def site(tmp_path, example):
    cfg = load_config()
    cfg["paths"]["data_dir"] = str(tmp_path / "data")
    cfg["search"]["mode"] = "keyword"
    httpd = Server(("127.0.0.1", 0), make_handler(App(cfg)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"

    def call(path, body=None, method=None, headers=None):
        data = body if isinstance(body, (bytes, type(None))) else json.dumps(body).encode()
        req = urllib.request.Request(base + path, data=data, method=method or ("POST" if data is not None else "GET"),
                                     headers={"Content-Type": "application/json", **(headers or {})})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                raw = r.read()
                return r.status, json.loads(raw) if "json" in r.headers["Content-Type"] else raw
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    call.data_dir, call.base = tmp_path / "data", base
    yield call
    httpd.shutdown()
    httpd.server_close()


def test_module_routes_assets_and_errors(site):
    assert site("/api/quotes", {"text": "hello world"}) == (200, {"id": 1})
    assert site("/api/quotes")[1]["items"][0]["text"] == "hello world"
    assert site("/api/quotes", {"text": " "})[0] == 400
    assert site("/api/quotes/99", method="DELETE")[0] == 404
    assert site("/api/quotes/1", method="DELETE") == (200, {"ok": True})
    page = site("/")[1].decode()
    assert '<script type="module" src="/features/quotes/quotes.js">' in page
    assert b"Hub.feature" in site("/features/quotes/quotes.js")[1]
    assert site("/features/quotes/__init__.py")[0] == 404


def test_other_sites_cannot_post_or_read(site):
    for ctype in ("text/plain", "application/x-www-form-urlencoded", "multipart/form-data; boundary=x"):
        assert site("/api/quotes", {"text": "x"}, headers={"Content-Type": ctype})[0] == 415
    assert site("/api/quotes", headers={"Host": "evil.example"})[0] == 403
    assert host_allowed("192.168.1.20:8765") and host_allowed("[::1]:8765") and not host_allowed("evil.example:8765")


def test_broken_module_is_skipped(tmp_path, monkeypatch):
    pkg = tmp_path / "features" / "broken_for_test"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text("raise RuntimeError('boom')")
    import features

    monkeypatch.setattr(features, "__path__", [*features.__path__, str(tmp_path / "features")])
    assert mods.discover(tmp_path / "features") == {}
    assert "boom" in mods.load_errors["broken_for_test"]
    mods.load_errors.clear()


def test_search_covers_modules_and_core(site):
    conn = connect(site.data_dir)
    cid = get_or_create_course(conn, "EE 202 Circuits")
    conn.execute("INSERT INTO assignments(course_id, title, due_at) VALUES (?, '100% nodal hello', '2027-01-05')", (cid,))
    conn.commit()
    site("/api/quotes", {"text": "hello 100% world"})
    groups = {g["id"]: g["results"] for g in site("/api/hub/search?q=hello%20100%25")[1]["groups"]}
    assert set(groups) == {"quotes", "deadlines"}
    assert site("/api/hub/search?q=hello_")[1]["groups"] == []  # _ is a letter here, not a wildcard


def test_failing_search_provider_is_reported(site, monkeypatch):
    monkeypatch.setattr(mods.features()["quotes"], "search_fn", lambda *a: 1 / 0)
    r = site("/api/hub/search?q=hello")[1]
    assert "ZeroDivisionError" in r["errors"]["quotes"]


def test_backup_and_restore_round_trip(site, monkeypatch):
    monkeypatch.setattr(mods.features()["quotes"], "files", ["quotes"])
    site("/api/quotes", {"text": "keep me"})
    (site.data_dir / "quotes").mkdir()
    (site.data_dir / "quotes" / "a.txt").write_text("file")
    name = site("/api/hub/backups", {})[1]["name"]
    zipped = site(f"/api/hub/backups/{name}")[1]
    site("/api/quotes/1", method="DELETE")
    site("/api/quotes", {"text": "later"})
    (site.data_dir / "quotes" / "a.txt").unlink()
    status, r = site("/api/hub/restore", zipped, headers={"Content-Type": "application/zip"})
    assert status == 200 and r["files"] == 1
    assert [q["text"] for q in site("/api/quotes")[1]["items"]] == ["keep me"]
    assert (site.data_dir / "quotes" / "a.txt").read_text() == "file"
    site(f"/api/hub/backups/{r['safety_backup']}/restore", {})  # a restore can be undone
    assert [q["text"] for q in site("/api/quotes")[1]["items"]] == ["later"]
    assert not list((site.data_dir / "tmp").iterdir())


def test_restore_refuses_bad_files(site):
    site("/api/quotes", {"text": "safe"})
    zip_type = {"Content-Type": "application/zip"}
    assert site("/api/hub/restore", b"not a zip", headers=zip_type)[0] == 400
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("manifest.json", '{"app": "study-hub", "schema_version": 1}')
        z.writestr("studyhub.db", b"garbage" * 500)
    assert "damaged" in site("/api/hub/restore", buf.getvalue(), headers=zip_type)[1]["error"]
    assert site("/api/quotes")[1]["items"][0]["text"] == "safe"
    assert site("/api/hub/backups/..%2Fstudyhub.db")[0] == 404
    for bad in ("files/quotes/../../x", "/etc/x", "files/other/x", "files/quotes/C:x", "files\\quotes\\x"):
        assert backup._safe_member(bad, ["quotes"]) is None


def test_auto_backup_once_a_day_and_export(tmp_path):
    conn = connect(tmp_path)
    get_or_create_course(conn, "Zürich 101")
    assert backup.auto(conn, tmp_path) and backup.auto(conn, tmp_path) is None
    z = zipfile.ZipFile(io.BytesIO(backup.export_tables(conn)))
    assert json.loads(z.read("json/courses.json"))[0]["name"] == "Zürich 101"
    assert not any("chunks_fts" in n for n in z.namelist())


def test_agent_tools_are_listed(example):
    tools = mods.agent_tools()
    assert tools["quotes.add"].writes and not tools["quotes.list"].writes
    assert tools["quotes.add"].schema()["required"] == ["text"]


def test_failing_demo_data_does_not_stop_the_demo(tmp_path, example, monkeypatch):
    monkeypatch.setattr(mods.features()["quotes"], "demo_fn", lambda ctx: 1 / 0)
    conn = connect(tmp_path)
    mods.seed_demo(conn, load_config())
    assert "demo data" in mods.load_errors.pop("quotes")
