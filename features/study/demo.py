"""Sample study data for `serve --demo`."""
from __future__ import annotations

import random
from datetime import timedelta

from study import cards, planner, quiz, schema, topics
from study.util import iso

EXTRA_CARDS = [
    ("cloze", "Pipelining", "The five classic stages are {{c1::IF}}, {{c2::ID}}, {{c3::EX}}, {{c4::MEM}} and {{c5::WB}}.", ""),
    ("basic", "Nodal analysis", "What is a **supernode**?", "Two non-reference nodes joined by a voltage source, treated as one node for KCL."),
    ("basic", "Thevenin equivalents", "Load for maximum power transfer?", "$R_L = R_{th}$"),
    ("reversed", "Caches", "Temporal locality", "Recently used data is likely to be used again soon"),
    ("basic", "Greedy interval scheduling", "Which greedy rule is optimal for interval scheduling?", "Earliest finish time first"),
]
QUESTIONS = """What does a load-use hazard need even with full forwarding?
A) Nothing
*B) One stall cycle
C) Two stall cycles
D) A pipeline flush
E: The loaded value only exists after MEM, one cycle too late for the next EX.

A 5 V source feeds a 10k resistor in series with a 10k resistor. What is the Thevenin resistance across the second one?
= 5k ± 1%
E: Short the source: 10k in parallel with 10k.

Dijkstra's algorithm works with negative edge weights.
= false
E: A settled vertex could later get a shorter path.

Hit time 1 ns, miss rate 5%, miss penalty 100 ns. What is the AMAT?
= 6 ns ± 1%"""
QUESTION_TOPICS = ["Data hazards and forwarding", "Thevenin equivalents", "Dijkstra shortest paths", "Average memory access time"]


def seed(ctx) -> None:
    conn, now, rng = ctx.conn, ctx.now, random.Random(4)
    schema.adopt_loose_cards(conn)
    tid = {r["name"]: r["id"] for r in conn.execute("SELECT id, name FROM topics")}
    for kind, topic, front, back in EXTRA_CARDS:
        cards.save_note(conn, ctx.cfg, {"kind": kind, "topic_id": tid[topic], "front": front, "back": back}, now=now)
    # A few weeks of history: some cards reviewed, some time logged.
    ids = [r["id"] for r in conn.execute("SELECT id FROM cards ORDER BY id LIMIT 9")]
    for cid in ids[6:]:
        for day in (9, 8, 5):
            cards.review(conn, cid, rng.choice([3, 3, 4]), rng.randint(4, 15), now=now - timedelta(days=day))
    courses = {r["code"]: r["id"] for r in conn.execute("SELECT id, code FROM courses WHERE code IN ('CSE 341', 'MTH 306', 'EE 202', 'CSE 331')")}
    for back in range(1, 45):
        if rng.random() < 0.25 and back > 4:
            continue
        for code in rng.sample(sorted(courses), rng.choice([1, 2, 2])):
            minutes = rng.choice([25, 25, 50, 50, 75])
            start = (now - timedelta(days=back)).replace(hour=rng.choice([15, 16, 19, 20]), minute=0)
            conn.execute("INSERT INTO study_focus(course_id, planned_min, started_at, ended_at, minutes) VALUES (?, ?, ?, ?, ?)",
                         (courses[code], minutes, iso(start), iso(start + timedelta(minutes=minutes)), minutes))
    for name, level in (("Pipelining", 4), ("Data hazards and forwarding", 2), ("Caches", 3), ("Nodal analysis", 4),
                        ("Mesh analysis", 2), ("Separable equations", 5), ("Dijkstra shortest paths", 3)):
        topics.rate(conn, tid[name], level, now - timedelta(days=2))
    quiz.import_questions(conn, {"text": QUESTIONS})
    rows = conn.execute("SELECT id FROM study_questions ORDER BY id").fetchall()
    for r, name in zip(rows, QUESTION_TOPICS):
        quiz.save_question(conn, {"topic_id": tid[name]}, r["id"])
    quiz.save_mistake(conn, {"topic_id": tid["Nodal analysis"], "source": "homework", "cause": "setup",
                             "prompt": "HW 3 #2: node equation at B had the wrong sign on the 2 mA source",
                             "mine": "Added the source current", "correct": "Current entering the node is subtracted",
                             "fix": "Draw an arrow on every branch before writing KCL"})
    quiz.save_mistake(conn, {"topic_id": tid["Average memory access time"], "source": "exam", "cause": "forgot",
                             "prompt": "Midterm 1 Q4: left the hit time out of AMAT", "correct": "hit time + miss rate x miss penalty"})
    planner.replan(conn, now)
