"""The inbox: quick captures land here, then get sorted into notes, deadlines, tasks or the library.

Capture never asks questions; it only stores text. `suggest` guesses where it belongs with plain
rules (no AI). Other features add places to sort to with register(), for example:

    from features.notes import inbox
    inbox.register("task", "Task", lambda conn, cfg, item, opts: {"id": 5, "label": "...", "url": "#/tasks"},
                   undo=lambda conn, cfg, result: ...)

`item` is the inbox row as a dict; `opts` has text, title, course_id, due and whatever the page sent.
"""
from __future__ import annotations

import json
import re
import sqlite3
from datetime import date, datetime, timedelta
from importlib.util import find_spec

from features.notes import schema, store
from tracker import store as tracker_store

_URL = re.compile(r"https?://\S+")
_TASKY = re.compile(r"^(todo|to do|task|remember to|don'?t forget|need to|gotta|have to|email|call|text|ask|buy|get|finish|submit|"
                    r"turn in|do|start|send|book|schedule|register|sign up|print|pick up|review|study|read|fix|return|pay|renew)\b", re.I)
_GRADED = re.compile(r"\b(hw|homework|lab report|lab \d|problem set|ps ?\d|quiz|project|essay|paper|assignment)\b", re.I)
_DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")

DESTINATIONS: dict[str, dict] = {}


def register(key: str, label: str, run, undo=None) -> None:
    DESTINATIONS[key] = {"label": label, "run": run, "undo": undo}


def parse_when(text: str, now: datetime | None = None) -> str | None:
    """The first date in plain words ("fri 5pm", "tomorrow", "jan 12", "1/12", "in 3 days"), or None."""
    now = now or datetime.now()
    today, low, day = now.date(), text.lower(), None
    if m := re.search(r"\b(\d{4}-\d{2}-\d{2})\b", low):
        try:
            day = date.fromisoformat(m.group(1))
        except ValueError:
            pass
    elif re.search(r"\b(today|tonight)\b", low):
        day = today
    elif re.search(r"\b(tomorrow|tmrw|tmr)\b", low):
        day = today + timedelta(days=1)
    elif m := re.search(r"\bin (\d{1,3}|a) (day|week)s?\b", low):
        day = today + timedelta(days=(1 if m.group(1) == "a" else int(m.group(1))) * (7 if m.group(2) == "week" else 1))
    elif m := re.search(r"\b(next )?(mon|tue|wed|thu|fri|sat|sun)(?:day|sday|nesday|rsday|urday|s|rs|r)?\b", low):
        ahead = ([d[:3] for d in _DAYS].index(m.group(2)) - today.weekday()) % 7 or 7
        day = today + timedelta(days=ahead + (7 if m.group(1) and ahead < 7 - today.weekday() else 0))
    else:
        m = re.search(r"\b(" + "|".join(_MONTHS) + r")[a-z]*\.? (\d{1,2})(?:st|nd|rd|th)?\b", low)
        parts = (_MONTHS.index(m.group(1)) + 1, int(m.group(2))) if m else None
        if not m and (m := re.search(r"(?<![\d/])(\d{1,2})/(\d{1,2})(?![\d/])", low)):
            parts = (int(m.group(1)), int(m.group(2)))
        if parts:
            try:
                day = date(today.year, *parts)
                if day < today:
                    day = date(today.year + 1, *parts)
            except ValueError:
                day = None
    if not day:
        return None
    if re.search(r"\b(midnight|11:59)\b", low):
        return f"{day}T23:59"
    if m := re.search(r"\b(\d{1,2})(?::(\d{2}))? ?(am|pm)\b", low):
        hour = int(m.group(1)) % 12 + (12 if m.group(3) == "pm" else 0)
        return f"{day}T{hour:02d}:{int(m.group(2) or 0) % 60:02d}"
    return f"{day}T23:59" if "tonight" in low else day.isoformat()


def suggest(conn: sqlite3.Connection, text: str, course_id: int | None = None) -> dict:
    """Where a capture probably belongs, and the details to fill in. Always shown before anything is saved."""
    text = text.strip()
    first = next((ln.strip() for ln in text.split("\n") if ln.strip()), "")
    if course_id is None:
        for c in conn.execute("SELECT id, name, code FROM courses"):
            names = [n for n in (c["code"], (c["code"] or "").replace(" ", ""), c["name"]) if n]
            if any(re.search(rf"(?<!\w){re.escape(n)}(?!\w)", text, re.I) for n in names):
                course_id = c["id"]
                break
    due = parse_when(text)
    only_link = _URL.fullmatch(text) or (len(text) < 200 and _URL.search(text))
    tasky = len(text) < 200 and "\n" not in text and bool(due or _TASKY.match(first))
    if only_link and "library" in DESTINATIONS:
        to = "library"
    elif due and course_id and _GRADED.search(text):
        to = "assignment"
    elif tasky and "task" in DESTINATIONS:
        to = "task"
    elif len(text) < 140 and "\n" not in text:
        to = "daily"
    else:
        to = "note"
    title = re.sub(r"^(#+|[-*]|\[ \])\s*|^(todo|task|note|idea)\s*[:-]\s*", "", first, flags=re.I).strip()
    return {"to": to, "title": title[:120] or "Capture", "course_id": course_id, "due": due}


