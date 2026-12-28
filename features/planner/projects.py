"""Projects (stable integer ids) and step templates that plan backwards from a due date.

Other parts of the app can call list_projects, get, create, update and delete directly.
"""
from __future__ import annotations

import sqlite3
from datetime import date, datetime, timedelta

from features.planner import tasks as T
from features.planner import util as U

STATUSES = ("active", "paused", "done", "archived")

# Step name, share of the time between now and the due date at which it should be finished, minutes.
TEMPLATES = {
    "lab_report": ("Lab report", [
        ("Read the handout and rubric", .1, 20), ("Clean up data and make figures", .35, 60),
        ("Write methods and results", .55, 60), ("Write discussion and conclusion", .75, 60),
        ("Write abstract, check citations and units", .9, 30), ("Proofread and submit", 1, 20)]),
    "paper": ("Paper or essay", [
        ("Pick a question and rough thesis", .1, 45), ("Find and skim sources", .25, 90),
        ("Read key sources and take notes", .4, 120), ("Outline", .5, 45), ("Write first draft", .7, 180),
        ("Revise the argument", .85, 90), ("Fix citations, proofread, submit", 1, 45)]),
    "problem_set": ("Problem set", [
        ("Read every problem, mark the hard ones", .15, 15), ("Do the ones I know", .45, 60),
        ("Work the hard ones, list questions", .7, 60), ("Office hours for what's left", .85, 30),
        ("Check the work and submit", 1, 20)]),
    "code_project": ("Coding project", [
        ("Read the spec and list requirements", .1, 30), ("Set up the repo and a failing test", .2, 45),
        ("Design the main pieces", .3, 45), ("Get the core working", .6, 180), ("Handle edge cases", .8, 90),
        ("Test against the spec, write the README", .92, 60), ("Final check and submit", 1, 20)]),
    "presentation": ("Presentation", [
        ("Decide the one main point", .15, 20), ("Outline the story", .3, 30), ("Make slides", .6, 90),
        ("Practice out loud, time it", .8, 30), ("Fix slides and practice again", .95, 45)]),
    "group_project": ("Group project", [
        ("Agree on goal, roles and meeting time", .1, 45), ("Split the work with dates", .15, 30),
        ("Finish my part, first version", .5, 180), ("Put the parts together", .7, 60),
        ("Review as a group", .85, 60), ("Final fixes and submit", 1, 45)]),
}


def list_projects(conn: sqlite3.Connection, include_closed: bool = False, now: datetime | None = None) -> list[dict]:
    """All projects with task counts, the next task, and whether the project is stuck (nothing to do next)."""
    now = now or U.now_local()
    where = "" if include_closed else "WHERE p.status IN ('active', 'paused')"
    rows = conn.execute(f"""
        SELECT p.*, co.name AS course, co.code AS _code, g.title AS goal,
          (SELECT COUNT(*) FROM plan_tasks t WHERE t.project_id = p.id AND t.deleted_at IS NULL AND t.parent_id IS NULL) AS total,
          (SELECT COUNT(*) FROM plan_tasks t WHERE t.project_id = p.id AND t.deleted_at IS NULL AND t.parent_id IS NULL
             AND t.status = 'done') AS done,
          (SELECT COUNT(*) FROM plan_tasks t WHERE t.project_id = p.id AND t.deleted_at IS NULL AND t.parent_id IS NULL
             AND t.status = 'waiting') AS waiting,
          (SELECT MAX(COALESCE(t.completed_at, t.created_at)) FROM plan_tasks t WHERE t.project_id = p.id) AS touched_at
        FROM plan_projects p LEFT JOIN courses co ON co.id = p.course_id LEFT JOIN plan_goals g ON g.id = p.goal_id
        {where} ORDER BY p.status = 'archived', p.status = 'done', p.status = 'paused', p.sort""").fetchall()
    out = []
    for r in rows:
        p = {**dict(r), "type": "project"}
        p["code"] = U.course_code(p["course"], p.pop("_code"))
        nxt = conn.execute("""SELECT id, title, due_at FROM plan_tasks WHERE project_id = ? AND deleted_at IS NULL AND
                              parent_id IS NULL AND status IN ('todo', 'doing')
                              ORDER BY status = 'todo', due_at IS NULL, due_at, priority DESC, sort LIMIT 1""",
                           (p["id"],)).fetchone()
        p["next"] = dict(nxt) if nxt else None
        p["stuck"] = p["status"] == "active" and not nxt and not p["waiting"]
        p["days_left"] = (date.fromisoformat(p["due_on"]) - now.date()).days if p["due_on"] else None
        out.append(p)
    return out


