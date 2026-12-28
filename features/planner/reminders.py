"""What to remind him about right now. The page asks once a minute and shows each key once per device."""
from __future__ import annotations

import math
import sqlite3
from datetime import datetime, timedelta

from features.planner import calendar as C
from features.planner import tasks as T
from features.planner import util as U


def due_now(conn: sqlite3.Connection, now: datetime | None = None) -> dict:
    """Reminders whose time has come and whose event has not started yet, soonest first.

    Lead times are in U.PREFS (minutes, 0 = off). A key holds the item's time, so moving it reminds again.
    """
    now = now or U.now_local()
    p = U.get_prefs(conn)
    if not p["remind"]:
        return {"on": False, "reminders": []}
    start_leads = [p["remind_start"]]
    leads = {"class": start_leads, "event": start_leads, "block": start_leads, "study": start_leads, "feed": start_leads,
             "exam": [p["remind_start"], p["remind_due"]], "task": [p["remind_task"]],
             "assignment": [p["remind_task"], p["remind_due"]]}
    last = now + timedelta(minutes=max(p["remind_start"], p["remind_task"], p["remind_due"]))
    out = []
    for x in C.feed(conn, now.date().isoformat(), last.date().isoformat(), now)["items"]:
        if x.get("done") or x.get("cancelled") or x.get("ghost"):
            continue
        all_day = U.is_all_day(x["start"])
        if all_day and x["type"] not in ("assignment", "exam"):
            continue  # untimed tasks are in the morning summary
        at = U.dt(x["start"] + "T23:59" if all_day else x["start"])
        # The latest lead that has passed: opening the app late gives one reminder, not two.
        passed = [n for n in leads[x["type"]] if n and at - timedelta(minutes=n) <= now < at]
        if not passed:
            continue
        name = f"{x['code']} {x['title']}" if x["type"] in ("assignment", "exam") else x["title"]
        out.append({"key": f"{x['type']}:{x['id']}:{x['start']}:{min(passed)}", "title": name,
                    "body": " · ".join(b for b in (_when(at, all_day, now, x["type"]), x.get("location")) if b),
                    "at": U.iso(at), "url": _url(x)})
    out.sort(key=lambda r: r["at"])
    today = now.date().isoformat()
    if p["remind_morning"] and now.strftime("%H:%M") >= p["day_start"]:
        due = [t for t in T.list_open(conn, now=now) if t["status"] != "waiting" and
               ((t["due_at"] and t["due_at"][:10] <= today) or (t["plan_on"] and t["plan_on"] <= today))]
        if due:
            names = ", ".join(t["title"] for t in due[:3]) + (f" and {len(due) - 3} more" if len(due) > 3 else "")
            out.append({"key": f"morning:{today}", "title": f"{len(due)} task{'s' if len(due) != 1 else ''} for today",
                        "body": names, "at": today, "url": "#/tasks"})
    return {"on": True, "reminders": out}


def _when(at: datetime, all_day: bool, now: datetime, kind: str) -> str:
    verb = "Due" if kind in ("task", "assignment") else "Starts"
    days = (at.date() - now.date()).days
    day = "today" if days == 0 else "tomorrow" if days == 1 else at.strftime("%A")
    if all_day:
        return f"{'Due ' if verb == 'Due' else ''}{day}".capitalize()
    mins = math.ceil((at - now).total_seconds() / 60)
    if mins <= 90:
        return f"{verb} in {mins} min"
    return f"{verb} {day} at {at.hour % 12 or 12}:{at.minute:02d} {'AM' if at.hour < 12 else 'PM'}"


def _url(x: dict) -> str:
    if x["type"] == "task":
        return f"#/tasks/{x['id']}"
    if x["type"] in ("assignment", "exam"):
        return "#/tracker"
    return f"#/calendar?mode=day&day={x['start'][:10]}"
