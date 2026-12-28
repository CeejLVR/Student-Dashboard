"""Every write an agent makes: done straight away, or held for your OK, and undoable either way.

While a write runs, temporary triggers note each database row before and after. That gives undo for
every feature's actions without those features having to support it. Undo refuses if you changed the
same thing since. Files an action wrote to disk are not covered.
"""
from __future__ import annotations

import json
import re
import sqlite3
from contextlib import contextmanager

from common import features as mods
from features.agents import access, folders, memory, skills
from features.agents.db import clean, no_secrets, now

SKIP = {"agents", "agent_activity", "agent_changes", "agent_runs", "agent_schedules", "meta", "cloud_usage"}


def _q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _tables(conn) -> dict[str, list[str]]:
    """Ordinary tables with a rowid, and their columns. Search indexes keep themselves up to date."""
    rows = conn.execute("SELECT name, sql FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'").fetchall()
    virtual = [r["name"] for r in rows if re.match(r"CREATE VIRTUAL", r["sql"] or "", re.I)]
    out = {}
    for r in rows:
        name = r["name"]
        if name in SKIP or name in virtual or any(name.startswith(v + "_") for v in virtual):
            continue
        if re.search(r"WITHOUT\s+ROWID", r["sql"], re.I):
            continue
        out[name] = [c["name"] for c in conn.execute(f"PRAGMA table_info({_q(name)})")]
    return out


def _json(cols: list[str], prefix: str = "") -> str:
    def value(c):
        c = prefix + _q(c)
        return f"CASE typeof({c}) WHEN 'blob' THEN '$blob:' || hex({c}) ELSE {c} END"
    return "json_object(" + ", ".join("'" + c.replace("'", "''") + "', " + value(c) for c in cols) + ")"


@contextmanager
def recorded(conn: sqlite3.Connection):
    """Collect {table, id, before, after} for every row changed inside the block."""
    tables, log = _tables(conn), []
    conn.execute("CREATE TEMP TABLE IF NOT EXISTS agent_row_log (n INTEGER PRIMARY KEY, tbl TEXT, rid INTEGER, "
                 "old TEXT, new TEXT)")
    conn.execute("DELETE FROM temp.agent_row_log")
    names = []
    try:
        for i, (t, cols) in enumerate(tables.items()):
            lit = "'" + t.replace("'", "''") + "'"
            for op, rid, old, new in (("INSERT", "new.rowid", "NULL", _json(cols, "new.")),
                                      ("UPDATE", "old.rowid", _json(cols, "old."), _json(cols, "new.")),
                                      ("DELETE", "old.rowid", _json(cols, "old."), "NULL")):
                name = f"agent_log_{i}_{op}"
                conn.execute(f"CREATE TEMP TRIGGER {name} AFTER {op} ON main.{_q(t)} BEGIN "
                             f"INSERT INTO agent_row_log(tbl, rid, old, new) VALUES ({lit}, {rid}, {old}, {new}); END")
                names.append(name)
        yield log
        merged: dict = {}
        for r in conn.execute("SELECT * FROM temp.agent_row_log ORDER BY n"):
            k = (r["tbl"], r["rid"])
            merged.setdefault(k, {"table": k[0], "id": k[1], "before": r["old"], "after": None})["after"] = r["new"]
        log += [m for m in merged.values() if m["before"] != m["after"]]
    finally:
        for name in names:
            try:
                conn.execute(f"DROP TRIGGER IF EXISTS temp.{name}")
            except sqlite3.Error:
                pass


# ---------------------------------------------------------------- the actions

def add_handoff(conn, data: dict, agent_id: int | None) -> dict:
    cur = conn.execute("INSERT INTO agent_handoffs(about, summary, next_steps, agent_id, created_at) VALUES (?,?,?,?,?)",
                       (memory.clean_about(data.get("about")), no_secrets(clean(data.get("summary"), "summary", 4000)),
                        no_secrets(clean(data.get("next_steps"), "next_steps", 4000, False)), agent_id, now()))
    return {"id": cur.lastrowid}


def _do(conn, cfg, agent_id, action: str, data: dict):
    if action == "memory.add":
        if data.get("replaces"):
            return memory.replace(conn, data["replaces"], data, agent_id, commit=False)
        return memory.add(conn, data, agent_id, commit=False)
    if action == "handoff.add":
        return add_handoff(conn, data, agent_id)
    if action == "skill.save":
        return skills.save(conn, data, origin="agent", overwrite=True, commit=False)
    if action.startswith("tool:"):
        tool = mods.agent_tools().get(action[5:])
        if not tool:
            raise ValueError("the feature this belongs to isn't installed any more")
        # An action can take a while (saving a web page downloads it). With a transaction open, either everything
        # else is locked out until it ends, or this fails because something else was saved in the meantime.
        conn.commit()
        return tool.handler(mods.Ctx(conn, cfg, feature=tool.name.split(".")[0]), **data)
    raise ValueError(f"unknown action {action}")


def check(conn, action: str, data: dict) -> None:
    """Catch mistakes before something is put in front of you."""
    if action == "memory.add":
        memory._fields(data)
        if data.get("replaces"):
            memory.get(conn, data["replaces"])
    elif action == "skill.save":
        skills._fields(data)
    elif action == "handoff.add":
        clean(data.get("summary"), "summary", 4000)
        memory.clean_about(data.get("about"))


