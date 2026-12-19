"""Assignments, exams, courses and grade categories: create, edit, delete, and grade maths.

The app owns this data (plan: Source of truth). The calendar is a copy, so a delete here also
removes the calendar event on the next sync (tracker/calendar_sync.py).

Dates are local wall-clock strings: "YYYY-MM-DD" for an all-day item or "YYYY-MM-DDTHH:MM[:SS]"
for a timed one, in America/New_York (the PC's zone). Weights and scores are percents.
"""
from __future__ import annotations

import re
import sqlite3
from datetime import date, datetime

KINDS = ("homework", "lab", "project", "quiz", "reading", "paper", "presentation", "other")
STATUSES = ("todo", "in_progress", "submitted", "graded")
POLICY_LEVELS = ("allowed", "limited", "prohibited", "unstated")

_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_DATETIME = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2})?$")


# ---------------------------------------------------------------- validation helpers

def clean_when(v, field: str = "date", required: bool = True) -> str | None:
    """Accept YYYY-MM-DD or YYYY-MM-DDTHH:MM[:SS] (no zone; local time). Returns a normalised string."""
    if v in (None, ""):
        if required:
            raise ValueError(f"{field} is required")
        return None
    v = str(v).strip().replace(" ", "T", 1)
    if _DATE.match(v):
        date.fromisoformat(v)
        return v
    if _DATETIME.match(v):
        return datetime.fromisoformat(v).replace(second=0).isoformat(timespec="minutes")
    raise ValueError(f"{field} must look like 2027-02-03 or 2027-02-03T23:59 (local time, no zone)")


def _pct(v, field: str, allow_over: bool = False) -> float | None:
    if v in (None, ""):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        raise ValueError(f"{field} must be a number")
    if f < 0 or (f > 100 and not allow_over):
        raise ValueError(f"{field} must be between 0 and 100")
    return round(f, 2)


def _text(v, field: str, limit: int = 2000, required: bool = False) -> str | None:
    v = (str(v).strip() if v is not None else "")
    if not v:
        if required:
            raise ValueError(f"{field} is required")
        return None
    if len(v) > limit:
        raise ValueError(f"{field} is too long (max {limit} characters)")
    return v


def _course_exists(conn: sqlite3.Connection, course_id) -> int:
    try:
        cid = int(course_id)
    except (TypeError, ValueError):
        raise ValueError("course_id is required")
    if not conn.execute("SELECT 1 FROM courses WHERE id = ?", (cid,)).fetchone():
        raise KeyError(f"course {cid}")
    return cid


# ---------------------------------------------------------------- courses

def save_course(conn: sqlite3.Connection, data: dict, course_id: int | None = None) -> dict:
    """Create (course_id None) or edit a course: name, code, term, AI policy text and level, categories."""
    course_id = save_course_nocommit(conn, data, course_id)
    conn.commit()
    return dict(conn.execute("SELECT * FROM courses WHERE id = ?", (course_id,)).fetchone())


def save_course_nocommit(conn: sqlite3.Connection, data: dict, course_id: int | None = None) -> int:
    fields = {}
    if course_id is None or "name" in data:
        fields["name"] = _text(data.get("name"), "name", 200, required=True)
    for key, limit in (("code", 30), ("term", 60), ("ai_policy", 4000)):
        if key in data:
            fields[key] = _text(data.get(key), key, limit)
    if "ai_policy_level" in data:
        lvl = data.get("ai_policy_level") or "unstated"
        if lvl not in POLICY_LEVELS:
            raise ValueError(f"ai_policy_level must be one of {POLICY_LEVELS}")
        fields["ai_policy_level"] = lvl
    try:
        if course_id is None:
            cur = conn.execute(f"INSERT INTO courses({', '.join(fields)}) VALUES ({', '.join('?' * len(fields))})",
                               list(fields.values()))
            course_id = cur.lastrowid
        elif fields:
            cur = conn.execute(f"UPDATE courses SET {', '.join(k + ' = ?' for k in fields)} WHERE id = ?",
                               [*fields.values(), course_id])
            if cur.rowcount == 0:
                raise KeyError(f"course {course_id}")
    except sqlite3.IntegrityError:
        raise ValueError("a course with that name already exists")
    if "categories" in data:
        set_categories(conn, course_id, data["categories"])
    return course_id


