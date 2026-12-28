"""SQLite schema for the whole app (Data model section of the plan).

Phase 1 uses courses, items, chunks, transcripts and cloud_usage. The other tables
are created now so later phases do not need a migration to start.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

SCHEMA_VERSION = 3

# Columns added after version 1 (table, column, type). Added in place on connect, so an
# existing database never needs rebuilding.
ADDED_COLUMNS = [
    ("courses", "code", "TEXT"),            # short label, e.g. "CSE 341"
    ("assignments", "kind", "TEXT"),        # homework, lab, project, reading, quiz
    ("assignments", "score", "REAL"),       # percent earned once graded
    ("exams", "score", "REAL"),
    ("exams", "location", "TEXT"),
    ("cloud_usage", "provider", "TEXT"),      # claude_code (plan) or api (billed per use)
    # v3 (Phase 2 tracker)
    ("courses", "ai_policy_level", "TEXT"), # allowed, limited, prohibited, unstated
    ("assignments", "category", "TEXT"),    # grade category, e.g. "Homework"
    ("assignments", "source", "TEXT"),      # manual or syllabus:<draft id>
    ("exams", "duration_min", "INTEGER"),
    ("exams", "category", "TEXT"),
    ("exams", "source", "TEXT"),
]

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);

CREATE TABLE IF NOT EXISTS settings (           -- dashboard preferences (theme, layout, tabs) as JSON
    key        TEXT PRIMARY KEY,
    value      TEXT NOT NULL,
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS courses (
    id            INTEGER PRIMARY KEY,
    name          TEXT NOT NULL UNIQUE,
    term          TEXT,
    syllabus_path TEXT,
    ai_policy     TEXT
);

CREATE TABLE IF NOT EXISTS items (
    id           INTEGER PRIMARY KEY,
    course_id    INTEGER NOT NULL REFERENCES courses(id) ON DELETE CASCADE,
    type         TEXT NOT NULL,             -- pdf, slides, note, audio
    path         TEXT NOT NULL UNIQUE,      -- absolute path of the original (never modified)
    sha256       TEXT NOT NULL,
    size_bytes   INTEGER,
    mtime        REAL,
    item_date    TEXT,                      -- file date (ISO), until a better date is known
    page_count   INTEGER,
    parser       TEXT,
    ocr_pages    TEXT,                      -- JSON list of pages with no extractable text
    status       TEXT NOT NULL DEFAULT 'ok',-- ok, error
    error        TEXT,
    ingested_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS chunks (
    id           INTEGER PRIMARY KEY,
    item_id      INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    seq          INTEGER NOT NULL,          -- order within the item
    page         INTEGER,                   -- 1-based page or slide number
    ts_start     REAL,                      -- audio timestamp (Phase 6)
    ts_end       REAL,
    text         TEXT NOT NULL,
    export_path  TEXT,                      -- plain-text export for any front end
    source_link  TEXT,                      -- file URI to the original page (#page=N)
    image_path   TEXT,                      -- page thumbnail (Phase 4)
    embedding    BLOB,                      -- float32, L2-normalised
    embed_model  TEXT                       -- model that produced the embedding
);
CREATE INDEX IF NOT EXISTS chunks_item ON chunks(item_id);

CREATE TABLE IF NOT EXISTS transcripts (
    id           INTEGER PRIMARY KEY,
    item_id      INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    page         INTEGER,
    source_hash  TEXT,                      -- hash of the page/audio it came from (cache key)
    text         TEXT NOT NULL,
    model        TEXT,
    user_edited  INTEGER NOT NULL DEFAULT 0,-- never overwrite when 1
    updated_at   TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS assignments (
    id INTEGER PRIMARY KEY, course_id INTEGER NOT NULL REFERENCES courses(id) ON DELETE CASCADE,
    title TEXT NOT NULL, due_at TEXT, weight REAL, status TEXT, progress REAL,
    description TEXT, calendar_event_id TEXT
);
CREATE TABLE IF NOT EXISTS exams (
    id INTEGER PRIMARY KEY, course_id INTEGER NOT NULL REFERENCES courses(id) ON DELETE CASCADE,
    title TEXT, exam_at TEXT, weight REAL, topics TEXT, calendar_event_id TEXT
);
CREATE TABLE IF NOT EXISTS topics (
    id INTEGER PRIMARY KEY, course_id INTEGER NOT NULL REFERENCES courses(id) ON DELETE CASCADE,
    name TEXT NOT NULL, week INTEGER, coverage REAL
);
CREATE TABLE IF NOT EXISTS study_sessions (
    id INTEGER PRIMARY KEY, topic_id INTEGER REFERENCES topics(id), assignment_id INTEGER REFERENCES assignments(id),
    planned_start TEXT, planned_end TEXT, completed INTEGER NOT NULL DEFAULT 0, calendar_event_id TEXT
);
CREATE TABLE IF NOT EXISTS cards (
    id INTEGER PRIMARY KEY, chunk_id INTEGER REFERENCES chunks(id) ON DELETE SET NULL,
    topic_id INTEGER REFERENCES topics(id), front TEXT NOT NULL, back TEXT NOT NULL, fsrs_state TEXT
);

CREATE TABLE IF NOT EXISTS grade_categories (   -- syllabus grading breakdown, percent of course grade
    id INTEGER PRIMARY KEY, course_id INTEGER NOT NULL REFERENCES courses(id) ON DELETE CASCADE,
    name TEXT NOT NULL, weight REAL NOT NULL, drop_lowest INTEGER NOT NULL DEFAULT 0,
    UNIQUE(course_id, name)
);

CREATE TABLE IF NOT EXISTS syllabus_drafts (    -- parsed syllabus waiting for review (never saved unreviewed)
    id          INTEGER PRIMARY KEY,
    course_name TEXT NOT NULL,
    file_name   TEXT,
    sha256      TEXT NOT NULL,                  -- cache key: the same file is never parsed twice
    draft       TEXT NOT NULL,                  -- JSON as parsed (the review form edits a copy)
    provider    TEXT,
    model       TEXT,
    status      TEXT NOT NULL DEFAULT 'pending',-- pending, applied, discarded
    created_at  TEXT NOT NULL DEFAULT (datetime('now')),
    applied_at  TEXT
);

CREATE TABLE IF NOT EXISTS calendar_links (     -- one row per item per calendar: prevents duplicate events
    kind        TEXT NOT NULL,                  -- assignment or exam
    item_id     INTEGER NOT NULL,
    calendar_id TEXT NOT NULL,
    event_id    TEXT NOT NULL,
    body_hash   TEXT NOT NULL,                  -- unchanged hash = no API call
    synced_at   TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (kind, item_id, calendar_id)
);

CREATE TABLE IF NOT EXISTS cloud_usage (
    id          INTEGER PRIMARY KEY,
    at          TEXT NOT NULL DEFAULT (datetime('now')),
    job_type    TEXT NOT NULL,
    model       TEXT,
    input_tokens  INTEGER,
    output_tokens INTEGER,
    cost_usd    REAL NOT NULL DEFAULT 0
);
"""

