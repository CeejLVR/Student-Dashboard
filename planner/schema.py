"""Tables for the planning package. All names start with plan_ so they cannot clash with other features."""
from __future__ import annotations

import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS plan_goals (
    id INTEGER PRIMARY KEY, title TEXT NOT NULL, why TEXT, area TEXT,
    metric     TEXT NOT NULL DEFAULT 'milestones',  -- milestones, number, tasks
    start_val REAL, current_val REAL, target_val REAL, unit TEXT,
    start_on TEXT, target_on TEXT,
    status     TEXT NOT NULL DEFAULT 'active',      -- active, done, dropped
    color TEXT, sort REAL NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL, closed_at TEXT
);
CREATE TABLE IF NOT EXISTS plan_milestones (
    id INTEGER PRIMARY KEY, goal_id INTEGER NOT NULL REFERENCES plan_goals(id) ON DELETE CASCADE,
    title TEXT NOT NULL, due_on TEXT, done_at TEXT, sort REAL NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS plan_projects (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL, description TEXT, color TEXT,
    course_id  INTEGER REFERENCES courses(id) ON DELETE SET NULL,
    goal_id    INTEGER REFERENCES plan_goals(id) ON DELETE SET NULL,
    status     TEXT NOT NULL DEFAULT 'active',      -- active, paused, done, archived
    due_on TEXT, sort REAL NOT NULL DEFAULT 0, created_at TEXT NOT NULL, closed_at TEXT
);
CREATE TABLE IF NOT EXISTS plan_tasks (
    id INTEGER PRIMARY KEY, title TEXT NOT NULL, notes TEXT,
    status     TEXT NOT NULL DEFAULT 'todo',        -- todo, doing, waiting, done
    priority   INTEGER NOT NULL DEFAULT 0,          -- 0 none, 1 low, 2 medium, 3 high
    due_at     TEXT,                                -- YYYY-MM-DD or YYYY-MM-DDTHH:MM, local time
    plan_on    TEXT,                                -- the day he intends to work on it
    est_min    INTEGER,
    tags       TEXT NOT NULL DEFAULT '[]',          -- JSON list
    recur      TEXT,                                -- JSON rule, see recur.py
    next_id    INTEGER,                             -- the repeat created when this one was completed
    parent_id  INTEGER REFERENCES plan_tasks(id) ON DELETE CASCADE,
    project_id INTEGER REFERENCES plan_projects(id) ON DELETE SET NULL,
    course_id  INTEGER REFERENCES courses(id) ON DELETE SET NULL,
    assignment_id INTEGER REFERENCES assignments(id) ON DELETE SET NULL,
    goal_id    INTEGER REFERENCES plan_goals(id) ON DELETE SET NULL,
    sort REAL NOT NULL DEFAULT 0, created_at TEXT NOT NULL, completed_at TEXT, deleted_at TEXT
);
CREATE INDEX IF NOT EXISTS plan_tasks_status ON plan_tasks(status, due_at);
CREATE INDEX IF NOT EXISTS plan_tasks_parent ON plan_tasks(parent_id);
CREATE INDEX IF NOT EXISTS plan_tasks_project ON plan_tasks(project_id);

CREATE TABLE IF NOT EXISTS plan_classes (           -- weekly class meetings
    id INTEGER PRIMARY KEY, course_id INTEGER REFERENCES courses(id) ON DELETE CASCADE,
    title TEXT, kind TEXT NOT NULL DEFAULT 'lecture',
    days TEXT NOT NULL,                             -- JSON list, 0 = Monday
    start_time TEXT NOT NULL, end_time TEXT NOT NULL,
    location TEXT, instructor TEXT, url TEXT, starts_on TEXT, ends_on TEXT
);
CREATE TABLE IF NOT EXISTS plan_class_skips (       -- one cancelled meeting
    class_id INTEGER NOT NULL REFERENCES plan_classes(id) ON DELETE CASCADE,
    day TEXT NOT NULL, note TEXT, PRIMARY KEY (class_id, day)
);
CREATE TABLE IF NOT EXISTS plan_breaks (            -- no classes from starts_on to ends_on
    id INTEGER PRIMARY KEY, title TEXT NOT NULL, starts_on TEXT NOT NULL, ends_on TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS plan_events (            -- personal events kept only in this app
    id INTEGER PRIMARY KEY, title TEXT NOT NULL, start_at TEXT NOT NULL, end_at TEXT NOT NULL,
    location TEXT, notes TEXT, color TEXT, recur TEXT, skips TEXT NOT NULL DEFAULT '[]'
);
CREATE TABLE IF NOT EXISTS plan_blocks (            -- time set aside for work
    id INTEGER PRIMARY KEY, title TEXT, start_at TEXT NOT NULL, end_at TEXT NOT NULL,
    task_id       INTEGER REFERENCES plan_tasks(id) ON DELETE CASCADE,
    assignment_id INTEGER REFERENCES assignments(id) ON DELETE CASCADE,
    done INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS plan_blocks_start ON plan_blocks(start_at);
CREATE TABLE IF NOT EXISTS plan_feeds (             -- read-only calendars from an .ics link or file
    id INTEGER PRIMARY KEY, name TEXT NOT NULL, url TEXT, color TEXT,
    enabled INTEGER NOT NULL DEFAULT 1, fetched_at TEXT, error TEXT
);
CREATE TABLE IF NOT EXISTS plan_feed_events (
    id INTEGER PRIMARY KEY, feed_id INTEGER NOT NULL REFERENCES plan_feeds(id) ON DELETE CASCADE,
    uid TEXT, title TEXT NOT NULL, start_at TEXT NOT NULL, end_at TEXT NOT NULL,
    location TEXT, notes TEXT, recur TEXT, skips TEXT NOT NULL DEFAULT '[]'
);
CREATE INDEX IF NOT EXISTS plan_feed_events_feed ON plan_feed_events(feed_id);

CREATE TABLE IF NOT EXISTS plan_habits (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL, emoji TEXT, color TEXT,
    cadence TEXT NOT NULL DEFAULT 'daily',          -- daily, days, weekly
    days    TEXT NOT NULL DEFAULT '[]',             -- for cadence 'days'
    per_week INTEGER,                               -- for cadence 'weekly'
    target INTEGER NOT NULL DEFAULT 1, unit TEXT,   -- count needed for the day to count
    goal_id INTEGER REFERENCES plan_goals(id) ON DELETE SET NULL,
    starts_on TEXT NOT NULL, archived_at TEXT, sort REAL NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS plan_habit_log (
    habit_id INTEGER NOT NULL REFERENCES plan_habits(id) ON DELETE CASCADE,
    day TEXT NOT NULL, count INTEGER NOT NULL DEFAULT 0,
    skipped INTEGER NOT NULL DEFAULT 0,             -- a rest or sick day: neither breaks nor extends a streak
    PRIMARY KEY (habit_id, day)
);
CREATE TABLE IF NOT EXISTS plan_reviews (
    week TEXT PRIMARY KEY,                          -- the Monday
    wins TEXT, stuck TEXT, change_next TEXT, focus TEXT NOT NULL DEFAULT '[]',
    energy INTEGER, stats TEXT, saved_at TEXT NOT NULL, finished_at TEXT
);
"""


def ensure(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
