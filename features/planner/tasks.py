"""Tasks and subtasks. Plain functions on a SQLite connection; bad input raises ValueError.

Other parts of the app (agents, quick capture, search) can call these directly:
list_open, get, create, quick_add, update, set_status, delete, restore.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime, timedelta

from features.planner import quickadd
from features.planner import recur as R
from features.planner import util as U
from tracker.store import clean_when

STATUSES = ("todo", "doing", "waiting", "done")
OPEN_ASSIGNMENT = "a.status IN ('todo', 'in_progress')"

_SELECT = """
SELECT t.*, p.name AS project, p.color AS project_color, co.name AS course, co.code AS _code,
       a.title AS assignment, a.due_at AS assignment_due,
       (SELECT COUNT(*) FROM plan_tasks s WHERE s.parent_id = t.id AND s.deleted_at IS NULL) AS sub_total,
       (SELECT COUNT(*) FROM plan_tasks s WHERE s.parent_id = t.id AND s.deleted_at IS NULL AND s.status = 'done') AS sub_done
FROM plan_tasks t LEFT JOIN plan_projects p ON p.id = t.project_id
LEFT JOIN courses co ON co.id = t.course_id LEFT JOIN assignments a ON a.id = t.assignment_id
"""


def _overdue(due: str | None, now: datetime) -> bool:
    if not due:
        return False
    return date.fromisoformat(due) < now.date() if U.is_all_day(due) else U.dt(due) < now


def _out(r: sqlite3.Row, now: datetime) -> dict:
    t = dict(r)
    t["type"] = "task"
    t["tags"] = json.loads(t["tags"] or "[]")
    t["recur"] = json.loads(t["recur"]) if t["recur"] else None
    t["recur_text"] = R.describe(t["recur"])
    t["code"] = U.course_code(t["course"], t.pop("_code"))
    t["overdue"] = t["status"] != "done" and _overdue(t["due_at"], now)
    t["days_left"] = (U.dt(t["due_at"]).date() - now.date()).days if t["due_at"] else None
    return t


def _query(conn, where: str, args=(), now: datetime | None = None, order: str = "") -> list[dict]:
    now = now or U.now_local()
    order = order or "t.due_at IS NULL, t.due_at, t.priority DESC, t.sort"
    return [_out(r, now) for r in conn.execute(f"{_SELECT} WHERE t.deleted_at IS NULL AND {where} ORDER BY {order}",
                                               args)]


def list_open(conn: sqlite3.Connection, project_id: int | None = None, now: datetime | None = None) -> list[dict]:
    """Every open top-level task, soonest due first, each with its subtasks."""
    where, args = "t.parent_id IS NULL AND t.status != 'done'", []
    if project_id:
        where, args = where + " AND t.project_id = ?", [project_id]
    return attach_subtasks(conn, _query(conn, where, args, now), now)


def list_done(conn: sqlite3.Connection, days: int = 30, now: datetime | None = None) -> list[dict]:
    now = now or U.now_local()
    return _query(conn, "t.parent_id IS NULL AND t.status = 'done' AND t.completed_at >= ?",
                  [(now - timedelta(days=days)).isoformat()], now, "t.completed_at DESC LIMIT 300")


def attach_subtasks(conn, rows: list[dict], now: datetime | None = None) -> list[dict]:
    subs: dict[int, list] = {}
    if any(t["sub_total"] for t in rows):
        for s in _query(conn, "t.parent_id IS NOT NULL", (), now, "t.sort, t.id"):
            subs.setdefault(s["parent_id"], []).append(s)
    for t in rows:
        t["subtasks"] = subs.get(t["id"], [])
    return rows


def get(conn: sqlite3.Connection, task_id: int, now: datetime | None = None) -> dict:
    rows = _query(conn, "t.id = ?", [task_id], now)
    if not rows:
        raise KeyError(f"task {task_id}")
    return attach_subtasks(conn, rows, now)[0]


def _tags(v) -> str:
    if isinstance(v, str):
        v = v.split(",")
    out = []
    for x in v or []:
        x = str(x).strip().lstrip("@#").lower()[:40]
        if x and x not in out:
            out.append(x)
    return json.dumps(out[:20])


def _fields(conn, data: dict, creating: bool) -> dict:
    f: dict = {}
    if creating or "title" in data:
        f["title"] = U.text(data.get("title"), "title", 300, required=True)
    if "notes" in data:
        f["notes"] = U.text(data["notes"], "notes", 20000)
    if "priority" in data:
        f["priority"] = U.integer(data["priority"] or 0, "priority", 0, 3)
    if "due_at" in data:
        f["due_at"] = clean_when(data["due_at"], "due date", required=False)
    if "plan_on" in data:
        f["plan_on"] = U.day(data["plan_on"], "work day")
    if "est_min" in data:
        f["est_min"] = U.integer(data["est_min"], "time needed", 1, 6000)
    if "tags" in data:
        f["tags"] = _tags(data["tags"])
    if "recur" in data:
        rule = R.clean(data["recur"])
        f["recur"] = json.dumps(rule) if rule else None
    for key, table, label in (("project_id", "plan_projects", "project"), ("course_id", "courses", "course"),
                              ("assignment_id", "assignments", "assignment"), ("goal_id", "plan_goals", "goal")):
        if key in data:
            f[key] = U.ref(conn, table, data[key], label)
    if "sort" in data:
        f["sort"] = U.number(data["sort"], "order") or 0
    return f


def create(conn: sqlite3.Connection, data: dict, now: datetime | None = None, commit: bool = True) -> dict:
    """Create a task. Only title is required. parent_id makes it a subtask (one level deep)."""
    now = now or U.now_local()
    f = _fields(conn, data, creating=True)
    status = U.choice(data.get("status") or "todo", "status", STATUSES)
    parent = U.ref(conn, "plan_tasks", data.get("parent_id"), "task")
    if parent:
        p = conn.execute("SELECT parent_id, project_id, course_id FROM plan_tasks WHERE id = ?", (parent,)).fetchone()
        if p["parent_id"]:
            raise ValueError("a subtask can't have its own subtasks")
        f.update(parent_id=parent, project_id=p["project_id"], course_id=p["course_id"], recur=None)
    if f.get("recur") and not f.get("due_at"):
        f["due_at"] = now.date().isoformat()  # a repeat needs a first date
    # Work for an assignment or project belongs to its course unless told otherwise.
    if not f.get("course_id"):
        for key, table in (("assignment_id", "assignments"), ("project_id", "plan_projects")):
            if f.get(key):
                f["course_id"] = conn.execute(f"SELECT course_id FROM {table} WHERE id = ?", (f[key],)).fetchone()[0]
                break
    f.setdefault("sort", U.next_sort(conn, "plan_tasks"))
    tid = U.insert(conn, "plan_tasks", {**f, "status": status, "created_at": now.isoformat(),
                                        "completed_at": now.isoformat() if status == "done" else None})
    for title in data.get("subtasks") or []:
        create(conn, {"title": title, "parent_id": tid}, now, commit=False)
    if commit:
        conn.commit()
    return get(conn, tid, now)


def quick_add(conn: sqlite3.Connection, line: str, defaults: dict | None = None, now: datetime | None = None) -> dict:
    """Create a task from one typed line. `defaults` fill in what the line leaves out."""
    now = now or U.now_local()
    p = quickadd.parse(conn, line, now)
    if not p["title"]:
        raise ValueError("type what needs doing")
    data = {k: v for k, v in (defaults or {}).items() if v not in (None, "", [])}
    data.update({k: p[k] for k in ("title", "due_at", "plan_on", "est_min", "priority", "tags", "project_id",
                                   "course_id", "recur") if p[k] not in (None, "", [], 0)})
    if p["end_at"]:  # "essay thu 3-5pm" also sets that time aside
        data.setdefault("est_min", int((U.dt(p["end_at"]) - U.dt(p["due_at"])).total_seconds() // 60))
    t = create(conn, data, now, commit=False)
    if p["end_at"]:
        U.insert(conn, "plan_blocks", {"task_id": t["id"], "start_at": p["due_at"], "end_at": p["end_at"]})
    conn.commit()
    return get(conn, t["id"], now)


def update(conn: sqlite3.Connection, task_id: int, data: dict, now: datetime | None = None) -> dict:
    now = now or U.now_local()
    cur = get(conn, task_id, now)
    f = _fields(conn, data, creating=False)
    if "recur" in f and f["recur"] and not f.get("due_at", cur["due_at"]):
        f["due_at"] = now.date().isoformat()
    if f:
        U.update(conn, "plan_tasks", task_id, f, "task")
        moved = {k: f[k] for k in ("project_id", "course_id") if k in f}
        if moved and cur["sub_total"]:
            conn.execute(f"UPDATE plan_tasks SET {', '.join(k + ' = ?' for k in moved)} WHERE parent_id = ?",
                         [*moved.values(), task_id])
    elif "status" not in data:
        raise ValueError("nothing to change")
    if "status" in data and data["status"] != cur["status"]:
        return set_status(conn, task_id, data["status"], now)
    conn.commit()
    return get(conn, task_id, now)


def set_status(conn: sqlite3.Connection, task_id: int, status: str, now: datetime | None = None) -> dict:
    """Move a task between todo, doing, waiting and done. Finishing a repeating task creates the next one
    (returned as "next"); reopening it removes that copy again if it is still untouched."""
    now = now or U.now_local()
    U.choice(status, "status", STATUSES)
    t = get(conn, task_id, now)
    if status == t["status"]:
        return t
    nxt = None
    if status == "done":
        conn.execute("UPDATE plan_tasks SET status = 'done', completed_at = ? WHERE id = ?", (now.isoformat(), task_id))
        if t["recur"]:
            nxt = _spawn_next(conn, t, now)
            conn.execute("UPDATE plan_tasks SET next_id = ? WHERE id = ?", (nxt, task_id))
    else:
        conn.execute("UPDATE plan_tasks SET status = ?, completed_at = NULL, next_id = NULL WHERE id = ?",
                     (status, task_id))
        if t["next_id"]:
            conn.execute("DELETE FROM plan_tasks WHERE id = ? AND status = 'todo'", (t["next_id"],))
    conn.commit()
    out = get(conn, task_id, now)
    out["next"] = get(conn, nxt, now) if nxt else None
    return out


def _spawn_next(conn, t: dict, now: datetime) -> int | None:
    due = t["due_at"] or now.date().isoformat()
    rule = dict(t["recur"])
    if rule.get("count"):
        if rule["count"] <= 1:
            return None
        rule["count"] -= 1
    if rule["freq"] == "monthly" and not rule.get("nth") and not rule.get("monthday"):
        rule["monthday"] = int(due[8:10])  # keep "the 31st" from drifting to the 28th after February
    d = R.next_after(rule, date.fromisoformat(due[:10]), now.date())
    if not d:
        return None
    plan = None
    if t["plan_on"]:
        lead = date.fromisoformat(due[:10]) - date.fromisoformat(t["plan_on"])
        plan = (d - lead).isoformat()
    copy = {k: t[k] for k in ("title", "notes", "priority", "est_min", "project_id", "course_id", "goal_id", "sort")}
    nid = U.insert(conn, "plan_tasks", {**copy, "tags": json.dumps(t["tags"]), "recur": json.dumps(rule),
                                        "due_at": d.isoformat() + due[10:], "plan_on": plan,
                                        "created_at": now.isoformat()})
    for s in t["subtasks"]:
        U.insert(conn, "plan_tasks", {"title": s["title"], "notes": s["notes"], "est_min": s["est_min"],
                                      "parent_id": nid, "project_id": t["project_id"], "course_id": t["course_id"],
                                      "sort": s["sort"], "created_at": now.isoformat()})
    return nid


def skip(conn: sqlite3.Connection, task_id: int, now: datetime | None = None) -> dict:
    """Push a repeating task to its next date without marking it done."""
    now = now or U.now_local()
    t = get(conn, task_id, now)
    if not t["recur"]:
        raise ValueError("only a repeating task can be skipped")
    d = R.next_after({k: v for k, v in t["recur"].items() if k != "after_done"},
                     date.fromisoformat(t["due_at"][:10]), now.date())
    if not d:
        raise ValueError("there is no later date in this repeat")
    return update(conn, task_id, {"due_at": d.isoformat() + t["due_at"][10:], "plan_on": None}, now)


def delete(conn: sqlite3.Connection, task_id: int, now: datetime | None = None) -> dict:
    """Hide a task and its subtasks. restore() brings them back for 30 days, then they are removed."""
    now = now or U.now_local()
    get(conn, task_id, now)
    stamp = now.isoformat()
    conn.execute("UPDATE plan_tasks SET deleted_at = ? WHERE (id = ? OR parent_id = ?) AND deleted_at IS NULL",
                 (stamp, task_id, task_id))
    conn.execute("DELETE FROM plan_tasks WHERE deleted_at < ?", ((now - timedelta(days=30)).isoformat(),))
    conn.commit()
    return {"deleted": True, "id": task_id}


def restore(conn: sqlite3.Connection, task_id: int, now: datetime | None = None) -> dict:
    row = conn.execute("SELECT deleted_at FROM plan_tasks WHERE id = ?", (task_id,)).fetchone()
    if not row:
        raise KeyError(f"task {task_id}")
    # Subtasks deleted on their own earlier have a different stamp and stay deleted.
    conn.execute("UPDATE plan_tasks SET deleted_at = NULL WHERE id = ? OR (parent_id = ? AND deleted_at = ?)",
                 (task_id, task_id, row["deleted_at"]))
    conn.commit()
    return get(conn, task_id, now)


def bulk(conn: sqlite3.Connection, ids: list, changes: dict, now: datetime | None = None) -> dict:
    """Apply one change to many tasks, e.g. move everything overdue to today."""
    allowed = {"due_at", "plan_on", "priority", "project_id", "status", "delete"}
    if not isinstance(ids, list) or not ids or len(ids) > 500:
        raise ValueError("pick at least one task")
    if not isinstance(changes, dict) or not changes or set(changes) - allowed:
        raise ValueError(f"changes can only be {', '.join(sorted(allowed))}")
    for i in ids:
        c = dict(changes)
        if c.pop("delete", None):
            delete(conn, int(i), now)
            continue
        if c.get("due_at") and U.is_all_day(c["due_at"]):  # moving the day keeps the time of day
            old = get(conn, int(i), now)["due_at"]
            c["due_at"] += old[10:] if old else ""
        update(conn, int(i), c, now)
    return {"changed": len(ids)}


def reorder(conn: sqlite3.Connection, ids: list, now: datetime | None = None) -> dict:
    """Save a hand-made order (board columns and subtasks)."""
    if not isinstance(ids, list):
        raise ValueError("ids must be a list")
    conn.executemany("UPDATE plan_tasks SET sort = ? WHERE id = ?", [(n, int(i)) for n, i in enumerate(ids)])
    conn.commit()
    return {"ordered": len(ids)}


def open_assignments(conn: sqlite3.Connection, now: datetime | None = None, days: int = 60) -> list[dict]:
    """Tracker assignments still to do, shown beside tasks. The Tracker stays their owner."""
    now = now or U.now_local()
    rows = conn.execute(f"""SELECT a.id, a.title, a.kind, a.due_at, a.weight, a.status, a.progress, a.course_id,
                            co.name AS course, co.code,
                            (SELECT COUNT(*) FROM plan_tasks t WHERE t.assignment_id = a.id AND t.deleted_at IS NULL) AS steps,
                            (SELECT COUNT(*) FROM plan_tasks t WHERE t.assignment_id = a.id AND t.deleted_at IS NULL
                              AND t.status = 'done') AS steps_done
                            FROM assignments a JOIN courses co ON co.id = a.course_id
                            WHERE {OPEN_ASSIGNMENT} AND a.due_at IS NOT NULL AND a.due_at < ? ORDER BY a.due_at""",
                        ((now + timedelta(days=days)).isoformat(),)).fetchall()
    out = []
    for r in rows:
        d = {**dict(r), "type": "assignment", "code": U.course_code(r["course"], r["code"])}
        d["overdue"] = _overdue(d["due_at"], now)
        d["days_left"] = (U.dt(d["due_at"]).date() - now.date()).days
        out.append(d)
    return out


def board(conn: sqlite3.Connection, now: datetime | None = None) -> dict:
    """Everything the Tasks page needs in one call."""
    from features.planner import projects

    now = now or U.now_local()
    tasks = list_open(conn, now=now)
    done_today = conn.execute("SELECT COUNT(*) FROM plan_tasks WHERE deleted_at IS NULL AND status = 'done' AND "
                              "parent_id IS NULL AND completed_at >= ?", (now.date().isoformat(),)).fetchone()[0]
    return {"today": now.date().isoformat(), "tasks": tasks, "assignments": open_assignments(conn, now),
            "done_today": done_today, "projects": projects.list_projects(conn, now=now),
            "courses": U.courses(conn), "tags": sorted({x for t in tasks for x in t["tags"]})}
