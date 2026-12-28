"""Tables for the agents feature, created on first use (nothing here touches other features' tables)."""
from __future__ import annotations

import re
import sqlite3
from datetime import datetime, timezone

SCHEMA = """
CREATE TABLE IF NOT EXISTS agents (
    id           INTEGER PRIMARY KEY,
    key          TEXT NOT NULL UNIQUE,              -- short name used when connecting, e.g. claude-code
    name         TEXT NOT NULL,
    purpose      TEXT NOT NULL DEFAULT '',
    instructions TEXT NOT NULL DEFAULT '',          -- written by you, sent as the agent's own instructions
    kind         TEXT NOT NULL DEFAULT 'connected', -- connected (an outside app) or resident (runs from Study Hub)
    runs_on      TEXT NOT NULL DEFAULT 'cloud',     -- cloud or local; cloud agents obey the cloud switch
    access       TEXT NOT NULL,                     -- JSON {area: off|read|suggest|write}
    skills       TEXT NOT NULL DEFAULT '[]',        -- JSON list of skill names to use first
    enabled      INTEGER NOT NULL DEFAULT 1,
    created_at   TEXT NOT NULL,
    last_seen    TEXT
);
CREATE TABLE IF NOT EXISTS agent_memory (
    id            INTEGER PRIMARY KEY,
    text          TEXT NOT NULL,
    kind          TEXT NOT NULL DEFAULT 'fact',     -- fact, preference, decision, lesson
    about         TEXT,                             -- project:3, folder:2, course:1, or empty for everything
    source        TEXT,                             -- where it came from, in the writer's words or as a ref
    agent_id      INTEGER REFERENCES agents(id) ON DELETE SET NULL,   -- empty = written by you
    status        TEXT NOT NULL DEFAULT 'unreviewed',   -- confirmed (by you) or unreviewed
    true_since    TEXT,                             -- when it became true, if that differs from created_at
    created_at    TEXT NOT NULL,
    checked_at    TEXT,                             -- last time you confirmed it
    replaced_by   INTEGER REFERENCES agent_memory(id) ON DELETE SET NULL,
    replaced_at   TEXT
);
CREATE TABLE IF NOT EXISTS agent_skills (
    id          INTEGER PRIMARY KEY,
    name        TEXT NOT NULL UNIQUE,
    description TEXT NOT NULL,
    body        TEXT NOT NULL,
    origin      TEXT NOT NULL DEFAULT 'you',        -- you, starter, agent, or the folder it was imported from
    enabled     INTEGER NOT NULL DEFAULT 1,
    uses        INTEGER NOT NULL DEFAULT 0,
    last_used   TEXT,
    updated_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS agent_folders (          -- project folders and repos agents can read the docs of
    id          INTEGER PRIMARY KEY,
    path        TEXT NOT NULL UNIQUE,
    name        TEXT NOT NULL,
    summary     TEXT NOT NULL DEFAULT '',
    project_ref TEXT,                               -- links the folder to a planning project, e.g. project:3
    created_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS agent_handoffs (         -- where a work session stopped, for the next agent
    id         INTEGER PRIMARY KEY,
    about      TEXT,
    summary    TEXT NOT NULL,
    next_steps TEXT NOT NULL DEFAULT '',
    agent_id   INTEGER REFERENCES agents(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS agent_changes (          -- every write by an agent: waiting, done or undone
    id         INTEGER PRIMARY KEY,
    agent_id   INTEGER REFERENCES agents(id) ON DELETE SET NULL,
    run_id     INTEGER,
    action     TEXT NOT NULL,
    summary    TEXT NOT NULL,
    payload    TEXT NOT NULL,                       -- JSON of what was asked for
    result     TEXT,                                -- JSON needed to undo it
    status     TEXT NOT NULL,                       -- pending, applied, rejected, undone
    created_at TEXT NOT NULL,
    decided_at TEXT
);
CREATE INDEX IF NOT EXISTS agent_changes_status ON agent_changes(status);
CREATE TABLE IF NOT EXISTS agent_activity (
    id        INTEGER PRIMARY KEY,
    at        TEXT NOT NULL,
    agent_id  INTEGER REFERENCES agents(id) ON DELETE CASCADE,
    run_id    INTEGER,
    tool      TEXT NOT NULL,
    detail    TEXT NOT NULL DEFAULT '',             -- what was asked, shortened
    refs      TEXT NOT NULL DEFAULT '[]',           -- JSON list of what it was shown
    ok        INTEGER NOT NULL DEFAULT 1,
    error     TEXT,
    change_id INTEGER
);
CREATE INDEX IF NOT EXISTS agent_activity_at ON agent_activity(at);
CREATE TABLE IF NOT EXISTS agent_runs (             -- jobs you gave a resident agent
    id         INTEGER PRIMARY KEY,
    agent_id   INTEGER NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
    task       TEXT NOT NULL,
    status     TEXT NOT NULL,                       -- running, done, failed, stopped
    result     TEXT,
    error      TEXT,
    model      TEXT,
    started_at TEXT NOT NULL,
    ended_at   TEXT
);
CREATE TABLE IF NOT EXISTS agent_schedules (        -- jobs that run by themselves; off until you turn one on
    id          INTEGER PRIMARY KEY,
    agent_id    INTEGER NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
    task        TEXT NOT NULL,
    days        TEXT NOT NULL,                      -- JSON list, 0 = Monday
    time        TEXT NOT NULL,                      -- HH:MM, the PC's local time
    enabled     INTEGER NOT NULL DEFAULT 0,
    last_day    TEXT,                               -- last date it ran, so it runs at most once a day
    last_run_id INTEGER,
    problem     TEXT,                               -- why it couldn't start, if it couldn't
    created_at  TEXT NOT NULL
);
"""


