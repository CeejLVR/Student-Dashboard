"""Planning: tasks, projects, class schedule, calendar, time blocks, habits, goals, weekly review.

Everything here works offline with no AI. Assignments and exams stay owned by tracker/: this module
reads and links them, never copies them. Nothing here writes to any outside calendar.
"""
from __future__ import annotations

from datetime import timedelta

from common.features import Feature, NotFound, match_all
from features.planner import calendar, goals, habits, projects, quickadd, review, routes, tasks
from features.planner.schema import SCHEMA

feature = Feature("planner", title="Planner", icon="check", schema=SCHEMA)


def _dispatch(method):
    def run(ctx, **parts):
        try:
            out = routes.handle(method, list(parts.values()), ctx.query, ctx.body if method == "POST" else None, ctx.conn)
        except KeyError as e:
            raise NotFound(f"{e.args[0]} no longer exists")
        if out is None:
            raise NotFound("not found")
        return out
    return run


for _path in ("<str:a>", "<str:a>/<str:b>", "<str:a>/<str:b>/<str:c>"):
    feature.get(_path)(_dispatch("GET"))
    feature.post(_path, limit=8_000_000)(_dispatch("POST"))  # room for a pasted .ics calendar


@feature.search
def search(ctx, q, limit):
    out = []
    where, args = match_all(q, "t.title", "t.notes", "t.tags")
    for r in ctx.conn.execute(f"""SELECT t.*, p.name AS project FROM plan_tasks t LEFT JOIN plan_projects p ON p.id = t.project_id
            WHERE t.deleted_at IS NULL AND {where} ORDER BY t.status = 'done', t.id DESC LIMIT ?""", [*args, limit]):
        out.append({"title": r["title"], "url": f"#/tasks/{r['parent_id'] or r['id']}", "icon": "check", "at": r["due_at"],
                    "meta": " · ".join(x for x in ("Task", r["project"], "done" if r["status"] == "done" else "") if x),
                    "snippet": (r["notes"] or "")[:160]})
    for table, cols, kind, url in (("plan_projects", ("name", "description"), "Project", "#/projects/{id}"),
                                   ("plan_goals", ("title", "why"), "Goal", "#/goals"),
                                   ("plan_events", ("title", "location", "notes"), "Event", "#/calendar?day={day}"),
                                   ("plan_habits", ("name",), "Habit", "#/habits")):
        where, args = match_all(q, *cols)
        for r in ctx.conn.execute(f"SELECT * FROM {table} WHERE {where} ORDER BY id DESC LIMIT ?", [*args, limit]):
            day = r["start_at"][:10] if kind == "Event" else ""
            out.append({"title": r[cols[0]], "url": url.format(id=r["id"], day=day), "meta": kind})
    words = q.lower()
    out.sort(key=lambda x: words not in x["title"].lower())
    return out[:limit]


# ---------------------------------------------------------------- actions agents may use

_S, _I = {"type": "string"}, {"type": "integer"}


def _slim(t):
    keep = ("id", "title", "status", "due_at", "plan_on", "priority", "est_min", "project_id", "project", "course", "tags",
            "notes", "recur_text", "overdue")
    out = {k: t[k] for k in keep if t.get(k)}
    if t.get("subtasks"):
        out["subtasks"] = [{"id": s["id"], "title": s["title"], "status": s["status"]} for s in t["subtasks"]]
    return out


@feature.tool("list_tasks", "List open tasks, soonest due first.", {"project_id": _I})
def tool_list(ctx, project_id=None):
    return [_slim(t) for t in tasks.list_open(ctx.conn, project_id)]


@feature.tool("add_task", "Add a task from one line. Understands dates, times, repeats, !high, ~2h, #project and @tag, "
              "e.g. 'lab report fri 5pm #cse341 !high ~2h'.", {"text": _S, "notes": _S}, required=["text"], writes=True)
def tool_add(ctx, text, notes=None):
    return _slim(tasks.quick_add(ctx.conn, text, {"notes": notes}))


@feature.tool("set_task_status", "Move a task to todo, doing, waiting or done.",
              {"id": _I, "status": {"type": "string", "enum": list(tasks.STATUSES)}}, required=["id", "status"], writes=True)
def tool_status(ctx, id, status):
    return _slim(tasks.set_status(ctx.conn, id, status))


@feature.tool("list_projects", "List active projects with their next step.")
def tool_projects(ctx):
    return [{k: p[k] for k in ("id", "name", "description", "status", "due_on", "course", "total", "done", "next", "stuck")}
            for p in projects.list_projects(ctx.conn)]


@feature.tool("get_project", "One project with its tasks.", {"id": _I}, required=["id"])
def tool_project(ctx, id):
    p = projects.get(ctx.conn, id)
    return {**{k: p[k] for k in ("id", "name", "description", "status", "due_on", "course")}, "tasks": [_slim(t) for t in p["tasks"]]}


