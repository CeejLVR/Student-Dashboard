"""The combined calendar: Tracker deadlines, tasks, classes, events, time blocks, study sessions and
read-only subscribed calendars. Also the class schedule and "Plan my day"."""
from __future__ import annotations

import json
import math
import sqlite3
from datetime import date, datetime, timedelta

from features.planner import ics
from features.planner import quickadd
from features.planner import recur as R
from features.planner import tasks as T
from features.planner import util as U

CLASS_KINDS = ("lecture", "recitation", "lab", "seminar", "office_hours", "work", "other")
# Rough minutes for an assignment with no estimate. Shown to him as a guess and easy to resize.
GUESS_MIN = {"homework": 120, "lab": 150, "project": 240, "quiz": 60, "reading": 45, "paper": 240,
             "presentation": 150, "other": 60}


# ---------------------------------------------------------------- feed

def feed(conn: sqlite3.Connection, start: str, end: str, now: datetime | None = None) -> dict:
    """Everything between two dates (inclusive), sorted by start. All-day items have 10-character dates."""
    now = now or U.now_local()
    lo, hi = date.fromisoformat(start), date.fromisoformat(end)
    if not timedelta(0) <= hi - lo <= timedelta(days=400):
        raise ValueError("pick a range of up to a year")
    s, e = lo.isoformat(), (hi + timedelta(days=1)).isoformat()
    items = _tracker(conn, s, e, now) + _tasks(conn, s, e, now) + _classes(conn, lo, hi) + _events(conn, lo, hi)
    items += _blocks(conn, s, e) + _study(conn, s, e) + _feeds(conn, lo, hi)
    items.sort(key=lambda x: (x["start"][:10], len(x["start"]) > 10, x["start"], x["title"]))
    breaks = [dict(r) for r in conn.execute("SELECT * FROM plan_breaks WHERE starts_on < ? AND ends_on >= ? "
                                            "ORDER BY starts_on", (e, s))]
    return {"start": start, "end": end, "now": U.iso(now), "items": items, "breaks": breaks,
            "prefs": U.get_prefs(conn)}


def _tracker(conn, s, e, now):
    out = []
    for r in conn.execute("""SELECT a.id, a.title, a.due_at, a.status, a.kind, a.weight, a.course_id, co.name AS course, co.code
                             FROM assignments a JOIN courses co ON co.id = a.course_id
                             WHERE a.due_at >= ? AND a.due_at < ?""", (s, e)):
        done = r["status"] in ("submitted", "graded")
        out.append({"type": "assignment", "id": r["id"], "title": r["title"], "start": r["due_at"][:16], "end": None,
                    "done": done, "kind": r["kind"], "weight": r["weight"], "course": r["course"],
                    "code": U.course_code(r["course"], r["code"]), "overdue": not done and T._overdue(r["due_at"], now)})
    for r in conn.execute("""SELECT x.id, x.title, x.exam_at, x.duration_min, x.location, x.weight, x.course_id,
                             co.name AS course, co.code FROM exams x JOIN courses co ON co.id = x.course_id
                             WHERE x.exam_at >= ? AND x.exam_at < ?""", (s, e)):
        end = None if U.is_all_day(r["exam_at"]) else U.iso(U.dt(r["exam_at"]) + timedelta(minutes=r["duration_min"] or 120))
        out.append({"type": "exam", "id": r["id"], "title": r["title"] or "Exam", "start": r["exam_at"][:16], "end": end,
                    "location": r["location"], "weight": r["weight"], "course": r["course"],
                    "code": U.course_code(r["course"], r["code"])})
    return out


