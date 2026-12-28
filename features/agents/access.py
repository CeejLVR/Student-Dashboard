"""Who the agents are and what each may do. New agents can read; writing is switched on per agent, per area."""
from __future__ import annotations

import json
import re
import sqlite3

from features.agents.db import clean, now
from common import cloud
from common import features as mods

LEVELS = ("off", "read", "suggest", "write")
# Areas that are always there: area -> (label, highest level it can be given, level for a new agent)
CORE_AREAS = {
    "courses": ("Course files and deadlines", "read", "read"),
    "grades": ("Grades and scores", "read", "off"),
    "memory": ("Memory", "write", "read"),
    "folders": ("Project folders and hand-offs", "write", "read"),
    # Skills are instructions other agents follow, so an agent can only ever suggest one.
    "skills": ("Skills", "suggest", "read"),
}
PRIVATE = ("money", "budget", "finance", "journal")  # features a new agent can't see until you allow it


def areas() -> dict:
    """The core areas plus one for every feature that offers agents something."""
    out = dict(CORE_AREAS)
    for f in mods.features().values():
        if f.id in ("agents", "hub") or not (f.tools or f.search_fn):
            continue
        top = "write" if any(t.writes for t in f.tools) else "read"
        if f.id in out:  # a feature that covers a core area, such as grades: keep the core name and default
            out[f.id] = (out[f.id][0], top, out[f.id][2])
        else:
            out[f.id] = (f.title, top, "off" if f.id in PRIVATE else "read")
    return out


def default_access() -> dict:
    return {area: a[2] for area, a in areas().items()}


class Denied(Exception):
    """The agent isn't allowed to do this. The message is shown to the agent."""


def clean_access(value) -> dict:
    if not isinstance(value, dict):
        raise ValueError("access must be an object")
    out, known = default_access(), areas()
    for area, level in value.items():
        if area not in known:
            continue  # a feature that isn't installed right now
        if level not in LEVELS or LEVELS.index(level) > LEVELS.index(known[area][1]):
            raise ValueError(f"{known[area][0]} can't be set to {level}")
        out[area] = level
    return out


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")[:40]


def _row(r: sqlite3.Row) -> dict:
    d = dict(r)
    d["access"] = {**default_access(), **json.loads(r["access"])}
    d["skills"] = json.loads(r["skills"])
    d["enabled"] = bool(r["enabled"])
    return d


def list_agents(conn) -> list[dict]:
    return [_row(r) for r in conn.execute("SELECT * FROM agents ORDER BY kind, id")]


def get(conn, agent_id: int) -> dict:
    r = conn.execute("SELECT * FROM agents WHERE id = ?", (agent_id,)).fetchone()
    if not r:
        raise ValueError("no such agent")
    return _row(r)


def save(conn, body: dict, agent_id: int | None = None) -> dict:
    old = get(conn, agent_id) if agent_id else {"purpose": "", "instructions": "", "kind": "resident",
                                                "runs_on": "cloud", "access": default_access(), "skills": [],
                                                "enabled": True, "name": ""}
    new = {**old, **{k: body[k] for k in ("name", "purpose", "instructions", "kind", "runs_on", "access", "skills",
                                          "enabled") if k in body}}
    name = clean(new["name"], "name", 60)
    purpose = clean(new["purpose"], "purpose", 300, False)
    instructions = clean(new["instructions"], "instructions", 8000, False)
    if new["kind"] not in ("connected", "resident"):
        raise ValueError("kind must be connected or resident")
    if new["runs_on"] not in ("cloud", "local"):
        raise ValueError("runs_on must be cloud or local")
    if not isinstance(new["enabled"], bool):
        raise ValueError("enabled must be true or false")
    if not isinstance(new["skills"], list) or not all(isinstance(s, str) for s in new["skills"]):
        raise ValueError("skills must be a list of names")
    access = json.dumps(clean_access(new["access"]))
    values = (name, purpose, instructions, new["kind"], new["runs_on"], access, json.dumps(new["skills"]),
              int(new["enabled"]))
    if agent_id:
        conn.execute("UPDATE agents SET name=?, purpose=?, instructions=?, kind=?, runs_on=?, access=?, skills=?, "
                     "enabled=? WHERE id=?", (*values, agent_id))
    else:
        base = slug(name) or "agent"
        key, n = base, 2
        while conn.execute("SELECT 1 FROM agents WHERE key = ?", (key,)).fetchone():
            key, n = f"{base}-{n}", n + 1
        agent_id = conn.execute("INSERT INTO agents(name, purpose, instructions, kind, runs_on, access, skills, "
                                "enabled, key, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                                (*values, key, now())).lastrowid
    conn.commit()
    return get(conn, agent_id)


def delete(conn, agent_id: int) -> dict:
    get(conn, agent_id)
    if conn.execute("SELECT 1 FROM agent_runs WHERE agent_id = ? AND status = 'running'", (agent_id,)).fetchone():
        raise ValueError("Stop this agent's job first.")
    conn.execute("UPDATE agent_changes SET status = 'rejected', decided_at = ? WHERE agent_id = ? AND status = 'pending'",
                 (now(), agent_id))
    conn.execute("DELETE FROM agents WHERE id = ?", (agent_id,))
    conn.commit()
    return {"deleted": agent_id}


def connect_as(conn, key: str) -> dict:
    """The agent for a connection. A name not seen before gets a new read-only entry you can edit."""
    key = slug(key) or "unnamed"
    r = conn.execute("SELECT * FROM agents WHERE key = ?", (key,)).fetchone()
    if r is None:
        conn.execute("INSERT OR IGNORE INTO agents(key, name, purpose, kind, access, created_at) VALUES (?,?,?,?,?,?)",
                     (key, key.replace("-", " ").title(), "Connected on its own. Check what it may do.", "connected",
                      json.dumps(default_access()), now()))
        conn.commit()
        r = conn.execute("SELECT * FROM agents WHERE key = ?", (key,)).fetchone()
    return _row(r)


def check_open(conn, cfg: dict, agent: dict) -> None:
    """Refuse a paused agent, and any cloud agent while the cloud switch is off."""
    if not agent["enabled"]:
        raise Denied(f"{agent['name']} is paused in Study Hub. The user can turn it back on on the Agents page.")
    if agent["runs_on"] == "cloud" and not cloud.enabled(conn, cfg):
        raise Denied("Cloud models are switched off in Study Hub, so nothing can be shared with a cloud agent. "
                     "The user can turn the switch on in the Study Hub sidebar or Settings, then try again.")


def can(agent: dict, area: str, level: str = "read") -> bool:
    return LEVELS.index(agent["access"].get(area, "off")) >= LEVELS.index(level)


def need(agent: dict, area: str, level: str = "read") -> None:
    if not can(agent, area, level):
        verb = "read" if level == "read" else "change"
        raise Denied(f"{agent['name']} isn't allowed to {verb} {areas()[area][0].lower()}. "
                     "The user can allow it on the Agents page in Study Hub.")
