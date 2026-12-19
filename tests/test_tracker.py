"""Phase 2 tracker: CRUD, grade maths, syllabus drafts (mock cloud), calendar sync (mock calendar)."""
import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from common import cloud
from common.config import load_config
from common.db import connect
from tests.fixtures import make_pdf
from tracker import calendar_sync as cs
from tracker import store, syllabus


@pytest.fixture
def env(tmp_path):
    cfg = load_config()
    cfg["paths"]["data_dir"] = str(tmp_path / "data")
    cfg["calendar"]["backend"] = "mock"
    conn = connect(cfg["paths"]["data_dir"])
    cid = store.save_course(conn, {"name": "CSE 365 Computer Security", "code": "CSE 365"})["id"]
    yield cfg, conn, cid, tmp_path
    conn.close()


# ---------------------------------------------------------------- store

def test_crud_validates_and_normalises(env):
    cfg, conn, cid, _ = env
    a = store.create_item(conn, "assignment", {"course_id": cid, "title": "HW1", "due_at": "2027-02-03 23:59:30",
                                               "weight": 7.5})
    assert a["due_at"] == "2027-02-03T23:59" and a["status"] == "todo" and a["source"] == "manual"
    assert store.update_item(conn, "assignment", a["id"], {"score": 92})["status"] == "graded"
    e = store.create_item(conn, "exam", {"course_id": cid, "title": "Midterm", "exam_at": "2027-03-10"})
    assert e["exam_at"] == "2027-03-10"
    for bad in ({"title": "x", "due_at": "Feb 3"}, {"title": "", "due_at": "2027-02-03"},
                {"title": "x", "due_at": "2027-02-30"}, {"title": "x", "due_at": "2027-02-03", "weight": 120},
                {"title": "x", "due_at": "2027-02-03", "kind": "essayish"}):
        with pytest.raises(ValueError):
            store.create_item(conn, "assignment", {"course_id": cid, **bad})
    with pytest.raises(KeyError):
        store.create_item(conn, "assignment", {"course_id": 999, "title": "x", "due_at": "2027-02-03"})
    store.delete_item(conn, "assignment", a["id"])
    with pytest.raises(KeyError):
        store.get_item(conn, "assignment", a["id"])


def test_course_policy_and_categories(env):
    cfg, conn, cid, _ = env
    c = store.save_course(conn, {"ai_policy_level": "limited", "ai_policy": "Explain only.",
                                 "categories": [{"name": "Homework", "weight": 30}, {"name": "Final", "weight": 30}]},
                          cid)
    assert c["ai_policy_level"] == "limited" and len(store.categories(conn, cid)) == 2
    with pytest.raises(ValueError):
        store.save_course(conn, {"categories": [{"name": "A", "weight": 70}, {"name": "B", "weight": 40}]}, cid)
    with pytest.raises(ValueError):
        store.save_course(conn, {"ai_policy_level": "sometimes"}, cid)
    with pytest.raises(ValueError):
        store.save_course(conn, {"name": "CSE 365 Computer Security"})  # duplicate name


def test_needed_on_final(env):
    cfg, conn, cid, _ = env
    assert store.needed_on_final(conn, cid, 90)["needed"] is None
    store.create_item(conn, "assignment", {"course_id": cid, "title": "HW", "due_at": "2027-02-01", "weight": 30,
                                           "score": 90})
    store.create_item(conn, "exam", {"course_id": cid, "title": "Midterm", "exam_at": "2027-03-01", "weight": 30,
                                     "score": 80})
    store.create_item(conn, "exam", {"course_id": cid, "title": "Final exam", "exam_at": "2027-05-10", "weight": 40})
    # Earned 30*90 + 30*80 = 5100 of 6000 graded. For 85 overall: (8500 - 5100) / 40 = 85.
    r = store.needed_on_final(conn, cid, 85)
    assert r["needed"] == 85.0 and r["verdict"] == "reachable"
    assert store.needed_on_final(conn, cid, 100)["verdict"] == "out of reach"
    assert store.needed_on_final(conn, cid, 50)["verdict"] == "already safe"


# ---------------------------------------------------------------- syllabus