def set_categories(conn: sqlite3.Connection, course_id: int, cats) -> list[dict]:
    """Replace a course's grade categories. Weights must not add up to more than 100."""
    if not isinstance(cats, list):
        raise ValueError("categories must be a list")
    rows, seen = [], set()
    for c in cats:
        name = _text((c or {}).get("name"), "category name", 80, required=True)
        if name.lower() in seen:
            raise ValueError(f"category {name} is listed twice")
        seen.add(name.lower())
        w = _pct(c.get("weight"), f"{name} weight")
        if w is None:
            raise ValueError(f"{name} needs a weight")
        rows.append((course_id, name, w, max(0, int(c.get("drop_lowest") or 0))))
    if sum(r[2] for r in rows) > 100.5:
        raise ValueError("category weights add up to more than 100%")
    conn.execute("DELETE FROM grade_categories WHERE course_id = ?", (course_id,))
    conn.executemany("INSERT INTO grade_categories(course_id, name, weight, drop_lowest) VALUES (?, ?, ?, ?)", rows)
    return categories(conn, course_id)


def categories(conn: sqlite3.Connection, course_id: int) -> list[dict]:
    rows = conn.execute("SELECT name, weight, drop_lowest FROM grade_categories WHERE course_id = ? "
                        "ORDER BY weight DESC, name", (course_id,)).fetchall()
    return [dict(r) for r in rows]


# ---------------------------------------------------------------- assignments and exams

def _assignment_fields(conn, data: dict, creating: bool) -> dict:
    f = {}
    if creating or "course_id" in data:
        f["course_id"] = _course_exists(conn, data.get("course_id"))
    if creating or "title" in data:
        f["title"] = _text(data.get("title"), "title", 200, required=True)
    if creating or "due_at" in data:
        f["due_at"] = clean_when(data.get("due_at"), "due date")
    if "kind" in data or creating:
        kind = (data.get("kind") or "homework").lower()
        if kind not in KINDS:
            raise ValueError(f"kind must be one of {KINDS}")
        f["kind"] = kind
    if "status" in data or creating:
        st = data.get("status") or "todo"
        if st not in STATUSES:
            raise ValueError(f"status must be one of {STATUSES}")
        f["status"] = st
    if "progress" in data:
        p = data.get("progress")
        p = 0.0 if p in (None, "") else float(p)
        if not 0 <= p <= 1:
            raise ValueError("progress must be between 0 and 1")
        f["progress"] = p
    if "weight" in data:
        f["weight"] = _pct(data.get("weight"), "weight")
    if "score" in data:
        f["score"] = _pct(data.get("score"), "score", allow_over=True)  # extra credit can pass 100
        if f["score"] is not None and "status" not in data:
            f["status"] = "graded"
    for key, limit in (("description", 4000), ("category", 80), ("source", 60)):
        if key in data:
            f[key] = _text(data.get(key), key, limit)
    return f


def _exam_fields(conn, data: dict, creating: bool) -> dict:
    f = {}
    if creating or "course_id" in data:
        f["course_id"] = _course_exists(conn, data.get("course_id"))
    if creating or "title" in data:
        f["title"] = _text(data.get("title"), "title", 200, required=True)
    if creating or "exam_at" in data:
        f["exam_at"] = clean_when(data.get("exam_at"), "exam date")
    if "weight" in data:
        f["weight"] = _pct(data.get("weight"), "weight")
    if "score" in data:
        f["score"] = _pct(data.get("score"), "score", allow_over=True)
    if "duration_min" in data:
        d = data.get("duration_min")
        d = None if d in (None, "") else int(d)
        if d is not None and not 5 <= d <= 600:
            raise ValueError("duration_min must be between 5 and 600")
        f["duration_min"] = d
    for key, limit in (("topics", 2000), ("location", 200), ("category", 80), ("source", 60)):
        if key in data:
            f[key] = _text(data.get(key), key, limit)
    return f


TABLES = {"assignment": ("assignments", _assignment_fields), "exam": ("exams", _exam_fields)}