def _tasks(conn, s, e, now):
    rows = T._query(conn, "t.due_at >= ? AND t.due_at < ?", [s, e], now)
    out = [{"type": "task", "id": t["id"], "title": t["title"], "start": t["due_at"], "end": None,
            "done": t["status"] == "done", "priority": t["priority"], "course": t["course"], "code": t["code"],
            "project": t["project"], "color": t["project_color"], "recur_text": t["recur_text"],
            "overdue": t["overdue"], "parent_id": t["parent_id"]} for t in rows]
    # Future repeats are shown faintly; they become real tasks when the current one is finished.
    lo, hi = date.fromisoformat(s), date.fromisoformat(e) - timedelta(days=1)
    for t in T._query(conn, "t.recur IS NOT NULL AND t.status != 'done' AND t.due_at IS NOT NULL", (), now):
        if t["recur"].get("after_done"):
            continue
        first = date.fromisoformat(t["due_at"][:10])
        for d in R.occurrences(t["recur"], first, max(lo, first + timedelta(days=1)), hi):
            out.append({"type": "task", "id": t["id"], "title": t["title"], "start": d.isoformat() + t["due_at"][10:],
                        "end": None, "done": False, "ghost": True, "priority": t["priority"], "course": t["course"],
                        "code": t["code"], "project": t["project"], "color": t["project_color"],
                        "recur_text": t["recur_text"]})
    return out


def _classes(conn, lo, hi):
    out = []
    breaks = [(r[0], r[1]) for r in conn.execute("SELECT starts_on, ends_on FROM plan_breaks")]
    skips = {(r[0], r[1]): r[2] for r in conn.execute("SELECT class_id, day, note FROM plan_class_skips")}
    for c in classes(conn):
        d = max(lo, date.fromisoformat(c["starts_on"])) if c["starts_on"] else lo
        last = min(hi, date.fromisoformat(c["ends_on"])) if c["ends_on"] else hi
        while d <= last:
            ds = d.isoformat()
            if d.weekday() in c["days"] and not any(a <= ds <= b for a, b in breaks):
                off = (c["id"], ds) in skips
                out.append({"type": "class", "id": c["id"], "title": c["label"], "start": f"{ds}T{c['start_time']}",
                            "end": f"{ds}T{c['end_time']}", "kind": c["kind"], "location": c["location"],
                            "course": c["course"], "code": c["code"], "cancelled": off,
                            "note": skips.get((c["id"], ds)), "url": c["url"]})
            d += timedelta(days=1)
    return out


def _expand(r, lo, hi):
    """(start, end) strings for each time a stored event happens in the range."""
    rule = json.loads(r["recur"]) if r["recur"] else None
    skips = set(json.loads(r["skips"] or "[]"))
    first, last = date.fromisoformat(r["start_at"][:10]), date.fromisoformat(r["end_at"][:10])
    span = last - first
    for d in R.occurrences(rule, first, lo - span, hi):
        if d.isoformat() not in skips:
            yield d.isoformat() + r["start_at"][10:], (d + span).isoformat() + r["end_at"][10:]


def _events(conn, lo, hi):
    out = []
    for r in conn.execute("SELECT * FROM plan_events WHERE start_at < ? AND (recur IS NOT NULL OR end_at >= ?)",
                          ((hi + timedelta(days=1)).isoformat(), lo.isoformat())):
        rule = json.loads(r["recur"]) if r["recur"] else None
        for a, b in _expand(r, lo, hi):
            out.append({"type": "event", "id": r["id"], "title": r["title"], "start": a, "end": b,
                        "location": r["location"], "notes": r["notes"], "color": r["color"], "recur": rule,
                        "recur_text": R.describe(rule), "first_start": r["start_at"], "first_end": r["end_at"]})
    return out


def _blocks(conn, s, e):
    return [{"type": "block", "id": r["id"], "title": r["title"] or r["task"] or r["assignment"] or "Focus time",
             "own_title": r["title"], "start": r["start_at"], "end": r["end_at"], "done": bool(r["done"]),
             "task_id": r["task_id"], "assignment_id": r["assignment_id"], "course": r["course"],
             "code": U.course_code(r["course"], r["code"]) if r["course"] else None}
            for r in conn.execute("""SELECT b.*, t.title AS task, a.title AS assignment, co.name AS course, co.code
                FROM plan_blocks b LEFT JOIN plan_tasks t ON t.id = b.task_id LEFT JOIN assignments a ON a.id = b.assignment_id
                LEFT JOIN courses co ON co.id = COALESCE(a.course_id, t.course_id)
                WHERE b.start_at >= ? AND b.start_at < ? AND t.deleted_at IS NULL""", (s, e))]