PARSED = {
    "course": {"code": "CSE 365", "name": "Computer Security", "term": "Spring 2027",
               "ai_policy": "No AI-written code.", "ai_policy_level": "limited", "ai_policy_page": 1},
    "grade_categories": [{"name": "Homework", "weight": 30, "drop_lowest": 0, "page": 1},
                         {"name": "Final", "weight": 40, "drop_lowest": None, "page": 1}],
    "assignments": [
        {"title": "HW1", "kind": "homework", "category": "Homework", "due": "2027-02-03T23:59", "weight": None,
         "description": None, "page": 2},
        {"title": "HW2", "kind": "homework", "category": "Homework", "due": "2027-02-17", "weight": None,
         "description": None, "page": 2},
        {"title": "HW3", "kind": "homework", "category": "Homework", "due": "TBD", "weight": None,
         "description": None, "page": 2},
        {"title": "Lab 1", "kind": "worksheet", "category": None, "due": "2027-02-10", "weight": 5,
         "description": None, "page": 2}],
    "exams": [{"title": "Final exam", "date": "2027-05-12T08:00", "duration_min": 180, "weight": None,
               "category": "Final", "location": "Knox 20", "topics": "All", "page": 2}],
    "topics": [{"week": 1, "name": "Threat models", "page": 2}],
    "warnings": [],
}


class Runner:
    def __init__(self, parsed=PARSED):
        self.calls = []
        self.parsed = parsed

    def __call__(self, conn, cfg, job_type, prompt, *, schema=None, system=None, stdin_text=None, images=()):
        self.calls.append({"job": job_type, "prompt": prompt, "schema": schema, "text": stdin_text})
        return cloud.CloudResult(text="", provider="mock", model="mock-1", structured=json.loads(json.dumps(self.parsed)))


@pytest.fixture
def pdf(tmp_path):
    p = tmp_path / "syllabus.pdf"
    make_pdf(p, ["CSE 365 syllabus. Grading: Homework 30%, Final 40%. " * 5, "Schedule: HW1 due Feb 3. " * 10])
    return p


def test_parse_makes_a_draft_only_and_caches_by_hash(env, pdf):
    cfg, conn, cid, _ = env
    before = pdf.read_bytes()
    run = Runner()
    d = syllabus.parse_syllabus(conn, cfg, pdf, "CSE 365 Computer Security", runner=run)
    assert d["status"] == "pending" and not d["cached"]
    assert run.calls[0]["job"] == "syllabus" and "=== Page 2 ===" in run.calls[0]["text"]
    assert run.calls[0]["schema"]["required"] == list(syllabus.SCHEMA["properties"])
    # Not saved yet: review comes first.
    assert conn.execute("SELECT COUNT(*) FROM assignments").fetchone()[0] == 0
    a = {x["title"]: x for x in d["draft"]["assignments"]}
    assert a["HW3"]["due"] is None and a["HW3"]["include"] is False      # TBD: flagged, not saved
    assert any("TBD" in w for w in d["draft"]["warnings"])
    assert a["Lab 1"]["kind"] == "other"                                 # unknown kind normalised
    assert a["HW1"]["weight"] == 15 and a["HW1"]["weight_from_category"]  # 30% split over 2 dated HWs
    again = syllabus.parse_syllabus(conn, cfg, pdf, "CSE 365 Computer Security", runner=run)
    assert again["cached"] and again["id"] == d["id"] and len(run.calls) == 1  # never paid twice
    assert pdf.read_bytes() == before


def test_parse_respects_cloud_switch(env, pdf):
    cfg, conn, cid, _ = env
    cfg["cloud"]["enabled"] = False
    with pytest.raises(cloud.CloudDisabled):
        syllabus.parse_syllabus(conn, cfg, pdf, "CSE 365 Computer Security")  # real cloud.run, switch off


