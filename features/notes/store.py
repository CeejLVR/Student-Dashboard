"""Notes: create, read, edit, link, search, history. Plain functions over the SQLite connection.

- `[[Title]]` links match note titles, ignoring case. A link to a title that does not exist yet is
  allowed and starts working once that note is created. Renaming a note updates every link to it.
- `[[course:3|CSE 341]]`, `[[assignment:12|HW 4]]`, `[[exam:2]]`, `[[topic:7]]` and
  `[[source:5#page=3|Lecture 03, p.3]]` point at rows the rest of the app owns.
- Every change bumps `rev`. Pass the rev you read as `base_rev`; if the note changed since, the write
  is refused with StaleNote instead of overwriting.
- Bad input raises ValueError, a missing note raises KeyError.
"""
from __future__ import annotations

import re
import sqlite3
from datetime import date, datetime, timedelta
from pathlib import Path

from common.db import has_fts5
from features.notes import markdown as md
from features.notes import schema, templates

MAX_BODY = 2_000_000
SNAPSHOT_MINUTES = 10   # typing keeps at most one version per this many minutes
MAX_VERSIONS = 200      # per note; named checkpoints are never pruned

# Where each kind of [[kind:id]] link gets its name and course. New features can add theirs here
# (and to markdown.ENTITY_KINDS).
ENTITIES = {
    "course": ("SELECT id, COALESCE(code, name) AS label, name AS detail, id AS course_id FROM courses", "id"),
    "assignment": ("SELECT a.id, a.title AS label, a.due_at AS detail, a.course_id FROM assignments a", "a.id"),
    "exam": ("SELECT e.id, COALESCE(c.code, c.name) || ' ' || COALESCE(e.title, 'exam') AS label, "
             "e.exam_at AS detail, e.course_id FROM exams e JOIN courses c ON c.id = e.course_id", "e.id"),
    "topic": ("SELECT t.id, t.name AS label, 'Week ' || t.week AS detail, t.course_id FROM topics t", "t.id"),
    "source": ("SELECT i.id, i.path AS label, i.page_count AS detail, i.course_id FROM items i", "i.id"),
}


class StaleNote(ValueError):
    """The note changed after the caller read it."""


def now_text() -> str:
    return datetime.now().isoformat(timespec="seconds")


def title_key(title: str) -> str:
    return re.sub(r"\s+", " ", title).strip().lower()


def clean_title(title) -> str:
    title = re.sub(r"[\[\]|\s]+", " ", str(title or "")).strip()[:200].strip()
    if re.match(r"^(" + "|".join(md.ENTITY_KINDS) + r"):\d+", title):
        title = title.replace(":", " ", 1)  # would read as a link to a course, assignment, ...
    return title or "Untitled"


def _free_title(conn: sqlite3.Connection, title: str, skip_id: int | None = None) -> str:
    """Titles are unique so links are never ambiguous: a repeat gets " (2)"."""
    base, n = title, 1
    while conn.execute("SELECT 1 FROM notes WHERE title_key = ? AND trashed_at IS NULL AND id IS NOT ?",
                       (title_key(title), skip_id)).fetchone():
        n += 1
        title = f"{base} ({n})"
    return title


def _author(author) -> str:
    return re.sub(r"\s+", " ", str(author or "me")).strip()[:60] or "me"


def _course(conn: sqlite3.Connection, course) -> sqlite3.Row | None:
    """A course by id, code or name. None or "" means no course."""
    if course in (None, "", 0):
        return None
    if str(course).isdigit():
        row = conn.execute("SELECT * FROM courses WHERE id = ?", (int(course),)).fetchone()
    else:
        row = conn.execute("SELECT * FROM courses WHERE name = ? COLLATE NOCASE OR code = ? COLLATE NOCASE",
                           (course, course)).fetchone()
    if not row:
        raise ValueError(f"no course called {course}")
    return row


def _row(conn: sqlite3.Connection, note_id) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM notes WHERE id = ?", (note_id,)).fetchone()
    if not row:
        raise KeyError(f"note {note_id}")
    return row


def _index(conn: sqlite3.Connection, note_id: int, body: str) -> None:
    """Rebuild the links and tags of one note from its text."""
    conn.execute("DELETE FROM note_links WHERE note_id = ?", (note_id,))
    conn.execute("DELETE FROM note_tags WHERE note_id = ?", (note_id,))
    rows = []
    for ln in md.links(body):
        target = ln.target
        if ln.kind == "note":
            target = _link_title(conn, target)
            if not target:
                continue  # [[#Heading]] points inside the same note
        rows.append((note_id, ln.kind, title_key(target), target, ln.page, ln.context))
    conn.executemany("INSERT INTO note_links(note_id, kind, target_key, label, page, context) "
                     "VALUES (?, ?, ?, ?, ?, ?)", rows)
    conn.executemany("INSERT INTO note_tags(note_id, tag) VALUES (?, ?)", [(note_id, t) for t in md.tags(body)])