def _study(conn, s, e):
    """Sessions made by the study planner, shown read-only."""
    return [{"type": "study", "id": r["id"], "title": r["topic"] or r["assignment"] or "Study",
             "start": r["planned_start"][:16], "end": (r["planned_end"] or r["planned_start"])[:16],
             "done": bool(r["completed"]), "course": r["course"],
             "code": U.course_code(r["course"], r["code"]) if r["course"] else None}
            for r in conn.execute("""SELECT s.*, tp.name AS topic, a.title AS assignment, co.name AS course, co.code
                FROM study_sessions s LEFT JOIN topics tp ON tp.id = s.topic_id LEFT JOIN assignments a ON a.id = s.assignment_id
                LEFT JOIN courses co ON co.id = COALESCE(tp.course_id, a.course_id)
                WHERE s.planned_start >= ? AND s.planned_start < ?""", (s, e))]


def _feeds(conn, lo, hi):
    out = []
    for r in conn.execute("""SELECT f.name AS feed, f.color, v.* FROM plan_feed_events v JOIN plan_feeds f ON f.id = v.feed_id
                             WHERE f.enabled = 1 AND v.start_at < ? AND (v.recur IS NOT NULL OR v.end_at >= ?)""",
                          ((hi + timedelta(days=1)).isoformat(), lo.isoformat())):
        for a, b in _expand(r, lo, hi):
            out.append({"type": "feed", "id": r["id"], "title": r["title"], "start": a, "end": b,
                        "location": r["location"], "notes": r["notes"], "color": r["color"], "feed": r["feed"]})
    return out


# ---------------------------------------------------------------- class schedule

def classes(conn: sqlite3.Connection) -> list[dict]:
    out = []
    for r in conn.execute("""SELECT c.*, co.name AS course, co.code FROM plan_classes c
                             LEFT JOIN courses co ON co.id = c.course_id ORDER BY c.start_time"""):
        c = dict(r)
        c["days"] = json.loads(c["days"])
        c["code"] = U.course_code(c["course"], c["code"]) if c["course"] else None
        c["label"] = c["title"] or " ".join(x for x in (c["code"], c["kind"].replace("_", " ")) if x).strip()
        out.append(c)
    return out


def schedule(conn: sqlite3.Connection) -> dict:
    return {"classes": classes(conn), "kinds": CLASS_KINDS, "courses": U.courses(conn),
            "breaks": [dict(r) for r in conn.execute("SELECT * FROM plan_breaks ORDER BY starts_on")]}


def save_class(conn, data: dict, class_id: int | None = None) -> dict:
    new = class_id is None
    f: dict = {}
    if new or "course_id" in data:
        f["course_id"] = U.ref(conn, "courses", data.get("course_id"), "course")
    if new or "title" in data:
        f["title"] = U.text(data.get("title"), "title", 120)
    if new and not f["course_id"] and not f["title"]:
        raise ValueError("pick a course or type a name")
    if new or "kind" in data:
        f["kind"] = U.choice(data.get("kind") or "lecture", "kind", CLASS_KINDS)
    if new or "days" in data:
        f["days"] = json.dumps(U.weekdays(data.get("days")))
    old = {} if new else dict(conn.execute("SELECT * FROM plan_classes WHERE id = ?", (class_id,)).fetchone() or {})
    if not new and not old:
        raise KeyError(f"class {class_id}")
    for k in ("start_time", "end_time"):
        if new or k in data:
            f[k] = U.clock(data.get(k), k.replace("_", " "))
    if f.get("start_time", old.get("start_time")) >= f.get("end_time", old.get("end_time")):
        raise ValueError("the class has to end after it starts")
    for k in ("starts_on", "ends_on"):
        if k in data:
            f[k] = U.day(data[k], k.replace("_", " "))
    for k, n in (("location", 200), ("instructor", 120), ("url", 500)):
        if k in data:
            f[k] = U.text(data[k], k, n)
    if f.get("url") and not f["url"].lower().startswith(("https://", "http://")):
        raise ValueError("the link must start with https://")
    if new:
        class_id = U.insert(conn, "plan_classes", f)
    else:
        U.update(conn, "plan_classes", class_id, f, "class")
    conn.commit()
    return next(c for c in classes(conn) if c["id"] == class_id)


