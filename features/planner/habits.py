"""Habits, daily check-ins and streaks."""
from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime, timedelta

from features.planner import util as U

CADENCES = ("daily", "days", "weekly")


def _due_on(h: dict, d: date) -> bool:
    return h["cadence"] != "days" or d.weekday() in h["days"]


def stats(h: dict, log: dict, today: date) -> dict:
    """Current streak, best streak and 30-day rate. log maps a date to (count, skipped).

    Today never breaks a streak before it is over. Skipped days are neutral. For "N times a week" habits
    the streak counts weeks, and the current week never breaks it.
    """
    start = date.fromisoformat(h["starts_on"])
    first = min([start, *(d for d, (c, _) in log.items() if c)])
    done = lambda d: log.get(d, (0, 0))[0] >= h["target"]
    skipped = lambda d: bool(log.get(d, (0, 0))[1]) and not done(d)
    best = run = 0
    if h["cadence"] == "weekly":
        w, unit = U.monday(first), "week"
        while w <= today:
            days = [w + timedelta(days=i) for i in range(7)]
            hit = sum(done(d) for d in days) >= h["per_week"]
            if hit:
                run += 1
            elif any(skipped(d) for d in days) or w == U.monday(today):
                pass
            else:
                run = 0
            best = max(best, run)
            w += timedelta(weeks=1)
        since = max(first, today - timedelta(days=27))
        got = sum(done(since + timedelta(days=i)) for i in range((today - since).days + 1))
        want = h["per_week"] * ((today - since).days + 1) / 7
        rate = min(1.0, got / want) if want else None
    else:
        d, unit = first, "day"
        while d <= today:
            if _due_on(h, d) and not skipped(d):
                if done(d):
                    run += 1
                elif d != today:
                    run = 0
            best = max(best, run)
            d += timedelta(days=1)
        since = max(first, today - timedelta(days=29))
        days = [since + timedelta(days=i) for i in range((today - since).days + 1)]
        days = [d for d in days if _due_on(h, d) and not skipped(d) and (d != today or done(d))]
        rate = sum(map(done, days)) / len(days) if days else None
    return {"streak": run, "best": best, "unit": unit, "rate": round(rate * 100) if rate is not None else None}


def list_habits(conn: sqlite3.Connection, now: datetime | None = None, weeks: int = 16, archived: bool = False) -> list[dict]:
    now = now or U.now_local()
    today = now.date()
    since = U.monday(today) - timedelta(weeks=weeks - 1)
    out = []
    for r in conn.execute(f"SELECT * FROM plan_habits WHERE archived_at IS {'NOT ' if archived else ''}NULL ORDER BY sort, id"):
        h = dict(r)
        h["days"] = json.loads(h["days"])
        log = {date.fromisoformat(x["day"]): (x["count"], x["skipped"])
               for x in conn.execute("SELECT * FROM plan_habit_log WHERE habit_id = ?", (h["id"],))}
        h.update(stats(h, log, today))
        h["today_count"], h["today_skipped"] = log.get(today, (0, 0))
        h["due_today"] = _due_on(h, today)
        h["done_today"] = h["today_count"] >= h["target"]
        week = [U.monday(today) + timedelta(days=i) for i in range(7)]
        h["week_done"] = sum(log.get(d, (0, 0))[0] >= h["target"] for d in week)
        h["log"] = {d.isoformat(): {"count": c, "skipped": bool(s)} for d, (c, s) in log.items() if d >= since}
        out.append(h)
    return out


def page(conn, now: datetime | None = None) -> dict:
    now = now or U.now_local()
    return {"today": now.date().isoformat(), "habits": list_habits(conn, now), "archived": list_habits(conn, now, 1, True)}


def save(conn, data: dict, habit_id: int | None = None, now: datetime | None = None) -> dict:
    now = now or U.now_local()
    new = habit_id is None
    f: dict = {}
    if new or "name" in data:
        f["name"] = U.text(data.get("name"), "name", 80, required=True)
    if "emoji" in data:
        f["emoji"] = U.text(data["emoji"], "icon", 16)
    if "color" in data:
        f["color"] = U.color(data["color"])
    if new or "cadence" in data:
        f["cadence"] = U.choice(data.get("cadence") or "daily", "how often", CADENCES)
        f["days"] = json.dumps(U.weekdays(data.get("days")) if f["cadence"] == "days" else [])
        f["per_week"] = U.integer(data.get("per_week"), "times a week", 1, 7, none_ok=False) if f["cadence"] == "weekly" else None
    if "target" in data:
        f["target"] = U.integer(data["target"] or 1, "daily target", 1, 1000)
    if "unit" in data:
        f["unit"] = U.text(data["unit"], "unit", 20)
    if "goal_id" in data:
        f["goal_id"] = U.ref(conn, "plan_goals", data["goal_id"], "goal")
    if "archived" in data:
        f["archived_at"] = now.isoformat() if data["archived"] else None
    if new:
        habit_id = U.insert(conn, "plan_habits", {**f, "starts_on": now.date().isoformat(),
                                                  "sort": U.next_sort(conn, "plan_habits")})
    else:
        U.update(conn, "plan_habits", habit_id, f, "habit")
    conn.commit()
    return next(h for a in (False, True) for h in list_habits(conn, now, archived=a) if h["id"] == habit_id)


def log(conn, habit_id: int, data: dict, now: datetime | None = None) -> dict:
    """Check in: {day?, count} sets the count, {delta} adds to it, {toggle} flips done, {skip} marks a rest day."""
    now = now or U.now_local()
    d = U.day(data.get("day"), "day") or now.date().isoformat()
    if d > now.date().isoformat():
        raise ValueError("that day hasn't happened yet")
    h = conn.execute("SELECT target FROM plan_habits WHERE id = ?", (habit_id,)).fetchone()
    if not h:
        raise KeyError(f"habit {habit_id}")
    row = conn.execute("SELECT count, skipped FROM plan_habit_log WHERE habit_id = ? AND day = ?", (habit_id, d)).fetchone()
    count, skipped = (row["count"], row["skipped"]) if row else (0, 0)
    if "skip" in data:
        skipped = int(bool(data["skip"]))
    elif data.get("toggle"):
        count, skipped = (0 if count >= h["target"] else h["target"]), 0
    elif "delta" in data:
        count, skipped = max(0, count + U.integer(data["delta"], "amount", -1000, 1000, False)), 0
    else:
        count, skipped = U.integer(data.get("count"), "count", 0, 100000, False), 0
    if count or skipped:
        conn.execute("INSERT OR REPLACE INTO plan_habit_log(habit_id, day, count, skipped) VALUES (?, ?, ?, ?)",
                     (habit_id, d, count, skipped))
    else:
        conn.execute("DELETE FROM plan_habit_log WHERE habit_id = ? AND day = ?", (habit_id, d))
    conn.commit()
    return next(h for a in (False, True) for h in list_habits(conn, now, archived=a) if h["id"] == habit_id)
