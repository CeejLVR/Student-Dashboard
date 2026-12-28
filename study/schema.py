"""Tables for the Study feature. ensure(conn) is safe to call on every connect.

It builds on the plan's own tables (cards, topics, study_sessions) by adding columns in place,
and adds the study-only ones. Times are local wall-clock strings, like the tracker's.
"""
from __future__ import annotations

import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS study_notes (        -- what you write; one note makes one or more cards
    id         INTEGER PRIMARY KEY,
    kind       TEXT NOT NULL,                   -- basic, reversed, cloze, image
    course_id  INTEGER REFERENCES courses(id) ON DELETE SET NULL,
    topic_id   INTEGER REFERENCES topics(id) ON DELETE SET NULL,
    deck       TEXT,                            -- optional name, kept from Anki imports
    front      TEXT NOT NULL,                   -- cloze: the whole text with {{c1::markers}}
    back       TEXT NOT NULL DEFAULT '',        -- cloze and image: extra text shown with the answer
    tags       TEXT NOT NULL DEFAULT '',        -- space separated
    image      TEXT,                            -- media file name (image cards)
    masks      TEXT,                            -- JSON [{x,y,w,h,label}] as fractions of the image
    guid       TEXT UNIQUE,                     -- Anki note id, so importing twice does not duplicate
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS study_notes_course ON study_notes(course_id);

CREATE TABLE IF NOT EXISTS study_reviews (      -- every rating; prev_* lets the last one be undone
    id         INTEGER PRIMARY KEY,
    card_id    INTEGER NOT NULL REFERENCES cards(id) ON DELETE CASCADE,
    at         TEXT NOT NULL,
    rating     INTEGER NOT NULL,                -- 1 again, 2 hard, 3 good, 4 easy
    seconds    REAL NOT NULL DEFAULT 0,
    mode       TEXT NOT NULL DEFAULT 'review',  -- review, or cram (does not move the schedule)
    was_new    INTEGER NOT NULL DEFAULT 0,
    prev       TEXT                             -- JSON of the card's scheduling columns before
);
CREATE INDEX IF NOT EXISTS study_reviews_at ON study_reviews(at);
CREATE INDEX IF NOT EXISTS study_reviews_card ON study_reviews(card_id);

CREATE TABLE IF NOT EXISTS study_questions (
    id          INTEGER PRIMARY KEY,
    kind        TEXT NOT NULL,                  -- choice, truefalse, numeric, short, worked
    course_id   INTEGER REFERENCES courses(id) ON DELETE SET NULL,
    topic_id    INTEGER REFERENCES topics(id) ON DELETE SET NULL,
    prompt      TEXT NOT NULL,
    choices     TEXT,                           -- JSON list (choice)
    answer      TEXT NOT NULL,                  -- choice: JSON list of indexes; others: text
    tolerance   REAL,                           -- numeric: percent of the answer
    explanation TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS study_quizzes (
    id          INTEGER PRIMARY KEY,
    title       TEXT NOT NULL,
    course_id   INTEGER REFERENCES courses(id) ON DELETE SET NULL,
    config      TEXT NOT NULL,                  -- JSON of the options it was built with
    items       TEXT NOT NULL,                  -- JSON snapshot of the questions, answers included
    started_at  TEXT NOT NULL,
    finished_at TEXT,
    score       REAL                            -- percent
);
CREATE TABLE IF NOT EXISTS study_answers (
    id          INTEGER PRIMARY KEY,
    quiz_id     INTEGER NOT NULL REFERENCES study_quizzes(id) ON DELETE CASCADE,
    pos         INTEGER NOT NULL,
    question_id INTEGER REFERENCES study_questions(id) ON DELETE SET NULL,
    topic_id    INTEGER REFERENCES topics(id) ON DELETE SET NULL,
    given       TEXT,
    correct     INTEGER,                        -- NULL until a self-graded answer is marked
    at          TEXT NOT NULL,
    UNIQUE(quiz_id, pos)
);
CREATE INDEX IF NOT EXISTS study_answers_question ON study_answers(question_id);

CREATE TABLE IF NOT EXISTS study_mistakes (
    id          INTEGER PRIMARY KEY,
    course_id   INTEGER REFERENCES courses(id) ON DELETE SET NULL,
    topic_id    INTEGER REFERENCES topics(id) ON DELETE SET NULL,
    question_id INTEGER REFERENCES study_questions(id) ON DELETE SET NULL,
    source      TEXT NOT NULL DEFAULT 'other',  -- quiz, exam, homework, lab, card, other
    prompt      TEXT NOT NULL,
    mine        TEXT NOT NULL DEFAULT '',
    correct     TEXT NOT NULL DEFAULT '',
    cause       TEXT NOT NULL DEFAULT 'unsorted',
    fix         TEXT NOT NULL DEFAULT '',       -- what to do differently next time
    times       INTEGER NOT NULL DEFAULT 1,
    streak      INTEGER NOT NULL DEFAULT 0,     -- right answers in a row since
    status      TEXT NOT NULL DEFAULT 'open',   -- open, fixed
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS study_focus (        -- focus timer log; ended_at NULL = running now
    id            INTEGER PRIMARY KEY,
    course_id     INTEGER REFERENCES courses(id) ON DELETE SET NULL,
    topic_id      INTEGER REFERENCES topics(id) ON DELETE SET NULL,
    assignment_id INTEGER REFERENCES assignments(id) ON DELETE SET NULL,
    session_id    INTEGER REFERENCES study_sessions(id) ON DELETE SET NULL,
    label         TEXT NOT NULL DEFAULT '',
    planned_min   INTEGER,                      -- NULL = count up
    started_at    TEXT NOT NULL,
    ended_at      TEXT,
    paused_at     TEXT,
    paused_sec    REAL NOT NULL DEFAULT 0,
    minutes       REAL,                         -- focused minutes, set when it ends
    note          TEXT NOT NULL DEFAULT '',
    source        TEXT NOT NULL DEFAULT 'timer' -- timer, manual
);
CREATE INDEX IF NOT EXISTS study_focus_at ON study_focus(started_at);

CREATE TABLE IF NOT EXISTS study_confidence (   -- history of self-ratings, newest one counts
    id       INTEGER PRIMARY KEY,
    topic_id INTEGER NOT NULL REFERENCES topics(id) ON DELETE CASCADE,
    level    INTEGER NOT NULL,                  -- 1 lost .. 5 could teach it
    at       TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS study_confidence_topic ON study_confidence(topic_id);
CREATE TABLE IF NOT EXISTS study_exam_topics (  -- only when you choose topics yourself
    exam_id  INTEGER NOT NULL REFERENCES exams(id) ON DELETE CASCADE,
    topic_id INTEGER NOT NULL REFERENCES topics(id) ON DELETE CASCADE,
    PRIMARY KEY (exam_id, topic_id)
);
CREATE TABLE IF NOT EXISTS study_estimates (    -- how long you think an item needs, in minutes
    kind    TEXT NOT NULL,                      -- assignment, exam
    item_id INTEGER NOT NULL,
    minutes INTEGER NOT NULL,
    PRIMARY KEY (kind, item_id)
);
CREATE TABLE IF NOT EXISTS study_recalls (      -- write-from-memory attempts
    id       INTEGER PRIMARY KEY,
    topic_id INTEGER NOT NULL REFERENCES topics(id) ON DELETE CASCADE,
    text     TEXT NOT NULL,
    at       TEXT NOT NULL
);
"""

COLUMNS = [
    ("cards", "note_id", "INTEGER REFERENCES study_notes(id) ON DELETE CASCADE"),
    ("cards", "ord", "INTEGER NOT NULL DEFAULT 0"),      # which cloze number, side or mask
    ("cards", "state", "TEXT NOT NULL DEFAULT 'new'"),   # new, learning, review, relearning
    ("cards", "due_at", "TEXT"),
    ("cards", "reps", "INTEGER NOT NULL DEFAULT 0"),
    ("cards", "lapses", "INTEGER NOT NULL DEFAULT 0"),
    ("cards", "suspended", "INTEGER NOT NULL DEFAULT 0"),
    ("cards", "flagged", "INTEGER NOT NULL DEFAULT 0"),
    ("cards", "buried_until", "TEXT"),
    ("study_sessions", "course_id", "INTEGER REFERENCES courses(id) ON DELETE CASCADE"),
    ("study_sessions", "exam_id", "INTEGER REFERENCES exams(id) ON DELETE CASCADE"),
    ("study_sessions", "kind", "TEXT"),                  # assignment, exam, topic, cards, custom
    ("study_sessions", "title", "TEXT"),
    ("study_sessions", "source", "TEXT NOT NULL DEFAULT 'manual'"),  # auto blocks can be re-planned
    ("study_sessions", "locked", "INTEGER NOT NULL DEFAULT 0"),
    ("study_sessions", "why", "TEXT"),
]


def ensure(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    for table, column, ctype in COLUMNS:
        if column not in {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ctype}")
    conn.executescript("CREATE INDEX IF NOT EXISTS cards_note ON cards(note_id);"
                       "CREATE INDEX IF NOT EXISTS cards_due ON cards(due_at);")
    adopt_loose_cards(conn)
    conn.commit()


def adopt_loose_cards(conn: sqlite3.Connection) -> None:
    """Give a note to cards made before notes existed (or added straight to the table)."""
    rows = conn.execute("SELECT k.id, k.front, k.back, k.topic_id, k.fsrs_state, t.course_id, "
                        "json_extract(k.fsrs_state, '$.due') AS due FROM cards k "
                        "LEFT JOIN topics t ON t.id = k.topic_id WHERE k.note_id IS NULL").fetchall()
    for r in rows:
        nid = conn.execute("INSERT INTO study_notes(kind, course_id, topic_id, front, back, created_at, updated_at) "
                           "VALUES ('basic', ?, ?, ?, ?, datetime('now', 'localtime'), datetime('now', 'localtime'))",
                           (r["course_id"], r["topic_id"], r["front"], r["back"])).lastrowid
        conn.execute("UPDATE cards SET note_id = ?, due_at = ? WHERE id = ?", (nid, r["due"], r["id"]))
