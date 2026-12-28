"""Small helpers shared by the study modules: clock, validation, preferences."""
from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime, timezone

PREFS_KEY = "study"
PREFS = {
    "new_per_day": 15, "reviews_per_day": 200, "retention": 0.9,   # flashcards
    "focus_min": 25, "break_min": 5, "sound": True,                # timer
    "weekly_goal_hours": 15, "course_goals": {},                   # course id -> hours a week
    "block_min": 50, "gap_min": 10, "horizon_days": 14,            # planner
    "windows": {"0": "16:00-18:00, 19:00-21:30", "1": "16:00-18:00, 19:00-21:30", "2": "16:00-18:00, 19:00-21:30",
                "3": "16:00-18:00, 19:00-21:30", "4": "15:00-18:00", "5": "11:00-15:00", "6": "13:00-18:00"},
}
RANGES = {"new_per_day": (0, 500), "reviews_per_day": (0, 5000), "retention": (0.7, 0.97), "focus_min": (5, 180),
          "break_min": (1, 60), "weekly_goal_hours": (0, 100), "block_min": (15, 180), "gap_min": (0, 60),
          "horizon_days": (3, 60)}


def now_local() -> datetime:
    return datetime.now().replace(microsecond=0)


def iso(d: datetime) -> str:
    return d.replace(microsecond=0).isoformat()


def parse_dt(s: str | None) -> datetime | None:
    """Local naive datetime from a stored string (a zone, if present, is converted to local)."""
    if not s:
        return None
    try:
        d = datetime.fromisoformat(s)
    except ValueError:
        return None
    return d.astimezone().replace(tzinfo=None) if d.tzinfo else d


def deadline(s: str | None) -> datetime | None:
    """When a tracker item is really due: an all-day date means the end of that day."""
    d = parse_dt(s)
    return d.replace(hour=23, minute=59) if d and len(s) == 10 else d


def to_utc(d: datetime) -> datetime:
    return d.astimezone(timezone.utc)


def text(v, field: str, limit: int = 20_000, required: bool = False) -> str:
    v = str(v if v is not None else "").strip()
    if required and not v:
        raise ValueError(f"{field} is required")
    if len(v) > limit:
        raise ValueError(f"{field} is too long (max {limit} characters)")
    return v


def number(v, field: str, lo: float, hi: float, default=None):
    if v in (None, ""):
        if default is None:
            raise ValueError(f"{field} is required")
        return default
    try:
        f = float(v)
    except (TypeError, ValueError):
        raise ValueError(f"{field} must be a number")
    if not lo <= f <= hi:
        raise ValueError(f"{field} must be between {lo:g} and {hi:g}")
    return f


def one_of(v, field: str, options) -> str:
    if v not in options:
        raise ValueError(f"{field} must be one of: {', '.join(options)}")
    return v


def link(conn: sqlite3.Connection, table: str, v, field: str) -> int | None:
    """Validate an optional id that points to another table."""
    if v in (None, "", 0, "0"):
        return None
    try:
        i = int(v)
    except (TypeError, ValueError):
        raise ValueError(f"{field} is not valid")
    if not conn.execute(f"SELECT 1 FROM {table} WHERE id = ?", (i,)).fetchone():
        raise ValueError(f"that {field} no longer exists")
    return i


def course_and_topic(conn: sqlite3.Connection, data: dict) -> tuple[int | None, int | None]:
    """A topic decides its course, so the two can never disagree."""
    topic = link(conn, "topics", data.get("topic_id"), "topic")
    if topic:
        return conn.execute("SELECT course_id FROM topics WHERE id = ?", (topic,)).fetchone()[0], topic
    return link(conn, "courses", data.get("course_id"), "course"), None


def code_of(row) -> str:
    """Short course label, the same rule the dashboard uses."""
    if not row["course"]:
        return ""
    m = re.match(r"([A-Z]{2,4}\s?\d{3})", row["course"])
    return row["code"] or (m.group(1) if m else row["course"][:10])


def parse_windows(s: str) -> list[tuple[int, int]]:
    """'16:00-18:00, 19:00-21:30' -> [(960, 1080), (1140, 1290)] in minutes after midnight."""
    out = []
    for part in re.split(r"[,;]", s or ""):
        if not part.strip():
            continue
        m = re.fullmatch(r"\s*(\d{1,2}):(\d{2})\s*-\s*(\d{1,2}):(\d{2})\s*", part)
        if not m:
            raise ValueError(f"'{part.strip()}' should look like 16:00-18:00")
        a, b = int(m[1]) * 60 + int(m[2]), int(m[3]) * 60 + int(m[4])
        if int(m[2]) > 59 or int(m[4]) > 59 or not 0 <= a < b <= 1440:
            raise ValueError(f"'{part.strip()}' is not a valid time range")
        out.append((a, b))
    out.sort()
    for (_, end), (start, _) in zip(out, out[1:]):
        if start < end:
            raise ValueError("study windows on one day must not overlap")
    return out


def prefs(conn: sqlite3.Connection) -> dict:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (PREFS_KEY,)).fetchone()
    return {**PREFS, **(json.loads(row["value"]) if row else {})}


def save_prefs(conn: sqlite3.Connection, changes: dict) -> dict:
    out = prefs(conn)
    for k, v in changes.items():
        if k in RANGES:
            f = number(v, k.replace("_", " "), *RANGES[k])
            out[k] = f if k in ("retention", "weekly_goal_hours") else int(f)
        elif k == "sound":
            out[k] = bool(v)
        elif k == "windows" and isinstance(v, dict):
            for day, s in v.items():
                if day in PREFS["windows"]:
                    parse_windows(s)
                    out["windows"] = {**out["windows"], day: s.strip()}
        elif k == "course_goals" and isinstance(v, dict):
            out[k] = {str(int(c)): number(h, "weekly goal", 0, 100) for c, h in v.items() if h not in (None, "")}
        else:
            raise ValueError(f"unknown study setting: {k}")
    conn.execute("INSERT INTO settings(key, value, updated_at) VALUES (?, ?, datetime('now')) ON CONFLICT(key) "
                 "DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at", (PREFS_KEY, json.dumps(out)))
    conn.commit()
    return out