def submit(conn, cfg, agent: dict, area: str, action: str, data: dict, summary: str, run_id=None) -> dict:
    """Do it now if the agent may write here, or queue it if it may only suggest."""
    access.need(agent, area, "suggest")
    check(conn, action, data)
    level = agent["access"][area]
    result, rows, status = None, None, "pending"
    try:
        if level == "write":
            with recorded(conn) as rows:
                result = _do(conn, cfg, agent["id"], action, data)
            status = "applied"
        cid = conn.execute("INSERT INTO agent_changes(agent_id, run_id, action, summary, payload, result, status, "
                           "created_at, decided_at) VALUES (?,?,?,?,?,?,?,?,?)",
                           (agent["id"], run_id, action, summary[:300], json.dumps(data),
                            json.dumps(rows) if rows is not None else None, status, now(),
                            now() if status == "applied" else None)).lastrowid
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    return {"change_id": cid, "status": status, "result": result}


def get(conn, change_id: int) -> dict:
    r = conn.execute("SELECT * FROM agent_changes WHERE id = ?", (change_id,)).fetchone()
    if not r:
        raise ValueError("no such change")
    return dict(r)


def decide(conn, cfg, change_id: int, approve: bool, edited: dict | None = None) -> dict:
    """Your answer to a suggestion. You can correct the text before approving."""
    c = get(conn, change_id)
    data = {**json.loads(c["payload"]), **(edited or {})}
    claimed = False
    try:
        # Claim it first, so two clicks can't do it twice.
        if not conn.execute("UPDATE agent_changes SET status = ?, decided_at = ? WHERE id = ? AND status = 'pending'",
                            ("applied" if approve else "rejected", now(), change_id)).rowcount:
            raise ValueError(f"this was already {c['status']}")
        claimed = True
        if approve:
            check(conn, c["action"], data)
            with recorded(conn) as rows:
                done = _do(conn, cfg, c["agent_id"], c["action"], data)
                if c["action"] == "memory.add":  # you read it and said yes
                    conn.execute("UPDATE agent_memory SET status = 'confirmed', checked_at = ? WHERE id = ?",
                                 (now(), done["id"]))
            conn.execute("UPDATE agent_changes SET payload = ?, result = ? WHERE id = ?",
                         (json.dumps(data), json.dumps(rows), change_id))
        conn.commit()
    except BaseException:
        conn.rollback()
        # Some features save as they go, which also saves the claim above. Put the suggestion back in the queue.
        if claimed:
            conn.execute("UPDATE agent_changes SET status = 'pending', decided_at = NULL WHERE id = ?", (change_id,))
            conn.commit()
        raise
    return get(conn, change_id)


def _value(v):
    return bytes.fromhex(v[6:]) if isinstance(v, str) and v.startswith("$blob:") else v


def undo(conn, change_id: int) -> dict:
    c = get(conn, change_id)
    if c["status"] != "applied":
        raise ValueError(f"this change is {c['status']}, so there's nothing to undo")
    if not c["result"]:
        raise ValueError("this change can't be undone")
    rows, tables = json.loads(c["result"]), _tables(conn)
    try:
        conn.execute("BEGIN IMMEDIATE") if not conn.in_transaction else None
        conn.execute("PRAGMA defer_foreign_keys = ON")
        for r in rows:
            cols = tables.get(r["table"])
            if cols is None:
                raise ValueError("the feature this belongs to isn't installed any more")
            cur = conn.execute(f"SELECT {_json(cols)} FROM {_q(r['table'])} WHERE rowid = ?", (r["id"],)).fetchone()
            was = json.loads(r["after"]) if r["after"] else None
            is_now = json.loads(cur[0]) if cur else None
            # Columns added by an update since then don't count as an edit.
            if (was is None) != (is_now is None) or (was and any(is_now.get(k) != v for k, v in was.items() if k in is_now)):
                raise ValueError("This was changed again afterwards, so undoing it would lose the newer version.")
        with recorded(conn) as touched:
            for r in reversed(rows):
                t, before = _q(r["table"]), json.loads(r["before"]) if r["before"] else None
                if before is None:
                    conn.execute(f"DELETE FROM {t} WHERE rowid = ?", (r["id"],))
                    continue
                before = {k: _value(v) for k, v in before.items() if k in tables[r["table"]]}
                if r["after"] is None:
                    conn.execute(f"INSERT INTO {t}(rowid, {', '.join(map(_q, before))}) "
                                 f"VALUES (?{', ?' * len(before)})", (r["id"], *before.values()))
                else:
                    conn.execute(f"UPDATE {t} SET {', '.join(_q(k) + ' = ?' for k in before)} WHERE rowid = ?",
                                 (*before.values(), r["id"]))
        if {(x["table"], x["id"]) for x in touched} - {(r["table"], r["id"]) for r in rows}:
            raise ValueError("Other things were added to this since, and undoing it would remove them too.")
        conn.execute("UPDATE agent_changes SET status = 'undone', decided_at = ? WHERE id = ?", (now(), change_id))
        conn.commit()
    except sqlite3.IntegrityError:
        conn.rollback()
        raise ValueError("Something else depends on this now, so it can't be undone.")
    except BaseException:
        conn.rollback()
        raise
    return get(conn, change_id)


def undo_run(conn, run_id: int) -> dict:
    done, errors = 0, []
    for r in conn.execute("SELECT id, summary FROM agent_changes WHERE run_id = ? AND status = 'applied' ORDER BY id DESC",
                          (run_id,)).fetchall():
        try:
            undo(conn, r["id"])
            done += 1
        except ValueError as e:
            errors.append(f"{r['summary']}: {e}")
    return {"undone": done, "errors": errors}
