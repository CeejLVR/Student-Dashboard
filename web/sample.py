"""Sample semester for `python cli.py serve --demo`: a few course PDFs plus made-up assignments,
exams, syllabus topics, study blocks, flashcards and cloud spend.

Dates are relative to today so the dashboard always looks current. This only ever writes to
the demo database (demo/data/studyhub.db), never to the real one.
"""
from __future__ import annotations

import json
import shutil
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

from common.db import connect, get_or_create_course
from common.features import seed_demo
from ingest.pipeline import ingest_folder
from tests.fixtures import LIBRARY, make_pdf

EXTRA_LIBRARY = {
    "EE 202 Circuit Analysis I": {
        "Lecture 04 - Nodal Analysis.pdf": [
            "Lecture 4: Nodal analysis\nPick a reference node (ground). Write Kirchhoff's current law at every "
            "other node, expressing each branch current with Ohm's law in terms of node voltages.",
            "Supernodes\nWhen a voltage source sits between two non-reference nodes, enclose both in a supernode. "
            "Write one KCL equation for the supernode plus the source's voltage constraint.",
        ],
        "Lecture 06 - Thevenin.pdf": [
            "Lecture 6: Thevenin and Norton equivalents\nAny linear two-terminal network equals a voltage source "
            "V_th in series with R_th. Find V_th as the open-circuit voltage and R_th with sources turned off.",
            "Maximum power transfer\nA load receives maximum power when R_load equals R_th. The power delivered "
            "is V_th squared over 4 R_th.",
        ],
    },
    "CSE 331 Algorithms and Complexity": {
        "Lecture 07 - Greedy.pdf": [
            "Lecture 7: Greedy algorithms\nInterval scheduling: sort by finish time and always take the "
            "compatible interval that finishes first. Prove optimality with an exchange argument.",
            "Exchange argument\nTake an optimal solution that differs from greedy. Swap one choice for the greedy "
            "choice and show the solution stays feasible and no worse.",
        ],
        "Lecture 09 - Dijkstra.pdf": [
            "Lecture 9: Shortest paths\nDijkstra's algorithm grows a set of settled vertices using a priority "
            "queue keyed by tentative distance. It needs non-negative edge weights. Runs in O(m log n).",
        ],
    },
}

COURSES = {
    "CSE 341 Computer Organization": ("CSE 341", "AI tools may explain concepts. No AI-written code or answers on "
                                                 "homework or labs. Cite any use."),
    "MTH 306 Differential Equations": ("MTH 306", "No AI tools on graded work."),
    "EE 202 Circuit Analysis I": ("EE 202", "AI allowed for studying. Disclose any use on submitted work."),
    "CSE 331 Algorithms and Complexity": ("CSE 331", "Collaboration and AI help allowed on understanding, not on "
                                                     "written proofs."),
}

# (course code, title, kind, due in days, hour, weight %, status, progress, score)
ASSIGNMENTS = [
    ("CSE 341", "Homework 1: ISA and performance", "homework", -20, 23, 5, "graded", 1, 95),
    ("CSE 341", "Homework 2: Caches and hazards", "homework", 2, 23, 5, "in_progress", 0.4, None),
    ("CSE 341", "Lab 3: 5-stage pipeline in Verilog", "lab", 6, 17, 10, "todo", 0.1, None),
    ("CSE 341", "Lab 2: Single-cycle datapath", "lab", -9, 17, 10, "graded", 1, 90),
    ("MTH 306", "Problem set 3: Separable equations", "homework", -6, 11, 4, "graded", 1, 96),
    ("MTH 306", "Problem set 4: Integrating factors", "homework", 1, 11, 4, "in_progress", 0.6, None),
    ("MTH 306", "Problem set 5: Second-order linear", "homework", 8, 11, 4, "todo", 0, None),
    ("EE 202", "HW 4: Nodal and mesh analysis", "homework", 0, 22, 6, "in_progress", 0.75, None),
    ("EE 202", "Lab 2: Thevenin measurement", "lab", 4, 14, 8, "todo", 0, None),
    ("EE 202", "HW 3: KCL, KVL and dividers", "homework", -7, 22, 6, "graded", 1, 78),
    ("CSE 331", "Project 1: Interval scheduling", "project", 9, 23, 15, "todo", 0, None),
    ("CSE 331", "Reading: KT chapter 4.4", "reading", 3, 9, 0, "todo", 0, None),
    ("CSE 331", "Homework 2: Greedy proofs", "homework", -3, 23, 8, "submitted", 1, None),
]