def skip_class(conn, class_id: int, data: dict) -> dict:
    """Cancel one meeting (or bring it back with undo)."""
    d = U.day(data.get("day"), "day", required=True)
    if data.get("undo"):
        conn.execute("DELETE FROM plan_class_skips WHERE class_id = ? AND day = ?", (class_id, d))
    else:
        if not conn.execute("SELECT 1 FROM plan_classes WHERE id = ?", (class_id,)).fetchone():
            raise KeyError(f"class {class_id}")
        conn.execute("INSERT OR REPLACE INTO plan_class_skips(class_id, day, note) VALUES (?, ?, ?)",
                     (class_id, d, U.text(data.get("note"), "note", 200)))
    conn.commit()
    return {"id": class_id, "day": d, "cancelled": not data.get("undo")}


def add_break(conn, data: dict) -> dict:
    f = {"title": U.text(data.get("title") or "No classes", "title", 120),
         "starts_on": U.day(data.get("starts_on"), "first day", True)}
    f["ends_on"] = U.day(data.get("ends_on") or f["starts_on"], "last day", True)
    if f["ends_on"] < f["starts_on"]:
        raise ValueError("the last day can't be before the first")
    f["id"] = U.insert(conn, "plan_breaks", f)
    conn.commit()
    return f


# ---------------------------------------------------------------- events and blocks

def _span(data: dict, old: dict | None, allow_all_day: bool) -> dict:
    s = data.get("start_at", (old or {}).get("start_at"))
    e = data.get("end_at", (old or {}).get("end_at"))
    if allow_all_day and s and U.is_all_day(str(s)):
        s = U.day(s, "start", True)
        e = U.day(str(e or s)[:10], "end", True)
        if e < s:
            raise ValueError("it can't end before it starts")
        return {"start_at": s, "end_at": e}
    s = U.timed(s, "start")
    e = U.timed(e, "end") if e else U.iso(U.dt(s) + timedelta(hours=1))
    if e <= s:
        raise ValueError("it has to end after it starts")
    return {"start_at": s, "end_at": e}


def save_event(conn, data: dict, event_id: int | None = None) -> dict:
    old = None
    if event_id is not None:
        row = conn.execute("SELECT * FROM plan_events WHERE id = ?", (event_id,)).fetchone()
        if not row:
            raise KeyError(f"event {event_id}")
        old = dict(row)
    f = _span(data, old, True)
    if old is None or "title" in data:
        f["title"] = U.text(data.get("title"), "title", 200, required=True)
    for k, n in (("location", 200), ("notes", 5000)):
        if k in data:
            f[k] = U.text(data[k], k, n)
    if "color" in data:
        f["color"] = U.color(data["color"])
    if "recur" in data:
        rule = R.clean(data["recur"])
        f["recur"] = json.dumps(rule) if rule else None
    if data.get("skip_day"):  # remove one time from a repeating event
        skips = set(json.loads(old["skips"])) if old else set()
        f["skips"] = json.dumps(sorted(skips | {U.day(data["skip_day"], "day", True)}))
    if event_id is None:
        event_id = U.insert(conn, "plan_events", f)
    else:
        U.update(conn, "plan_events", event_id, f, "event")
    conn.commit()
    return dict(conn.execute("SELECT * FROM plan_events WHERE id = ?", (event_id,)).fetchone())


