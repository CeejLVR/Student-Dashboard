"""Flashcards from notes: `question :: answer` lines go to the study feature's deck.

Sending is always asked for, never automatic. Editing a line and sending again updates the same card,
so its review schedule survives. Removing a line leaves its card in the deck.
"""
from __future__ import annotations

import re
import sqlite3

from features.notes import schema, store


def _plain(conn: sqlite3.Connection, text: str) -> str:
    """[[links]] as readable words, since the deck cannot follow them."""
    def name(m: re.Match) -> str:
        if m.group(2):
            return m.group(2).strip()
        e = re.fullmatch(r"(\w+):(\d+)(?:#page=\d+)?", m.group(1).strip())
        found = store.entity(conn, e.group(1), int(e.group(2))) if e and e.group(1) in store.ENTITIES else None
        return found["label"] if found else m.group(1).strip()
    return re.sub(r"\[\[([^\[\]\n|]+)(?:\|([^\[\]\n]*))?\]\]", name, text)


def _plan(conn: sqlite3.Connection, note_id: int) -> tuple[list, list, int]:
    """(new lines, [(study id, line)] to update, number of lines)."""
    lines: dict[str, dict] = {}
    for c in store.cards(conn, note_id):
        front = _plain(conn, c["front"])
        lines.setdefault(front, {"front": front, "back": _plain(conn, c["back"])})
    known = conn.execute("SELECT c.* FROM note_cards c JOIN study_notes s ON s.id = c.study_id AND s.created_at = c.made_at WHERE c.note_id = ? "
                         "ORDER BY c.study_id", (note_id,)).fetchall()
    changed, left = [], dict(lines)
    loose = []
    for k in known:
        line = left.pop(k["front"], None)
        if not line:
            loose.append(k)
        elif line["back"] != k["back"]:
            changed.append((k["study_id"], line))
    for k in loose:  # question reworded, same answer: still the same card
        same = next((f for f, ln in left.items() if ln["back"] == k["back"]), None)
        if same:
            changed.append((k["study_id"], left.pop(same)))
    return list(left.values()), changed, len(lines)


def _has_study(conn: sqlite3.Connection) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'study_notes'").fetchone() is not None


def status(conn: sqlite3.Connection, note_id: int) -> dict:
    if not _has_study(conn):
        return {"lines": 0, "new": 0, "changed": 0}
    new, changed, total = _plan(conn, note_id)
    return {"lines": total, "new": len(new), "changed": len(changed)}


def send(conn: sqlite3.Connection, cfg: dict, note_id: int, commit: bool = True) -> dict:
    """Add new lines to the flashcard deck and update edited ones."""
    from study import cards as deck

    schema.ensure(conn)
    if not _has_study(conn):
        raise ValueError("the study feature is not available")
    note = store.get_note(conn, note_id)
    new, changed, _ = _plan(conn, note_id)
    for study_id, line in changed:
        deck.save_note(conn, cfg, line, study_id, commit=False)
        conn.execute("UPDATE note_cards SET front = ?, back = ? WHERE study_id = ?", (line["front"], line["back"], study_id))
    for line in new:
        made = deck.save_note(conn, cfg, {**line, "course_id": note["course_id"], "tags": " ".join(note["tags"])}, commit=False)
        conn.execute("INSERT OR REPLACE INTO note_cards SELECT id, ?, ?, ?, created_at FROM study_notes WHERE id = ?",
                     (note_id, line["front"], line["back"], made["id"]))
    if commit:
        conn.commit()
    return {"added": len(new), "updated": len(changed)}


def send_all(conn: sqlite3.Connection, cfg: dict) -> dict:
    ids = {c["note_id"] for c in store.cards(conn)}
    done = [send(conn, cfg, i, commit=False) for i in sorted(ids)]
    conn.commit()
    return {k: sum(d[k] for d in done) for k in ("added", "updated")}
