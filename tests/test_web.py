import hashlib
import json
import threading
import urllib.error
import urllib.request
from datetime import datetime
from http.server import ThreadingHTTPServer

import pytest

from common.config import load_config
from web import api
from web.sample import build_demo
from web.server import App, make_handler


@pytest.fixture
def demo(tmp_path, monkeypatch):
    monkeypatch.setattr("common.features._loaded", {})  # core only: modules bring their own samples and tests
    cfg = load_config()
    cfg["search"]["mode"] = "keyword"
    cfg["models"]["ollama_url"] = "http://127.0.0.1:9"  # never reach a real Ollama in tests
    conn = build_demo(cfg, tmp_path / "demo")
    yield cfg, conn, tmp_path / "demo" / "library"
    conn.close()


def test_overview_has_courses_deadlines_and_cloud(demo):
    cfg, conn, _ = demo
    o = api.overview(conn, cfg)
    assert {c["code"] for c in o["courses"]} == {"CSE 341", "MTH 306", "EE 202", "CSE 331"}
    assert o["counts"]["files"] == 9
    assert o["upcoming"] and all(d["days_left"] is not None for d in o["upcoming"])
    assert o["cloud"]["spent_usd"] == pytest.approx(0.37)  # only API calls cost money
    assert o["cloud"]["calls_by_provider"] == {"claude_code": 3, "api": 1}
    assert any(g["name"] == "Laplace transforms" for g in o["gaps"])  # no notes mention it


def test_search_results_cite_and_link_to_page(demo):
    cfg, conn, _ = demo
    r = api.search_api(conn, cfg, "load-use hazard stall")
    top = r["results"][0]
    assert top["source_name"] == "Lecture 03 - Pipelining.pdf" and top["page"] == 2
    assert top["open_url"] == f"/files/{top['item_id']}#page=2"
    assert top["citation"].endswith("p.2")
    none = api.search_api(conn, cfg, "quantum chromodynamics")
    assert none["results"] == [] and none["message"] == api.NOT_FOUND


def test_grade_and_needed_on_final(demo):
    cfg, conn, _ = demo
    cid = conn.execute("SELECT id FROM courses WHERE code = 'MTH 306'").fetchone()[0]
    g = api.grade_summary(conn, cid)
    # Graded: PS3 96 (w4) and midterm 88 (w25) -> 89.1
    assert g["current"] == pytest.approx((96 * 4 + 88 * 25) / 29, abs=0.1)
    assert g["final"]["title"] == "Final exam" and set(g["final"]["needed"]) == {"90", "80"}


def test_update_assignment_validates(demo):
    cfg, conn, _ = demo
    aid = conn.execute("SELECT id FROM assignments WHERE status = 'todo' LIMIT 1").fetchone()[0]
    assert api.update_assignment(conn, aid, {"status": "submitted"})["status"] == "submitted"
    with pytest.raises(ValueError):
        api.update_assignment(conn, aid, {"status": "done-ish"})
    with pytest.raises(KeyError):
        api.update_assignment(conn, 99999, {"status": "todo"})


def test_chat_preview_points_to_sources_never_guesses(demo):
    cfg, conn, _ = demo
    r = api.chat_preview(conn, cfg, "integrating factor", course="MTH 306 Differential Equations")
    assert r["sources"] and r["sources"][0]["source_name"] == "Week 3 Notes.pdf"
    r = api.chat_preview(conn, cfg, "quantum chromodynamics")
    assert not r["sources"] and api.NOT_FOUND in r["reply"]


def test_study_cards_and_plan(demo):
    cfg, conn, _ = demo
    s = api.study(conn, datetime.now())
    assert len(s["cards_due"]) == 6 and s["cards_total"] == 8
    assert len(s["plan"]) == 4


def test_http_server_routes_and_originals_untouched(demo):
    cfg, conn, lib = demo
    before = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in lib.rglob("*.pdf")}
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(cfg)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    get = lambda path: urllib.request.urlopen(base + path, timeout=10)
    try:
        assert b"Study Hub" in get("/").read()
        assert get("/static/app.js").status == 200
        data = json.loads(get("/api/search?q=AMAT").read())
        item = data["results"][0]["item_id"]
        assert get(f"/files/{item}").read()[:4] == b"%PDF"
        page = lib / "saved page.html"
        page.write_text("<script>fetch('/api/settings')</script>")
        conn.execute("INSERT INTO items(course_id, type, path, sha256) VALUES (1, 'web', ?, 'x')", (str(page),))
        conn.commit()
        saved = conn.execute("SELECT id FROM items WHERE type = 'web'").fetchone()[0]
        assert get(f"/files/{saved}").headers["Content-Security-Policy"] == "sandbox"
        assert get(f"/thumb/{item}/1.png").read()[:8] == b"\x89PNG\r\n\x1a\n"
        for bad in ("/static/../server.py", "/files/99999", "/thumb/1/999.png", "/api/nope"):
            with pytest.raises(urllib.error.HTTPError) as e:
                get(bad)
            assert e.value.code == 404
        req = urllib.request.Request(base + "/api/assignments/1", data=b'{"status": "bogus"}', method="POST",
                                     headers={"Content-Type": "application/json"})
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(req, timeout=10)
        assert e.value.code == 400
    finally:
        httpd.shutdown()
        httpd.server_close()
    assert before == {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in lib.rglob("*.pdf")}


def test_settings_persist_and_validate(demo):
    cfg, conn, _ = demo
    assert api.get_settings(conn) == {"settings": {}, "updated_at": None}
    api.save_settings(conn, {"theme": "forest", "hidden": ["chat"]})
    assert api.get_settings(conn)["settings"] == {"theme": "forest", "hidden": ["chat"]}
    with pytest.raises(ValueError):
        api.save_settings(conn, ["not", "an", "object"])
    with pytest.raises(ValueError):
        api.save_settings(conn, {"x": "y" * 30_000})


def test_cloud_switch_overrides_config_and_never_caps(demo):
    cfg, conn, _ = demo
    cfg["cloud"]["enabled"] = False
    c = api.cloud(conn, cfg)
    assert c["enabled"] is False and c["calls"] == 4 and "cap_usd" not in c
    assert api.set_cloud_enabled(conn, cfg, True)["enabled"] is True
    assert api.cloud_enabled(conn, cfg) is True
    with pytest.raises(ValueError):
        api.set_cloud_enabled(conn, cfg, "yes")