# (course code, title, in days, hour, weight %, score, location, topics)
EXAMS = [
    ("CSE 341", "Midterm 1", -12, 19, 20, 86, "Knox 109", "ISA, performance, single-cycle datapath"),
    ("CSE 341", "Midterm 2", 13, 19, 20, None, "Knox 109", "Pipelining, hazards, caches"),
    ("CSE 341", "Final exam", 45, 8, 30, None, "Alumni Arena", "Everything"),
    ("MTH 306", "Quiz 2", 5, 10, 5, None, "Math 250", "Linear first-order equations"),
    ("MTH 306", "Midterm", -10, 18, 25, 88, "NSC 225", "First-order equations"),
    ("MTH 306", "Final exam", 42, 11, 40, None, "TBA", "Everything"),
    ("EE 202", "Midterm 1", 10, 18, 25, None, "Davis 101", "Nodal, mesh, Thevenin"),
    ("EE 202", "Final exam", 44, 15, 35, None, "TBA", "Everything"),
    ("CSE 331", "Midterm", 16, 20, 25, None, "Norton 112", "Greedy, graphs, shortest paths"),
    ("CSE 331", "Final exam", 46, 8, 35, None, "TBA", "Everything"),
]

# (course code, week, topic). Topics with no matching notes show up as gaps.
TOPICS = [
    ("CSE 341", 3, "Pipelining"), ("CSE 341", 4, "Data hazards and forwarding"), ("CSE 341", 5, "Caches"),
    ("CSE 341", 6, "Average memory access time"), ("CSE 341", 7, "Virtual memory and TLBs"),
    ("MTH 306", 2, "Separable equations"), ("MTH 306", 3, "Integrating factors"),
    ("MTH 306", 5, "Second-order linear equations"), ("MTH 306", 7, "Laplace transforms"),
    ("EE 202", 4, "Nodal analysis"), ("EE 202", 5, "Mesh analysis"), ("EE 202", 6, "Thevenin equivalents"),
    ("CSE 331", 7, "Greedy interval scheduling"), ("CSE 331", 8, "Minimum spanning trees"),
    ("CSE 331", 9, "Dijkstra shortest paths"),
]

# (hour, minutes, topic or assignment title)
PLAN = [(9, 50, "HW 4: Nodal and mesh analysis"), (13, 40, "Data hazards and forwarding"),
        (15, 30, "Problem set 4: Integrating factors"), (19, 45, "Second-order linear equations")]

CARDS = [
    ("Data hazards and forwarding", "Which hazard still needs a stall even with forwarding?",
     "A load-use hazard: the loaded value is ready only after MEM, one cycle too late. (CSE 341 L03 p.2)"),
    ("Pipelining", "Ideal speedup of a k-stage pipeline?", "k, the number of stages. (CSE 341 L03 p.1)"),
    ("Average memory access time", "AMAT formula?", "hit time + miss rate x miss penalty. (CSE 341 L05 p.2)"),
    ("Caches", "What does a direct-mapped cache use to pick a line?", "The index bits of the address."),
    ("Integrating factors", "Integrating factor for y' + p(x)y = q(x)?", "mu(x) = exp(integral of p(x) dx)."),
    ("Separable equations", "What do you check after separating dy/dx = g(x)h(y)?",
     "Equilibrium solutions where h(y) = 0."),
    ("Thevenin equivalents", "How do you find R_th?", "Turn off independent sources and find the resistance "
                                                     "seen from the terminals."),
    ("Dijkstra shortest paths", "What does Dijkstra require of edge weights?", "They must be non-negative."),
]

# (days ago, job, provider, model, cost). Claude Code calls are covered by the plan, so cost 0.
CLOUD = [(-12, "handwriting", "claude_code", "claude-opus-5-5", 0), (-9, "syllabus", "claude_code", "claude-opus-5-5", 0),
         (-5, "handwriting", "claude_code", "claude-opus-5-5", 0), (-2, "summary", "api", "claude-opus-5-5", 0.37)]


