"""One-way sync: app assignments and exams -> a dedicated School calendar in Google Calendar.

Plan: Tracker > Google Calendar sync, and Cautions > Calendar.
- The app owns the data. Each run makes the calendar match it: new items are created, edited
  items are updated, deleted items are removed. Events edited by hand in Google are overwritten.
- Duplicates are prevented three ways: the stored event ID per item and calendar (calendar_links),
  a body hash so unchanged items make no API call, and a private `studyhub_key` property on every
  event that is looked up before any insert (covers a lost database or a half-finished run).
- Only calendars this app created are written. The Google backend asks for the
  `calendar.app.created` scope, so Google itself refuses writes to personal calendars.
- Times are sent as local wall-clock plus timeZone America/New_York, so DST is Google's job.
  Date-only items become all-day events (end date is exclusive, so end = day + 1).
- Modes: dry_run (no writes, no Google connection needed), test (a throwaway calendar),
  real (the School calendar; refused until a test run has succeeded once).
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import date, datetime, timedelta
from pathlib import Path

from common import cloud as _settings  # reuse the settings-table helpers

MODES = ("dry_run", "test", "real")
IDS_KEY = "calendar_ids"
TEST_PASSED_KEY = "calendar_test_passed"
LAST_SYNC_KEY = "calendar_last_sync"
APP_TAG = "studyhub"


class CalendarError(RuntimeError):
    pass


class NotConnected(CalendarError):
    """No Google sign-in yet: run `python cli.py calendar auth` on the PC."""


class EventGone(CalendarError):
    """The event was deleted in Google (404/410)."""


def cal_cfg(cfg: dict) -> dict:
    c = {"backend": "google", "calendar_name": "School", "test_calendar_name": "Study Hub TEST (safe to delete)",
         "time_zone": "America/New_York", "credentials_file": "config/google_client_secret.json",
         "token_file": "", "assignment_minutes": 30, "exam_minutes": 120, "reminder_minutes": [1440],
         "exam_reminder_minutes": [10080, 1440]}
    c.update(cfg.get("calendar") or {})
    return c


# ---------------------------------------------------------------- event bodies

def _key(kind: str, item_id: int) -> str:
    return f"{kind}-{item_id}"


def _when(s: str) -> tuple[bool, datetime | date]:
    if len(s) == 10:
        return True, date.fromisoformat(s)
    return False, datetime.fromisoformat(s)


def build_event(item: dict, cfg: dict) -> dict:
    """Google Calendar event body for one assignment or exam row (joined with its course)."""
    c = cal_cfg(cfg)
    tz = c["time_zone"]
    kind = item["type"]
    at = item["due_at"] if kind == "assignment" else item["exam_at"]
    all_day, when = _when(at)
    code = item.get("code") or item.get("course") or ""
    done = kind == "assignment" and item.get("status") in ("submitted", "graded")
    summary = f"{'✓ ' if done else ''}{code}: {item['title']}" if code else item["title"]
    lines = []
    if kind == "assignment":
        lines.append(" · ".join(x for x in [(item.get("kind") or "").capitalize(),
                                            f"{item['weight']:g}% of grade" if item.get("weight") else "",
                                            f"due {when.strftime('%I:%M %p').lstrip('0')}" if not all_day else "due"]
                                if x))
    else:
        lines.append(" · ".join(x for x in ["Exam", f"{item['weight']:g}% of grade" if item.get("weight") else "",
                                            item.get("location") or ""] if x))
        if item.get("topics"):
            lines.append(f"Covers: {item['topics']}")
    if item.get("description"):
        lines.append(item["description"])
    lines.append("Added by Study Hub. Edit it in the app; changes made here are overwritten on the next sync.")
    body = {"summary": summary[:300], "description": "\n\n".join(lines),
            "extendedProperties": {"private": {"studyhub_key": _key(kind, item["id"]), "studyhub_app": APP_TAG}},
            "transparency": "transparent" if kind == "assignment" else "opaque",
            "reminders": {"useDefault": False, "overrides": [
                {"method": "popup", "minutes": int(m)}
                for m in (c["reminder_minutes"] if kind == "assignment" else c["exam_reminder_minutes"])][:5]}}
    if kind == "exam" and item.get("location"):
        body["location"] = item["location"]
    if all_day:
        body["start"] = {"date": when.isoformat()}
        body["end"] = {"date": (when + timedelta(days=1)).isoformat()}
    else:
        if kind == "assignment":
            start, end = when - timedelta(minutes=int(c["assignment_minutes"])), when
        else:
            start, end = when, when + timedelta(minutes=int(item.get("duration_min") or c["exam_minutes"]))
        body["start"] = {"dateTime": start.isoformat(timespec="seconds"), "timeZone": tz}
        body["end"] = {"dateTime": end.isoformat(timespec="seconds"), "timeZone": tz}
    return body


def body_hash(body: dict) -> str:
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()[:16]


# ---------------------------------------------------------------- backends

class MockCalendar:
    """In-memory (or JSON-file) stand-in for Google Calendar, used by tests and the demo."""

    name = "mock"

    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path else None
        self.calendars: dict[str, dict] = {}
        self.calls: list[str] = []
        self.fail_on: set[str] = set()   # e.g. {"insert"} to simulate an API error
        if self.path and self.path.exists():
            self.calendars = json.loads(self.path.read_text(encoding="utf-8"))
        self._n = sum(len(c["events"]) for c in self.calendars.values()) + len(self.calendars)

    def _save(self):
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self.calendars, indent=1), encoding="utf-8")

    def _next(self, prefix):
        self._n += 1
        return f"{prefix}{self._n:04d}"

    def _check(self, op):
        self.calls.append(op)
        if op in self.fail_on:
            raise CalendarError(f"mock {op} failed")

    def create_calendar(self, summary: str, tz: str) -> str:
        self._check("create_calendar")
        cid = self._next("cal") + "@group.calendar.google.com"
        self.calendars[cid] = {"summary": summary, "timeZone": tz, "events": {}}
        self._save()
        return cid

    def calendar_exists(self, cal: str) -> bool:
        self.calls.append("get_calendar")
        return cal in self.calendars

    def _events(self, cal):
        if cal not in self.calendars:
            raise CalendarError(f"calendar {cal} is not one this app created")
        return self.calendars[cal]["events"]

    def insert(self, cal: str, body: dict) -> str:
        self._check("insert")
        eid = self._next("ev")
        self._events(cal)[eid] = json.loads(json.dumps(body))
        self._save()
        return eid

    def update(self, cal: str, eid: str, body: dict) -> None:
        self._check("update")
        ev = self._events(cal)
        if eid not in ev:
            raise EventGone(eid)
        ev[eid] = json.loads(json.dumps(body))
        self._save()

    def delete(self, cal: str, eid: str) -> None:
        self._check("delete")
        if self._events(cal).pop(eid, None) is None:
            raise EventGone(eid)
        self._save()

    def find_by_key(self, cal: str, key: str) -> str | None:
        self.calls.append("find")
        for eid, ev in self._events(cal).items():
            if ev.get("extendedProperties", {}).get("private", {}).get("studyhub_key") == key:
                return eid
        return None


def get_backend(cfg: dict):
    c = cal_cfg(cfg)
    if c["backend"] == "mock":
        return MockCalendar(Path(cfg["paths"]["data_dir"]) / "mock_calendar.json")
    if c["backend"] == "google":
        from tracker.gcal import GoogleCalendar

        return GoogleCalendar.from_config(cfg)
    raise CalendarError(f"unknown calendar backend {c['backend']!r} (use google or mock)")


# ---------------------------------------------------------------- sync

def _items(conn: sqlite3.Connection, course_id: int | None) -> list[dict]:
    where, args = ("WHERE x.course_id = ?", [course_id]) if course_id else ("", [])
    rows = conn.execute(f"""SELECT 'assignment' AS type, x.*, co.name AS course, co.code FROM assignments x
                            JOIN courses co ON co.id = x.course_id {where}""", args).fetchall()
    rows += conn.execute(f"""SELECT 'exam' AS type, x.*, co.name AS course, co.code FROM exams x
                             JOIN courses co ON co.id = x.course_id {where}""", args).fetchall()
    return [dict(r) for r in rows]


def _calendar_ids(conn) -> dict:
    return _settings._setting(conn, IDS_KEY) or {}


def status(conn: sqlite3.Connection, cfg: dict) -> dict:
    c = cal_cfg(cfg)
    ids = _calendar_ids(conn)
    out = {"backend": c["backend"], "calendar_name": c["calendar_name"], "test_calendar_name": c["test_calendar_name"],
           "time_zone": c["time_zone"], "calendar_ids": ids,
           "test_passed": _settings._setting(conn, TEST_PASSED_KEY), "last_sync": _settings._setting(conn, LAST_SYNC_KEY),
           "linked": {m: conn.execute("SELECT COUNT(*) FROM calendar_links WHERE calendar_id = ?",
                                      (ids.get(m, ""),)).fetchone()[0] for m in ("test", "real")}}
    if c["backend"] == "google":
        from tracker import gcal

        out.update(gcal.connection_status(cfg))
    else:
        out.update(connected=True, message="Mock calendar (for testing): events go to data/mock_calendar.json.")
    return out


def sync(conn: sqlite3.Connection, cfg: dict, mode: str = "dry_run", *, backend=None, course_id: int | None = None,
         allow_real_without_test: bool = False, now: datetime | None = None) -> dict:
    """Make the target calendar match the app. Returns counts and a list of actions (planned or done)."""
    if mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}")
    c = cal_cfg(cfg)
    target = "test" if mode == "test" else "real"
    if mode == "real" and not allow_real_without_test and not _settings._setting(conn, TEST_PASSED_KEY):
        raise CalendarError("Run a sync to the test calendar first. The School calendar unlocks after one clean "
                            "test run (plan: Cautions > Calendar).")
    ids = _calendar_ids(conn)
    cal_id = ids.get(target if mode != "dry_run" else "real")
    cal_name = c["test_calendar_name"] if target == "test" else c["calendar_name"]
    result = {"mode": mode, "calendar_name": cal_name, "calendar_id": cal_id, "created": 0, "updated": 0,
              "deleted": 0, "unchanged": 0, "recovered": 0, "calendar_created": False, "errors": [], "actions": []}

    if mode != "dry_run":
        if backend is None:
            backend = get_backend(cfg)
        if cal_id == "primary" or (cal_id and "@" in cal_id and not cal_id.endswith("@group.calendar.google.com")):
            raise CalendarError("Refusing to write to a personal calendar.")
        if not cal_id or not backend.calendar_exists(cal_id):
            cal_id = backend.create_calendar(cal_name, c["time_zone"])
            ids[target] = cal_id
            _settings._set(conn, IDS_KEY, ids)
            # Links to a calendar that is gone are useless; drop them so items are re-created.
            conn.execute("DELETE FROM calendar_links WHERE calendar_id NOT IN (?, ?)",
                         (ids.get("test", ""), ids.get("real", "")))
            conn.commit()
            result["calendar_created"] = True
            result["calendar_id"] = cal_id
    elif not cal_id:
        result["calendar_created"] = True  # would be created

    links = {(r["kind"], r["item_id"]): dict(r) for r in
             conn.execute("SELECT * FROM calendar_links WHERE calendar_id = ?", (cal_id or "",))}
    items = _items(conn, course_id)
    seen = set()

    def act(action, it_kind, it_id, title, when=None, err=None):
        result["actions"].append({"action": action, "kind": it_kind, "id": it_id, "title": title, "when": when,
                                  **({"error": err} if err else {})})

    for it in sorted(items, key=lambda x: (x.get("due_at") or x.get("exam_at") or "")):
        at = it.get("due_at") if it["type"] == "assignment" else it.get("exam_at")
        if not at:
            continue
        k = (it["type"], it["id"])
        seen.add(k)
        try:
            body = build_event(it, cfg)
        except ValueError as e:
            result["errors"].append(f"{it['title']}: {e}")
            continue
        h = body_hash(body)
        link = links.get(k)
        if link and link["body_hash"] == h:
            result["unchanged"] += 1
            continue
        action = "update" if link else "create"
        if mode == "dry_run":
            result["created" if action == "create" else "updated"] += 1
            act(action, it["type"], it["id"], body["summary"], at)
            continue
        try:
            eid = None
            if link:
                try:
                    backend.update(cal_id, link["event_id"], body)
                    eid = link["event_id"]
                except EventGone:
                    action = "create"  # deleted by hand in Google; the app is the source of truth
            if eid is None:
                found = backend.find_by_key(cal_id, _key(*k))
                if found:
                    backend.update(cal_id, found, body)
                    eid, action = found, "recovered"
                else:
                    eid = backend.insert(cal_id, body)
            conn.execute("INSERT INTO calendar_links(kind, item_id, calendar_id, event_id, body_hash, synced_at) "
                         "VALUES (?, ?, ?, ?, ?, datetime('now')) ON CONFLICT(kind, item_id, calendar_id) DO UPDATE "
                         "SET event_id = excluded.event_id, body_hash = excluded.body_hash, "
                         "synced_at = excluded.synced_at", (*k, cal_id, eid, h))
            if target == "real":
                table = "assignments" if k[0] == "assignment" else "exams"
                conn.execute(f"UPDATE {table} SET calendar_event_id = ? WHERE id = ?", (eid, k[1]))
            conn.commit()
            result[{"create": "created", "update": "updated", "recovered": "recovered"}[action]] += 1
            act(action, it["type"], it["id"], body["summary"], at)
        except CalendarError as e:
            result["errors"].append(f"{it['title']}: {e}")
            act("error", it["type"], it["id"], body["summary"], at, str(e))

    # Items deleted from the app: remove their events (whole-calendar runs only).
    if course_id is None:
        for k, link in links.items():
            if k in seen:
                continue
            exists = conn.execute(f"SELECT 1 FROM {'assignments' if k[0] == 'assignment' else 'exams'} WHERE id = ?",
                                  (k[1],)).fetchone()
            if exists:
                continue  # undated item: keep its event until it has a date again
            if mode == "dry_run":
                result["deleted"] += 1
                act("delete", k[0], k[1], f"(deleted {k[0]} #{k[1]})")
                continue
            try:
                try:
                    backend.delete(cal_id, link["event_id"])
                except EventGone:
                    pass
                conn.execute("DELETE FROM calendar_links WHERE kind = ? AND item_id = ? AND calendar_id = ?",
                             (*k, cal_id))
                conn.commit()
                result["deleted"] += 1
                act("delete", k[0], k[1], f"(deleted {k[0]} #{k[1]})")
            except CalendarError as e:
                result["errors"].append(f"delete {k[0]} #{k[1]}: {e}")

    stamp = (now or datetime.now()).replace(microsecond=0).isoformat()
    if mode != "dry_run":
        _settings._set(conn, LAST_SYNC_KEY, {"mode": mode, "at": stamp, "errors": len(result["errors"])})
        if mode == "test" and not result["errors"] and course_id is None:
            _settings._set(conn, TEST_PASSED_KEY, stamp)
    return result