def _link_title(conn: sqlite3.Connection, target: str) -> str:
    """The title part of `Title#Heading`. A note really called "C# basics" wins over a heading."""
    if "#" in target and not conn.execute("SELECT 1 FROM notes WHERE title_key = ? AND trashed_at IS NULL",
                                          (title_key(target),)).fetchone():
        return target.split("#", 1)[0].strip()
    return target


def _snapshot(conn: sqlite3.Connection, row: sqlite3.Row, label: str | None = None) -> int:
    vid = conn.execute("INSERT INTO note_versions(note_id, title, body, author, label, saved_at) "
                       "VALUES (?, ?, ?, ?, ?, ?)",
                       (row["id"], row["title"], row["body"], row["author"], label, now_text())).lastrowid
    conn.execute("DELETE FROM note_versions WHERE note_id = ? AND label IS NULL AND id NOT IN "
                 "(SELECT id FROM note_versions WHERE note_id = ? AND label IS NULL ORDER BY id DESC LIMIT ?)",
                 (row["id"], row["id"], MAX_VERSIONS))
    return vid


def _worth_keeping(conn: sqlite3.Connection, row: sqlite3.Row, new_body: str, author: str) -> bool:
    last = conn.execute("SELECT * FROM note_versions WHERE note_id = ? ORDER BY id DESC LIMIT 1",
                        (row["id"],)).fetchone()
    if last and last["body"] == row["body"] and last["title"] == row["title"]:
        return False
    if author != row["author"] or len(new_body) < len(row["body"]) - 200:
        return True  # someone else's text, or a big deletion, is always kept
    since = (datetime.now() - timedelta(minutes=SNAPSHOT_MINUTES)).isoformat(timespec="seconds")
    return bool(row["body"].strip()) and (last is None or last["saved_at"] < since)


# ---------------------------------------------------------------- create and edit

def create_note(conn: sqlite3.Connection, title: str = "", body: str = "", *, course=None, kind: str = "note",
                template=None, author: str = "me", pinned: bool = False, created_at: str | None = None,
                commit: bool = True) -> dict:
    """Create a note and return it. `template` (id or key) fills title and body when they are empty."""
    schema.ensure(conn)
    c = _course(conn, course)
    if template:
        t = templates.get_template(conn, template)
        kind = "note" if t["kind"] == "daily" else t["kind"]
        title = title or templates.fill(t["title"], course=c).strip()
        body = body or templates.fill(t["body"], title=title, course=c)
    return _insert(conn, title, body, c, kind, _author(author), pinned, None, created_at, commit)


def _insert(conn, title, body, course, kind, author, pinned=False, daily=None, created_at=None, commit=True) -> dict:
    body = _clean_body(body)
    title = _free_title(conn, clean_title(title))
    now = now_text()
    cur = conn.execute(
        "INSERT INTO notes(title, title_key, body, kind, course_id, daily_date, pinned, author, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (title, title_key(title), body, kind, course["id"] if course else None, daily, int(bool(pinned)), author,
         created_at or now, now))
    _index(conn, cur.lastrowid, body)
    if commit:
        conn.commit()
    return get_note(conn, cur.lastrowid)


def _clean_body(body) -> str:
    if not isinstance(body, str):
        raise ValueError("a note's text must be a string")
    if len(body) > MAX_BODY:
        raise ValueError("this note is too long; split it into smaller notes")
    return body.replace("\r\n", "\n")


