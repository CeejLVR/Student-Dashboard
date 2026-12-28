"""Long-term memory shared by all agents.

Every entry says who wrote it, where it came from and whether you have confirmed it. A changed fact
replaces the old entry and the old one is kept, so you can see what was believed and when.
"""
from __future__ import annotations

import json
import re

from features.agents.db import clean, no_secrets, now, score, words

KINDS = ("fact", "preference", "decision", "lesson")
ABOUT = re.compile(r"^(project|folder|course):\d+$")
SELECT = ("SELECT m.*, a.name AS agent FROM agent_memory m LEFT JOIN agents a ON a.id = m.agent_id ")


def clean_about(about) -> str | None:
    if not about:
        return None
    if not isinstance(about, str) or not ABOUT.match(about):
        raise ValueError("about must look like project:3, folder:2 or course:1 (use the refs from start_here or search)")
    return about


def _fields(data: dict) -> dict:
    kind = data.get("kind") or "fact"
    if kind not in KINDS:
        raise ValueError(f"kind must be one of: {', '.join(KINDS)}")
    since = data.get("true_since") or None
    if since and not re.match(r"^\d{4}-\d{2}-\d{2}$", str(since)):
        raise ValueError("true_since must be a date like 2027-02-03")
    return {"text": no_secrets(clean(data.get("text"), "text", 1000)), "kind": kind,
            "about": clean_about(data.get("about")), "source": clean(data.get("source"), "source", 300, False) or None,
            "true_since": since}


def get(conn, memory_id) -> dict:
    r = conn.execute(SELECT + "WHERE m.id = ?", (memory_id,)).fetchone()
    if not r:
        raise ValueError(f"no memory with id {memory_id}")
    return dict(r)


def list_all(conn, include_replaced: bool = False) -> list[dict]:
    where = "" if include_replaced else "WHERE m.replaced_at IS NULL "
    return [dict(r) for r in conn.execute(SELECT + where + "ORDER BY m.id DESC")]


def current(conn, about: str | None = None, limit: int = 50) -> list[dict]:
    """Entries in force, confirmed ones first. about=None gives the ones that apply everywhere."""
    cond, args = ("m.about IS NULL", []) if about is None else ("m.about = ?", [about])
    return [dict(r) for r in conn.execute(
        SELECT + f"WHERE m.replaced_at IS NULL AND {cond} ORDER BY m.status = 'confirmed' DESC, m.id DESC LIMIT ?",
        (*args, limit))]


def find(conn, query: str, limit: int = 10) -> list[tuple[float, dict]]:
    q = words(query)
    hits = [(score(q, "", m["text"]) * (1.2 if m["status"] == "confirmed" else 1), m) for m in list_all(conn)]
    return sorted([h for h in hits if h[0] > 0], key=lambda h: -h[0])[:limit]


def same_as(conn, text: str, about: str | None) -> dict | None:
    """An entry in force that says the same thing word for word, ignoring order, case and punctuation."""
    key = sorted(re.findall(r"\w+", text.lower()))
    for m in current(conn, about, 100000):
        if sorted(re.findall(r"\w+", m["text"].lower())) == key:
            return m
    return None


def add(conn, data: dict, agent_id: int | None = None, commit: bool = True) -> dict:
    f = _fields(data)
    mine = agent_id is None
    cur = conn.execute("INSERT INTO agent_memory(text, kind, about, source, agent_id, status, true_since, created_at, "
                       "checked_at) VALUES (?,?,?,?,?,?,?,?,?)",
                       (f["text"], f["kind"], f["about"], f["source"], agent_id, "confirmed" if mine else "unreviewed",
                        f["true_since"], now(), now() if mine else None))
    if commit:
        conn.commit()
    return get(conn, cur.lastrowid)


def replace(conn, memory_id: int, data: dict, agent_id: int | None = None, commit: bool = True) -> dict:
    """Write a new entry that takes over from an old one. The old one stays in the history."""
    old = get(conn, memory_id)
    if old["replaced_at"]:
        raise ValueError(f"memory {memory_id} was already replaced"
                         + (f" by memory {old['replaced_by']}" if old["replaced_by"] else ""))
    data = {"kind": old["kind"], "about": old["about"], **{k: v for k, v in data.items() if v}}
    new = add(conn, data, agent_id, commit=False)
    conn.execute("UPDATE agent_memory SET replaced_by = ?, replaced_at = ? WHERE id = ?", (new["id"], now(), memory_id))
    if commit:
        conn.commit()
    return new


def confirm(conn, memory_id: int) -> dict:
    get(conn, memory_id)
    conn.execute("UPDATE agent_memory SET status = 'confirmed', checked_at = ? WHERE id = ?", (now(), memory_id))
    conn.commit()
    return get(conn, memory_id)


def edit(conn, memory_id: int, data: dict) -> dict:
    """Your own correction. Changing the words keeps the old version in the history."""
    old = get(conn, memory_id)
    merged = {**{k: old[k] for k in ("text", "kind", "about", "source", "true_since")},
              **{k: data[k] for k in ("text", "kind", "about", "source", "true_since") if k in data}}
    if clean(merged["text"], "text", 1000) != old["text"]:
        return replace(conn, memory_id, merged)
    f = _fields(merged)
    conn.execute("UPDATE agent_memory SET kind=?, about=?, source=?, true_since=?, status='confirmed', checked_at=? "
                 "WHERE id=?", (f["kind"], f["about"], f["source"], f["true_since"], now(), memory_id))
    conn.commit()
    return get(conn, memory_id)


def forget(conn, memory_id: int, commit: bool = True) -> dict:
    """Really delete it, including the older versions it replaced, so nothing derived is left behind."""
    get(conn, memory_id)
    ids, todo = [], [memory_id]
    while todo:
        i = todo.pop()
        ids.append(i)
        todo += [r["id"] for r in conn.execute("SELECT id FROM agent_memory WHERE replaced_by = ?", (i,))]
    for i in ids:
        conn.execute("DELETE FROM agent_memory WHERE id = ?", (i,))
    # The change log keeps that something was remembered, but not the words.
    for c in conn.execute("SELECT id, result FROM agent_changes WHERE result LIKE '%agent_memory%'").fetchall():
        if any(r["table"] == "agent_memory" and r["id"] in ids for r in json.loads(c["result"])):
            conn.execute("UPDATE agent_changes SET summary = 'Remembered something you later deleted', payload = '{}', "
                         "result = NULL WHERE id = ?", (c["id"],))
            conn.execute("UPDATE agent_activity SET detail = '' WHERE change_id = ?", (c["id"],))
    if commit:
        conn.commit()
    return {"deleted": ids}


def similar_pairs(conn, floor: float = 0.6) -> list[tuple[dict, dict]]:
    """Pairs that may repeat or contradict each other, for the health check."""
    items = [(m, set(words(m["text"]))) for m in list_all(conn)[:500]]
    out = []
    for i, (a, wa) in enumerate(items):
        for b, wb in items[i + 1:]:
            if a["about"] == b["about"] and len(wa) > 2 and len(wa & wb) / max(len(wa | wb), 1) >= floor:
                out.append((a, b))
    return out