def now() -> str:
    """UTC with a Z, so the page can show it in local time."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------- small shared helpers

STOP = set("a an and are as at be by can do does for from how i in is it of on or the that this to was what when "
           "where which who why will with you your my me we our about into".split())


def words(text: str) -> list[str]:
    found = re.findall(r"\w+", (text or "").lower())
    return [w for w in found if w not in STOP] or found


def score(query: list[str], title: str, body: str) -> float:
    """Simple keyword score: how many of the words appear, with matches in the title worth more."""
    if not query:
        return 0.0
    t, b = title.lower(), body.lower()
    total = 0.0
    for w in set(query):
        stem = w[:-1] if len(w) > 4 and w.endswith("s") else w
        if stem in t:
            total += 2
        if stem in b:
            total += 1 + min(b.count(stem), 5) * 0.1
    return total / len(set(query))


def snippet(text: str, query: list[str], width: int = 260) -> str:
    low = text.lower()
    hits = [i for i in (low.find(w) for w in query) if i >= 0]
    start = max(0, min(hits) - width // 4) if hits else 0
    s = re.sub(r"\s+", " ", text[start:start + width]).strip()
    return ("…" if start else "") + s + ("…" if start + width < len(text) else "")


def clean(value, field: str, limit: int, required: bool = True) -> str:
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise ValueError(f"{field} must be text")
    value = value.strip()
    if required and not value:
        raise ValueError(f"{field} can't be empty")
    if len(value) > limit:
        raise ValueError(f"{field} is too long ({len(value)} characters, the limit is {limit})")
    return value


SECRET = re.compile(r"(sk-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_\w{20,}|AKIA[0-9A-Z]{16}|"
                    r"AIza[\w-]{30,}|xox[abprs]-[\w-]{10,}|-----BEGIN [A-Z ]*PRIVATE KEY|"
                    r"(?:password|passwd|api[_ -]?key|secret|token)\s*(?:is|=|:)\s*\S{6,})", re.I)


def no_secrets(text: str) -> str:
    if SECRET.search(text or ""):
        raise ValueError("That looks like it contains a password or key. Study Hub doesn't store those for agents.")
    return text