def update_note(conn: sqlite3.Connection, note_id: int, *, title: str | None = None, body: str | None = None,
                course=False, kind: str | None = None, pinned: bool | None = None, base_rev: int | None = None,
                author: str = "me", commit: bool = True) -> dict:
    """Change any of the given fields. `course=None` clears the course; leaving it out keeps it."""
    schema.ensure(conn)
    conn.commit()
    conn.execute("BEGIN IMMEDIATE")  # read and write in one go, so two savers cannot interleave
    try:
        row = _row(conn, note_id)
        if row["trashed_at"]:
            raise ValueError("this note is in the trash; restore it first")
        if base_rev is not None and int(base_rev) != row["rev"]:
            raise StaleNote("this note was changed somewhere else since you opened it")
        author = _author(author)
        new_title = row["title"] if title is None or row["daily_date"] else clean_title(title)
        if new_title != row["title"]:
            new_title = _free_title(conn, new_title, note_id)
        new_body = row["body"] if body is None else _clean_body(body)
        changed_text = new_title != row["title"] or new_body != row["body"]
        fields = {}
        if changed_text:
            if _worth_keeping(conn, row, new_body, author):
                _snapshot(conn, row)
            fields |= {"title": new_title, "title_key": title_key(new_title), "body": new_body, "author": author,
                       "updated_at": now_text()}
        if course is not False:
            c = _course(conn, course)
            fields["course_id"] = c["id"] if c else None
        if kind is not None and not row["daily_date"]:
            fields["kind"] = str(kind)[:30] or "note"
        if pinned is not None:
            fields["pinned"] = int(bool(pinned))
        fields = {k: v for k, v in fields.items() if v != row[k]}
        if fields:
            conn.execute(f"UPDATE notes SET {', '.join(f'{k} = ?' for k in fields)}, rev = rev + 1 WHERE id = ?",
                         (*fields.values(), note_id))
        if "body" in fields:
            _index(conn, note_id, new_body)
        if "title_key" in fields:
            _rename_links(conn, row["title_key"], new_title, author)
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    return get_note(conn, note_id)


def _rename_links(conn: sqlite3.Connection, old_key: str, new_title: str, author: str) -> int:
    """Point every [[old title]] at the new title, in other notes and in the renamed one."""
    ids = [r["note_id"] for r in conn.execute(
        "SELECT DISTINCT note_id FROM note_links WHERE kind = 'note' AND target_key = ?", (old_key,))]
    for nid in ids:
        row = _row(conn, nid)
        body = row["body"]
        for ln in reversed(md.links(body)):
            if ln.kind != "note":
                continue
            if title_key(ln.target) == old_key:
                heading = ""
            elif title_key(ln.target.split("#", 1)[0]) == old_key:
                heading = "#" + ln.target.split("#", 1)[1]
            else:
                continue
            inner = new_title + heading + (f"|{ln.alias}" if ln.alias else "")
            body = f"{body[:ln.start]}[[{inner}]]{body[ln.end:]}"
        if body != row["body"]:
            _snapshot(conn, row)
            conn.execute("UPDATE notes SET body = ?, author = ?, rev = rev + 1 WHERE id = ?", (body, author, nid))
            _index(conn, nid, body)
    return len(ids)


def append_to_note(conn: sqlite3.Connection, note_id: int, text: str, *, heading: str | None = None,
                   author: str = "me") -> dict:
    """Add text at the end of a note, or at the end of the section under `heading` (added if missing)."""
    schema.ensure(conn)
    row = _row(conn, note_id)
    text = _clean_body(text).strip("\n")
    if not text.strip():
        raise ValueError("nothing to add")
    body = row["body"].rstrip("\n")
    if heading:
        lines = body.split("\n")
        plain = md.mask(body).split("\n")
        heads = [(i, len(m.group(1)), m.group(2).strip().lower()) for i, ln in enumerate(plain)
                 if (m := re.match(r"(#{1,6})\s+(.+)$", ln))]
        at = next((h for h in heads if h[2] == heading.strip().lower()), None)
        if at:
            end = next((h[0] for h in heads if h[0] > at[0] and h[1] <= at[1]), len(lines))
            while end > at[0] + 1 and not lines[end - 1].strip():
                end -= 1
            rest = "\n".join(lines[end:]).lstrip("\n")
            new = "\n".join(lines[:end]) + "\n" + text + ("\n\n" + rest if rest else "") + "\n"
            return update_note(conn, note_id, body=new, base_rev=row["rev"], author=author)
        text = f"## {heading.strip()}\n{text}"
    return update_note(conn, note_id, body=(body + "\n\n" if body else "") + text + "\n", base_rev=row["rev"],
                       author=author)


def link_notes(conn: sqlite3.Connection, from_id: int, to_id: int, *, author: str = "me") -> dict:
    """Add a link from one note to another under "Related", unless it already links there."""
    schema.ensure(conn)
    target = _row(conn, to_id)
    if from_id == to_id:
        raise ValueError("a note cannot link to itself")
    if conn.execute("SELECT 1 FROM note_links WHERE note_id = ? AND kind = 'note' AND target_key = ?",
                    (from_id, target["title_key"])).fetchone():
        return get_note(conn, from_id)
    return append_to_note(conn, from_id, f"- [[{target['title']}]]", heading="Related", author=author)


