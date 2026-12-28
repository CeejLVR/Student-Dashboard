"""HTTP routes under /api/planner. handle() returns JSON-ready data, or None when nothing matches."""
from __future__ import annotations

import sqlite3

from features.planner import calendar as C
from features.planner import goals, habits, projects, quickadd, reminders, review
from features.planner import tasks as T
from features.planner import util as U


def handle(method: str, parts: list[str], q: dict, body: dict | None, conn: sqlite3.Connection, cfg: dict | None = None):
    """parts is the path after /api/planner, already split."""
    head = parts[0] if parts else ""
    rid = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else None
    act = parts[2] if len(parts) > 2 else (parts[1] if len(parts) > 1 and rid is None else None)
    if len(parts) > 3:
        return None
    if method == "GET":
        return _get(conn, head, rid, act, q)
    if method == "POST":
        return _post(conn, head, rid, act, body or {})
    return None


def _get(conn, head, rid, act, q):
    if rid is None and act is None:
        simple = {"today": lambda: review.today(conn), "tasks": lambda: T.board(conn),
                  "projects": lambda: {"projects": projects.list_projects(conn, True), "templates": projects.templates(),
                                       "courses": U.courses(conn),
                                       "goals": [{"id": g["id"], "title": g["title"]} for g in goals.list_goals(conn)
                                                 if g["status"] == "active"]},
                  "calendar": lambda: C.feed(conn, U.day(q.get("start"), "start", True), U.day(q.get("end"), "end", True)),
                  "schedule": lambda: C.schedule(conn), "feeds": lambda: {"feeds": C.feeds(conn)},
                  "workload": lambda: {"weeks": C.workload(conn)}, "habits": lambda: habits.page(conn),
                  "goals": lambda: {"goals": goals.list_goals(conn)}, "review": lambda: review.get(conn, q.get("week")),
                  "reminders": lambda: reminders.due_now(conn),
                  "prefs": lambda: U.get_prefs(conn)}
        return simple[head]() if head in simple else None
    if (head, act) == ("tasks", "done"):
        return {"tasks": T.list_done(conn, U.integer(q.get("days") or 30, "days", 1, 3650))}
    if rid is not None and act is None:
        one = {"tasks": T.get, "projects": projects.get, "goals": goals.get}.get(head)
        return one(conn, rid) if one else None
    return None


def _post(conn, head, rid, act, b):
    if rid is None:
        fn = {
            ("tasks", None): lambda: T.create(conn, b),
            ("tasks", "parse"): lambda: quickadd.parse(conn, b.get("text", "")),
            ("tasks", "quick"): lambda: T.quick_add(conn, b.get("text", ""), b.get("defaults")),
            ("tasks", "bulk"): lambda: T.bulk(conn, b.get("ids"), b.get("changes")),
            ("tasks", "reorder"): lambda: T.reorder(conn, b.get("ids")),
            ("projects", None): lambda: projects.create(conn, b),
            ("breakdown", None): lambda: projects.breakdown(conn, b),
            ("events", None): lambda: C.save_event(conn, b),
            ("events", "quick"): lambda: C.quick_event(conn, b.get("text", "")),
            ("blocks", None): lambda: C.save_block(conn, b),
            ("classes", None): lambda: C.save_class(conn, b),
            ("breaks", None): lambda: C.add_break(conn, b),
            ("feeds", None): lambda: C.add_feed(conn, b),
            ("feeds", "refresh"): lambda: C.refresh_feeds(conn, b),
            ("plan-day", None): lambda: C.plan_day(conn, b.get("day")),
            ("plan-day", "accept"): lambda: C.accept_plan(conn, b.get("blocks")),
            ("habits", None): lambda: habits.save(conn, b),
            ("goals", None): lambda: goals.save(conn, b),
            ("review", None): lambda: review.save(conn, b),
            ("prefs", None): lambda: U.set_prefs(conn, b),
        }.get((head, act))
    else:
        fn = {
            ("tasks", None): lambda: T.update(conn, rid, b),
            ("tasks", "status"): lambda: T.set_status(conn, rid, b.get("status")),
            ("tasks", "skip"): lambda: T.skip(conn, rid),
            ("tasks", "delete"): lambda: T.delete(conn, rid),
            ("tasks", "restore"): lambda: T.restore(conn, rid),
            ("projects", None): lambda: projects.update(conn, rid, b),
            ("projects", "delete"): lambda: projects.delete(conn, rid, bool(b.get("with_tasks"))),
            ("events", None): lambda: C.save_event(conn, b, rid),
            ("events", "delete"): lambda: U.delete(conn, "plan_events", rid, "event"),
            ("blocks", None): lambda: C.save_block(conn, b, rid),
            ("blocks", "delete"): lambda: U.delete(conn, "plan_blocks", rid, "block"),
            ("classes", None): lambda: C.save_class(conn, b, rid),
            ("classes", "skip"): lambda: C.skip_class(conn, rid, b),
            ("classes", "delete"): lambda: U.delete(conn, "plan_classes", rid, "class"),
            ("breaks", "delete"): lambda: U.delete(conn, "plan_breaks", rid, "break"),
            ("feeds", None): lambda: C.update_feed(conn, rid, b),
            ("feeds", "delete"): lambda: U.delete(conn, "plan_feeds", rid, "calendar"),
            ("habits", None): lambda: habits.save(conn, b, rid),
            ("habits", "log"): lambda: habits.log(conn, rid, b),
            ("habits", "delete"): lambda: U.delete(conn, "plan_habits", rid, "habit"),
            ("goals", None): lambda: goals.save(conn, b, rid),
            ("goals", "milestone"): lambda: goals.milestone(conn, rid, b),
            ("goals", "delete"): lambda: U.delete(conn, "plan_goals", rid, "goal"),
        }.get((head, act))
    return fn() if fn else None
