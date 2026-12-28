"""Launcher, money, internships, reference and grades: storage rules and date and money maths."""
from datetime import date, datetime

import pytest

from common.db import connect
from common.features import features
from features import career, links, money


class Ctx:
    demo = False
    on_this_pc = False

    def __init__(self, conn):
        self.conn, self.query, self.body, self.now, self.cfg = conn, {}, {}, datetime(2027, 2, 10, 9, 0), {}
        self.kv = {}

    def setting(self, k, default=None):
        return self.kv.get(k, default)

    def set_setting(self, k, v):
        self.kv[k] = v


@pytest.fixture
def ctx(tmp_path):
    conn = connect(tmp_path)
    yield Ctx(conn)
    conn.close()


def call(ctx, fid, method, path="", body=None):
    route, args = features()[fid].match(method, [p for p in path.split("/") if p])
    ctx.body = body or {}
    return route.handler(ctx, **args)


def test_links_block_script_addresses(ctx):
    assert links.clean_url("github.com") == "https://github.com"
    assert links.clean_url("localhost:3000/x") == "https://localhost:3000/x"
    assert links.clean_url("vscode://") == "vscode://"
    for bad in ("javascript:alert(1)", "JAVASCRIPT:alert(1)", "data:text/html,x", "java\nscript:x", "file:///c:/x", "program:/bin/sh", ""):
        with pytest.raises(ValueError):
            links.clean_url(bad)
    i = call(ctx, "links", "POST", "", {"title": "A", "url": "a.com"})["id"]
    call(ctx, "links", "POST", f"{i}/used")
    assert call(ctx, "links", "GET")["items"][0]["uses"] == 1


def test_next_charge_keeps_month_end():
    a = date(2027, 1, 31)
    assert money.next_charge(a, "monthly", date(2027, 2, 1)) == date(2027, 2, 28)
    assert money.next_charge(a, "monthly", date(2027, 3, 1)) == date(2027, 3, 31)
    assert money.next_charge(a, "yearly", date(2027, 2, 1)) == date(2028, 1, 31)
    assert money.next_charge(date(2027, 2, 1), "weekly", date(2027, 2, 9)) == date(2027, 2, 15)
    assert money.next_charge(date(2027, 2, 10), "monthly", date(2027, 2, 10)) == date(2027, 2, 10)


def test_month_budget_counts_upcoming_subscriptions_once(ctx):
    call(ctx, "money", "POST", "transactions", {"amount": "$1,000.10", "day": "2027-02-01", "category": "Rent and bills"})
    call(ctx, "money", "POST", "transactions", {"amount": 0.2, "day": "2027-02-28", "category": "Food"})
    call(ctx, "money", "POST", "budgets", {"budgets": {"Food": 1200}})
    s = call(ctx, "money", "POST", "subscriptions", {"name": "Music", "amount": 5.99, "anchor": "2026-12-10"})["id"]
    d = money.month_view(ctx.conn, "2027-02", date(2027, 2, 10))
    assert (d["spent"], d["upcoming_subs"], d["left"], d["days_left"]) == (100030, 599, 120000 - 100030 - 599, 19)
    call(ctx, "money", "POST", f"subscriptions/{s}/paid")
    after = money.month_view(ctx.conn, "2027-02", date(2027, 2, 10))
    assert after["upcoming_subs"] == 0 and after["left"] == d["left"]
    with pytest.raises(ValueError):
        call(ctx, "money", "POST", "transactions", {"amount": -5, "day": "2027-02-01"})


def test_bank_import_skips_duplicates_and_learns_categories(ctx):
    csv = "Account,123\nDate,Description,Amount\n02/03/2027,TIM HORTONS #12,-4.50\n02/03/2027,TIM HORTONS #12,-4.50\n02/04/2027,PAYROLL,300.00\n"
    r = call(ctx, "money", "POST", "import", {"csv": csv, "commit": True})
    assert (r["found"], r["new"]) == (3, 3)                       # two identical coffees are two purchases
    assert call(ctx, "money", "POST", "import", {"csv": csv, "commit": True})["new"] == 0
    ctx.conn.execute("UPDATE money_transactions SET category = 'Food' WHERE kind = 'expense'")
    more = call(ctx, "money", "POST", "import", {"csv": "Date,Description,Debit,Credit\n2027-02-05,TIM HORTONS #99,3.25,\n"})
    assert more["rows"][0] == {"day": "2027-02-05", "amount": 325, "kind": "expense", "note": "TIM HORTONS #99", "category": "Food"}