def create_item(conn: sqlite3.Connection, kind: str, data: dict, commit: bool = True) -> dict:
    table, fields_fn = TABLES[kind]
    f = fields_fn(conn, data, creating=True)
    f.setdefault("source", "manual")
    cur = conn.execute(f"INSERT INTO {table}({', '.join(f)}) VALUES ({', '.join('?' * len(f))})", list(f.values()))
    if commit:
        conn.commit()
    return get_item(conn, kind, cur.lastrowid)


def update_item(conn: sqlite3.Connection, kind: str, item_id: int, data: dict) -> dict:
    table, fields_fn = TABLES[kind]
    f = fields_fn(conn, data, creating=False)
    if not f:
        raise ValueError("nothing to change")
    cur = conn.execute(f"UPDATE {table} SET {', '.join(k + ' = ?' for k in f)} WHERE id = ?", [*f.values(), item_id])
    if cur.rowcount == 0:
        raise KeyError(f"{kind} {item_id}")
    conn.commit()
    return get_item(conn, kind, item_id)


def delete_item(conn: sqlite3.Connection, kind: str, item_id: int) -> dict:
    """Delete from the app. Its calendar_links row stays, so the next sync removes the event too."""
    table, _ = TABLES[kind]
    if kind == "assignment":
        conn.execute("UPDATE study_sessions SET assignment_id = NULL WHERE assignment_id = ?", (item_id,))
    cur = conn.execute(f"DELETE FROM {table} WHERE id = ?", (item_id,))
    if cur.rowcount == 0:
        raise KeyError(f"{kind} {item_id}")
    conn.commit()
    return {"deleted": True, "kind": kind, "id": item_id}


def get_item(conn: sqlite3.Connection, kind: str, item_id: int) -> dict:
    table, _ = TABLES[kind]
    row = conn.execute(f"SELECT * FROM {table} WHERE id = ?", (item_id,)).fetchone()
    if not row:
        raise KeyError(f"{kind} {item_id}")
    return {"type": kind, **dict(row)}


# ---------------------------------------------------------------- grades

def _graded_rows(conn, course_id):
    return list(conn.execute(
        "SELECT weight, score FROM assignments WHERE course_id = ? AND score IS NOT NULL AND weight IS NOT NULL "
        "UNION ALL SELECT weight, score FROM exams WHERE course_id = ? AND score IS NOT NULL AND weight IS NOT NULL",
        (course_id, course_id)))


def needed_on_final(conn: sqlite3.Connection, course_id: int, target: float) -> dict:
    """Score needed on the final exam to finish the course at `target` percent.

    Same assumption as the dashboard card: other ungraded work scores your current average.
    Returns needed=None when there is no ungraded final with a weight, or nothing graded yet.
    """
    target = _pct(target, "target")
    graded = _graded_rows(conn, course_id)
    done_w = sum(r["weight"] for r in graded)
    final = conn.execute("SELECT id, title, weight FROM exams WHERE course_id = ? AND score IS NULL AND "
                         "title LIKE '%final%' AND weight > 0 ORDER BY exam_at LIMIT 1", (course_id,)).fetchone()
    if not final:
        return {"target": target, "needed": None, "reason": "No ungraded final exam with a weight in this course."}
    if not done_w:
        return {"target": target, "needed": None, "reason": "Nothing graded yet."}
    earned = sum(r["weight"] * r["score"] for r in graded)
    current = earned / done_w
    total_w = conn.execute("SELECT COALESCE((SELECT SUM(weight) FROM assignments WHERE course_id = ?), 0) + "
                           "COALESCE((SELECT SUM(weight) FROM exams WHERE course_id = ?), 0)",
                           (course_id, course_id)).fetchone()[0]
    other_w = max(0.0, total_w - done_w - final["weight"])
    need = round((target * total_w - earned - other_w * current) / final["weight"], 1)
    verdict = "already safe" if need <= 0 else ("out of reach" if need > 100 else "reachable")
    return {"target": target, "needed": need, "verdict": verdict, "final": final["title"],
            "final_weight": final["weight"], "current": round(current, 1), "graded_weight": round(done_w, 1),
            "total_weight": round(total_w, 1)}
