"""Focus timer. The running session lives in the database, so it survives reloads and shows on every device."""
from __future__ import annotations

from datetime import datetime, timedelta

from study.util import code_of, course_and_topic, iso, link, now_local, number, parse_dt, text

FORGOTTEN_MIN = 10   # a countdown left this long past its end is closed at its planned length

SELECT = """SELECT f.*, co.name AS course, co.code, t.name AS topic, a.title AS assignment FROM study_focus f
            LEFT JOIN courses co ON co.id = f.course_id LEFT JOIN topics t ON t.id = f.topic_id
            LEFT JOIN assignments a ON a.id = f.assignment_id"""


def _elapsed(r, now: datetime) -> float:
    """Focused seconds so far, without pauses."""
    end = parse_dt(r["paused_at"]) or now
    return max(0.0, (end - parse_dt(r["started_at"])).total_seconds() - r["paused_sec"])


def _dict(r, now: datetime) -> dict:
    d = {**dict(r), "code": code_of(r)}
    if not r["ended_at"]:
        d["elapsed_sec"] = _elapsed(r, now)
    return d


def current(conn, now: datetime | None = None) -> dict | None:
    now = now or now_local()
    r = conn.execute(SELECT + " WHERE f.ended_at IS NULL ORDER BY f.id DESC LIMIT 1").fetchone()
    if not r:
        return None
    if r["planned_min"] and not r["paused_at"] and _elapsed(r, now) > (r["planned_min"] + FORGOTTEN_MIN) * 60:
        end = parse_dt(r["started_at"]) + timedelta(minutes=r["planned_min"], seconds=r["paused_sec"])
        conn.execute("UPDATE study_focus SET ended_at = ?, minutes = ? WHERE id = ?", (iso(end), r["planned_min"], r["id"]))
        conn.commit()
        return None
    return _dict(r, now)


def _links(conn, data: dict) -> dict:
    """What the time is for. A plan block or an assignment fills in the course."""
    data = dict(data)
    session = link(conn, "study_sessions", data.get("session_id"), "plan block")
    if session:
        s = conn.execute("SELECT * FROM study_sessions WHERE id = ?", (session,)).fetchone()
        for k in ("topic_id", "assignment_id", "course_id"):
            data[k] = data.get(k) or s[k]
        data["label"] = data.get("label") or s["title"]
    course, topic = course_and_topic(conn, data)
    assignment = link(conn, "assignments", data.get("assignment_id"), "assignment")
    if assignment:
        course = conn.execute("SELECT course_id FROM assignments WHERE id = ?", (assignment,)).fetchone()[0]
    return {"course_id": course, "topic_id": topic, "assignment_id": assignment, "session_id": session,
            "label": text(data.get("label"), "label", 200)}


def start(conn, data: dict, now: datetime | None = None) -> dict:
    now = now or now_local()
    if current(conn, now):
        raise ValueError("a timer is already running")
    f = _links(conn, data)
    f["planned_min"] = None if data.get("minutes") in (None, "", 0) else int(number(data["minutes"], "minutes", 1, 300))
    f["started_at"] = iso(now)
    conn.execute(f"INSERT INTO study_focus({', '.join(f)}) VALUES ({', '.join('?' * len(f))})", list(f.values()))
    conn.commit()
    return current(conn, now)


def change(conn, data: dict, now: datetime | None = None) -> dict:
    """action: pause, resume, extend (minutes), finish (note, done), discard."""
    now, action = now or now_local(), data.get("action")
    r = conn.execute(SELECT + " WHERE f.ended_at IS NULL ORDER BY f.id DESC LIMIT 1").fetchone()
    if not r:
        raise ValueError("no timer is running")
    if action == "pause" and not r["paused_at"]:
        conn.execute("UPDATE study_focus SET paused_at = ? WHERE id = ?", (iso(now), r["id"]))
    elif action == "resume" and r["paused_at"]:
        gap = (now - parse_dt(r["paused_at"])).total_seconds()
        conn.execute("UPDATE study_focus SET paused_at = NULL, paused_sec = paused_sec + ? WHERE id = ?", (gap, r["id"]))
    elif action == "extend" and r["planned_min"]:
        conn.execute("UPDATE study_focus SET planned_min = planned_min + ? WHERE id = ?",
                     (int(number(data.get("minutes"), "minutes", 1, 120, 5)), r["id"]))
    elif action == "discard":
        conn.execute("DELETE FROM study_focus WHERE id = ?", (r["id"],))
    elif action == "finish":
        minutes = _elapsed(r, now) / 60
        if r["planned_min"]:
            minutes = min(minutes, r["planned_min"])
        minutes = round(minutes, 1)
        conn.execute("UPDATE study_focus SET ended_at = ?, paused_at = NULL, minutes = ?, note = ? WHERE id = ?",
                     (r["paused_at"] or iso(now), minutes, text(data.get("note"), "note", 2000), r["id"]))
        if data.get("done") and r["session_id"]:
            conn.execute("UPDATE study_sessions SET completed = 1 WHERE id = ?", (r["session_id"],))
        conn.commit()
        return {"active": None, "logged": _dict(conn.execute(SELECT + " WHERE f.id = ?", (r["id"],)).fetchone(), now)}
    elif action not in ("pause", "resume"):
        raise ValueError("unknown timer action")
    conn.commit()
    return {"active": current(conn, now), "logged": None}


def log(conn, data: dict, focus_id: int | None = None) -> dict:
    """Add time by hand, or fix or delete an entry."""
    if focus_id is not None:
        if not conn.execute("SELECT 1 FROM study_focus WHERE id = ? AND ended_at IS NOT NULL", (focus_id,)).fetchone():
            raise KeyError(f"time entry {focus_id}")
        if data.get("delete"):
            conn.execute("DELETE FROM study_focus WHERE id = ?", (focus_id,))
            conn.commit()
            return {"deleted": True}
    f = _links(conn, data)
    f["minutes"] = number(data.get("minutes"), "minutes", 1, 1440)
    at = parse_dt(str(data.get("started_at") or "")) or now_local() - timedelta(minutes=f["minutes"])
    f.update(started_at=iso(at), ended_at=iso(at + timedelta(minutes=f["minutes"])), note=text(data.get("note"), "note", 2000))
    if focus_id is None:
        f["source"] = "manual"
        focus_id = conn.execute(f"INSERT INTO study_focus({', '.join(f)}) VALUES ({', '.join('?' * len(f))})",
                                list(f.values())).lastrowid
    else:
        conn.execute(f"UPDATE study_focus SET {', '.join(k + ' = ?' for k in f)} WHERE id = ?", [*f.values(), focus_id])
    conn.commit()
    return _dict(conn.execute(SELECT + " WHERE f.id = ?", (focus_id,)).fetchone(), now_local())


def recent(conn, limit: int = 30) -> list[dict]:
    now = now_local()
    return [_dict(r, now) for r in conn.execute(SELECT + " WHERE f.ended_at IS NOT NULL ORDER BY f.started_at DESC LIMIT ?",
                                                (limit,))]
