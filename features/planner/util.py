"""Small shared helpers: clock, validation, course codes, preferences."""
from __future__ import annotations

import json
import re
import sqlite3
from datetime import date, datetime, timedelta

from tracker.store import clean_when

DAY_NAMES = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
TIME = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
PREFS_KEY = "planner"
PREFS = {"day_start": "09:00", "day_end": "21:00", "max_block": 90, "break_min": 10, "week_start": 0,
         # reminders, in minutes before; 0 turns one kind off
         "remind": True, "remind_start": 10, "remind_task": 30, "remind_due": 1440, "remind_morning": True}


def now_local() -> datetime:
    return datetime.now().replace(microsecond=0)


def is_all_day(s: str | None) -> bool:
    return bool(s) and len(s) == 10


def dt(s: str) -> datetime:
    return datetime.fromisoformat(s)


def iso(d: datetime) -> str:
    return d.isoformat(timespec="minutes")


def monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


def text(v, field: str, limit: int = 200, required: bool = False) -> str | None:
    v = str(v).strip() if v is not None else ""
    if not v:
        if required:
            raise ValueError(f"{field} is required")
        return None
    if len(v) > limit:
        raise ValueError(f"{field} is too long (max {limit} characters)")
    return v


def day(v, field: str = "date", required: bool = False) -> str | None:
    if v in (None, ""):
        if required:
            raise ValueError(f"{field} is required")
        return None
    try:
        return date.fromisoformat(str(v)).isoformat()
    except ValueError:
        raise ValueError(f"{field} must look like 2027-02-03")


def timed(v, field: str) -> str:
    s = clean_when(v, field)
    if is_all_day(s):
        raise ValueError(f"{field} needs a time")
    return s


def clock(v, field: str) -> str:
    v = str(v or "").strip()[:5]
    if not TIME.match(v):
        raise ValueError(f"{field} must look like 09:30")
    return v


def integer(v, field: str, lo: int, hi: int, none_ok: bool = True) -> int | None:
    if v in (None, ""):
        if none_ok:
            return None
        raise ValueError(f"{field} is required")
    try:
        n = int(v)
    except (TypeError, ValueError):
        raise ValueError(f"{field} must be a whole number")
    if not lo <= n <= hi:
        raise ValueError(f"{field} must be between {lo} and {hi}")
    return n


def number(v, field: str) -> float | None:
    if v in (None, ""):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        raise ValueError(f"{field} must be a number")
    if f != f or abs(f) > 1e12:
        raise ValueError(f"{field} must be a number")
    return f


def choice(v, field: str, allowed) -> str:
    if v not in allowed:
        raise ValueError(f"{field} must be one of {', '.join(allowed)}")
    return v


def color(v) -> str | None:
    if v in (None, ""):
        return None
    if not HEX.match(str(v)):
        raise ValueError("color must look like #315efb")
    return str(v).lower()


def weekdays(v, field: str = "days", required: bool = True) -> list[int]:
    try:
        out = sorted({int(x) for x in (v or [])})
    except (TypeError, ValueError):
        raise ValueError(f"{field} must be a list of weekdays")
    if any(not 0 <= x <= 6 for x in out):
        raise ValueError(f"{field} must be weekdays 0 (Mon) to 6 (Sun)")
    if required and not out:
        raise ValueError("pick at least one day")
    return out


def ref(conn: sqlite3.Connection, table: str, v, label: str) -> int | None:
    """Check an optional foreign key and return it as an int."""
    if v in (None, "", 0, "0"):
        return None
    try:
        n = int(v)
    except (TypeError, ValueError):
        raise ValueError(f"{label} is not valid")
    if not conn.execute(f"SELECT 1 FROM {table} WHERE id = ?", (n,)).fetchone():
        raise ValueError(f"that {label} no longer exists")
    return n


def insert(conn: sqlite3.Connection, table: str, f: dict) -> int:
    return conn.execute(f"INSERT INTO {table}({', '.join(f)}) VALUES ({', '.join('?' * len(f))})",
                        list(f.values())).lastrowid


def update(conn: sqlite3.Connection, table: str, row_id: int, f: dict, label: str) -> None:
    if not f:
        raise ValueError("nothing to change")
    cur = conn.execute(f"UPDATE {table} SET {', '.join(k + ' = ?' for k in f)} WHERE id = ?", [*f.values(), row_id])
    if cur.rowcount == 0:
        raise KeyError(f"{label} {row_id}")


def delete(conn: sqlite3.Connection, table: str, row_id: int, label: str) -> dict:
    if conn.execute(f"DELETE FROM {table} WHERE id = ?", (row_id,)).rowcount == 0:
        raise KeyError(f"{label} {row_id}")
    conn.commit()
    return {"deleted": True, "id": row_id}


def next_sort(conn: sqlite3.Connection, table: str) -> float:
    return conn.execute(f"SELECT COALESCE(MAX(sort), 0) + 1 FROM {table}").fetchone()[0]


def course_code(name: str | None, code: str | None) -> str | None:
    if code or not name:
        return code
    m = re.match(r"([A-Z]{2,4}\s?\d{3})", name)
    return m.group(1) if m else name[:10]


def courses(conn: sqlite3.Connection) -> list[dict]:
    return [{"id": r["id"], "name": r["name"], "code": course_code(r["name"], r["code"])}
            for r in conn.execute("SELECT id, name, code FROM courses ORDER BY name")]


def get_prefs(conn: sqlite3.Connection) -> dict:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (PREFS_KEY,)).fetchone()
    saved = json.loads(row["value"]) if row else {}
    return {**PREFS, **{k: v for k, v in saved.items() if k in PREFS}}


def set_prefs(conn: sqlite3.Connection, data: dict) -> dict:
    p = get_prefs(conn)
    for k in ("day_start", "day_end"):
        if k in data:
            p[k] = clock(data[k], k.replace("_", " "))
    if p["day_start"] >= p["day_end"]:
        raise ValueError("the day has to end after it starts")
    if "max_block" in data:
        p["max_block"] = integer(data["max_block"], "longest block", 25, 240, none_ok=False)
    if "break_min" in data:
        p["break_min"] = integer(data["break_min"], "break", 0, 60, none_ok=False)
    for k, label in (("remind_start", "class reminder"), ("remind_task", "task reminder"), ("remind_due", "deadline reminder")):
        if k in data:
            p[k] = integer(data[k], label, 0, 10080, none_ok=False)
    for k in ("remind", "remind_morning"):
        if k in data:
            if not isinstance(data[k], bool):
                raise ValueError(f"{k} must be true or false")
            p[k] = data[k]
    if "week_start" in data:
        p["week_start"] = 6 if integer(data["week_start"], "week start", 0, 6) == 6 else 0
    conn.execute("INSERT INTO settings(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET "
                 "value = excluded.value, updated_at = datetime('now')", (PREFS_KEY, json.dumps(p)))
    conn.commit()
    return p