def set_todo(conn: sqlite3.Connection, note_id: int, line: int, done: bool, *, text: str | None = None,
             author: str = "me") -> dict:
    """Tick or untick the checkbox on a 0-based line. `text` guards against the line having moved."""
    row = _row(conn, note_id)
    match = [t for t in md.todos(row["body"]) if t["line"] == line]
    if text is not None and (not match or match[0]["text"] != text):
        same = [t for t in md.todos(row["body"]) if t["text"] == text and t["done"] != done]
        if len(same) != 1:
            raise ValueError("that checkbox moved; reload the note")
        line = same[0]["line"]
    return update_note(conn, note_id, body=md.set_todo(row["body"], line, done), base_rev=row["rev"], author=author)


# ---------------------------------------------------------------- daily notes

def daily_note(conn: sqlite3.Connection, day: str | None = None, *, create: bool = True, author: str = "me") -> dict | None:
    """The daily note for a date (today by default), made from the daily template when it is missing."""
    schema.ensure(conn)
    d = date.fromisoformat(day) if day else date.today()
    row = conn.execute("SELECT * FROM notes WHERE daily_date = ?", (d.isoformat(),)).fetchone()
    if row and row["trashed_at"]:
        if not create:
            return None
        return restore_note(conn, row["id"])
    if row:
        return get_note(conn, row["id"])
    if not create:
        return None
    t = templates.get_template(conn, "daily")
    try:
        return _insert(conn, d.isoformat(), templates.fill(t["body"], title=d.isoformat(), day=d), None, "daily",
                       _author(author), daily=d.isoformat())
    except sqlite3.IntegrityError:  # another tab made it a moment ago
        conn.rollback()
        return daily_note(conn, d.isoformat(), create=create, author=author)


def day_activity(conn: sqlite3.Connection, day: str) -> dict:
    """What else belongs to a day: work due, and notes written then."""
    date.fromisoformat(day)
    due = conn.execute("""
        SELECT 'assignment' AS kind, a.id, a.title, a.due_at AS at, a.status, COALESCE(c.code, c.name) AS code, c.name AS course
        FROM assignments a JOIN courses c ON c.id = a.course_id WHERE substr(a.due_at, 1, 10) = ?
        UNION ALL SELECT 'exam', e.id, e.title, e.exam_at, NULL, COALESCE(c.code, c.name), c.name
        FROM exams e JOIN courses c ON c.id = e.course_id WHERE substr(e.exam_at, 1, 10) = ? ORDER BY at""",
        (day, day)).fetchall()
    notes = conn.execute("SELECT * FROM notes WHERE trashed_at IS NULL AND daily_date IS NULL AND "
                         "(substr(created_at, 1, 10) = ? OR substr(updated_at, 1, 10) = ?) ORDER BY updated_at DESC LIMIT 30",
                         (day, day)).fetchall()
    return {"date": day, "due": [dict(r) for r in due],
            "notes": [{"id": r["id"], "title": r["title"], "new": r["created_at"][:10] == day} for r in notes]}


# ---------------------------------------------------------------- trash

def trash_note(conn: sqlite3.Connection, note_id: int) -> dict:
    schema.ensure(conn)
    _row(conn, note_id)
    conn.execute("UPDATE notes SET trashed_at = ?, rev = rev + 1 WHERE id = ? AND trashed_at IS NULL", (now_text(), note_id))
    conn.commit()
    return {"trashed": True, "id": note_id}


def restore_note(conn: sqlite3.Connection, note_id: int) -> dict:
    row = _row(conn, note_id)
    if row["trashed_at"]:
        title = _free_title(conn, row["title"], note_id)
        conn.execute("UPDATE notes SET trashed_at = NULL, title = ?, title_key = ?, rev = rev + 1 WHERE id = ?",
                     (title, title_key(title), note_id))
        conn.commit()
    return get_note(conn, note_id)


def delete_forever(conn: sqlite3.Connection, note_id: int) -> dict:
    """Only notes already in the trash can be deleted for good."""
    if not _row(conn, note_id)["trashed_at"]:
        raise ValueError("move the note to the trash first")
    conn.execute("DELETE FROM notes WHERE id = ?", (note_id,))
    conn.commit()
    return {"deleted": True, "id": note_id}


# ---------------------------------------------------------------- read

def _summary(conn: sqlite3.Connection, r: sqlite3.Row, tags: list[str] | None = None) -> dict:
    d = {k: r[k] for k in ("id", "title", "kind", "course_id", "daily_date", "rev", "author", "created_at",
                           "updated_at", "trashed_at")}
    d["pinned"] = bool(r["pinned"])
    d["excerpt"] = md.excerpt(r["body"])
    d["tags"] = tags if tags is not None else [t["tag"] for t in conn.execute(
        "SELECT tag FROM note_tags WHERE note_id = ? ORDER BY tag", (r["id"],))]
    return d


