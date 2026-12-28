"""Goals measured by milestones, a number, or the tasks linked to them."""
from __future__ import annotations

import sqlite3
from datetime import date, datetime

from features.planner import util as U

METRICS = ("milestones", "number", "tasks")
STATUSES = ("active", "done", "dropped")


def list_goals(conn: sqlite3.Connection, now: datetime | None = None) -> list[dict]:
    now = now or U.now_local()
    out = []
    for r in conn.execute("SELECT * FROM plan_goals ORDER BY status != 'active', target_on IS NULL, target_on, sort"):
        g = dict(r)
        g["milestones"] = [dict(m) for m in conn.execute("SELECT * FROM plan_milestones WHERE goal_id = ? ORDER BY sort, id",
                                                         (g["id"],))]
        g["projects"] = [dict(p) for p in conn.execute("SELECT id, name, status FROM plan_projects WHERE goal_id = ?", (g["id"],))]
        g["habits"] = [dict(h) for h in conn.execute("SELECT id, name, emoji FROM plan_habits WHERE goal_id = ? AND "
                                                     "archived_at IS NULL", (g["id"],))]
        t = conn.execute("""SELECT COUNT(*) AS n, COALESCE(SUM(status = 'done'), 0) AS done FROM plan_tasks
                            WHERE deleted_at IS NULL AND parent_id IS NULL AND (goal_id = ? OR project_id IN
                            (SELECT id FROM plan_projects WHERE goal_id = ?))""", (g["id"], g["id"])).fetchone()
        g["tasks_total"], g["tasks_done"] = t["n"], t["done"]
        p = None
        if g["metric"] == "milestones" and g["milestones"]:
            p = sum(bool(m["done_at"]) for m in g["milestones"]) / len(g["milestones"])
        elif g["metric"] == "tasks" and t["n"]:
            p = t["done"] / t["n"]
        elif g["metric"] == "number" and g["target_val"] is not None:
            a, b = g["start_val"] or 0, g["target_val"]
            p = ((g["current_val"] if g["current_val"] is not None else a) - a) / (b - a) if b != a else None
        g["progress"] = None if p is None else round(100 * max(0, min(1, p)))
        g["days_left"] = g["expected"] = g["pace"] = None
        if g["target_on"]:
            end, start = date.fromisoformat(g["target_on"]), date.fromisoformat(g["start_on"] or g["created_at"][:10])
            g["days_left"] = (end - now.date()).days
            if end > start:
                g["expected"] = round(100 * max(0, min(1, (now.date() - start).days / (end - start).days)))
                if g["progress"] is not None and g["status"] == "active":
                    g["pace"] = "behind" if g["progress"] < g["expected"] - 10 else "ahead" if g["progress"] > g["expected"] + 10 else "on track"
        out.append(g)
    return out


def get(conn, goal_id: int, now=None) -> dict:
    g = next((x for x in list_goals(conn, now) if x["id"] == goal_id), None)
    if not g:
        raise KeyError(f"goal {goal_id}")
    return g


def save(conn, data: dict, goal_id: int | None = None, now: datetime | None = None) -> dict:
    now = now or U.now_local()
    new = goal_id is None
    f: dict = {}
    if new or "title" in data:
        f["title"] = U.text(data.get("title"), "title", 200, required=True)
    for k, n in (("why", 2000), ("area", 40), ("unit", 20)):
        if k in data:
            f[k] = U.text(data[k], k, n)
    if new or "metric" in data:
        f["metric"] = U.choice(data.get("metric") or "milestones", "measure", METRICS)
    for k in ("start_val", "current_val", "target_val"):
        if k in data:
            f[k] = U.number(data[k], k.replace("_val", " value"))
    if new and f["metric"] == "number" and f.get("target_val") is None:
        raise ValueError("a number goal needs a target")
    for k in ("start_on", "target_on"):
        if k in data:
            f[k] = U.day(data[k], "date")
    if "color" in data:
        f["color"] = U.color(data["color"])
    if "status" in data:
        f["status"] = U.choice(data["status"], "status", STATUSES)
        f["closed_at"] = None if f["status"] == "active" else now.isoformat()
    if new:
        f.setdefault("start_on", now.date().isoformat())
        goal_id = U.insert(conn, "plan_goals", {**f, "created_at": now.isoformat(), "sort": U.next_sort(conn, "plan_goals")})
        for m in data.get("milestones") or []:
            if str(m).strip():
                _add_milestone(conn, goal_id, {"title": m})
    else:
        U.update(conn, "plan_goals", goal_id, f, "goal")
    conn.commit()
    return get(conn, goal_id, now)


def _add_milestone(conn, goal_id: int, data: dict) -> None:
    U.insert(conn, "plan_milestones", {"goal_id": goal_id, "title": U.text(data.get("title"), "title", 200, required=True),
                                       "due_on": U.day(data.get("due_on"), "date"), "sort": U.next_sort(conn, "plan_milestones")})


def milestone(conn, goal_id: int, data: dict, now: datetime | None = None) -> dict:
    """Add {title}, tick {id, done}, or remove {id, delete}."""
    now = now or U.now_local()
    get(conn, goal_id, now)
    if data.get("id"):
        mid = int(data["id"])
        if data.get("delete"):
            conn.execute("DELETE FROM plan_milestones WHERE id = ? AND goal_id = ?", (mid, goal_id))
        else:
            conn.execute("UPDATE plan_milestones SET done_at = ? WHERE id = ? AND goal_id = ?",
                         (now.isoformat() if data.get("done") else None, mid, goal_id))
    else:
        _add_milestone(conn, goal_id, data)
    conn.commit()
    return get(conn, goal_id, now)