def test_apply_reviewed_draft_and_reapply_updates(env, pdf):
    cfg, conn, cid, _ = env
    d = syllabus.parse_syllabus(conn, cfg, pdf, "CSE 365 Computer Security", runner=Runner())
    reviewed = json.loads(json.dumps(d["draft"]))
    reviewed["assignments"][1]["due"] = "2027-02-18"          # reviewer fixes a date
    reviewed["assignments"][3]["include"] = False             # and drops the lab
    r = syllabus.apply_draft(conn, d["id"], reviewed)
    assert r["assignments_added"] == 2 and r["exams_added"] == 1 and r["topics_added"] == 1
    rows = {x["title"]: dict(x) for x in conn.execute("SELECT * FROM assignments")}
    assert set(rows) == {"HW1", "HW2"} and rows["HW2"]["due_at"] == "2027-02-18" and rows["HW1"]["weight"] == 15
    final = conn.execute("SELECT * FROM exams").fetchone()
    assert final["weight"] == 40 and final["duration_min"] == 180      # weight filled from "Final" category
    course = conn.execute("SELECT * FROM courses WHERE id = ?", (cid,)).fetchone()
    assert course["ai_policy_level"] == "limited" and course["ai_policy"] == "No AI-written code."
    with pytest.raises(ValueError):
        syllabus.apply_draft(conn, d["id"], reviewed)                  # already applied
    # A new parse of an updated syllabus updates the same items instead of duplicating them.
    d2 = syllabus.parse_syllabus(conn, cfg, pdf, "CSE 365 Computer Security", runner=Runner(), force=True)
    r2 = syllabus.apply_draft(conn, d2["id"])
    assert r2["assignments_added"] == 1 and r2["assignments_updated"] == 2  # Lab 1 new, HW1/HW2 updated
    assert conn.execute("SELECT COUNT(*) FROM assignments").fetchone()[0] == 3


def test_apply_is_all_or_nothing(env, pdf):
    cfg, conn, cid, _ = env
    d = syllabus.parse_syllabus(conn, cfg, pdf, "CSE 365 Computer Security", runner=Runner())
    reviewed = json.loads(json.dumps(d["draft"]))
    reviewed["assignments"][2]["include"] = True               # HW3 has no date
    with pytest.raises(ValueError):
        syllabus.apply_draft(conn, d["id"], reviewed)
    assert conn.execute("SELECT COUNT(*) FROM assignments").fetchone()[0] == 0
    assert syllabus.get_draft(conn, d["id"])["status"] == "pending"


def test_scanned_pdf_is_refused_before_any_cloud_call(env, tmp_path):
    cfg, conn, cid, _ = env
    p = tmp_path / "scan.pdf"
    make_pdf(p, ["", ""])
    run = Runner()
    with pytest.raises(ValueError):
        syllabus.parse_syllabus(conn, cfg, p, "X", runner=run)
    assert run.calls == []


# ---------------------------------------------------------------- calendar events

def _item(**kw):
    base = {"type": "assignment", "id": 1, "title": "HW1", "code": "CSE 365", "kind": "homework", "weight": 7.5,
            "status": "todo", "due_at": "2027-02-03T23:59"}
    base.update(kw)
    return base


def test_event_times_dst_and_all_day():
    cfg = load_config()
    # DST starts 2027-03-14 in New York. Both sides keep their wall-clock time plus the zone name,
    # so Google applies the right offset; no fixed UTC offset is ever sent.
    before = cs.build_event(_item(due_at="2027-03-13T23:59"), cfg)
    after = cs.build_event(_item(due_at="2027-03-15T23:59"), cfg)
    for ev, day in ((before, "13"), (after, "15")):
        assert ev["end"] == {"dateTime": f"2027-03-{day}T23:59:00", "timeZone": "America/New_York"}
        assert ev["start"]["dateTime"] == f"2027-03-{day}T23:29:00"
        assert "+" not in ev["end"]["dateTime"] and "Z" not in ev["end"]["dateTime"]
    # Fall back (2027-11-07): 1:30 AM happens twice; still sent as wall time + zone.
    assert cs.build_event(_item(due_at="2027-11-07T01:30"), cfg)["end"]["dateTime"] == "2027-11-07T01:30:00"
    allday = cs.build_event(_item(due_at="2027-12-31"), cfg)
    assert allday["start"] == {"date": "2027-12-31"} and allday["end"] == {"date": "2028-01-01"}  # exclusive end
    exam = cs.build_event({"type": "exam", "id": 4, "title": "Final", "code": "CSE 365", "exam_at": "2027-05-12T08:00",
                           "duration_min": 180, "weight": 40, "location": "Knox 20"}, cfg)
    assert exam["end"]["dateTime"] == "2027-05-12T11:00:00" and exam["transparency"] == "opaque"
    assert exam["extendedProperties"]["private"]["studyhub_key"] == "exam-4"
    assert cs.build_event(_item(status="submitted"), cfg)["summary"].startswith("✓ ")


