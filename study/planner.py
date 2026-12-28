"""Study planner: fills your free study windows with the most valuable work.

Order comes from deadline and grade weight first (the plan's rule), then weak topics. Blocks you add,
move or lock stay put; only the planner's own open blocks are replaced when you re-plan.
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta
from statistics import median

from study import cards as cards_mod
from study import exams as exams_mod
from study import topics as topics_mod
from study.util import (code_of, course_and_topic, deadline, iso, link, now_local, number, one_of, parse_dt,
                        parse_windows, prefs, text)

KINDS = ("assignment", "exam", "topic", "cards", "custom")
DEFAULT_MINUTES = {"homework": 180, "lab": 240, "project": 600, "quiz": 60, "reading": 60, "paper": 480,
                   "presentation": 240, "other": 120}
MIN_BLOCK = 15

SELECT = """SELECT s.*, t.name AS topic, a.title AS assignment, e.title AS exam,
                   co.name AS course, co.code, (SELECT COALESCE(SUM(f.minutes), 0) FROM study_focus f
                   WHERE f.session_id = s.id) AS focused
            FROM study_sessions s LEFT JOIN topics t ON t.id = s.topic_id
            LEFT JOIN assignments a ON a.id = s.assignment_id LEFT JOIN exams e ON e.id = s.exam_id
            LEFT JOIN courses co ON co.id = COALESCE(s.course_id, t.course_id, a.course_id, e.course_id)"""


def _dict(r) -> dict:
    return {**dict(r), "code": code_of(r), "title": r["title"] or r["assignment"] or r["topic"] or r["exam"] or "Study"}


def sessions(conn, start: datetime, end: datetime) -> list[dict]:
    return [_dict(r) for r in conn.execute(SELECT + " WHERE s.planned_start >= ? AND s.planned_start < ? "
                                           "ORDER BY s.planned_start", (iso(start), iso(end)))]


def commitments(conn, start: datetime, end: datetime) -> list[dict]:
    """Classes, events, subscribed calendars and time blocks from the Planning feature (empty without it)."""
    from common.features import features

    if "planner" not in features() or not conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'plan_classes'").fetchone():
        return []
    from features.planner import calendar

    last = (end - timedelta(seconds=1)).date()
    out = []
    for x in calendar.feed(conn, start.date().isoformat(), last.isoformat())["items"]:
        # All-day items (holidays, birthdays) don't take up study time; finished blocks no longer do.
        if x["type"] in ("class", "event", "feed", "block") and x.get("end") and len(x["start"]) > 10 \
                and not x.get("cancelled") and not x.get("done"):
            out.append({"type": x["type"], "title": x["title"], "start": parse_dt(x["start"]), "end": parse_dt(x["end"]),
                        "assignment_id": x.get("assignment_id")})
    return out


def with_clashes(conn, rows: list[dict], now: datetime) -> list[dict]:
    """Mark open blocks that now overlap a class or event (added after the plan was made)."""
    ahead = [s for s in rows if not s["completed"] and s["planned_end"] > iso(now)]
    if ahead:
        busy = commitments(conn, now, parse_dt(ahead[-1]["planned_end"]) + timedelta(days=1))
        for s in ahead:
            a, b = parse_dt(s["planned_start"]), parse_dt(s["planned_end"])
            s["clash"] = next((x["title"] for x in busy if x["start"] < b and x["end"] > a), None)
    return rows


# ---------------------------------------------------------------- what needs doing

def usual_minutes(conn) -> dict:
    """{(course_id, kind): minutes} from time logged on finished work, once there are two examples to go on."""
    seen: dict = {}
    for r in conn.execute("SELECT a.course_id, a.kind, SUM(f.minutes) AS m FROM assignments a JOIN study_focus f ON f.assignment_id = a.id "
                          "WHERE a.status IN ('submitted', 'graded') AND f.minutes IS NOT NULL GROUP BY a.id HAVING m >= 10"):
        seen.setdefault((r["course_id"], r["kind"]), []).append(r["m"])
    return {k: round(median(v) / 5) * 5 for k, v in seen.items() if len(v) >= 2}


def assignment_work(conn, now: datetime) -> list[dict]:
    """Open assignments with the minutes still needed."""
    rows = conn.execute("""SELECT a.*, co.name AS course, co.code, x.minutes AS est,
          (SELECT COALESCE(SUM(minutes), 0) FROM study_focus f WHERE f.assignment_id = a.id)
          + (SELECT COALESCE(SUM((julianday(planned_end) - julianday(planned_start)) * 1440), 0) FROM study_sessions s
             WHERE s.assignment_id = a.id AND s.completed = 1
             AND NOT EXISTS (SELECT 1 FROM study_focus f WHERE f.session_id = s.id)) AS spent
        FROM assignments a JOIN courses co ON co.id = a.course_id
        LEFT JOIN study_estimates x ON x.kind = 'assignment' AND x.item_id = a.id
        WHERE a.due_at IS NOT NULL AND COALESCE(a.status, 'todo') IN ('todo', 'in_progress') ORDER BY a.due_at""")
    out, usual = [], usual_minutes(conn)
    for a in rows:
        learned = usual.get((a["course_id"], a["kind"]))
        total = a["est"] or learned or DEFAULT_MINUTES.get(a["kind"], 120)
        # Trust whichever says more is done: the progress slider or the time logged. Open work keeps a little.
        left = max(20, min(total * (1 - (a["progress"] or 0)), total - a["spent"]))
        out.append({"kind": "assignment", "assignment_id": a["id"], "course_id": a["course_id"], "course": a["course"],
                    "code": code_of(a), "title": a["title"], "weight": a["weight"] or 0, "due": deadline(a["due_at"]),
                    "due_at": a["due_at"], "from": now, "left": math.ceil(left / 5) * 5, "estimate": total,
                    "own_estimate": bool(a["est"]), "learned": bool(learned and not a["est"]), "spent": round(a["spent"])})
    return out


def exam_work(conn, now: datetime, block: int) -> list[dict]:
    out = []
    for e in exams_mod.upcoming(conn, now):
        at = deadline(e["at"])
        credit = e["done_min"]          # finished prep is taken off the earliest steps
        for s in exams_mod.prep_steps(conn, e, block):
            used = min(credit, s["minutes"])
            credit -= used
            left = s["minutes"] - used
            start, end = exams_mod.step_dates(at, s)
            if end <= now:              # behind schedule: do it any time before the exam
                end = at
            if left >= MIN_BLOCK:
                out.append({"kind": "exam", "exam_id": e["id"], "topic_id": s["topic_id"], "course_id": e["course_id"],
                            "course": e["course"], "code": e["code"], "title": s["title"], "weight": e["weight"] or 10,
                            "due": end, "exam_at": at, "exam": e["title"], "from": max(start, now), "left": left})
    return out


def topic_work(conn, now: datetime, horizon: datetime, covered: set) -> list[dict]:
    """One short session for each weak topic that no exam prep already covers (at most three)."""
    weak = [t for t in topics_mod.topics(conn, coverage=False)
            if t["id"] not in covered and t["ready"] is not None and t["ready"] < 50]
    return [{"kind": "topic", "topic_id": t["id"], "course_id": t["course_id"], "course": t["course"], "code": t["code"],
             "title": f"Strengthen {t['name']}", "weight": 2, "due": horizon, "from": now, "left": 40,
             "ready": t["ready"]} for t in sorted(weak, key=lambda t: t["ready"])[:3]]


# ---------------------------------------------------------------- placing blocks

def _free(conn, day: datetime, p: dict, now: datetime, keep: list, taken: list) -> list[list[datetime]]:
    """Free [start, end] pieces of a day's study windows, minus kept blocks, commitments and timed exams."""
    gap = timedelta(minutes=p["gap_min"])
    pieces = [[day + timedelta(minutes=a), day + timedelta(minutes=b)] for a, b in parse_windows(p["windows"][str(day.weekday())])]
    soon = now.replace(second=0, microsecond=0) + timedelta(minutes=5 - now.minute % 5)  # next five-minute mark
    busy = [(parse_dt(s["planned_start"]) - gap, parse_dt(s["planned_end"]) + gap) for s in keep]
    busy += [(x["start"] - gap, x["end"] + gap) for x in taken]
    for e in conn.execute("SELECT exam_at, duration_min FROM exams WHERE exam_at LIKE ?", (day.date().isoformat() + "T%",)):
        at = parse_dt(e["exam_at"])
        busy.append((at - timedelta(minutes=30), at + timedelta(minutes=(e["duration_min"] or 120) + 30)))
    busy.append((day, soon) if soon > day else (day, day))
    for a, b in busy:
        cut = []
        for x, y in pieces:
            if b <= x or a >= y:
                cut.append([x, y])
                continue
            if a > x:
                cut.append([x, a])
            if b < y:
                cut.append([b, y])
        pieces = cut
    return sorted(q for q in pieces if (q[1] - q[0]).total_seconds() >= MIN_BLOCK * 60)