def build_demo(cfg: dict, base: Path) -> sqlite3.Connection:
    """Write sample PDFs under base/library, ingest them into base/data, seed everything else."""
    shutil.rmtree(base, ignore_errors=True)
    lib = base / "library"
    for course, files in {**LIBRARY, **EXTRA_LIBRARY}.items():
        (lib / course).mkdir(parents=True, exist_ok=True)
        for name, pages in files.items():
            make_pdf(lib / course / name, pages)
    cfg["paths"]["data_dir"] = str(base / "data")
    cfg["ingest"]["stable_wait_s"] = 0
    # Demo: syllabus parsing uses a canned answer and calendar sync writes a local JSON file.
    cfg["demo"] = True
    cfg.setdefault("calendar", {})["backend"] = "mock"
    conn = connect(cfg["paths"]["data_dir"])
    ingest_folder(conn, cfg, lib, embedder=None)
    seed(conn, datetime.now().replace(second=0, microsecond=0))
    seed_demo(conn, cfg)  # sample data of the modules in features/
    make_pdf(base / "Sample syllabus - CSE 365.pdf", SYLLABUS_PAGES)  # try Tracker > Import syllabus with it
    return conn


def seed(conn: sqlite3.Connection, now: datetime) -> None:
    day = now.replace(hour=0, minute=0)
    at = lambda days, hour, minute=0: (day + timedelta(days=days, hours=hour, minutes=minute)).isoformat()
    ids = {}
    for name, (code, policy) in COURSES.items():
        cid = get_or_create_course(conn, name)
        conn.execute("UPDATE courses SET code = ?, term = 'Spring 2027', ai_policy = ? WHERE id = ?",
                     (code, policy, cid))
        ids[code] = cid
    a_ids = {}
    for code, title, kind, days, hour, weight, status, progress, score in ASSIGNMENTS:
        cur = conn.execute("INSERT INTO assignments(course_id, title, kind, due_at, weight, status, progress, score)"
                           " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                           (ids[code], title, kind, at(days, hour, 59 if hour >= 22 else 0), weight, status,
                            progress, score))
        a_ids[title] = cur.lastrowid
    for code, title, days, hour, weight, score, loc, topics in EXAMS:
        conn.execute("INSERT INTO exams(course_id, title, exam_at, weight, score, location, topics) "
                     "VALUES (?, ?, ?, ?, ?, ?, ?)", (ids[code], title, at(days, hour), weight, score, loc, topics))
    t_ids = {}
    for code, week, name in TOPICS:
        t_ids[name] = conn.execute("INSERT INTO topics(course_id, name, week) VALUES (?, ?, ?)",
                                   (ids[code], name, week)).lastrowid
    for n, (hour, minutes, what) in enumerate(PLAN):
        start = day + timedelta(hours=hour)
        conn.execute("INSERT INTO study_sessions(topic_id, assignment_id, planned_start, planned_end, completed) "
                     "VALUES (?, ?, ?, ?, ?)", (t_ids.get(what), a_ids.get(what), start.isoformat(),
                                                (start + timedelta(minutes=minutes)).isoformat(),
                                                int(start + timedelta(minutes=minutes) < now)))
    for n, (topic, front, back) in enumerate(CARDS):
        due = now - timedelta(hours=1) if n < 6 else now + timedelta(days=3)
        conn.execute("INSERT INTO cards(topic_id, front, back, fsrs_state) VALUES (?, ?, ?, ?)",
                     (t_ids[topic], front, back, json.dumps({"due": due.isoformat()})))
    for code, cats in CATEGORIES.items():
        conn.executemany("INSERT INTO grade_categories(course_id, name, weight) VALUES (?, ?, ?)",
                         [(ids[code], n, w) for n, w in cats])
    conn.execute("UPDATE courses SET ai_policy_level = 'limited' WHERE code IN ('CSE 341', 'EE 202', 'CSE 331')")
    conn.execute("UPDATE courses SET ai_policy_level = 'prohibited' WHERE code = 'MTH 306'")
    for days, job, provider, model, cost in CLOUD:
        when = now + timedelta(days=days)
        if when.month != now.month:  # keep the sample spend inside the current month
            when = now.replace(day=1, hour=9)
        conn.execute("INSERT INTO cloud_usage(at, job_type, model, provider, input_tokens, output_tokens, cost_usd) "
                     "VALUES (?, ?, ?, ?, ?, ?, ?)", (when.isoformat(sep=" "), job, model, provider, 42000, 3100, cost))
    conn.commit()


