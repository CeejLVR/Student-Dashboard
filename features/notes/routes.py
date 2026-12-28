"""HTTP API for the notes and inbox pages: /api/notes/... and /api/inbox/...

handle() returns a dict (sent as JSON), a File (sent as bytes) or None for an unknown address.
"""
from __future__ import annotations

import difflib
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

from features.notes import cards, files, inbox, schema, store, templates

VENDOR = Path(__file__).resolve().parent / "vendor"
VENDOR_TYPES = {".mjs": "text/javascript", ".css": "text/css", ".woff2": "font/woff2"}
MAX_BODY_BYTES = 35_000_000  # a 25 MB attachment as base64


@dataclass
class File:
    data: bytes
    mime: str
    headers: dict = field(default_factory=dict)


def _full(conn: sqlite3.Connection, note: dict) -> dict:
    nid = note["id"]
    extra = {"outgoing": store.outgoing(conn, nid), "backlinks": store.backlinks(conn, nid),
             "cards": cards.status(conn, nid), "mentions": [] if note["trashed_at"] else store.mentions(conn, nid)}
    if note["daily_date"]:
        extra["day"] = store.day_activity(conn, note["daily_date"])
    return {**note, **extra}


def handle(conn: sqlite3.Connection, cfg: dict, method: str, parts: list[str], q: dict, body: dict):
    schema.ensure(conn)
    if parts[0] == "inbox":
        return _inbox(conn, cfg, method, parts[1:], body)
    p = parts[1:]
    return (_get if method == "GET" else _post)(conn, cfg, p, q, body)


def _get(conn, cfg, p, q, body):
    if not p:
        return {"notes": store.search(conn, q.get("q", ""), int(q.get("limit") or 300), course=q.get("course"),
                                      tag=q.get("tag"), kind=q.get("kind"), trashed=q.get("trash") == "1"),
                "tags": store.tags(conn), "inbox": inbox.count(conn)}
    simple = {"index": store.link_index, "graph": store.graph, "todos": lambda c: {"todos": store.open_todos(c)},
              "health": store.health, "templates": lambda c: {"templates": templates.list_templates(c)}}
    if len(p) == 1 and p[0] in simple:
        return simple[p[0]](conn)
    if p == ["cards"]:
        return {"cards": store.cards(conn, int(q["note"]) if q.get("note") else None, course=q.get("course"))}
    if p == ["days"]:  # dates in a month that have a daily note
        return {"days": [r[0] for r in conn.execute("SELECT daily_date FROM notes WHERE trashed_at IS NULL AND "
                                                    "substr(daily_date, 1, 7) = ?", (q.get("month", ""),))]}
    if len(p) == 2 and p[0] == "vendor":  # KaTeX, kept in the repo so math works offline
        f = VENDOR / p[1]
        if f.parent == VENDOR and f.suffix in VENDOR_TYPES and f.is_file():
            return File(f.read_bytes(), VENDOR_TYPES[f.suffix], {"Cache-Control": "max-age=604800"})
        return None
    if p == ["export.zip"]:
        return File(files.export_zip(conn, cfg), "application/zip",
                    {"Content-Disposition": 'attachment; filename="study-hub-notes.zip"', "Cache-Control": "no-store"})
    if len(p) == 2 and p[0] == "files":
        f = files.read_file(conn, cfg, p[1])
        if not f:
            return None
        inline = f[1] in files.INLINE
        return File(f[0], f[1] if inline else "application/octet-stream",
                    {"Cache-Control": "max-age=31536000, immutable", **({} if inline else {"Content-Disposition": "attachment"})})
    if len(p) == 3 and p[0] == "for" and p[2].isdigit():  # notes about a course, assignment, exam, source, topic
        if p[1] not in store.ENTITIES:
            return None
        return {"notes": store.linked_from(conn, p[1], p[2])}
    if p and p[0].isdigit():
        nid = int(p[0])
        if len(p) == 1:
            return _full(conn, store.get_note(conn, nid))
        if p[1:] == ["versions"]:
            return {"versions": store.versions(conn, nid)}
        if len(p) == 3 and p[1] == "versions" and p[2].isdigit():
            v, now = store.get_version(conn, nid, int(p[2])), store.get_note(conn, nid)
            diff = difflib.unified_diff(v["body"].split("\n"), now["body"].split("\n"), lineterm="", n=2)
            return {**v, "diff": list(diff)[2:]}
    return None


def _post(conn, cfg, p, q, b):
    if not p:
        return _full(conn, store.create_note(conn, b.get("title", ""), b.get("body", ""), course=b.get("course_id"),
                                             template=b.get("template")))
    if p == ["daily"]:
        return _full(conn, store.daily_note(conn, b.get("date") or None))
    if p == ["files"]:
        return files.save_file(conn, cfg, b.get("name"), b.get("mime"), b.get("data"))
    if p == ["import"]:
        return files.import_markdown(conn, str(b.get("name") or "note.md"), str(b.get("text") or ""))
    if p == ["cards"]:
        return cards.send_all(conn, cfg)
    if p == ["templates"]:
        return templates.save_template(conn, None, b)
    if len(p) == 2 and p[0] == "templates" and p[1].isdigit():
        return templates.save_template(conn, int(p[1]), b)
    if not p[0].isdigit():
        return None
    nid, action = int(p[0]), p[1] if len(p) == 2 else None
    if len(p) == 1:
        fields = {k: b[k] for k in ("title", "body", "kind", "pinned", "base_rev") if k in b}
        if "course_id" in b:
            fields["course"] = b["course_id"]
        try:
            return _full(conn, store.update_note(conn, nid, **fields))
        except store.StaleNote as e:
            return {"conflict": str(e), "note": _full(conn, store.get_note(conn, nid))}
    if action == "todo":
        return _full(conn, store.set_todo(conn, nid, int(b["line"]), bool(b.get("done")), text=b.get("text")))
    if action == "link-mention":
        return store.link_mention(conn, int(b["source_id"]), nid)
    if action == "cards":
        return cards.send(conn, cfg, nid)
    if action == "checkpoint":
        return store.save_checkpoint(conn, nid, b.get("label"))
    if action == "restore-version":
        return _full(conn, store.restore_version(conn, nid, int(b["version_id"])))
    simple = {"trash": store.trash_note, "restore": store.restore_note, "delete": store.delete_forever}
    return simple[action](conn, nid) if action in simple else None


def _inbox(conn, cfg, method, p, b):
    if method == "GET":
        return inbox.list_items(conn) if not p else {"count": inbox.count(conn)} if p == ["count"] else None
    if not p:
        return inbox.capture(conn, b.get("text"), source=b.get("source") or "capture", course=b.get("course_id"))
    if not p[0].isdigit():
        return None
    iid = int(p[0])
    if len(p) == 1:
        return inbox.update_item(conn, iid, text=b.get("text"), snooze_until=b.get("snooze_until"))
    if p[1:] == ["sort"]:
        return inbox.sort_item(conn, cfg, iid, str(b.get("to")), {k: v for k, v in b.items() if k != "to"})
    if p[1:] == ["undo"]:
        return inbox.undo_sort(conn, cfg, iid)
    return None