def _score(w: dict, start: datetime, today: int, last: bool) -> float:
    days = max(0.0, ((w.get("exam_at") or w["due"]) - start).total_seconds() / 86400)
    s = (w["weight"] + 2) * math.sqrt(w["left"] / 60) / (days + 1) ** 1.5
    return s * 0.7 ** today * (0.6 if last else 1)


def _why(w: dict, day: datetime) -> str:
    when = w.get("exam_at") or w["due"]
    n = (when.date() - day.date()).days
    gap = "today" if n == 0 else "tomorrow" if n == 1 else f"in {n} days" if n > 0 else "overdue"
    weight = f" · {w['weight']:g}% of grade" if w["weight"] else ""
    if w["kind"] == "topic":
        return f"Readiness {w['ready']}%"
    if w["kind"] == "exam":
        return f"{w['exam']} {gap}{weight}"
    return (f"Due {gap}" if n >= 0 else "Overdue") + weight


def replan(conn, now: datetime | None = None) -> dict:
    """Rebuild the planner's own upcoming blocks. Returns what could not fit before its deadline."""
    now, p = now or now_local(), prefs(conn)
    today = now.replace(hour=0, minute=0, second=0)
    horizon = today + timedelta(days=p["horizon_days"])
    # A block in progress stays, as do finished, locked and hand-made ones.
    conn.execute("DELETE FROM study_sessions WHERE source = 'auto' AND completed = 0 AND locked = 0 "
                 "AND NOT (planned_start <= ? AND planned_end > ?)", (iso(now), iso(now)))
    kept = sessions(conn, today, horizon)
    booked: dict = {}
    for s in kept:
        if not s["completed"] and s["planned_end"] > iso(now):
            key = ("a", s["assignment_id"]) if s["assignment_id"] else ("e", s["exam_id"]) if s["exam_id"] else ("t", s["topic_id"])
            booked[key] = booked.get(key, 0) + (parse_dt(s["planned_end"]) - parse_dt(s["planned_start"])).total_seconds() / 60
    taken = commitments(conn, today, horizon)
    for x in taken:                 # time already set aside for an assignment on the calendar counts as planned
        if x["assignment_id"] and x["end"] > now:
            key = ("a", x["assignment_id"])
            booked[key] = booked.get(key, 0) + (x["end"] - max(x["start"], now)).total_seconds() / 60
    exam_items = exam_work(conn, now, p["block_min"])
    work = assignment_work(conn, now) + exam_items
    work += topic_work(conn, now, horizon, {w["topic_id"] for w in exam_items if w["from"] < horizon})
    for w in work:
        key = ("a", w["assignment_id"]) if w["kind"] == "assignment" else ("e", w["exam_id"]) if w["kind"] == "exam" else ("t", w["topic_id"])
        used = min(booked.get(key, 0), w["left"])
        booked[key] = booked.get(key, 0) - used
        w["left"] -= used
    due_cards = _card_forecast(conn, now, p["horizon_days"])
    made = 0
    for n in range(p["horizon_days"]):
        day = today + timedelta(days=n)
        keep = [s for s in kept if s["planned_start"][:10] == day.date().isoformat()]
        free, count, last = _free(conn, day, p, now, keep, taken), {}, None
        if free and due_cards[n] and not any(s["kind"] == "cards" for s in keep):
            minutes = max(10, min(30, math.ceil(due_cards[n] * 0.4 / 5) * 5))
            a = free[0][0]
            _insert(conn, a, minutes, {"kind": "cards", "title": "Flashcard review", "why": f"{due_cards[n]} cards due"})
            free[0][0] = a + timedelta(minutes=minutes + p["gap_min"])
            made += 1
        for piece in free:
            while (piece[1] - piece[0]).total_seconds() >= MIN_BLOCK * 60:
                start, room = piece[0], int((piece[1] - piece[0]).total_seconds() // 60)
                ready = [(i, w) for i, w in enumerate(work) if w["left"] >= 5 and w["from"] < start + timedelta(minutes=1)
                         and (w["due"] >= start + timedelta(minutes=MIN_BLOCK) or w["due"] <= now)]
                if not ready:
                    break
                i, w = max(ready, key=lambda x: _score(x[1], start, count.get(x[0], 0), x[0] == last))
                before_due = int((w["due"] - start).total_seconds() // 60) if w["due"] > now else room
                minutes = min(p["block_min"], room, before_due, max(MIN_BLOCK, w["left"]))
                if 0 < w["left"] - minutes < MIN_BLOCK and minutes + w["left"] - minutes <= min(room, before_due):
                    minutes = w["left"]     # don't leave a scrap for another day
                _insert(conn, start, int(minutes), {**w, "why": _why(w, day)})
                w["left"] -= minutes
                count[i], last, made = count.get(i, 0) + 1, i, made + 1
                piece[0] = start + timedelta(minutes=int(minutes) + p["gap_min"])
    short: dict = {}
    for w in work:
        due = w.get("exam_at") or w["due"]
        if w["left"] >= MIN_BLOCK and w["kind"] != "topic" and due < horizon:
            key = (w["kind"], w.get("assignment_id") or w["exam_id"])
            short.setdefault(key, {"title": w["title"] if w["kind"] == "assignment" else w["exam"], "code": w["code"],
                                   "course": w["course"], "due": iso(due), "minutes": 0, "kind": w["kind"]})
            short[key]["minutes"] += round(w["left"])
    conn.commit()
    return {"made": made, "short": list(short.values())}


def _insert(conn, start: datetime, minutes: int, w: dict) -> int:
    return conn.execute("INSERT INTO study_sessions(topic_id, assignment_id, exam_id, course_id, kind, title, why, source, "
                        "planned_start, planned_end) VALUES (?, ?, ?, ?, ?, ?, ?, 'auto', ?, ?)",
                        (w.get("topic_id"), w.get("assignment_id"), w.get("exam_id"), w.get("course_id"), w["kind"], w["title"],
                         w.get("why"), iso(start), iso(start + timedelta(minutes=minutes)))).lastrowid


def _card_forecast(conn, now: datetime, days: int) -> list[int]:
    out = [0] * days
    out[0] = cards_mod.due_count(conn, None, now)["total"]
    for r in conn.execute("SELECT substr(due_at, 1, 10) AS d, COUNT(*) AS n FROM cards WHERE state != 'new' AND suspended = 0 "
                          "AND due_at IS NOT NULL GROUP BY d"):
        n = (datetime.fromisoformat(r["d"]) - now.replace(hour=0, minute=0, second=0)).days
        if 0 < n < days:
            out[n] = r["n"]
    return out


# ---------------------------------------------------------------- editing blocks

def save_session(conn, data: dict, session_id: int | None = None) -> dict:
    """Add, move, tick off, lock or delete a block. Moving a planner block locks it where you put it."""
    old = None
    if session_id is not None:
        old = conn.execute("SELECT * FROM study_sessions WHERE id = ?", (session_id,)).fetchone()
        if not old:
            raise KeyError(f"plan block {session_id}")
        if data.get("delete"):
            conn.execute("DELETE FROM study_sessions WHERE id = ?", (session_id,))
            conn.commit()
            return {"deleted": True}
    f: dict = {}
    if old is None or "start" in data or "minutes" in data:
        start = parse_dt(str(data.get("start") or (old["planned_start"] if old else "")))
        if not start:
            raise ValueError("choose a day and time")
        length = (parse_dt(old["planned_end"]) - parse_dt(old["planned_start"])).total_seconds() / 60 if old else 50
        minutes = int(number(data.get("minutes"), "minutes", 5, 600, length))
        f.update(planned_start=iso(start), planned_end=iso(start + timedelta(minutes=minutes)), locked=1)
    for k in ("completed", "locked"):
        if k in data:
            f[k] = int(bool(data[k]))
    if "title" in data:
        f["title"] = text(data["title"], "title", 200) or None
    if old is None:
        course, topic = course_and_topic(conn, data)
        assignment = link(conn, "assignments", data.get("assignment_id"), "assignment")
        exam = link(conn, "exams", data.get("exam_id"), "exam")
        kind = data.get("kind") or ("assignment" if assignment else "exam" if exam else "topic" if topic else "custom")
        if not (f.get("title") or assignment or topic or exam):
            raise ValueError("say what the block is for")
        f.update(course_id=course, topic_id=topic, assignment_id=assignment, exam_id=exam, source="manual",
                 kind=one_of(kind, "kind", KINDS))
        session_id = conn.execute(f"INSERT INTO study_sessions({', '.join(f)}) VALUES ({', '.join('?' * len(f))})",
                                  list(f.values())).lastrowid
    elif f:
        conn.execute(f"UPDATE study_sessions SET {', '.join(k + ' = ?' for k in f)} WHERE id = ?", [*f.values(), session_id])
    conn.commit()
    return _dict(conn.execute(SELECT + " WHERE s.id = ?", (session_id,)).fetchone())


def set_assignment_minutes(conn, assignment_id: int, minutes) -> dict:
    if not link(conn, "assignments", assignment_id, "assignment"):
        raise KeyError(f"assignment {assignment_id}")
    exams_mod.set_estimate(conn, "assignment", assignment_id, minutes)
    conn.commit()
    return {"ok": True}