def test_applications_track_dates_and_follow_ups(ctx):
    i = call(ctx, "career", "POST", "", {"company": "Acme"})["id"]
    call(ctx, "career", "POST", str(i), {"stage": "applied"})
    a = call(ctx, "career", "GET")["items"][0]
    assert a["applied_on"] == "2027-02-10" and [e["stage"] for e in a["events"]] == ["saved", "applied"] and not a["attention"]
    assert "follow up" in career.attention(a, date(2027, 2, 24))
    call(ctx, "career", "POST", str(i), {"stage": "interview"})
    assert call(ctx, "career", "GET")["stats"]["response_rate"] == 100
    with pytest.raises(ValueError):
        call(ctx, "career", "POST", str(i), {"url": "javascript:alert(1)"})
    call(ctx, "career", "DELETE", str(i))
    assert not ctx.conn.execute("SELECT * FROM career_events").fetchall()


def test_reference_deleted_builtins_stay_deleted(ctx, tmp_path):
    f = call(ctx, "reference", "GET")
    assert len(f["formulas"]) > 50 and len(f["snippets"]) > 10
    call(ctx, "reference", "DELETE", f"formulas/{f['formulas'][0]['id']}")
    ctx.conn.commit()
    from features.reference import seed
    seed(ctx.conn)
    assert len(call(ctx, "reference", "GET")["formulas"]) == len(f["formulas"]) - 1


def test_grades_reads_tracker_and_checks_cutoffs(ctx):
    ctx.conn.execute("INSERT INTO courses(id, name) VALUES (1, 'CSE 341')")
    ctx.conn.execute("INSERT INTO assignments(course_id, title, weight, score) VALUES (1, 'HW', 10, 90)")
    call(ctx, "grades", "POST", "courses/1", {"credits": 4})
    c = call(ctx, "grades", "GET")["courses"][0]
    assert c["credits"] == 4 and c["items"][0]["score"] == 90 and c["cutoffs"] is None
    call(ctx, "grades", "POST", "guesses", {"guesses": {"1:assignment:1": 88}})
    d = call(ctx, "grades", "GET")
    assert d["guesses"] == {"1:assignment:1": 88} and d["courses"][0]["items"][0]["score"] == 90
    with pytest.raises(ValueError):
        call(ctx, "grades", "POST", "guesses", {"guesses": {"x": 1}})
    with pytest.raises(ValueError):
        call(ctx, "grades", "POST", "courses/1", {"cutoffs": {k: 90 for k in ("A", "A-")}})


def test_programs_start_only_from_this_pc(ctx, tmp_path, monkeypatch):
    app, opened = tmp_path / "tool.exe", []
    app.write_text("x")
    monkeypatch.setattr(links, "open_path", opened.append)
    with pytest.raises(ValueError):
        call(ctx, "links", "POST", "programs", {"path": str(app)})
    ctx.on_this_pc = True
    i = call(ctx, "links", "POST", "programs", {"path": f'"{app}"'})["id"]
    for bad in ("tool.exe", str(tmp_path / "missing.exe"), "\\\\server\\share\\x.exe", ""):
        with pytest.raises(ValueError):
            call(ctx, "links", "POST", "programs", {"path": bad})
    call(ctx, "links", "POST", f"{i}/start")
    assert opened == [str(app)] and call(ctx, "links", "GET")["items"][0]["uses"] == 1
    ctx.on_this_pc = False
    with pytest.raises(ValueError):
        call(ctx, "links", "POST", f"{i}/start")
    with pytest.raises(ValueError):                    # the ordinary edit form can't smuggle a program in
        call(ctx, "links", "POST", str(i), {"url": "program:/bin/sh"})
    assert opened == [str(app)]


def test_server_knows_which_requests_are_local(tmp_path):
    import json
    import threading
    import urllib.request
    from http.server import ThreadingHTTPServer

    from common.config import load_config
    from web.server import App, make_handler
    cfg = load_config()
    cfg["paths"]["data_dir"] = str(tmp_path)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(cfg)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        def local(**headers):
            req = urllib.request.Request(f"http://127.0.0.1:{httpd.server_port}/api/links/programs",
                                         headers={k.replace("_", "-"): v for k, v in headers.items()})
            with urllib.request.urlopen(req, timeout=10) as r:
                return json.load(r)["available"]
        assert local()
        assert not local(X_Forwarded_For="100.64.0.2")
        assert not local(Host="192.168.1.5:8765")
    finally:
        httpd.shutdown()
        httpd.server_close()
