"""Tables owned by the notes package. Created on demand by ensure(); safe to call often."""
from __future__ import annotations

import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS notes (
    id         INTEGER PRIMARY KEY,
    title      TEXT NOT NULL,
    title_key  TEXT NOT NULL,                 -- lower-case title: what [[links]] match on
    body       TEXT NOT NULL DEFAULT '',      -- Markdown, exactly as typed
    kind       TEXT NOT NULL DEFAULT 'note',  -- note, daily, lecture, lab, ... (from the template used)
    course_id  INTEGER REFERENCES courses(id) ON DELETE SET NULL,
    daily_date TEXT UNIQUE,                   -- YYYY-MM-DD for daily notes
    pinned     INTEGER NOT NULL DEFAULT 0,
    rev        INTEGER NOT NULL DEFAULT 1,    -- goes up on every change; stops stale tabs overwriting
    author     TEXT NOT NULL DEFAULT 'me',    -- who made the latest text change
    created_at TEXT NOT NULL,                 -- local wall-clock time
    updated_at TEXT NOT NULL,
    trashed_at TEXT
);
CREATE INDEX IF NOT EXISTS notes_title_key ON notes(title_key);
CREATE UNIQUE INDEX IF NOT EXISTS notes_live_title ON notes(title_key) WHERE trashed_at IS NULL;

CREATE TABLE IF NOT EXISTS note_links (       -- rebuilt from the text on every save
    note_id    INTEGER NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
    kind       TEXT NOT NULL,                 -- note, course, assignment, exam, source, topic
    target_key TEXT NOT NULL,                 -- title_key for notes, the row id for everything else
    label      TEXT,                          -- the title as typed (names notes that don't exist yet)
    page       INTEGER,                       -- page of a source
    context    TEXT                           -- the line the link sits on
);
CREATE INDEX IF NOT EXISTS note_links_note ON note_links(note_id);
CREATE INDEX IF NOT EXISTS note_links_target ON note_links(kind, target_key);

CREATE TABLE IF NOT EXISTS note_tags (
    note_id INTEGER NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
    tag     TEXT NOT NULL,
    PRIMARY KEY (note_id, tag)
);
CREATE INDEX IF NOT EXISTS note_tags_tag ON note_tags(tag);

CREATE TABLE IF NOT EXISTS note_versions (    -- the text as it was before a change
    id       INTEGER PRIMARY KEY,
    note_id  INTEGER NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
    title    TEXT NOT NULL,
    body     TEXT NOT NULL,
    author   TEXT NOT NULL,                   -- who wrote this text
    label    TEXT,                            -- a name for checkpoints saved by hand
    saved_at TEXT NOT NULL                    -- when this text was last current
);
CREATE INDEX IF NOT EXISTS note_versions_note ON note_versions(note_id);

CREATE TABLE IF NOT EXISTS note_cards (       -- flashcards made from "question :: answer" lines
    study_id INTEGER PRIMARY KEY,             -- study_notes.id
    note_id  INTEGER NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
    front    TEXT NOT NULL,                   -- the line as last sent, to spot edits
    back     TEXT NOT NULL,
    made_at  TEXT NOT NULL                    -- study_notes.created_at: SQLite can reuse a deleted id
);
CREATE INDEX IF NOT EXISTS note_cards_note ON note_cards(note_id);

CREATE TABLE IF NOT EXISTS note_templates (
    id      INTEGER PRIMARY KEY,
    key     TEXT UNIQUE,                      -- set for built-in templates
    name    TEXT NOT NULL,
    kind    TEXT NOT NULL,
    title   TEXT NOT NULL DEFAULT '',         -- title pattern, e.g. "{{course}} lecture {{date}}"
    body    TEXT NOT NULL,
    deleted INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS note_files (       -- pasted images and attachments, stored by hash
    sha256     TEXT PRIMARY KEY,
    name       TEXT NOT NULL,
    mime       TEXT NOT NULL,
    size_bytes INTEGER NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS inbox (
    id          INTEGER PRIMARY KEY,
    text        TEXT NOT NULL,
    source      TEXT NOT NULL DEFAULT 'capture', -- where it came from: capture, phone, an agent, ...
    author      TEXT NOT NULL DEFAULT 'me',
    course_id   INTEGER REFERENCES courses(id) ON DELETE SET NULL,
    status      TEXT NOT NULL DEFAULT 'new',  -- new, sorted, dismissed
    snooze_until TEXT,                        -- YYYY-MM-DD: hidden until then
    result      TEXT,                         -- JSON: where it went, used for the link and for undo
    created_at  TEXT NOT NULL,
    sorted_at   TEXT
);
CREATE INDEX IF NOT EXISTS inbox_status ON inbox(status);
"""

FTS = """
CREATE VIRTUAL TABLE IF NOT EXISTS notes_fts USING fts5(
    title, body, content='notes', content_rowid='id', tokenize='porter unicode61'
);
CREATE TRIGGER IF NOT EXISTS notes_ai AFTER INSERT ON notes BEGIN
    INSERT INTO notes_fts(rowid, title, body) VALUES (new.id, new.title, new.body);
END;
CREATE TRIGGER IF NOT EXISTS notes_ad AFTER DELETE ON notes BEGIN
    INSERT INTO notes_fts(notes_fts, rowid, title, body) VALUES ('delete', old.id, old.title, old.body);
END;
CREATE TRIGGER IF NOT EXISTS notes_au AFTER UPDATE OF title, body ON notes BEGIN
    INSERT INTO notes_fts(notes_fts, rowid, title, body) VALUES ('delete', old.id, old.title, old.body);
    INSERT INTO notes_fts(rowid, title, body) VALUES (new.id, new.title, new.body);
END;
"""


def ensure(conn: sqlite3.Connection) -> None:
    """Create the notes tables if this database does not have them yet."""
    if conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'note_cards_note'").fetchone():
        return
    conn.executescript(SCHEMA)
    try:
        conn.executescript(FTS)
    except sqlite3.OperationalError:
        pass  # no FTS5 in this SQLite build: search falls back to LIKE
    conn.commit()