def _item(r: sqlite3.Row) -> dict:
    return {**dict(r), "result": json.loads(r["result"]) if r["result"] else None}


def _get(conn: sqlite3.Connection, item_id: int) -> dict:
    schema.ensure(conn)
    r = conn.execute("SELECT * FROM inbox WHERE id = ?", (item_id,)).fetchone()
    if not r:
        raise KeyError(f"inbox item {item_id}")
    return _item(r)


def capture(conn: sqlite3.Connection, text: str, *, source: str = "capture", course=None, author: str = "me") -> dict:
    """Drop text into the inbox. This is what the quick-capture box calls."""
    schema.ensure(conn)
    text = str(text or "").strip()
    if not text:
        raise ValueError("nothing to capture")
    if len(text) > store.MAX_BODY:
        raise ValueError("that is too long to capture")
    c = store._course(conn, course)
    cur = conn.execute("INSERT INTO inbox(text, source, author, course_id, created_at) VALUES (?, ?, ?, ?, ?)",
                       (text, str(source)[:40], store._author(author), c["id"] if c else None, store.now_text()))
    conn.commit()
    return _get(conn, cur.lastrowid)


def count(conn: sqlite3.Connection) -> int:
    schema.ensure(conn)
    return conn.execute("SELECT COUNT(*) FROM inbox WHERE status = 'new' AND (snooze_until IS NULL OR snooze_until <= ?)",
                        (date.today().isoformat(),)).fetchone()[0]


def list_items(conn: sqlite3.Connection) -> dict:
    """Waiting items (oldest first) with suggestions, snoozed ones, and the last 20 sorted."""
    schema.ensure(conn)
    today = date.today().isoformat()
    rows = [_item(r) for r in conn.execute("SELECT * FROM inbox WHERE status = 'new' ORDER BY id")]
    new = [{**r, "suggest": suggest(conn, r["text"], r["course_id"])} for r in rows if (r["snooze_until"] or "") <= today]
    recent = [_item(r) for r in conn.execute("SELECT * FROM inbox WHERE status != 'new' ORDER BY sorted_at DESC, id DESC LIMIT 20")]
    return {"items": new, "snoozed": [r for r in rows if (r["snooze_until"] or "") > today], "recent": recent,
            "destinations": [{"key": k, "label": v["label"]} for k, v in DESTINATIONS.items()]}


def update_item(conn: sqlite3.Connection, item_id: int, *, text: str | None = None, snooze_until: str | None = None) -> dict:
    _get(conn, item_id)
    if text is not None:
        if not str(text).strip():
            raise ValueError("a capture cannot be empty")
        conn.execute("UPDATE inbox SET text = ? WHERE id = ?", (str(text).strip(), item_id))
    if snooze_until is not None:
        day = date.fromisoformat(snooze_until).isoformat() if snooze_until else None
        conn.execute("UPDATE inbox SET snooze_until = ? WHERE id = ?", (day, item_id))
    conn.commit()
    return _get(conn, item_id)


def sort_item(conn: sqlite3.Connection, cfg: dict, item_id: int, to: str, opts: dict | None = None) -> dict:
    """Send an item somewhere (a DESTINATIONS key, or "dismiss"). Returns the item with its result."""
    item = _get(conn, item_id)
    if item["status"] != "new":
        raise ValueError("this was already sorted")
    if to == "dismiss":
        result, status = {"to": "dismiss"}, "dismissed"
    elif to in DESTINATIONS:
        guess = suggest(conn, item["text"], item["course_id"])
        o = {"text": item["text"], "title": guess["title"], "course_id": guess["course_id"], "due": guess["due"], **(opts or {})}
        result, status = {"to": to, **(DESTINATIONS[to]["run"](conn, cfg, item, o) or {})}, "sorted"
    else:
        raise ValueError(f"cannot sort to {to}")
    conn.execute("UPDATE inbox SET status = ?, result = ?, sorted_at = ? WHERE id = ?",
                 (status, json.dumps(result), store.now_text(), item_id))
    conn.commit()
    return _get(conn, item_id)


