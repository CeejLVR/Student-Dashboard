"""Weekly review (facts gathered automatically, a few questions to answer) and the Today summary."""
from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime, timedelta

from features.planner import calendar as C
from features.planner import goals, habits, projects
from features.planner import tasks as T
from features.planner import util as U


def get(conn: sqlite3.Connection, week: str | None = None, now: datetime | None = None) -> dict:
    now = now or U.now_local()
    # On Monday and Tuesday the review is usually still about the week that just ended.
    d = date.fromisoformat(U.day(week, "week")) if week else now.date() - timedelta(days=2)
    mon = U.monday(d)
    nxt = mon + timedelta(days=7)
    a, b = mon.isoformat(), nxt.isoformat()
    done = T._query(conn, "t.parent_id IS NULL AND t.status = 'done' AND t.completed_at >= ? AND t.completed_at < ?",
                    [a, b], now, "t.completed_at")
    mins = conn.execute("SELECT COALESCE(SUM((julianday(end_at) - julianday(start_at)) * 1440), 0), "
                        "COALESCE(SUM(CASE WHEN done THEN (julianday(end_at) - julianday(start_at)) * 1440 END), 0) "
                        "FROM plan_blocks WHERE start_at >= ? AND start_at < ?", (a, b)).fetchone()
    turned_in = [dict(r) for r in conn.execute(
        """SELECT a.title, a.status, a.score, co.code, co.name AS course FROM assignments a JOIN courses co ON co.id = a.course_id
           WHERE a.due_at >= ? AND a.due_at < ? AND a.status IN ('submitted', 'graded') ORDER BY a.due_at""", (a, b))]
    hab = []
    last = min(now.date(), mon + timedelta(days=6))
    for h in habits.list_habits(conn, now, weeks=60):
        days = [mon + timedelta(days=i) for i in range((last - mon).days + 1)]
        want = h["per_week"] if h["cadence"] == "weekly" else sum(
            habits._due_on(h, x) and not h["log"].get(x.isoformat(), {}).get("skipped") for x in days)
        got = sum(h["log"].get(x.isoformat(), {}).get("count", 0) >= h["target"] for x in days)
        hab.append({"id": h["id"], "name": h["name"], "emoji": h["emoji"], "done": got, "want": want, "streak": h["streak"],
                    "unit": h["unit"]})
    open_tasks = T.list_open(conn, now=now)
    row = conn.execute("SELECT * FROM plan_reviews WHERE week = ?", (a,)).fetchone()
    saved = {**dict(row), "focus": json.loads(row["focus"])} if row else None
    prev = conn.execute("SELECT focus FROM plan_reviews WHERE week = ?", ((mon - timedelta(days=7)).isoformat(),)).fetchone()
    ahead = [x for x in C.feed(conn, b, (nxt + timedelta(days=6)).isoformat(), now)["items"]
             if x["type"] in ("assignment", "exam") and not x.get("done")]
    return {"week": a, "next_week": b, "today": now.date().isoformat(), "saved": saved,
            "last_focus": json.loads(prev[0]) if prev else [],
            "done": done, "turned_in": turned_in, "blocked_min": round(mins[0]), "blocked_done_min": round(mins[1]),
            "habits": hab, "overdue": [t for t in open_tasks if t["overdue"]],
            "waiting": [t for t in open_tasks if t["status"] == "waiting"],
            "no_date": sum(not t["due_at"] and not t["plan_on"] for t in open_tasks),
            "stuck_projects": [p for p in projects.list_projects(conn, now=now) if p["stuck"]],
            "goals": [g for g in goals.list_goals(conn, now) if g["status"] == "active"],
            "ahead": ahead, "workload": C.workload(conn, 6, now),
            "history": [dict(r) for r in conn.execute("SELECT week, energy, finished_at FROM plan_reviews "
                                                      "ORDER BY week DESC LIMIT 12")]}


def save(conn, data: dict, now: datetime | None = None) -> dict:
    now = now or U.now_local()
    week = U.monday(date.fromisoformat(U.day(data.get("week"), "week", True))).isoformat()
    focus = [U.text(x, "focus", 200) for x in (data.get("focus") or [])]
    f = {k: U.text(data.get(k), k, 5000) for k in ("wins", "stuck", "change_next")}
    f.update(focus=json.dumps([x for x in focus if x][:5]), energy=U.integer(data.get("energy"), "energy", 1, 5),
             saved_at=now.isoformat(), finished_at=now.isoformat() if data.get("finish") else None)
    conn.execute(f"""INSERT INTO plan_reviews(week, {', '.join(f)}) VALUES (?, {', '.join('?' * len(f))})
                     ON CONFLICT(week) DO UPDATE SET {', '.join(f'{k} = excluded.{k}' for k in f if k != 'finished_at')},
                     finished_at = COALESCE(excluded.finished_at, finished_at)""", [week, *f.values()])
    conn.commit()
    return get(conn, week, now)


def today(conn: sqlite3.Connection, now: datetime | None = None) -> dict:
    """Small summary for the hub's Today page."""
    now = now or U.now_local()
    d = now.date().isoformat()
    open_tasks = T.list_open(conn, now=now)
    due = [t for t in open_tasks if (t["due_at"] and t["due_at"][:10] <= d) or (t["plan_on"] and t["plan_on"] <= d)]
    timed = [x for x in C.feed(conn, d, d, now)["items"] if x.get("end") and len(x["start"]) > 10 and not x.get("cancelled")]
    focus = conn.execute("SELECT focus FROM plan_reviews WHERE week = ?",
                         ((U.monday(now.date()) - timedelta(days=7)).isoformat(),)).fetchone()
    return {"tasks": due, "agenda": timed, "next": next((x for x in timed if x["end"] > U.iso(now)), None),
            "habits": [h for h in habits.list_habits(conn, now, 1) if h["due_today"]],
            "focus": json.loads(focus[0]) if focus else []}