def get_note(conn: sqlite3.Connection, note_id: int) -> dict:
    """One note with its text, tags and rev."""
    schema.ensure(conn)
    r = _row(conn, note_id)
    return {**_summary(conn, r), "body": r["body"], "words": len(re.findall(r"\w+", r["body"]))}


def find_note(conn: sqlite3.Connection, title: str) -> dict | None:
    """A note by title, ignoring case."""
    schema.ensure(conn)
    r = conn.execute("SELECT id FROM notes WHERE title_key = ? AND trashed_at IS NULL", (title_key(title),)).fetchone()
    return get_note(conn, r["id"]) if r else None


def _fts_query(q: str) -> str:
    words = re.findall(r"\w+", q)
    return " ".join(f'"{w}"' for w in words[:-1]) + (f' "{words[-1]}"*' if words else "")


def search(conn: sqlite3.Connection, query: str = "", limit: int = 20, *, course=None, tag: str | None = None,
           kind: str | None = None, trashed: bool = False) -> list[dict]:
    """Notes matching every word (best first), or the latest notes when the query is empty.

    `#tag` words in the query filter by tag. Results carry a `snippet` around the match.
    """
    schema.ensure(conn)
    where, args = ["n.trashed_at IS NOT NULL" if trashed else "n.trashed_at IS NULL"], []
    tags = [t.lower().rstrip("/") for t in re.findall(r"(?:^|\s)#([\w/-]+)", query or "")] + ([tag.lower().lstrip("#")] if tag else [])
    query = re.sub(r"(^|\s)#[\w/-]+", " ", query or "").strip()
    for t in tags:  # a parent tag also finds its children: exam finds exam/midterm
        where.append("EXISTS (SELECT 1 FROM note_tags t WHERE t.note_id = n.id AND (t.tag = ? OR substr(t.tag, 1, ?) = ?))")
        args += [t, len(t) + 1, t + "/"]
    if course:
        where.append("n.course_id = ?")
        args.append(_course(conn, course)["id"])
    if kind:
        where.append("n.kind = ?")
        args.append(kind)
    limit = max(1, min(int(limit), 1000))
    if re.search(r"\w", query):
        if has_fts5(conn):
            sql = f"""SELECT n.*, snippet(notes_fts, 1, '', '', '…', 24) AS snip FROM notes_fts JOIN notes n ON n.id = notes_fts.rowid
                      WHERE notes_fts MATCH ? AND {' AND '.join(where)} ORDER BY bm25(notes_fts, 8.0, 1.0) LIMIT ?"""
            args = [_fts_query(query), *args, limit]
        else:
            words = re.findall(r"\w+", query)
            where += ["(n.title LIKE ? OR n.body LIKE ?)"] * len(words)
            args += [f"%{w}%" for w in words for _ in range(2)] + [limit]
            sql = f"SELECT n.*, NULL AS snip FROM notes n WHERE {' AND '.join(where)} ORDER BY n.updated_at DESC LIMIT ?"
    else:
        sql = f"SELECT n.*, NULL AS snip FROM notes n WHERE {' AND '.join(where)} ORDER BY n.pinned DESC, n.updated_at DESC, n.id DESC LIMIT ?"
        args.append(limit)
    rows = conn.execute(sql, args).fetchall()
    by_note: dict[int, list[str]] = {}
    for t in conn.execute("SELECT note_id, tag FROM note_tags ORDER BY tag"):
        by_note.setdefault(t["note_id"], []).append(t["tag"])
    return [{**_summary(conn, r, by_note.get(r["id"], [])),
             "snippet": md.excerpt(r["snip"], 220) if r["snip"] else md.excerpt(r["body"])} for r in rows]


def tags(conn: sqlite3.Connection) -> list[dict]:
    schema.ensure(conn)
    return [dict(r) for r in conn.execute(
        "SELECT t.tag, COUNT(*) AS notes FROM note_tags t JOIN notes n ON n.id = t.note_id "
        "WHERE n.trashed_at IS NULL GROUP BY t.tag ORDER BY notes DESC, t.tag")]


def entity(conn: sqlite3.Connection, kind: str, entity_id: int) -> dict | None:
    """Name and course of a linked course, assignment, exam, topic or source file."""
    if kind not in ENTITIES:
        raise ValueError(f"unknown link kind {kind}")
    sql, id_col = ENTITIES[kind]
    r = conn.execute(f"{sql} WHERE {id_col} = ?", (entity_id,)).fetchone()
    return _entity(kind, r) if r else None


