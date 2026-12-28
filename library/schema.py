"""Library tables. All start with lib_ so no other feature collides with them.

An item is still one row in the shared `items` table, with its passages in `chunks`, so the existing
search, chat and study pages see every imported file with no change.
"""
from __future__ import annotations

import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS lib_files (          -- extra facts about an item
    item_id     INTEGER PRIMARY KEY REFERENCES items(id) ON DELETE CASCADE,
    title       TEXT,
    origin      TEXT NOT NULL DEFAULT 'ingest', -- upload, watch, clip, ingest (command line)
    source_url  TEXT,
    author      TEXT,
    site        TEXT,
    published   TEXT,
    sort_state  TEXT NOT NULL DEFAULT 'manual', -- sure, guess, unsorted, manual (set by the user)
    sort_reason TEXT,
    suggestions TEXT,                           -- JSON [{course_id, course, score}]
    view_path   TEXT,                           -- derived PDF the reader shows (NULL = the original PDF)
    converter   TEXT,                           -- how the view was made, e.g. libreoffice, built-in
    missing     INTEGER NOT NULL DEFAULT 0,     -- original not found at its path
    note        TEXT,                           -- the user's own note about the whole item
    toc         TEXT,                           -- JSON [[level, title, page]]
    words       INTEGER NOT NULL DEFAULT 0,
    added_at    TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
CREATE INDEX IF NOT EXISTS lib_files_url ON lib_files(source_url);

CREATE TABLE IF NOT EXISTS lib_pages (          -- text as read from the file, before any transcript
    item_id  INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    page     INTEGER NOT NULL,
    text     TEXT NOT NULL DEFAULT '',
    page_key TEXT,                              -- id that survives page moves (Supernote page id or a hash)
    PRIMARY KEY (item_id, page)
);

CREATE TABLE IF NOT EXISTS lib_highlights (
    id         INTEGER PRIMARY KEY,
    item_id    INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    page       INTEGER NOT NULL,
    kind       TEXT NOT NULL DEFAULT 'text',    -- text, area (a box drawn on the page), page (a page note)
    color      TEXT NOT NULL DEFAULT 'yellow',
    quote      TEXT NOT NULL DEFAULT '',
    comment    TEXT NOT NULL DEFAULT '',
    rects      TEXT NOT NULL DEFAULT '[]',      -- JSON [[x0, y0, x1, y1]] as fractions of the page
    detached   INTEGER NOT NULL DEFAULT 0,      -- the file changed and the quoted text is gone
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
CREATE INDEX IF NOT EXISTS lib_highlights_item ON lib_highlights(item_id, page);

CREATE TABLE IF NOT EXISTS lib_collections (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE, color TEXT, description TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
CREATE TABLE IF NOT EXISTS lib_collection_items (
    collection_id INTEGER NOT NULL REFERENCES lib_collections(id) ON DELETE CASCADE,
    item_id       INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    added_at      TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    PRIMARY KEY (collection_id, item_id)
);
CREATE TABLE IF NOT EXISTS lib_tags (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE);
CREATE TABLE IF NOT EXISTS lib_item_tags (
    tag_id  INTEGER NOT NULL REFERENCES lib_tags(id) ON DELETE CASCADE,
    item_id INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    PRIMARY KEY (tag_id, item_id)
);

CREATE TABLE IF NOT EXISTS lib_reading (        -- where you are in each item, and the reading list
    item_id     INTEGER PRIMARY KEY REFERENCES items(id) ON DELETE CASCADE,
    status      TEXT NOT NULL DEFAULT 'none',   -- none (just opened), to_read, reading, done
    priority    INTEGER NOT NULL DEFAULT 0,     -- 1 = important
    due         TEXT,                           -- YYYY-MM-DD
    page        INTEGER NOT NULL DEFAULT 0,     -- last page seen
    furthest    INTEGER NOT NULL DEFAULT 0,     -- furthest page seen, drives the progress bar
    listed_at   TEXT,
    finished_at TEXT,
    last_read_at TEXT
);

CREATE TABLE IF NOT EXISTS lib_folders (        -- watched folders
    id INTEGER PRIMARY KEY, path TEXT NOT NULL UNIQUE, active INTEGER NOT NULL DEFAULT 1,
    last_scan TEXT, last_error TEXT
);
CREATE TABLE IF NOT EXISTS lib_seen (           -- what the watcher already handled, so scans stay cheap
    path TEXT PRIMARY KEY, size INTEGER, mtime REAL, state TEXT NOT NULL, error TEXT
);                                              -- state: ok, error, removed (user removed it: don't re-add)

CREATE TABLE IF NOT EXISTS lib_lessons (        -- learned when the user corrects a course
    token TEXT NOT NULL, course_id INTEGER NOT NULL REFERENCES courses(id) ON DELETE CASCADE,
    n INTEGER NOT NULL DEFAULT 1, PRIMARY KEY (token, course_id)
);
"""

FTS = """
CREATE VIRTUAL TABLE IF NOT EXISTS lib_highlights_fts USING fts5(
    quote, comment, content='lib_highlights', content_rowid='id', tokenize='porter unicode61'
);
CREATE TRIGGER IF NOT EXISTS lib_hl_ai AFTER INSERT ON lib_highlights BEGIN
    INSERT INTO lib_highlights_fts(rowid, quote, comment) VALUES (new.id, new.quote, new.comment);
END;
CREATE TRIGGER IF NOT EXISTS lib_hl_ad AFTER DELETE ON lib_highlights BEGIN
    INSERT INTO lib_highlights_fts(lib_highlights_fts, rowid, quote, comment)
    VALUES ('delete', old.id, old.quote, old.comment);
END;
CREATE TRIGGER IF NOT EXISTS lib_hl_au AFTER UPDATE OF quote, comment ON lib_highlights BEGIN
    INSERT INTO lib_highlights_fts(lib_highlights_fts, rowid, quote, comment)
    VALUES ('delete', old.id, old.quote, old.comment);
    INSERT INTO lib_highlights_fts(rowid, quote, comment) VALUES (new.id, new.quote, new.comment);
END;
"""


def ensure(conn: sqlite3.Connection) -> None:
    """Create the library tables if needed. Safe to call on every connect."""
    conn.executescript(SCHEMA)
    try:
        conn.executescript(FTS)
    except sqlite3.OperationalError:
        pass  # SQLite without FTS5: highlight search falls back to LIKE
    conn.commit()