def quick_event(conn, line: str, now: datetime | None = None) -> dict:
    p = quickadd.parse(conn, line, now)
    if not p["title"] or not p["due_at"]:
        raise ValueError("type a name and a day, like: study group thu 3-5pm")
    end = p["end_at"]
    if not end and not U.is_all_day(p["due_at"]):
        end = U.iso(U.dt(p["due_at"]) + timedelta(minutes=p["est_min"] or 60))
    title = f"{p['course']} {p['title']}" if p["course"] else p["title"]
    return save_event(conn, {"title": title, "start_at": p["due_at"], "end_at": end, "recur": p["recur"]})


def save_block(conn, data: dict, block_id: int | None = None, commit: bool = True) -> dict:
    old = None
    if block_id is not None:
        row = conn.execute("SELECT * FROM plan_blocks WHERE id = ?", (block_id,)).fetchone()
        if not row:
            raise KeyError(f"block {block_id}")
        old = dict(row)
    f = _span(data, old, False)
    if "title" in data:
        f["title"] = U.text(data["title"], "title", 200)
    if "done" in data:
        f["done"] = int(bool(data["done"]))
    for k, table, label in (("task_id", "plan_tasks", "task"), ("assignment_id", "assignments", "assignment")):
        if k in data:
            f[k] = U.ref(conn, table, data[k], label)
    if block_id is None:
        block_id = U.insert(conn, "plan_blocks", f)
    else:
        U.update(conn, "plan_blocks", block_id, f, "block")
    if commit:
        conn.commit()
    return dict(conn.execute("SELECT * FROM plan_blocks WHERE id = ?", (block_id,)).fetchone())


# ---------------------------------------------------------------- subscribed calendars (read-only)

def feeds(conn) -> list[dict]:
    return [dict(r) for r in conn.execute("""SELECT f.*, (SELECT COUNT(*) FROM plan_feed_events v WHERE v.feed_id = f.id)
                                             AS events FROM plan_feeds f ORDER BY f.name""")]


def _store_feed(conn, feed_id: int, events: list[dict], now: datetime) -> None:
    conn.execute("DELETE FROM plan_feed_events WHERE feed_id = ?", (feed_id,))
    for e in events:
        U.insert(conn, "plan_feed_events", {**e, "feed_id": feed_id, "recur": json.dumps(e["recur"]) if e["recur"] else None,
                                            "skips": json.dumps(e["skips"])})
    conn.execute("UPDATE plan_feeds SET fetched_at = ?, error = NULL WHERE id = ?", (now.isoformat(), feed_id))


def add_feed(conn, data: dict, now: datetime | None = None, fetch=ics.fetch) -> dict:
    """Add from a link (kept up to date) or from the text of an .ics file (a one-time copy)."""
    now = now or U.now_local()
    name = U.text(data.get("name"), "name", 80, required=True)
    url = ics.clean_url(data["url"]) if data.get("url") else None
    if not url and not data.get("text"):
        raise ValueError("paste a calendar link or choose a file")
    try:
        events = ics.parse(fetch(url) if url else data["text"])
    except OSError as e:
        raise ValueError(f"could not open that calendar link ({getattr(e, 'reason', e)})")
    fid = U.insert(conn, "plan_feeds", {"name": name, "url": url, "color": U.color(data.get("color"))})
    _store_feed(conn, fid, events, now)
    conn.commit()
    return next(f for f in feeds(conn) if f["id"] == fid)


def update_feed(conn, feed_id: int, data: dict) -> dict:
    f: dict = {}
    if "name" in data:
        f["name"] = U.text(data["name"], "name", 80, required=True)
    if "color" in data:
        f["color"] = U.color(data["color"])
    if "enabled" in data:
        f["enabled"] = int(bool(data["enabled"]))
    U.update(conn, "plan_feeds", feed_id, f, "calendar")
    conn.commit()
    return next(x for x in feeds(conn) if x["id"] == feed_id)