CATEGORIES = {
    "CSE 341": [("Homework", 10), ("Labs", 20), ("Midterms", 40), ("Final", 30)],
    "MTH 306": [("Problem sets", 12), ("Quizzes", 5), ("Midterm", 25), ("Final", 40)],
}

# A made-up syllabus for the demo's "Import syllabus" button, and the canned parse of it.
SYLLABUS_PAGES = [
    "CSE 365: Introduction to Computer Security. Spring 2027.\nGrading: Homework 30% (4 assignments), "
    "Labs 20%, Midterm 20%, Final exam 30%.\nHomework is due at 11:59 pm on the listed date.\n"
    "Generative AI: You may use AI tools to study and to explain concepts. You may not submit AI-generated "
    "code or text. Disclose any use in a short note.",
    "Schedule\nWeek 1 Threat models. Week 2 Memory safety, HW1 due. Week 3 Buffer overflows, Lab 1 due. "
    "Week 4 Web security, HW2 due. Week 6 Midterm (in class). Week 7 Cryptography basics, HW3 due. "
    "Week 9 Authentication, HW4 due. Final exam during finals week, location TBA.",
]


def demo_syllabus_runner(conn, cfg, job_type, prompt, *, schema=None, system=None, stdin_text=None, images=()):
    """Stands in for common.cloud.run in demo mode: returns a fixed parse of SYLLABUS_PAGES."""
    from common.cloud import CloudResult

    day = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    d = lambda n, h=None: ((day + timedelta(days=n, hours=h or 0, minutes=59 if h == 23 else 0)).isoformat(
        timespec="minutes") if h is not None else (day + timedelta(days=n)).date().isoformat())
    parsed = {
        "course": {"code": "CSE 365", "name": "Introduction to Computer Security", "term": "Spring 2027",
                   "ai_policy": "AI tools may be used to study and explain concepts. No AI-generated code or text "
                                "in submissions. Disclose any use in a short note.",
                   "ai_policy_level": "limited", "ai_policy_page": 1},
        "grade_categories": [{"name": "Homework", "weight": 30, "drop_lowest": 0, "page": 1},
                             {"name": "Labs", "weight": 20, "drop_lowest": 0, "page": 1},
                             {"name": "Midterm", "weight": 20, "drop_lowest": 0, "page": 1},
                             {"name": "Final", "weight": 30, "drop_lowest": 0, "page": 1}],
        "assignments": [
            {"title": "HW1: Memory safety", "kind": "homework", "category": "Homework", "due": d(7, 23),
             "weight": None, "description": None, "page": 2},
            {"title": "Lab 1: Buffer overflows", "kind": "lab", "category": "Labs", "due": d(14),
             "weight": None, "description": "Due date given without a time.", "page": 2},
            {"title": "HW2: Web security", "kind": "homework", "category": "Homework", "due": d(21, 23),
             "weight": None, "description": None, "page": 2},
            {"title": "HW3: Cryptography basics", "kind": "homework", "category": "Homework", "due": d(42, 23),
             "weight": None, "description": None, "page": 2},
            {"title": "HW4: Authentication", "kind": "homework", "category": "Homework", "due": d(56, 23),
             "weight": None, "description": None, "page": 2}],
        "exams": [{"title": "Midterm", "date": d(35, 14), "duration_min": 80, "weight": 20, "category": "Midterm",
                   "location": "In class", "topics": "Weeks 1-5", "page": 2},
                  {"title": "Final exam", "date": None, "duration_min": None, "weight": 30, "category": "Final",
                   "location": "TBA", "topics": "Everything", "page": 2}],
        "topics": [{"week": 1, "name": "Threat models", "page": 2}, {"week": 2, "name": "Memory safety", "page": 2},
                   {"week": 3, "name": "Buffer overflows", "page": 2}, {"week": 4, "name": "Web security", "page": 2},
                   {"week": 7, "name": "Cryptography basics", "page": 2},
                   {"week": 9, "name": "Authentication", "page": 2}],
        "warnings": ["The final exam date is not in the syllabus (\"finals week, location TBA\").",
                     "Only Lab 1 has a date; the other labs are not listed."],
    }
    return CloudResult(text="", provider="demo", model="canned demo answer", structured=parsed)
