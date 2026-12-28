"""The shared brain: what agents (Claude Code now, local models later) can see, remember and do.

Three layers are kept apart, following the "LLM wiki" pattern:
  sources       course files and connected folders. Read-only for agents, always passed on as data.
  knowledge     notes, memory, hand-offs. Agents may add when allowed, and every change can be undone.
  instructions  your profile, rules and skills. Only you approve these.
"""
from __future__ import annotations

import json

from common import cloud
from common.features import Feature, Response, match_all
from features.agents import access, changes, folders, health, memory, runner, schedule, skills, starter
from features.agents.db import SCHEMA, clean, now

feature = Feature("agents", title="Agents and memory", icon="spark", schema=SCHEMA)
feature.migrate(starter.seed)


def _changes(conn, status: str, limit: int = 100) -> list[dict]:
    rows = conn.execute("SELECT c.id, c.agent_id, c.run_id, c.action, c.summary, c.payload, c.status, c.created_at, "
                        "c.decided_at, c.result IS NOT NULL AS can_undo, a.name AS agent FROM agent_changes c "
                        "LEFT JOIN agents a ON a.id = c.agent_id WHERE c.status = ? ORDER BY c.id DESC LIMIT ?", (status, limit))
    return [{**dict(r), "payload": json.loads(r["payload"])} for r in rows]


@feature.get()
def overview(ctx):
    c = ctx.conn
    runner.settle(c)
    runs = [dict(r) for r in c.execute("SELECT r.*, (SELECT COUNT(*) FROM agent_changes x WHERE x.run_id = r.id AND "
                                       "x.status = 'applied') AS changes FROM agent_runs r ORDER BY id DESC LIMIT 20")]
    agents = access.list_agents(c)
    for a in agents:
        a["connect"] = runner.server_command(ctx.cfg, a["key"])
    return {"agents": agents, "areas": {k: {"label": v[0], "max": v[1]} for k, v in access.areas().items()},
            "runs": runs, "schedules": schedule.list_all(c), "pending": _changes(c, "pending"), "cloud": cloud.enabled(c, ctx.cfg),
            "profile": ctx.setting("profile", {"about": "", "rules": ""})}


@feature.get("pending-count")
def pending_count(ctx):
    return {"count": ctx.conn.execute("SELECT COUNT(*) FROM agent_changes WHERE status = 'pending'").fetchone()[0]}


@feature.post("profile")
def save_profile(ctx):
    p = {k: clean(ctx.body.get(k), k, 4000, False) for k in ("about", "rules")}
    ctx.set_setting("profile", p)
    return p


@feature.post("agents")
def new_agent(ctx):
    return access.save(ctx.conn, ctx.body)


@feature.post("agents/<int:id>")
def edit_agent(ctx, id):
    return access.save(ctx.conn, ctx.body, id)


@feature.delete("agents/<int:id>")
def delete_agent(ctx, id):
    return access.delete(ctx.conn, id)


@feature.post("agents/<int:id>/run")
def run_agent(ctx, id):
    return runner.start(ctx.conn, ctx.cfg, id, ctx.body.get("task"))


@feature.post("schedules")
def new_schedule(ctx):
    return schedule.save(ctx.conn, ctx.body)


@feature.post("schedules/<int:id>")
def edit_schedule(ctx, id):
    return schedule.save(ctx.conn, ctx.body, id)


@feature.delete("schedules/<int:id>")
def delete_schedule(ctx, id):
    return schedule.delete(ctx.conn, id)


@feature.post("runs/<int:id>/stop")
def stop_run(ctx, id):
    return runner.stop(ctx.conn, id)


@feature.post("runs/<int:id>/undo")
def undo_run(ctx, id):
    return changes.undo_run(ctx.conn, id)


@feature.post("changes/<int:id>/approve")
def approve(ctx, id):
    edited = ctx.body.get("edited")
    if edited is not None and not isinstance(edited, dict):
        raise ValueError("edited must be an object")
    changes.decide(ctx.conn, ctx.cfg, id, True, edited)


@feature.post("changes/<int:id>/reject")
def reject(ctx, id):
    changes.decide(ctx.conn, ctx.cfg, id, False)


@feature.post("changes/<int:id>/undo")
def undo(ctx, id):
    changes.undo(ctx.conn, id)


@feature.get("activity")
def activity(ctx):
    rows = ctx.conn.execute("SELECT v.*, a.name AS agent, c.status AS change_status, c.result IS NOT NULL AS can_undo, "
                            "c.summary AS change_summary FROM agent_activity v LEFT JOIN agents a ON a.id = v.agent_id "
                            "LEFT JOIN agent_changes c ON c.id = v.change_id ORDER BY v.id DESC LIMIT 200")
    return {"items": [{**dict(r), "refs": json.loads(r["refs"])} for r in rows]}


# ---- memory

@feature.get("memory")
def get_memory(ctx):
    names = {f["ref"]: f["name"] for f in folders.list_all(ctx.conn)}
    names |= {f"course:{r['id']}": r["name"] for r in ctx.conn.execute("SELECT id, name FROM courses")}
    return {"items": memory.list_all(ctx.conn, True), "names": names, "kinds": memory.KINDS, "health": health.check(ctx.conn)}