# ---------------------------------------------------------------- calendar sync

def _events(mock, cal):
    return mock.calendars[cal]["events"]


def test_sync_creates_updates_and_never_duplicates(env):
    cfg, conn, cid, _ = env
    mock = cs.MockCalendar()
    a = store.create_item(conn, "assignment", {"course_id": cid, "title": "HW1", "due_at": "2027-02-03T23:59"})
    store.create_item(conn, "exam", {"course_id": cid, "title": "Midterm", "exam_at": "2027-03-10T14:00"})
    r = cs.sync(conn, cfg, "test", backend=mock)
    cal = r["calendar_id"]
    assert r["calendar_created"] and r["created"] == 2 and not r["errors"]
    assert mock.calendars[cal]["summary"] == "Study Hub TEST (safe to delete)"
    assert mock.calendars[cal]["timeZone"] == "America/New_York"
    # Second run: nothing changed, so no writes at all.
    mock.calls.clear()
    r = cs.sync(conn, cfg, "test", backend=mock)
    assert r["unchanged"] == 2 and not {"insert", "update", "delete"} & set(mock.calls)
    # Edit -> the same event is updated, never a second one.
    eid = conn.execute("SELECT event_id FROM calendar_links WHERE kind='assignment'").fetchone()[0]
    store.update_item(conn, "assignment", a["id"], {"due_at": "2027-02-05T17:00", "title": "HW1 (extended)"})
    r = cs.sync(conn, cfg, "test", backend=mock)
    assert r["updated"] == 1 and len(_events(mock, cal)) == 2
    assert _events(mock, cal)[eid]["summary"] == "CSE 365: HW1 (extended)"
    assert _events(mock, cal)[eid]["end"]["dateTime"] == "2027-02-05T17:00:00"
    # Delete in the app -> event removed.
    store.delete_item(conn, "assignment", a["id"])
    r = cs.sync(conn, cfg, "test", backend=mock)
    assert r["deleted"] == 1 and len(_events(mock, cal)) == 1


def test_sync_recovers_from_hand_deleted_event_and_lost_links(env):
    cfg, conn, cid, _ = env
    mock = cs.MockCalendar()
    a = store.create_item(conn, "assignment", {"course_id": cid, "title": "HW1", "due_at": "2027-02-03T23:59"})
    cal = cs.sync(conn, cfg, "test", backend=mock)["calendar_id"]
    # Someone deletes the event in Google, then the item changes: it is re-created (app is the source of truth).
    _events(mock, cal).clear()
    store.update_item(conn, "assignment", a["id"], {"weight": 10})
    r = cs.sync(conn, cfg, "test", backend=mock)
    assert r["created"] == 1 and len(_events(mock, cal)) == 1
    # The link table is lost (say, a restored database): the private key finds the event, no duplicate.
    conn.execute("DELETE FROM calendar_links")
    conn.commit()
    r = cs.sync(conn, cfg, "test", backend=mock)
    assert r["recovered"] == 1 and r["created"] == 0 and len(_events(mock, cal)) == 1


def test_real_calendar_locked_until_clean_test_and_dry_run_writes_nothing(env):
    cfg, conn, cid, _ = env
    mock = cs.MockCalendar()
    store.create_item(conn, "assignment", {"course_id": cid, "title": "HW1", "due_at": "2027-02-03"})
    with pytest.raises(cs.CalendarError):
        cs.sync(conn, cfg, "real", backend=mock)
    r = cs.sync(conn, cfg, "dry_run", backend=mock)
    assert r["created"] == 1 and r["calendar_created"] and mock.calls == [] and mock.calendars == {}
    assert conn.execute("SELECT COUNT(*) FROM calendar_links").fetchone()[0] == 0
    # A test run with an error does not unlock the real calendar.
    mock.fail_on = {"insert"}
    r = cs.sync(conn, cfg, "test", backend=mock)
    assert r["errors"] and not cs._settings._setting(conn, cs.TEST_PASSED_KEY)
    mock.fail_on = set()
    assert not cs.sync(conn, cfg, "test", backend=mock)["errors"]
    r = cs.sync(conn, cfg, "real", backend=mock)
    assert r["calendar_name"] == "School" and r["created"] == 1
    assert len(mock.calendars) == 2  # test and School are separate calendars
    eid = conn.execute("SELECT calendar_event_id FROM assignments").fetchone()[0]
    assert eid in _events(mock, r["calendar_id"])  # real event ID is stored on the assignment
    # Now the preview compares against the School calendar: nothing to do.
    assert cs.sync(conn, cfg, "dry_run", backend=mock)["unchanged"] == 1