def undo_sort(conn: sqlite3.Connection, cfg: dict, item_id: int) -> dict:
    """Put a sorted item back in the inbox and take back what sorting created, where possible."""
    item = _get(conn, item_id)
    if item["status"] == "new":
        return item
    result = item["result"] or {}
    undo = DESTINATIONS.get(result.get("to"), {}).get("undo")
    if undo:
        undo(conn, cfg, result)
    conn.execute("UPDATE inbox SET status = 'new', result = NULL, sorted_at = NULL WHERE id = ?", (item_id,))
    conn.commit()
    return _get(conn, item_id)


# ---------------------------------------------------------------- built-in places

def _note_result(n: dict, added: str | None = None) -> dict:
    return {"id": n["id"], "label": n["title"], "url": f"#/notes?id={n['id']}", "added": added}


def _to_note(conn, cfg, item, o):
    lines = o["text"].split("\n")
    body = "\n".join(lines[1:]).strip() if lines[0].strip() == o["title"] else o["text"]
    return _note_result(store.create_note(conn, o["title"], body, course=o["course_id"], author=item["author"]))


def _append(conn, note, item, o):
    text = o["text"] if "\n" in o["text"] else f"- {o['text']}"
    return _note_result(store.append_to_note(conn, note["id"], text, heading="Captured", author=item["author"]), text)


def _to_daily(conn, cfg, item, o):
    return _append(conn, store.daily_note(conn, item["created_at"][:10]), item, o)


def _to_existing(conn, cfg, item, o):
    if not o.get("note_id"):
        raise ValueError("choose a note to add this to")
    return _append(conn, store.get_note(conn, int(o["note_id"])), item, o)


def _to_assignment(conn, cfg, item, o):
    if not o["course_id"]:
        raise ValueError("choose a course for this deadline")
    if not o["due"]:
        raise ValueError("choose a due date for this deadline")
    a = tracker_store.create_item(conn, "assignment", {"course_id": o["course_id"], "title": o["title"], "at": o["due"],
                                                       "due_at": o["due"], "description": o["text"] if o["text"] != o["title"] else ""})
    return {"id": a["id"], "label": o["title"], "url": "#/tracker"}


def _to_task(conn, cfg, item, o):
    from features.planner import tasks

    notes = "" if o["text"].strip() == o["title"] else o["text"]
    t = tasks.create(conn, {"title": o["title"], "due_at": o["due"], "course_id": o["course_id"], "notes": notes})
    return {"id": t["id"], "label": t["title"], "url": "#/tasks"}


def _undo_task(conn, cfg, result):
    from features.planner import tasks

    try:
        tasks.delete(conn, result["id"])
    except KeyError:
        pass


def _to_library(conn, cfg, item, o):
    """Save the first link as a page to read. Anything typed around the link becomes the item's note."""
    from common.features import Ctx
    from features import library

    m = _URL.search(o["text"])
    if not m:
        raise ValueError("there is no link in this one; the library takes web links")
    url = m.group(0).rstrip(".,;:!?)]}'\"")
    r = library.save_clip(Ctx(conn, cfg, body={"url": url, "course_id": o["course_id"], "read_later": True}, feature="library"))
    rest = " ".join(o["text"].replace(url, " ", 1).split()).strip(" .,;:-")
    existed = bool(r.get("duplicate") or r.get("unchanged"))
    title = conn.execute("SELECT title FROM lib_files WHERE item_id = ?", (r["item_id"],)).fetchone()
    if rest and not existed:
        library.change_items(Ctx(conn, cfg, body={"ids": [r["item_id"]], "note": rest}, feature="library"))
    return {"id": r["item_id"], "label": (title and title["title"]) or url, "url": f"#/library/{r['item_id']}",
            "existed": existed}


def _undo_library(conn, cfg, result):
    from common.features import Ctx, NotFound
    from features import library

    if not result.get("existed"):
        try:
            library.remove(Ctx(conn, cfg, feature="library"), result["id"])
        except NotFound:
            pass


def _undo_append(conn, cfg, result):
    try:
        n = store.get_note(conn, result["id"])
    except KeyError:
        return
    if n["trashed_at"] or n["body"].count(result["added"]) != 1:
        return  # edited since: leave the text where it is
    store.update_note(conn, n["id"], body=n["body"].replace(result["added"] + "\n", "", 1), base_rev=n["rev"])


def _undo_assignment(conn, cfg, result):
    try:
        tracker_store.delete_item(conn, "assignment", result["id"])
    except KeyError:
        pass


register("note", "New note", _to_note, lambda conn, cfg, r: store.trash_note(conn, r["id"]))
register("daily", "Daily note", _to_daily, _undo_append)
register("append", "Add to a note", _to_existing, _undo_append)
register("assignment", "Deadline", _to_assignment, _undo_assignment)
if find_spec("features.planner"):
    register("task", "Task", _to_task, _undo_task)
if find_spec("features.library"):
    register("library", "Library", _to_library, _undo_library)