def get(conn: sqlite3.Connection, project_id: int, now: datetime | None = None) -> dict:
    """One project with all its tasks (open ones in board order, then the latest 50 finished)."""
    now = now or U.now_local()
    p = next((x for x in list_projects(conn, True, now) if x["id"] == project_id), None)
    if not p:
        raise KeyError(f"project {project_id}")
    where = "t.project_id = ? AND t.parent_id IS NULL AND "
    rows = T._query(conn, where + "t.status != 'done'", [project_id], now, "t.sort, t.id")
    rows += T._query(conn, where + "t.status = 'done'", [project_id], now, "t.completed_at DESC LIMIT 50")
    p["tasks"] = T.attach_subtasks(conn, rows, now)
    return p


def _fields(conn, data: dict, creating: bool) -> dict:
    f: dict = {}
    if creating or "name" in data:
        f["name"] = U.text(data.get("name"), "name", 120, required=True)
    if "description" in data:
        f["description"] = U.text(data["description"], "description", 10000)
    if "color" in data:
        f["color"] = U.color(data["color"])
    if "due_on" in data:
        f["due_on"] = U.day(data["due_on"], "due date")
    if "course_id" in data:
        f["course_id"] = U.ref(conn, "courses", data["course_id"], "course")
    if "goal_id" in data:
        f["goal_id"] = U.ref(conn, "plan_goals", data["goal_id"], "goal")
    if "status" in data:
        f["status"] = U.choice(data["status"], "status", STATUSES)
    if "sort" in data:
        f["sort"] = U.number(data["sort"], "order") or 0
    return f


def create(conn: sqlite3.Connection, data: dict, now: datetime | None = None) -> dict:
    now = now or U.now_local()
    f = _fields(conn, data, creating=True)
    f.setdefault("sort", U.next_sort(conn, "plan_projects"))
    pid = U.insert(conn, "plan_projects", {**f, "created_at": now.isoformat()})
    if data.get("template"):
        if not f.get("due_on"):
            conn.rollback()
            raise ValueError("a template needs a due date to plan back from")
        breakdown(conn, {"template": data["template"], "project_id": pid, "due": f["due_on"]}, now, commit=False)
    conn.commit()
    return get(conn, pid, now)


def update(conn: sqlite3.Connection, project_id: int, data: dict, now: datetime | None = None) -> dict:
    now = now or U.now_local()
    f = _fields(conn, data, creating=False)
    if "status" in f:
        f["closed_at"] = now.isoformat() if f["status"] in ("done", "archived") else None
    U.update(conn, "plan_projects", project_id, f, "project")
    conn.commit()
    return get(conn, project_id, now)


def delete(conn: sqlite3.Connection, project_id: int, with_tasks: bool = False, now: datetime | None = None) -> dict:
    """Delete a project. Its tasks are kept without a project unless with_tasks is set."""
    if with_tasks:
        for (tid,) in conn.execute("SELECT id FROM plan_tasks WHERE project_id = ? AND parent_id IS NULL AND "
                                   "deleted_at IS NULL", (project_id,)).fetchall():
            T.delete(conn, tid, now)
    return U.delete(conn, "plan_projects", project_id, "project")


def templates() -> list[dict]:
    return [{"key": k, "name": name, "steps": [s[0] for s in steps], "minutes": sum(s[2] for s in steps)}
            for k, (name, steps) in TEMPLATES.items()]


def breakdown(conn: sqlite3.Connection, data: dict, now: datetime | None = None, commit: bool = True) -> dict:
    """Create dated steps for an assignment or project, spread between today and its due date.

    data: template, and assignment_id or project_id, and optionally due and steps (names to use instead).
    """
    now = now or U.now_local()
    key = data.get("template")
    if key not in TEMPLATES:
        raise ValueError("pick a template")
    steps = TEMPLATES[key][1]
    if data.get("steps") is not None:
        keep = [str(s) for s in data["steps"]]
        steps = [s for s in steps if s[0] in keep]
        if not steps:
            raise ValueError("keep at least one step")
    aid = U.ref(conn, "assignments", data.get("assignment_id"), "assignment")
    pid = U.ref(conn, "plan_projects", data.get("project_id"), "project")
    due = data.get("due")
    if aid and not due:
        due = conn.execute("SELECT due_at FROM assignments WHERE id = ?", (aid,)).fetchone()[0]
    if not due:
        raise ValueError("there is no due date to plan back from")
    end = date.fromisoformat(due[:10])
    span = max(0, (end - now.date()).days)
    out = []
    for title, at, mins in steps:
        d = now.date() + timedelta(days=min(span, round(span * at)))
        # A past deadline still gets steps, all due today.
        when = max(d, now.date()).isoformat()
        out.append(T.create(conn, {"title": title, "due_at": when, "est_min": mins, "assignment_id": aid,
                                   "project_id": pid}, now, commit=False))
    if commit:
        conn.commit()
    return {"created": out}