@feature.tool("agenda", "Classes, exams, deadlines, events and planned work between two dates (YYYY-MM-DD).",
              {"start": _S, "end": _S}, required=["start", "end"])
def tool_agenda(ctx, start, end):
    return [{k: v for k, v in x.items() if v not in (None, "", False)} for x in calendar.feed(ctx.conn, start, end)["items"]]


@feature.demo
def demo(ctx):
    c, now = ctx.conn, ctx.now
    day = lambda n: (now.date() + timedelta(days=n)).isoformat()
    ids = {r["code"]: r["id"] for r in c.execute("SELECT id, code FROM courses")}
    g = goals.save(c, {"title": "Finish the semester at 3.7", "metric": "number", "start_val": 3.4, "current_val": 3.52,
                       "target_val": 3.7, "unit": "GPA", "target_on": day(110), "why": "Keeps the co-op applications open."})
    goals.save(c, {"title": "Land a summer internship", "target_on": day(75), "milestones":
                   ["Resume reviewed", "Ten applications sent", "Two mock interviews", "Offer signed"]})
    first = goals.list_goals(c)[0]
    goals.milestone(c, first["id"], {"id": first["milestones"][0]["id"], "done": True} if first["milestones"] else {"title": "Start"})
    car = projects.create(c, {"name": "Solar car telemetry", "color": "#d9822b", "due_on": day(30),
                              "description": "Radio link from the car's CAN bus to the pit laptop."})
    app = projects.create(c, {"name": "Internship applications", "color": "#7c4dff"})
    projects.create(c, {"name": "Interval scheduling project", "course_id": ids.get("CSE 331"), "color": "#0f8f86",
                        "due_on": day(9), "template": "code_project"})
    projects.create(c, {"name": "Personal website", "color": "#c2416b"})
    for title, st, extra in (("Order CAN transceiver", "waiting", {}), ("Write packet format", "doing", {"due_at": day(1), "priority": 2}),
                             ("Test radio range in the lot", "todo", {"due_at": day(6), "est_min": 120}),
                             ("Plot battery voltage live", "todo", {}), ("Pick a radio module", "done", {})):
        tasks.create(c, {"title": title, "status": st, "project_id": car["id"], **extra})
    t = tasks.create(c, {"title": "Update resume with solar car work", "due_at": day(0), "priority": 3, "est_min": 45,
                         "project_id": app["id"], "subtasks": ["Add telemetry bullet", "Trim to one page", "Export PDF"]})
    tasks.set_status(c, t["subtasks"][0]["id"], "done")
    for line in ("email Dr. Lee about lab makeup tomorrow 10am !high ~10m", "laundry every sun @home", "renew parking permit yesterday",
                 "read KT 4.4 start tomorrow ~45m #cse331", "call home every sun 6pm", "return library books in 3 days @errands"):
        if line.endswith("yesterday"):
            tasks.create(c, {"title": "Renew parking permit", "due_at": day(-1), "tags": ["errands"]})
        else:
            tasks.quick_add(c, line)
    for code, kind, days, a, b, loc in (("CSE 341", "lecture", [0, 2, 4], "10:00", "10:50", "Knox 109"),
                                        ("MTH 306", "lecture", [0, 2, 4], "13:00", "13:50", "NSC 225"),
                                        ("EE 202", "lecture", [1, 3], "11:00", "12:20", "Davis 101"),
                                        ("CSE 331", "lecture", [1, 3], "14:00", "15:20", "Norton 112"),
                                        ("CSE 341", "lab", [2], "15:00", "16:50", "Davis 338")):
        calendar.save_class(c, {"course_id": ids.get(code), "title": None if ids.get(code) else code, "kind": kind, "days": days,
                                "start_time": a, "end_time": b, "location": loc})
    calendar.quick_event(c, "Solar car meeting every tue 6-7:30pm")
    calendar.quick_event(c, "Climbing with Sam sat 11am-1pm")
    for n, (name, emoji, extra, miss) in enumerate((("Review flashcards", "🧠", {}, 9), ("Gym", "🏋️", {"cadence": "weekly", "per_week": 3}, 2),
                                                    ("Water", "💧", {"target": 6, "unit": "glasses"}, 5),
                                                    ("Code for fun", "💻", {"cadence": "days", "days": [0, 2, 4]}, 7))):
        h = habits.save(c, {"name": name, "emoji": emoji, **extra})
        for back in range(1, 70):
            if (back * 7 + n) % miss:
                habits.log(c, h["id"], {"day": day(-back), "count": extra.get("target", 1)})
    c.execute("UPDATE plan_habits SET starts_on = ?", (day(-69),))