FTS_SCHEMA = """
CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
    text, content='chunks', content_rowid='id', tokenize='porter unicode61'
);
CREATE TRIGGER IF NOT EXISTS chunks_ai AFTER INSERT ON chunks BEGIN
    INSERT INTO chunks_fts(rowid, text) VALUES (new.id, new.text);
END;
CREATE TRIGGER IF NOT EXISTS chunks_ad AFTER DELETE ON chunks BEGIN
    INSERT INTO chunks_fts(chunks_fts, rowid, text) VALUES ('delete', old.id, old.text);
END;
CREATE TRIGGER IF NOT EXISTS chunks_au AFTER UPDATE OF text ON chunks BEGIN
    INSERT INTO chunks_fts(chunks_fts, rowid, text) VALUES ('delete', old.id, old.text);
    INSERT INTO chunks_fts(rowid, text) VALUES (new.id, new.text);
END;
"""


def has_fts5(conn: sqlite3.Connection) -> bool:
    return conn.execute(
        "SELECT 1 FROM sqlite_master WHERE name='chunks_fts'"
    ).fetchone() is not None


def connect(data_dir: str | Path, init: bool = True) -> sqlite3.Connection:
    """Open (and create if needed) data/studyhub.db. init=False skips the schema check, for a server
    that has already done it once."""
    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(data_dir / "studyhub.db")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    if not init:
        return conn
    conn.execute("PRAGMA journal_mode = WAL")
    init_schema(conn)
    return conn


def init_schema(conn: sqlite3.Connection) -> None:
    """Create missing tables and columns, for the core and for every feature module. Safe to repeat."""
    conn.executescript(SCHEMA)
    try:
        conn.executescript(FTS_SCHEMA)
    except sqlite3.OperationalError:
        pass  # SQLite built without FTS5: search falls back to a plain scan
    for table, column, ctype in ADDED_COLUMNS:
        have = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
        if column not in have:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ctype}")
    from common.features import setup_schema

    setup_schema(conn)  # tables of the modules in features/
    conn.execute(
        "INSERT OR REPLACE INTO meta(key, value) VALUES ('schema_version', ?)", (str(SCHEMA_VERSION),)
    )
    conn.commit()


def get_or_create_course(conn: sqlite3.Connection, name: str) -> int:
    row = conn.execute("SELECT id FROM courses WHERE name = ?", (name,)).fetchone()
    if row:
        return row["id"]
    cur = conn.execute("INSERT INTO courses(name) VALUES (?)", (name,))
    return cur.lastrowid
