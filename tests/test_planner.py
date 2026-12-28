from datetime import date, datetime, timedelta

import pytest

from common.db import connect
from features.planner import calendar, goals, habits, ics, projects, quickadd, recur, reminders, review, routes, tasks
from features.planner import util as U

NOW = datetime(2027, 2, 1, 14, 0)  # a Monday


@pytest.fixture
def conn(tmp_path):
    c = connect(tmp_path)
    c.execute("INSERT INTO courses(name, code) VALUES ('CSE 341 Computer Organization', 'CSE 341')")
    c.execute("INSERT INTO assignments(course_id, title, kind, due_at, weight, status, progress) "
              "VALUES (1, 'Lab 3', 'lab', '2027-02-08T17:00', 10, 'todo', 0)")
    c.execute("INSERT INTO exams(course_id, title, exam_at, weight) VALUES (1, 'Midterm', '2027-02-04T19:00', 20)")
    projects.create(c, {"name": "Solar car"}, NOW)
    c.commit()
    yield c
    c.close()


@pytest.mark.parametrize("line, title, due", [
    ("lab report fri 5pm", "Lab report", "2027-02-05T17:00"),
    ("quiz mon", "Quiz", "2027-02-08"),                      # typed on a Monday: the next one
    ("standup mon 4pm", "Standup", "2027-02-01T16:00"),      # unless today's time is still ahead
    ("essay by next fri noon", "Essay", "2027-02-12T12:00"),
    ("meeting at 10", "Meeting", "2027-02-02T10:00"),        # 10 am has passed
    ("problems 3-5 by 2/15", "Problems 3-5", "2027-02-15"),
    ("solve problem #3 in 2 days", "Solve problem #3", "2027-02-03"),
    ("read about the sun", "Read about the sun", None),
    ('"Friday" essay tomorrow', "Friday essay", "2027-02-02"),
    ("pay rent every month on the 1st", "Pay rent", "2027-02-01"),
    ("weekly report", "Weekly report", None),
])
def test_quick_add_dates(conn, line, title, due):
    p = quickadd.parse(conn, line, NOW)
    assert (p["title"], p["due_at"]) == (title, due)


def test_quick_add_details_and_spans(conn):
    line = "wire harness thu 3-5pm #solar !high ~2h @shop"
    p = quickadd.parse(conn, line, NOW)
    assert (p["project"], p["priority"], p["est_min"], p["tags"]) == ("Solar car", 3, 120, ["shop"])
    assert (p["due_at"], p["end_at"]) == ("2027-02-04T15:00", "2027-02-04T17:00")
    assert {line[s["start"]:s["end"]] for s in p["spans"]} == {"thu", "3-5pm", "#solar", "!high", "~2h", "@shop"}
    assert quickadd.parse(conn, "CSE 341 homework", NOW)["course"] == "CSE 341"


def test_repeat_rules():
    d = date
    monthly = {"freq": "monthly", "interval": 1, "monthday": 31}
    assert recur.occurrences(monthly, d(2027, 1, 31), d(2027, 1, 1), d(2027, 4, 30)) == [
        d(2027, 1, 31), d(2027, 2, 28), d(2027, 3, 31), d(2027, 4, 30)]
    second_tue = {"freq": "monthly", "interval": 1, "nth": [2, 1]}
    assert recur.occurrences(second_tue, d(2027, 2, 9), d(2027, 2, 1), d(2027, 3, 31)) == [d(2027, 2, 9), d(2027, 3, 9)]
    # A late daily task comes back today, not on a day already gone.
    assert recur.next_after({"freq": "daily", "interval": 1}, d(2027, 1, 20), d(2027, 2, 1)) == d(2027, 2, 1)
    assert recur.next_after({"freq": "daily", "interval": 3, "after_done": True}, d(2027, 1, 20), d(2027, 2, 1)) == d(2027, 2, 4)


def test_finishing_a_repeat_makes_one_next_task_and_undo_removes_it(conn):
    t = tasks.quick_add(conn, "gym every mon 5pm", now=NOW)
    tasks.create(conn, {"title": "Pack bag", "parent_id": t["id"]}, NOW)
    nxt = tasks.set_status(conn, t["id"], "done", NOW)["next"]
    assert nxt["due_at"] == "2027-02-08T17:00" and [s["title"] for s in nxt["subtasks"]] == ["Pack bag"]
    tasks.set_status(conn, t["id"], "todo", NOW)
    assert [x["id"] for x in tasks.list_open(conn, now=NOW)] == [t["id"]]