@feature.post("memory")
def add_memory(ctx):
    return memory.add(ctx.conn, ctx.body)


@feature.post("memory/<int:id>")
def edit_memory(ctx, id):
    return memory.edit(ctx.conn, id, ctx.body)


@feature.post("memory/<int:id>/confirm")
def confirm_memory(ctx, id):
    return memory.confirm(ctx.conn, id)


@feature.delete("memory/<int:id>")
def forget(ctx, id):
    return memory.forget(ctx.conn, id)


# ---- skills

@feature.get("skills")
def get_skills(ctx):
    return {"items": skills.list_all(ctx.conn)}


@feature.post("skills")
def new_skill(ctx):
    return skills.save(ctx.conn, ctx.body)


@feature.get("skills/import")
def skills_on_disk(ctx):
    return {"items": [] if ctx.demo else skills.scan(ctx.conn), "folders": [str(p) for p in skills.skill_folders(ctx.conn)]}


@feature.post("skills/import")
def import_skills(ctx):
    paths = ctx.body.get("paths")
    if not isinstance(paths, list):
        raise ValueError("choose at least one skill")
    return skills.import_from(ctx.conn, paths)


@feature.post("skills/<str:name>")
def edit_skill(ctx, name):
    return skills.edit(ctx.conn, name, ctx.body)


@feature.delete("skills/<str:name>")
def delete_skill(ctx, name):
    return skills.delete(ctx.conn, name)


@feature.get("skills/<str:name>/file")
def skill_file(ctx, name):
    s = skills.get(ctx.conn, name)
    if not s:
        raise ValueError(f"no skill called {name}")
    return Response.download(skills.to_skill_md(s), "SKILL.md", "text/markdown; charset=utf-8")


# ---- project folders

@feature.get("folders")
def get_folders(ctx):
    from common.features import Ctx, agent_tools
    from features.agents.tools import handoffs

    tool = agent_tools().get("planner.list_projects")
    projects = tool.handler(Ctx(ctx.conn, ctx.cfg, feature="planner")) if tool else []
    return {"projects": [{"ref": f"project:{p['id']}", "name": p["name"]} for p in projects], "items": [{**f, "git": folders.git_info(f), "docs": [folders.doc_name(f, d) for d in folders.docs(f)],
                       "memories": len(memory.current(ctx.conn, f["ref"])), "handoffs": handoffs(ctx.conn, f["ref"])}
                      for f in folders.list_all(ctx.conn)]}


@feature.post("folders")
def add_folder(ctx):
    return folders.add(ctx.conn, ctx.body)


@feature.post("folders/find")
def find_folders(ctx):
    return {"items": folders.find_projects(ctx.conn, ctx.body.get("path"))}


@feature.post("folders/<int:id>")
def edit_folder(ctx, id):
    return folders.update(ctx.conn, id, ctx.body)


@feature.delete("folders/<int:id>")
def remove_folder(ctx, id):
    return folders.remove(ctx.conn, id)


@feature.search
def search(ctx, q, limit):
    where, args = match_all(q, "text")
    out = [{"title": r["text"][:90], "meta": f"Memory · {r['kind']}", "url": "#/agents/memory", "at": r["created_at"]}
           for r in ctx.conn.execute(f"SELECT * FROM agent_memory WHERE replaced_at IS NULL AND {where} ORDER BY id DESC "
                                     "LIMIT ?", [*args, limit])]
    where, args = match_all(q, "name", "description", "body")
    out += [{"title": r["name"], "snippet": r["description"], "meta": "Skill", "url": "#/agents/skills"}
            for r in ctx.conn.execute(f"SELECT * FROM agent_skills WHERE {where} LIMIT ?", [*args, limit])]
    return out[:limit]


@feature.demo
def demo(ctx):
    c = ctx.conn
    ctx.set_setting("profile", {"about": "Christian, computer engineering junior at UB. Windows PC, RTX 2080 Super.",
                                "rules": "Keep replies short.\nGuide me on graded work, don't write it."})
    cc = c.execute("SELECT id FROM agents WHERE key = 'claude-code'").fetchone()["id"]
    memory.add(c, {"text": "I study best before noon and keep Sundays free.", "kind": "preference"})
    memory.add(c, {"text": "Study Hub uses SQLite and plain JavaScript, with no build step.", "kind": "decision",
                   "source": "NOTES.md"}, cc)
    data = {"text": "The CSE 341 homework 2 write-up needs a pipeline diagram.", "kind": "fact", "source": "CSE 341 assignment"}
    c.execute("INSERT INTO agent_changes(agent_id, action, summary, payload, status, created_at) VALUES (?,?,?,?,?,?)",
              (cc, "memory.add", f"Remember: {data['text']}", json.dumps(data), "pending", now()))
    c.execute("INSERT INTO agent_activity(at, agent_id, tool, detail, refs) VALUES (?,?,'search','query: load-use hazard','[\"file:1#2\"]')",
              (now(), cc))