def _entity(kind: str, r: sqlite3.Row) -> dict:
    label = Path(r["label"].replace("\\", "/")).stem if kind == "source" else r["label"]
    return {"kind": kind, "id": r["id"], "label": label, "detail": r["detail"], "course_id": r["course_id"]}


def link_index(conn: sqlite3.Connection) -> dict:
    """Everything a [[link]] can point at, for autocomplete and for showing live names."""
    schema.ensure(conn)
    notes = conn.execute("SELECT id, title, kind, course_id, daily_date FROM notes WHERE trashed_at IS NULL "
                         "ORDER BY updated_at DESC").fetchall()
    entities = [_entity(kind, r) for kind, (sql, _) in ENTITIES.items() for r in conn.execute(sql)]
    ghosts = conn.execute("SELECT MIN(l.label) AS label FROM note_links l JOIN notes s ON s.id = l.note_id AND s.trashed_at IS NULL "
                          "LEFT JOIN notes n ON n.title_key = l.target_key AND n.trashed_at IS NULL "
                          "WHERE l.kind = 'note' AND n.id IS NULL GROUP BY l.target_key").fetchall()
    return {"notes": [dict(r) for r in notes], "entities": entities, "tags": tags(conn),
            "missing": [r["label"] for r in ghosts]}


def outgoing(conn: sqlite3.Connection, note_id: int) -> list[dict]:
    """What a note links to. Notes that don't exist yet have id None."""
    schema.ensure(conn)
    out, seen = [], set()
    for ln in conn.execute("SELECT l.*, n.id AS nid, n.title FROM note_links l LEFT JOIN notes n ON l.kind = 'note' "
                           "AND n.title_key = l.target_key AND n.trashed_at IS NULL WHERE l.note_id = ? ORDER BY l.rowid",
                           (note_id,)):
        key = (ln["kind"], ln["target_key"], ln["page"])
        if key in seen:
            continue
        seen.add(key)
        if ln["kind"] == "note":
            out.append({"kind": "note", "id": ln["nid"], "label": ln["title"] or ln["label"]})
        else:
            e = entity(conn, ln["kind"], int(ln["target_key"]))
            out.append({**(e or {"kind": ln["kind"], "id": None, "label": f"Deleted {ln['kind']}"}), "page": ln["page"]})
    return out


def backlinks(conn: sqlite3.Connection, note_id: int) -> list[dict]:
    """Notes that link here, each with the lines the links sit on."""
    schema.ensure(conn)
    return linked_from(conn, "note", _row(conn, note_id)["title_key"], skip=note_id)


def linked_from(conn: sqlite3.Connection, kind: str, target, skip: int | None = None) -> list[dict]:
    """Notes linking to a target: a note's title, or the id of a course, assignment, source, ..."""
    schema.ensure(conn)
    out: dict[int, dict] = {}
    for r in conn.execute("SELECT l.context, l.page, n.id, n.title, n.kind, n.updated_at FROM note_links l JOIN notes n "
                          "ON n.id = l.note_id WHERE l.kind = ? AND l.target_key = ? AND n.trashed_at IS NULL "
                          "ORDER BY n.updated_at DESC, l.rowid", (kind, title_key(str(target)))):
        if r["id"] == skip:
            continue
        d = out.setdefault(r["id"], {"id": r["id"], "title": r["title"], "kind": r["kind"],
                                     "updated_at": r["updated_at"], "contexts": [], "pages": []})
        if r["context"] not in d["contexts"]:
            d["contexts"].append(r["context"])
        if r["page"] and r["page"] not in d["pages"]:
            d["pages"].append(r["page"])
    return list(out.values())


def _mention_re(title: str) -> re.Pattern:
    return re.compile(r"(?<!\w)" + r"\s+".join(map(re.escape, title.split())) + r"(?!\w)", re.I)


def _unlinked(body: str) -> str:
    return re.sub(r"\[\[[^\]\n]*\]\]|\[[^\]\n]*\]\([^)\n]*\)|https?://\S+", md._blank, md.mask(body))