def test_never_writes_a_personal_calendar(env):
    cfg, conn, cid, _ = env
    for bad in ("primary", "christian@gmail.com"):
        cs._settings._set(conn, cs.IDS_KEY, {"test": bad})
        with pytest.raises(cs.CalendarError):
            cs.sync(conn, cfg, "test", backend=cs.MockCalendar())


def test_google_backend_sends_expected_requests():
    """GoogleCalendar against Google's own HTTP mock: no network, real client library."""
    pytest.importorskip("googleapiclient")
    from googleapiclient.discovery import build
    from googleapiclient.http import HttpMockSequence

    from tracker.gcal import GoogleCalendar

    seq = HttpMockSequence([
        ({"status": "200"}, json.dumps({"id": "abc@group.calendar.google.com"})),
        ({"status": "200"}, json.dumps({"items": []})),
        ({"status": "200"}, json.dumps({"id": "ev1"})),
        ({"status": "200"}, json.dumps({"id": "ev1", "status": "cancelled"})),
        ({"status": "404"}, json.dumps({"error": {"code": 404}})),
    ])
    svc = build("calendar", "v3", http=seq, static_discovery=True)
    g = GoogleCalendar(svc)
    assert g.create_calendar("School", "America/New_York") == "abc@group.calendar.google.com"
    assert g.find_by_key("abc@group.calendar.google.com", "assignment-1") is None
    assert g.insert("abc@group.calendar.google.com", {"summary": "x"}) == "ev1"
    with pytest.raises(cs.EventGone):
        g.update("abc@group.calendar.google.com", "ev1", {"summary": "y"})  # cancelled = deleted by hand
    with pytest.raises(cs.EventGone):
        g.delete("abc@group.calendar.google.com", "ev1")


# ---------------------------------------------------------------- HTTP (demo mode)

def test_http_tracker_flow_in_demo(tmp_path):
    from web.sample import build_demo
    from web.server import App, make_handler

    cfg = load_config()
    cfg["search"]["mode"] = "keyword"
    cfg["models"]["ollama_url"] = "http://127.0.0.1:9"
    build_demo(cfg, tmp_path / "demo").close()
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(cfg)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"

    def call(path, body=None, ctype="application/json"):
        data = body if isinstance(body, bytes) or body is None else json.dumps(body).encode()
        req = urllib.request.Request(base + path, data=data, method="POST" if data is not None else "GET",
                                     headers={"Content-Type": ctype})
        return json.loads(urllib.request.urlopen(req, timeout=10).read())

    try:
        pdf = (tmp_path / "demo" / "Sample syllabus - CSE 365.pdf").read_bytes()
        draft = call("/api/syllabus/parse?course=CSE%20365%20Computer%20Security&name=s.pdf", pdf, "application/pdf")
        assert draft["status"] == "pending" and draft["draft"]["course"]["ai_policy_level"] == "limited"
        assert call("/api/tracker")["drafts"][0]["id"] == draft["id"]
        r = call(f"/api/syllabus/drafts/{draft['id']}/apply", {"draft": draft["draft"]})
        assert r["assignments_added"] == 5
        cid = r["course_id"]
        new = call("/api/assignments", {"course_id": cid, "title": "Extra credit", "due_at": "2027-04-01"})
        assert call(f"/api/assignments/{new['id']}", {"delete": True})["deleted"]
        assert call("/api/calendar")["backend"] == "mock"
        assert call("/api/calendar/sync", {"mode": "test"})["created"] > 0
        assert call("/api/courses/1/needed?target=90")["target"] == 90
        with pytest.raises(urllib.error.HTTPError) as e:   # cross-site form posts are refused
            call("/api/calendar/sync", b"mode=test", "application/x-www-form-urlencoded")
        assert e.value.code == 415
        with pytest.raises(urllib.error.HTTPError) as e:
            call("/api/syllabus/parse?course=X", b"not a pdf", "application/pdf")
        assert e.value.code == 400
    finally:
        httpd.shutdown()
        httpd.server_close()