def test_delete_restore_and_bad_input(conn):
    t = tasks.create(conn, {"title": "A", "subtasks": ["one", "two"]}, NOW)
    tasks.delete(conn, t["subtasks"][0]["id"], NOW - timedelta(hours=1))
    tasks.delete(conn, t["id"], NOW)
    assert tasks.list_open(conn, now=NOW) == []
    assert [s["title"] for s in tasks.restore(conn, t["id"], NOW)["subtasks"]] == ["two"]
    for bad in ({"title": ""}, {"title": "x", "priority": 9}, {"title": "x", "due_at": "soon"}, {"title": "x", "project_id": 99}):
        with pytest.raises(ValueError):
            tasks.create(conn, bad, NOW)


def test_breakdown_spreads_steps_and_leaves_the_assignment_alone(conn):
    steps = projects.breakdown(conn, {"template": "lab_report", "assignment_id": 1}, NOW)["created"]
    dues = [s["due_at"] for s in steps]
    assert dues == sorted(dues) and dues[-1] == "2027-02-08" and steps[0]["course"].startswith("CSE 341")
    assert conn.execute("SELECT status, progress FROM assignments").fetchone()[:] == ("todo", 0)


def test_project_next_step_and_stuck(conn):
    assert projects.list_projects(conn, now=NOW)[0]["stuck"]
    tasks.create(conn, {"title": "Order parts", "project_id": 1}, NOW)
    p = projects.get(conn, 1, NOW)
    assert not p["stuck"] and p["next"]["title"] == "Order parts" and len(p["tasks"]) == 1
    projects.delete(conn, 1)
    assert tasks.list_open(conn, now=NOW)[0]["project_id"] is None


def test_calendar_combines_everything_and_respects_breaks(conn):
    c = calendar.save_class(conn, {"course_id": 1, "days": [0, 2], "start_time": "10:00", "end_time": "10:50"})
    calendar.add_break(conn, {"title": "Break", "starts_on": "2027-02-10"})
    calendar.skip_class(conn, c["id"], {"day": "2027-02-03"})
    calendar.quick_event(conn, "study group every thu 3-5pm", NOW)
    items = calendar.feed(conn, "2027-02-01", "2027-02-14", NOW)["items"]
    assert [(x["start"], x["cancelled"]) for x in items if x["type"] == "class"] == [
        ("2027-02-01T10:00", False), ("2027-02-03T10:00", True), ("2027-02-08T10:00", False)]
    assert [x["start"] for x in items if x["type"] == "event"] == ["2027-02-04T15:00", "2027-02-11T15:00"]
    assert {"assignment", "exam"} <= {x["type"] for x in items}


def test_plan_day_never_overlaps_busy_time(conn):
    calendar.save_class(conn, {"course_id": 1, "days": [0], "start_time": "15:00", "end_time": "16:00"})
    tasks.create(conn, {"title": "Essay", "due_at": "2027-02-01", "est_min": 200, "priority": 3}, NOW)
    plan = calendar.plan_day(conn, "2027-02-01", NOW)
    assert sum(b["minutes"] for b in plan["blocks"] if b["title"] == "Essay") == 200
    spans = sorted([(b["start_at"], b["end_at"]) for b in plan["blocks"]] + [("2027-02-01T15:00", "2027-02-01T16:00")])
    assert all(a[1] <= b[0] for a, b in zip(spans, spans[1:])) and spans[0][0] >= "2027-02-01T14:00"
    assert conn.execute("SELECT COUNT(*) FROM plan_blocks").fetchone()[0] == 0  # a suggestion saves nothing
    calendar.accept_plan(conn, plan["blocks"])
    again = calendar.plan_day(conn, "2027-02-01", NOW)["blocks"]
    assert not any(b["title"] == "Essay" for b in again)  # its time is already set aside


def test_ics_import(conn):
    text = "\r\n".join(["BEGIN:VCALENDAR", "BEGIN:VEVENT", "UID:a", "SUMMARY:Club\\, big", "DTSTART:20270202T180000",
                        "DTEND:20270202T190000", "RRULE:FREQ=WEEKLY;BYDAY=TU;COUNT=3", "EXDATE:20270209T180000", "END:VEVENT",
                        "BEGIN:VEVENT", "UID:b", "SUMMARY:Trip", "DTSTART;VALUE=DATE:20270205", "DTEND;VALUE=DATE:20270208",
                        "END:VEVENT", "BEGIN:VEVENT", "SUMMARY:broken", "END:VEVENT", "END:VCALENDAR"])
    calendar.add_feed(conn, {"name": "Club", "text": text}, NOW)
    got = [(x["title"], x["start"], x["end"]) for x in calendar.feed(conn, "2027-02-01", "2027-02-28", NOW)["items"] if x["type"] == "feed"]
    assert got == [("Club, big", "2027-02-02T18:00", "2027-02-02T19:00"), ("Trip", "2027-02-05", "2027-02-07"),
                   ("Club, big", "2027-02-16T18:00", "2027-02-16T19:00")]
    with pytest.raises(ValueError):
        ics.parse("<html>sign in</html>")
    with pytest.raises(ValueError):
        ics.clean_url("file:///etc/passwd")


