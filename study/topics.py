"""Syllabus topics: confidence ratings, gaps, and how ready each one is.

A topic's readiness mixes whatever evidence exists: your own rating, how likely FSRS thinks you are
to recall its cards, and how you did on its quiz questions.
"""
from __future__ import annotations

import re
import sqlite3
from datetime import datetime

from ask.search import keyword_search, snippet, terms
from study.cards import SELECT, recall, scheduler
from study.util import code_of, iso, link, now_local, number, text

LEVELS = {1: "Lost", 2: "Shaky", 3: "Okay", 4: "Solid", 5: "Could teach it"}
WEIGHTS = {"confidence": 0.3, "recall": 0.35, "quiz": 0.35}


def _passages(conn, name: str, course: str) -> list:
    hits = keyword_search(conn, name, course, 8)
    # Same relative cut as search, so one common word does not count as coverage.
    return [h for h in hits if h[1] >= hits[0][1] * 0.5] if hits else []


def quiz_accuracy(conn, topic_id: int, last: int = 12) -> tuple[float | None, int]:
    rows = conn.execute("SELECT correct FROM study_answers WHERE topic_id = ? AND correct IS NOT NULL "
                        "ORDER BY id DESC LIMIT ?", (topic_id, last)).fetchall()
    return (sum(r["correct"] for r in rows) / len(rows) if rows else None), len(rows)


def readiness(signals: dict) -> float | None:
    """0..1 from the signals that exist (None ones are left out and the rest re-weighted)."""
    have = {k: v for k, v in signals.items() if v is not None}
    if not have:
        return None
    return sum(WEIGHTS[k] * v for k, v in have.items()) / sum(WEIGHTS[k] for k in have)


def topics(conn: sqlite3.Connection, course_id: int | None = None, when: datetime | None = None,
           coverage: bool = True, ids: list[int] | None = None) -> list[dict]:
    """Every topic with its signals. `when` asks how likely recall is at that moment (an exam)."""
    when = when or now_local()
    where, args = "", []
    if course_id:
        where, args = " WHERE t.course_id = ?", [course_id]
    elif ids is not None:
        where, args = f" WHERE t.id IN ({','.join('?' * len(ids))})", list(ids)
    rows = conn.execute("SELECT t.id, t.name, t.week, t.course_id, co.name AS course, co.code FROM topics t "
                        f"JOIN courses co ON co.id = t.course_id{where} ORDER BY co.name, t.week IS NULL, t.week, t.id",
                        args).fetchall()
    sched, cards = scheduler(conn), {}
    for k in conn.execute(SELECT + " WHERE k.suspended = 0 AND n.topic_id IS NOT NULL"):
        cards.setdefault(k["note_topic"], []).append(recall(sched, k, when))
    rated = {r["topic_id"]: r for r in conn.execute(
        "SELECT topic_id, level, at FROM study_confidence WHERE id IN (SELECT MAX(id) FROM study_confidence GROUP BY topic_id)")}
    out = []
    for t in rows:
        mine, conf = cards.get(t["id"], []), rated.get(t["id"])
        acc, answered = quiz_accuracy(conn, t["id"])
        d = {"id": t["id"], "name": t["name"], "week": t["week"], "course_id": t["course_id"], "course": t["course"],
             "code": code_of(t), "confidence": conf["level"] if conf else None, "rated_at": conf["at"] if conf else None,
             "cards": len(mine), "recall": round(sum(mine) / len(mine), 3) if mine else None,
             "quiz": round(acc, 3) if acc is not None else None, "answered": answered}
        r = readiness({"confidence": (d["confidence"] - 1) / 4 if d["confidence"] else None,
                       "recall": d["recall"], "quiz": d["quiz"]})
        d["ready"] = round(r * 100) if r is not None else None
        if coverage:
            d["passages"] = len(_passages(conn, t["name"], t["course"]))
            d["level"] = "gap" if not d["passages"] else "thin" if d["passages"] < 2 else "good"
        flags = []
        if coverage and not d["passages"]:
            flags.append("no notes found")
        if d["confidence"] and d["confidence"] <= 2:
            flags.append("low confidence")
        if acc is not None and answered >= 3 and acc < 0.6:
            flags.append(f"{round(acc * 100)}% on quizzes")
        if (d["confidence"] or 0) >= 4 and acc is not None and answered >= 3 and acc < 0.7:
            flags.append("rated higher than your quiz results")
        d["flags"] = flags
        out.append(d)
    return out