def mentions(conn: sqlite3.Connection, note_id: int, limit: int = 20) -> list[dict]:
    """Notes that name this one in plain text without linking to it."""
    row = _row(conn, note_id)
    if len(row["title"]) < 3 or row["daily_date"] or row["title_key"].startswith("untitled"):
        return []
    pattern, out = _mention_re(row["title"]), []
    linked = {r["note_id"] for r in conn.execute(
        "SELECT note_id FROM note_links WHERE kind = 'note' AND target_key = ?", (row["title_key"],))}
    first = row["title"].split()[0].replace("%", "").replace("_", "")
    for r in conn.execute("SELECT id, title, body FROM notes WHERE trashed_at IS NULL AND id != ? AND body LIKE ? "
                          "ORDER BY updated_at DESC", (note_id, f"%{first}%")):
        m = None if r["id"] in linked else pattern.search(_unlinked(r["body"]))
        if m:
            a = r["body"].rfind("\n", 0, m.start()) + 1
            b = r["body"].find("\n", m.end())
            out.append({"id": r["id"], "title": r["title"],
                        "context": r["body"][a : b if b != -1 else None].strip()[:300]})
            if len(out) >= limit:
                break
    return out


def link_mention(conn: sqlite3.Connection, source_id: int, target_id: int, *, author: str = "me") -> dict:
    """Turn the first plain-text mention of target in source into a link."""
    source, target = _row(conn, source_id), _row(conn, target_id)
    m = _mention_re(target["title"]).search(_unlinked(source["body"]))
    if not m:
        raise ValueError("that note no longer mentions this one")
    typed = source["body"][m.start():m.end()]
    link = f"[[{target['title']}]]" if typed == target["title"] else f"[[{target['title']}|{typed}]]"
    return update_note(conn, source_id, body=source["body"][:m.start()] + link + source["body"][m.end():],
                       base_rev=source["rev"], author=author)


def open_todos(conn: sqlite3.Connection, limit: int = 200) -> list[dict]:
    """Unticked checkboxes across all notes, latest notes first. Empty template boxes are skipped."""
    schema.ensure(conn)
    out = []
    for r in conn.execute("SELECT n.id, n.title, n.body, n.course_id, n.daily_date FROM notes n WHERE trashed_at IS NULL "
                          "AND body LIKE '%[ ] %' ORDER BY updated_at DESC"):
        for t in md.todos(r["body"]):
            if not t["done"]:
                out.append({"note_id": r["id"], "note": r["title"], "course_id": r["course_id"], "line": t["line"],
                            "text": t["text"]})
                if len(out) >= limit:
                    return out
    return out


def cards(conn: sqlite3.Connection, note_id: int | None = None, *, course=None) -> list[dict]:
    """`question :: answer` lines from one note, a course's notes, or all notes."""
    schema.ensure(conn)
    where, args = "trashed_at IS NULL AND body LIKE '% :: %'", []
    if note_id is not None:
        where, args = where + " AND id = ?", [note_id]
    elif course:
        where, args = where + " AND course_id = ?", [_course(conn, course)["id"]]
    placeholder = {("term", "definition"), ("question", "answer")}  # untouched template lines
    return [{"note_id": r["id"], "note": r["title"], "course_id": r["course_id"], **c}
            for r in conn.execute(f"SELECT id, title, course_id, body FROM notes WHERE {where} ORDER BY updated_at DESC", args)
            for c in md.cards(r["body"]) if (c["front"], c["back"]) not in placeholder]


def health(conn: sqlite3.Connection) -> dict:
    """Upkeep list: notes nothing connects to, links to missing notes or deleted items, empty notes."""
    schema.ensure(conn)
    orphans = conn.execute("""
        SELECT n.id, n.title, n.updated_at FROM notes n WHERE n.trashed_at IS NULL AND n.daily_date IS NULL
        AND NOT EXISTS (SELECT 1 FROM note_links l WHERE l.note_id = n.id)
        AND NOT EXISTS (SELECT 1 FROM note_links l JOIN notes s ON s.id = l.note_id AND s.trashed_at IS NULL
                        WHERE l.kind = 'note' AND l.target_key = n.title_key AND l.note_id != n.id)
        ORDER BY n.updated_at DESC""").fetchall()
    broken = conn.execute("""
        SELECT s.id AS note_id, s.title AS note, l.kind, l.label AS target FROM note_links l
        JOIN notes s ON s.id = l.note_id AND s.trashed_at IS NULL
        LEFT JOIN notes n ON n.title_key = l.target_key AND n.trashed_at IS NULL
        WHERE l.kind = 'note' AND n.id IS NULL ORDER BY s.title""").fetchall()
    gone = [{"note_id": r["note_id"], "note": r["title"], "kind": r["kind"], "target": f"{r['kind']} {r['target_key']}"}
            for r in conn.execute("SELECT DISTINCT l.note_id, l.kind, l.target_key, s.title FROM note_links l JOIN notes s "
                                  "ON s.id = l.note_id AND s.trashed_at IS NULL WHERE l.kind != 'note'")
            if not entity(conn, r["kind"], int(r["target_key"]))]
    empty = conn.execute("SELECT id, title FROM notes WHERE trashed_at IS NULL AND trim(body, ' ' || char(10)) = ''").fetchall()
    return {"orphans": [dict(r) for r in orphans], "broken_links": [dict(r) for r in broken] + gone,
            "empty": [dict(r) for r in empty]}