def test_failed_refresh_keeps_the_old_copy(conn):
    text = "BEGIN:VCALENDAR\nBEGIN:VEVENT\nSUMMARY:A\nDTSTART:20270202T180000\nEND:VEVENT\nEND:VCALENDAR"
    calendar.add_feed(conn, {"name": "X", "url": "webcal://example.com/a.ics"}, NOW, fetch=lambda u: text)

    def down(url):
        raise OSError("no network")
    f = calendar.refresh_feeds(conn, {}, NOW, fetch=down)["feeds"][0]
    assert f["events"] == 1 and "no network" in f["error"]


def test_streaks(conn):
    h = habits.save(conn, {"name": "Read"}, now=NOW - timedelta(days=10))
    for back in (1, 2, 4, 5, 6):
        habits.log(conn, h["id"], {"day": (NOW - timedelta(days=back)).date().isoformat(), "toggle": True}, NOW)
    got = habits.list_habits(conn, NOW)[0]
    assert (got["streak"], got["best"]) == (2, 3)  # today isn't over, so it doesn't break the streak
    got = habits.log(conn, h["id"], {"day": "2027-01-29", "skip": True}, NOW)
    assert got["streak"] == 5  # a rest day bridges the gap
    w = habits.save(conn, {"name": "Gym", "cadence": "weekly", "per_week": 2}, now=NOW - timedelta(days=14))
    for d in ("2027-01-19", "2027-01-20", "2027-01-26", "2027-01-28"):
        w = habits.log(conn, w["id"], {"day": d, "toggle": True}, NOW)
    assert (w["streak"], w["unit"]) == (2, "week")
    with pytest.raises(ValueError):
        habits.log(conn, h["id"], {"day": "2027-02-02", "toggle": True}, NOW)


def test_goals_and_review(conn):
    g = goals.save(conn, {"title": "GPA", "metric": "number", "start_val": 3.0, "current_val": 3.5, "target_val": 4.0,
                          "target_on": "2027-05-01"}, now=NOW)
    assert (g["progress"], g["pace"]) == (50, "ahead")
    t = tasks.create(conn, {"title": "Old", "due_at": "2027-01-28"}, NOW)
    r = review.get(conn, "2027-01-25", NOW)
    assert [x["id"] for x in r["overdue"]] == [t["id"]] and r["workload"][0]["exams"] == 1
    review.save(conn, {"week": "2027-01-27", "wins": "ok", "focus": ["Midterm", ""], "finish": True}, NOW)
    assert review.get(conn, "2027-02-01", NOW)["last_focus"] == ["Midterm"]
    assert review.today(conn, NOW)["focus"] == ["Midterm"]


def test_every_page_route_answers(conn):
    for path in ("today", "tasks", "tasks/done", "projects", "projects/1", "schedule", "feeds", "workload", "habits", "goals",
                 "review", "prefs", "reminders"):
        assert routes.handle("GET", path.split("/"), {}, None, conn) is not None, path
    assert routes.handle("GET", ["nope"], {}, None, conn) is None


def test_reminders(conn):
    calendar.save_class(conn, {"course_id": 1, "days": [0], "start_time": "14:08", "end_time": "15:00"})
    c2 = calendar.save_class(conn, {"title": "Cancelled one", "days": [0], "start_time": "14:05", "end_time": "15:00"})
    calendar.skip_class(conn, c2["id"], {"day": "2027-02-01"})
    t = tasks.create(conn, {"title": "Call", "due_at": "2027-02-01T14:20"}, NOW)
    tasks.create(conn, {"title": "Later", "due_at": "2027-02-01T18:00"}, NOW)
    got = lambda now=NOW: {r["title"]: r["body"] for r in reminders.due_now(conn, now)["reminders"]}
    assert got() == {"CSE 341 lecture": "Starts in 8 min", "Call": "Due in 20 min", "2 tasks for today": "Call, Later"}
    tasks.set_status(conn, t["id"], "done", NOW)
    assert "Call" not in got()
    # A day before the exam, then again shortly before it starts, never both at once.
    day_before = datetime(2027, 2, 3, 20, 0)
    assert got(day_before)["CSE 341 Midterm"] == "Starts tomorrow at 7:00 PM"
    keys = [[r["key"] for r in reminders.due_now(conn, n)["reminders"] if r["key"].startswith("exam")]
            for n in (day_before, datetime(2027, 2, 4, 18, 55), datetime(2027, 2, 4, 19, 0))]
    assert [len(k) for k in keys] == [1, 1, 0] and keys[0] != keys[1]
    U.set_prefs(conn, {"remind": False})
    assert reminders.due_now(conn, NOW) == {"on": False, "reminders": []}