def save_topic(conn, data: dict, topic_id: int | None = None) -> dict:
    f = {}
    if topic_id is None:
        f["course_id"] = link(conn, "courses", data.get("course_id"), "course")
        if not f["course_id"]:
            raise ValueError("choose a course")
    if topic_id is None or "name" in data:
        f["name"] = text(data.get("name"), "name", 200, required=True)
    if "week" in data:
        f["week"] = None if data["week"] in (None, "") else int(number(data["week"], "week", 0, 60))
    if topic_id is None:
        topic_id = conn.execute(f"INSERT INTO topics({', '.join(f)}) VALUES ({', '.join('?' * len(f))})",
                                list(f.values())).lastrowid
    elif f and not conn.execute(f"UPDATE topics SET {', '.join(k + ' = ?' for k in f)} WHERE id = ?",
                                [*f.values(), topic_id]).rowcount:
        raise KeyError(f"topic {topic_id}")
    conn.commit()
    return dict(conn.execute("SELECT * FROM topics WHERE id = ?", (topic_id,)).fetchone())


def bulk_add(conn, course_id, raw: str) -> dict:
    """One topic per line. 'Week 3: Pipelining' or '3. Pipelining' sets the week; repeats are skipped."""
    cid = link(conn, "courses", course_id, "course")
    if not cid:
        raise ValueError("choose a course")
    have = {r["name"].lower() for r in conn.execute("SELECT name FROM topics WHERE course_id = ?", (cid,))}
    added = 0
    for line in text(raw, "topics", 50_000, required=True).splitlines():
        m = re.match(r"\s*(?:week|wk)?\s*(\d{1,2})\s*[:.)\-–]\s*(.+)", line, re.I)
        week, name = (int(m[1]), m[2].strip()) if m else (None, line.strip(" -*•\t"))
        if name and name.lower() not in have:
            conn.execute("INSERT INTO topics(course_id, name, week) VALUES (?, ?, ?)", (cid, name[:200], week))
            have.add(name.lower())
            added += 1
    conn.commit()
    return {"added": added}


def delete_topic(conn, topic_id: int) -> dict:
    """Remove a topic. Its cards, questions and logged time stay, just without a topic."""
    conn.execute("UPDATE cards SET topic_id = NULL WHERE topic_id = ?", (topic_id,))
    conn.execute("DELETE FROM study_sessions WHERE topic_id = ? AND completed = 0", (topic_id,))
    conn.execute("UPDATE study_sessions SET title = COALESCE(title, (SELECT name FROM topics WHERE id = topic_id)), "
                 "topic_id = NULL WHERE topic_id = ?", (topic_id,))
    if not conn.execute("DELETE FROM topics WHERE id = ?", (topic_id,)).rowcount:
        conn.rollback()
        raise KeyError(f"topic {topic_id}")
    conn.commit()
    return {"deleted": True}


def rate(conn, topic_id: int, level, now: datetime | None = None) -> dict:
    level = int(number(level, "confidence", 1, 5))
    if not link(conn, "topics", topic_id, "topic"):
        raise KeyError(f"topic {topic_id}")
    conn.execute("INSERT INTO study_confidence(topic_id, level, at) VALUES (?, ?, ?)",
                 (topic_id, level, iso(now or now_local())))
    conn.commit()
    return {"topic_id": topic_id, "confidence": level}


def detail(conn, topic_id: int) -> dict:
    """One topic with its note passages, rating history and earlier write-from-memory attempts."""
    found = topics(conn, ids=[topic_id])
    if not found:
        raise KeyError(f"topic {topic_id}")
    t = found[0]
    hits = _passages(conn, t["name"], t["course"])[:5]
    items = {r["id"]: r["item_id"] for r in conn.execute(
        f"SELECT id, item_id FROM chunks WHERE id IN ({','.join('?' * len(hits))})", [h[0]["id"] for h in hits])}
    t["sources"] = [{"name": re.split(r"[\\/]", r["path"])[-1], "page": r["page"], "text": snippet(r["text"], terms(t["name"]), 700),
                     "url": f"/files/{items[r['id']]}#page={r['page'] or 1}"} for r, _ in hits]
    t["history"] = [dict(r) for r in conn.execute("SELECT level, at FROM study_confidence WHERE topic_id = ? ORDER BY id",
                                                  (topic_id,))]
    t["recalls"] = [dict(r) for r in conn.execute("SELECT id, text, at FROM study_recalls WHERE topic_id = ? "
                                                  "ORDER BY id DESC LIMIT 10", (topic_id,))]
    return t


def save_recall(conn, topic_id: int, body: str) -> dict:
    if not link(conn, "topics", topic_id, "topic"):
        raise KeyError(f"topic {topic_id}")
    conn.execute("INSERT INTO study_recalls(topic_id, text, at) VALUES (?, ?, ?)",
                 (topic_id, text(body, "text", 50_000, required=True), iso(now_local())))
    conn.commit()
    return detail(conn, topic_id)
