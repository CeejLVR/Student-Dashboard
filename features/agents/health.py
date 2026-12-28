"""Health check for the brain: plain rules, no AI. Agents get the same list so they can suggest fixes."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from features.agents import folders, memory, skills

STALE_DAYS = 90


def check(conn) -> list[dict]:
    out = []
    add = lambda kind, text, ref=None: out.append({"kind": kind, "text": text, "ref": ref})
    for a, b in memory.similar_pairs(conn)[:20]:
        add("overlap", f"These may repeat or contradict each other: “{a['text']}” and “{b['text']}”",
            f"memory:{a['id']} memory:{b['id']}")
    old = (datetime.now(timezone.utc) - timedelta(days=STALE_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    for m in memory.list_all(conn):
        if (m["checked_at"] or m["created_at"]) < old and m["kind"] != "decision":
            add("stale", f"Not checked for {STALE_DAYS} days: “{m['text']}”", f"memory:{m['id']}")
        if not m["source"] and m["agent"] and m["status"] != "confirmed":
            add("no-source", f"An agent wrote this without saying where it came from: “{m['text']}”", f"memory:{m['id']}")
        if m["about"] and m["about"].startswith("folder:") and not conn.execute(
                "SELECT 1 FROM agent_folders WHERE id = ?", (m["about"].split(":")[1],)).fetchone():
            add("lost-link", f"Belongs to a folder that is no longer connected: “{m['text']}”", f"memory:{m['id']}")
    for f in folders.list_all(conn):
        if not f["exists"]:
            add("missing-folder", f"{f['name']} isn't at {f['path']} any more.", f["ref"])
        elif not folders.docs(f):
            add("no-notes", f"{f['name']} has no README, NOTES or docs for agents to read.", f["ref"])
    for s in skills.list_all(conn, True):
        if len(s["description"]) < 40 or "use" not in s["description"].lower():
            add("vague-skill", f"The skill {s['name']} doesn't say when to use it, so agents may miss it.", f"skill:{s['name']}")
    return out