def refresh_feeds(conn, data: dict | None = None, now: datetime | None = None, fetch=ics.fetch) -> dict:
    """Re-read linked calendars. With stale_only, skip any read in the last hour. A failure keeps the old copy."""
    now = now or U.now_local()
    n = 0
    for f in feeds(conn):
        if not f["url"] or not f["enabled"]:
            continue
        if (data or {}).get("stale_only") and f["fetched_at"] and now - U.dt(f["fetched_at"]) < timedelta(hours=1):
            continue
        try:
            _store_feed(conn, f["id"], ics.parse(fetch(f["url"])), now)
            n += 1
        except (OSError, ValueError) as e:
            conn.execute("UPDATE plan_feeds SET error = ?, fetched_at = ? WHERE id = ?",
                         (str(getattr(e, "reason", e))[:200], now.isoformat(), f["id"]))
        conn.commit()
    return {"refreshed": n, "feeds": feeds(conn)}


# ---------------------------------------------------------------- plan my day

def plan_day(conn: sqlite3.Connection, day: str, now: datetime | None = None) -> dict:
    """Suggest time blocks for one day: the most urgent work goes into the free gaps first.

    Saves nothing. He accepts, edits or drops the suggestions, and accept_plan() saves the rest.
    """
    now = now or U.now_local()
    d = date.fromisoformat(U.day(day, "day", True))
    if d < now.date():
        raise ValueError("that day is over")
    prefs = U.get_prefs(conn)
    lo, hi = U.dt(f"{d}T{prefs['day_start']}"), U.dt(f"{d}T{prefs['day_end']}")
    if d == now.date():
        lo = max(lo, _round_up(now))
    gap = timedelta(minutes=prefs["break_min"])
    busy = []
    for x in feed(conn, day, day, now)["items"]:
        if x.get("end") and len(x["start"]) > 10 and not x.get("cancelled") and x["type"] not in ("assignment", "task"):
            busy.append((U.dt(x["start"]) - gap, U.dt(x["end"]) + gap))
    free, at = [], lo
    for a, b in sorted(busy):
        if a > at:
            free.append([at, min(a, hi)])
        at = max(at, b)
    if at < hi:
        free.append([at, hi])
    free = [[_round_up(a), b] for a, b in free if b > a]
    free_min = int(sum(max(0, (b - a).total_seconds()) for a, b in free) // 60)

    picks, left_over = [], []
    for w in _work(conn, d, now):
        todo = w["today_min"]
        for g in free:
            limit = min(g[1], w["before"]) if w["before"] else g[1]
            while todo >= 15 and (limit - g[0]).total_seconds() / 60 >= min(25, todo):
                mins = min(todo, prefs["max_block"], int((limit - g[0]).total_seconds() // 60) // 5 * 5)
                end = g[0] + timedelta(minutes=mins)
                picks.append({"title": w["title"], "task_id": w["task_id"], "assignment_id": w["assignment_id"],
                              "course": w["course"], "code": w["code"], "start_at": U.iso(g[0]), "end_at": U.iso(end),
                              "minutes": mins, "why": w["why"]})
                g[0] = end + gap
                todo -= mins
            if todo < 15:
                break
        if todo >= 15 and w["urgent"]:
            left_over.append({"title": w["title"], "minutes": todo, "why": w["why"]})
    picks.sort(key=lambda b: b["start_at"])
    return {"day": day, "blocks": picks, "free_min": free_min, "no_room": left_over}


def _round_up(t: datetime) -> datetime:
    t = t.replace(second=0, microsecond=0) + timedelta(minutes=(15 - t.minute % 15) % 15)
    return t


def _work(conn, d: date, now: datetime) -> list[dict]:
    planned = {}  # minutes already set aside from now on
    for r in conn.execute("SELECT task_id, assignment_id, start_at, end_at FROM plan_blocks WHERE end_at > ? AND done = 0",
                          (U.iso(now),)):
        k = ("t", r["task_id"]) if r["task_id"] else ("a", r["assignment_id"])
        planned[k] = planned.get(k, 0) + (U.dt(r["end_at"]) - U.dt(r["start_at"])).total_seconds() / 60
    out = []

    def add(key, title, mins, due, weight, prio, chosen, row, ids):
        mins = mins - planned.get(key, 0)
        left = (U.dt(due).date() - d).days if due else None
        if mins < 15 or (left is not None and left > 14 and not chosen) or (due is None and not chosen and not prio):
            return
        urgent = left is not None and left <= 1
        # Spread bigger work over the days left; anything due by tomorrow gets all its time today.
        share = mins if urgent or chosen or mins <= 45 else max(30, math.ceil(mins / max(1, left or 3) / 15) * 15)
        score = (100 / (max(left, 0) + 1) if left is not None else 8) + prio * 12 + (weight or 0) + (60 if chosen else 0)
        if left is not None and left < 0:
            score += 40
        ahead = (U.dt(due).date() - now.date()).days if due else None
        when = ("" if ahead is None else "overdue" if ahead < 0 else "due today" if ahead == 0 else
                "due tomorrow" if ahead == 1 else f"due in {ahead} days")
        why = " · ".join(x for x in ("you picked this day" if chosen else "", when,
                                     f"{weight:g}% of grade" if weight else "", "high priority" if prio == 3 else "") if x)
        before = U.dt(due) if due and len(due) > 10 and left == 0 else None
        out.append({"title": title, "today_min": math.ceil(min(mins, share) / 5) * 5, "score": score, "why": why or "no due date",
                    "urgent": urgent or chosen, "before": before, "course": row["course"], "code": row["code"], **ids})

    for t in T.list_open(conn, now=now):
        if t["status"] == "waiting" or (t["plan_on"] and t["plan_on"] > d.isoformat()):
            continue
        subs = [s for s in t["subtasks"] if s["status"] != "done"]
        mins = t["est_min"] or sum(s["est_min"] or 15 for s in subs) or 30
        add(("t", t["id"]), t["title"], mins, t["due_at"], 0, t["priority"], t["plan_on"] == d.isoformat(), t,
            {"task_id": t["id"], "assignment_id": None})
    for a in T.open_assignments(conn, now, days=15):
        if a["steps"] > a["steps_done"]:
            continue  # its steps are already in the task list
        mins = GUESS_MIN.get(a["kind"], 60) * (1 - (a["progress"] or 0))
        add(("a", a["id"]), a["title"], mins, a["due_at"], a["weight"], 0, False, a,
            {"task_id": None, "assignment_id": a["id"]})
    return sorted(out, key=lambda w: -w["score"])


def accept_plan(conn, blocks: list) -> dict:
    if not isinstance(blocks, list) or not blocks or len(blocks) > 50:
        raise ValueError("there is nothing to save")
    keys = ("start_at", "end_at", "task_id", "assignment_id")
    try:
        for b in blocks:
            f = {k: b.get(k) for k in keys}
            if not f["task_id"] and not f["assignment_id"]:
                f["title"] = b.get("title")
            save_block(conn, f, commit=False)
    except Exception:
        conn.rollback()
        raise
    conn.commit()
    return {"saved": len(blocks)}


def workload(conn: sqlite3.Connection, weeks: int = 6, now: datetime | None = None) -> list[dict]:
    """Deadlines, exams and grade weight for each coming week, so crunch weeks show early."""
    now = now or U.now_local()
    start = U.monday(now.date())
    out = []
    for n in range(weeks):
        a, b = start + timedelta(weeks=n), start + timedelta(weeks=n, days=6)
        items = [x for x in _tracker(conn, a.isoformat(), (b + timedelta(days=1)).isoformat(), now)
                 if not x.get("done")]
        tasks = conn.execute("SELECT COUNT(*) FROM plan_tasks WHERE deleted_at IS NULL AND parent_id IS NULL AND "
                             "status != 'done' AND due_at >= ? AND due_at < ?",
                             (a.isoformat(), (b + timedelta(days=1)).isoformat())).fetchone()[0]
        exams = [x for x in items if x["type"] == "exam"]
        weight = round(sum(x["weight"] or 0 for x in items), 1)
        out.append({"week": a.isoformat(), "assignments": len(items) - len(exams), "exams": len(exams),
                    "tasks": tasks, "weight": weight, "crunch": len(exams) >= 2 or len(items) >= 6 or weight >= 40,
                    "titles": [f"{x['code']} {x['title']}" for x in items]})
    return out