def graph(conn: sqlite3.Connection) -> dict:
    """Nodes and edges for the graph view. Node ids are "kind:id" ("missing:title" for unwritten notes)."""
    schema.ensure(conn)
    rows = conn.execute("SELECT id, title, title_key, kind, course_id, daily_date FROM notes WHERE trashed_at IS NULL").fetchall()
    by_key = {r["title_key"]: r["id"] for r in rows}
    nodes = {f"note:{r['id']}": {"id": f"note:{r['id']}", "kind": "note", "label": r["title"], "course_id": r["course_id"],
                                 "daily": bool(r["daily_date"])} for r in rows}
    edges: set[tuple[str, str]] = set()

    def add_entity(kind: str, eid: int) -> str | None:
        key = f"{kind}:{eid}"
        if key not in nodes:
            e = entity(conn, kind, eid)
            if not e:
                return None
            nodes[key] = {"id": key, "kind": kind, "label": e["label"], "course_id": e["course_id"]}
        return key

    for r in rows:
        if r["course_id"] and (c := add_entity("course", r["course_id"])):
            edges.add((f"note:{r['id']}", c))
    for ln in conn.execute("SELECT note_id, kind, target_key, label FROM note_links"):
        src = f"note:{ln['note_id']}"
        if src not in nodes:
            continue
        if ln["kind"] != "note":
            dst = add_entity(ln["kind"], int(ln["target_key"]))
        elif ln["target_key"] in by_key:
            dst = f"note:{by_key[ln['target_key']]}"
        else:
            dst = f"missing:{ln['target_key']}"
            nodes.setdefault(dst, {"id": dst, "kind": "missing", "label": ln["label"], "course_id": None})
        if dst and dst != src:
            edges.add((src, dst))
    for t in conn.execute("SELECT note_id, tag FROM note_tags"):
        if f"note:{t['note_id']}" in nodes:
            nodes.setdefault(f"tag:{t['tag']}", {"id": f"tag:{t['tag']}", "kind": "tag", "label": f"#{t['tag']}", "course_id": None})
            edges.add((f"note:{t['note_id']}", f"tag:{t['tag']}"))
    return {"nodes": list(nodes.values()), "edges": sorted(edges)}


# ---------------------------------------------------------------- version history

def versions(conn: sqlite3.Connection, note_id: int) -> list[dict]:
    """Earlier texts of a note, newest first, with who wrote each."""
    schema.ensure(conn)
    _row(conn, note_id)
    return [dict(r) for r in conn.execute("SELECT id, title, author, label, saved_at, length(body) AS chars FROM note_versions "
                                          "WHERE note_id = ? ORDER BY id DESC", (note_id,))]


def get_version(conn: sqlite3.Connection, note_id: int, version_id: int) -> dict:
    r = conn.execute("SELECT * FROM note_versions WHERE id = ? AND note_id = ?", (version_id, note_id)).fetchone()
    if not r:
        raise KeyError(f"version {version_id}")
    return dict(r)


def save_checkpoint(conn: sqlite3.Connection, note_id: int, label: str) -> dict:
    schema.ensure(conn)
    label = str(label or "").strip()[:80] or "Checkpoint"
    vid = _snapshot(conn, _row(conn, note_id), label)
    conn.commit()
    return {k: v for k, v in get_version(conn, note_id, vid).items() if k != "body"}


def restore_version(conn: sqlite3.Connection, note_id: int, version_id: int, *, base_rev: int | None = None,
                    author: str = "me") -> dict:
    """Bring an earlier text back. The current text is kept as a version first, so this can be undone."""
    v = get_version(conn, note_id, version_id)
    row = _row(conn, note_id)
    if base_rev is not None and int(base_rev) != row["rev"]:
        raise StaleNote("this note was changed somewhere else since you opened it")
    last = conn.execute("SELECT title, body FROM note_versions WHERE note_id = ? ORDER BY id DESC LIMIT 1", (note_id,)).fetchone()
    if (last["title"], last["body"]) != (row["title"], row["body"]) and (v["title"], v["body"]) != (row["title"], row["body"]):
        _snapshot(conn, row)
        conn.commit()
    return update_note(conn, note_id, title=v["title"], body=v["body"], base_rev=row["rev"], author=author)
