"""Exam countdowns, readiness, and the prep steps the planner puts on the calendar."""
from __future__ import annotations

import math
import re
from datetime import datetime, timedelta

from study import topics as topics_mod
from study.util import code_of, deadline, link, now_local, number

ALL_TOPICS = re.compile(r"\b(everything|comprehensive|cumulative|all (topics|material|chapters))\b", re.I)
COMMON = {"and", "the", "for", "with", "from", "chapter", "chapters", "week", "weeks", "introduction", "basic", "basics"}


def _words(s: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9]+", s.lower()) if len(w) > 2 and w not in COMMON]


def _same(a: str, b: str) -> bool:
    """cache/caches, pipeline/pipelining: compare word stems roughly."""
    n = min(len(a), len(b), 6)
    return a == b or (n >= 4 and a[:n] == b[:n])


def match_topics(listed: str | None, course_topics: list) -> tuple[list[int], list[str]]:
    """Turn an exam's free-text topic list into topic ids, plus the phrases that match nothing."""
    if not listed or ALL_TOPICS.search(listed):
        return [t["id"] for t in course_topics], []
    ids, unmatched = [], []
    for phrase in re.split(r"[,;\n]", listed):
        phrase = phrase.strip()
        if not phrase:
            continue
        weeks = re.search(r"\bweeks?\s*(\d+)\s*(?:-|–|to|through)\s*(\d+)", phrase, re.I)
        if weeks:
            hit = [t["id"] for t in course_topics if t["week"] and int(weeks[1]) <= t["week"] <= int(weeks[2])]
        else:
            want = _words(phrase)
            hit = [t["id"] for t in course_topics if want and
                   all(any(_same(w, x) for x in _words(t["name"])) for w in want)]
        if hit:
            ids += [i for i in hit if i not in ids]
        else:
            unmatched.append(phrase)
    return ids, unmatched


def _row(conn, exam_id: int):
    r = conn.execute("SELECT e.*, co.name AS course, co.code FROM exams e JOIN courses co ON co.id = e.course_id "
                     "WHERE e.id = ?", (exam_id,)).fetchone()
    if not r:
        raise KeyError(f"exam {exam_id}")
    return r


def exam_topic_ids(conn, exam) -> tuple[list[int], list[str], bool]:
    chosen = [r["topic_id"] for r in conn.execute("SELECT topic_id FROM study_exam_topics WHERE exam_id = ?",
                                                  (exam["id"],))]
    if chosen:
        return chosen, [], True
    ts = conn.execute("SELECT id, name, week FROM topics WHERE course_id = ? ORDER BY week, id",
                      (exam["course_id"],)).fetchall()
    return *match_topics(exam["topics"], ts), False


def default_minutes(weight: float | None) -> int:
    """A 25% midterm gets about 5 hours of prep unless you set your own number."""
    return int(max(90, min(900, round((weight or 10) * 12 / 30) * 30)))


def describe(conn, exam, now: datetime, coverage: bool = False) -> dict:
    at = deadline(exam["exam_at"])
    ids, extra, chosen = exam_topic_ids(conn, exam)
    ts = topics_mod.topics(conn, ids=ids, when=max(at, now), coverage=coverage) if ids else []
    scores = [t["ready"] for t in ts if t["ready"] is not None]
    est = conn.execute("SELECT minutes FROM study_estimates WHERE kind = 'exam' AND item_id = ?", (exam["id"],)).fetchone()
    done = conn.execute("SELECT COALESCE(SUM((julianday(planned_end) - julianday(planned_start)) * 1440), 0) "
                        "FROM study_sessions WHERE exam_id = ? AND completed = 1", (exam["id"],)).fetchone()[0]
    booked = conn.execute("SELECT COALESCE(SUM((julianday(planned_end) - julianday(planned_start)) * 1440), 0) "
                          "FROM study_sessions WHERE exam_id = ? AND completed = 0", (exam["id"],)).fetchone()[0]
    return {"id": exam["id"], "title": exam["title"], "course_id": exam["course_id"], "course": exam["course"],
            "code": code_of(exam), "at": exam["exam_at"], "weight": exam["weight"], "location": exam["location"],
            "days_left": (at.date() - now.date()).days, "topics": ts, "other_topics": extra, "chosen": chosen,
            # Topics with no evidence count as 0 so the number is not flattering.
            "ready": round(sum(scores) / len(ts)) if scores else None, "unrated": len(ts) - len(scores),
            "minutes": est["minutes"] if est else default_minutes(exam["weight"]), "own_estimate": bool(est),
            "done_min": round(done), "booked_min": round(booked)}


def upcoming(conn, now: datetime | None = None, coverage: bool = False) -> list[dict]:
    now = now or now_local()
    rows = conn.execute("SELECT e.*, co.name AS course, co.code FROM exams e JOIN courses co ON co.id = e.course_id "
                        "WHERE e.exam_at >= ? AND e.score IS NULL ORDER BY e.exam_at", (now.date().isoformat(),)).fetchall()
    return [describe(conn, r, now, coverage) for r in rows if deadline(r["exam_at"]) >= now]


def save(conn, exam_id: int, data: dict) -> dict:
    """Set which topics the exam covers (empty list = work it out) and how long you want to prepare."""
    exam = _row(conn, exam_id)
    if "topic_ids" in data:
        ids = {link(conn, "topics", i, "topic") for i in data["topic_ids"] or []}
        for i in ids:
            if conn.execute("SELECT course_id FROM topics WHERE id = ?", (i,)).fetchone()[0] != exam["course_id"]:
                raise ValueError("that topic belongs to another course")
        conn.execute("DELETE FROM study_exam_topics WHERE exam_id = ?", (exam_id,))
        conn.executemany("INSERT INTO study_exam_topics VALUES (?, ?)", [(exam_id, i) for i in ids])
    if "minutes" in data:
        set_estimate(conn, "exam", exam_id, data["minutes"])
    conn.commit()
    return describe(conn, exam, now_local(), coverage=True)


def set_estimate(conn, kind: str, item_id: int, minutes) -> None:
    conn.execute("DELETE FROM study_estimates WHERE kind = ? AND item_id = ?", (kind, item_id))
    if minutes not in (None, "", 0):
        conn.execute("INSERT INTO study_estimates VALUES (?, ?, ?)",
                     (kind, item_id, int(number(minutes, "minutes", 5, 6000))))


def prep_window(weight: float | None) -> int:
    """How many days before the exam to begin: 3 for a small quiz, up to three weeks for a big final."""
    return max(3, min(21, round((weight or 10) / 2.5) + 3))


def prep_steps(conn, exam: dict, block: int) -> list[dict]:
    """Ordered prep work: weak topics first, a spaced second pass, then mixed practice near the end.

    Each step has minutes and a day range (first, last) counted in days before the exam.
    """
    window = prep_window(exam["weight"])
    names = [(t["id"], t["name"], 1 - (t["ready"] if t["ready"] is not None else 30) / 100) for t in exam["topics"]]
    names += [(None, p, 0.7) for p in exam["other_topics"]]
    names = names or [(None, "All course material", 0.7)]
    total = exam["minutes"]
    practice = min(max(block, total * 0.25), total)
    # A topic that is already strong still gets a short look.
    need = [max(0.15, n) for _, _, n in names]
    first_total = (total - practice) * 0.7
    steps = []
    for (tid, name, _), n in sorted(zip(names, need), key=lambda x: -x[1]):
        steps.append({"topic_id": tid, "title": f"Review {name}", "minutes": first_total * n / sum(need),
                      "first": window, "last": max(1, math.ceil(window * 0.35))})
    weak = sorted(zip(names, need), key=lambda x: -x[1])[: max(1, math.ceil(len(names) / 2))]
    for (tid, name, _), n in weak:
        steps.append({"topic_id": tid, "title": f"Second pass: {name}", "minutes": (total - practice) * 0.3 / len(weak),
                      "first": max(2, math.ceil(window * 0.4)), "last": 1})
    steps.append({"topic_id": None, "title": "Practice exam, then fix mistakes", "minutes": practice,
                  "first": max(2, math.ceil(window * 0.3)), "last": 0})
    return _whole_blocks(steps, block)


def _whole_blocks(steps: list[dict], block: int) -> list[dict]:
    """Steps too short to be worth a sitting are combined with the next one in the same phase."""
    out: list[dict] = []
    for s in steps:
        prev = out[-1] if out else None
        if prev and prev["minutes"] < min(25, block) and (prev["first"], prev["last"]) == (s["first"], s["last"]):
            prev["title"] += ", " + re.sub(r"^(Review|Second pass:) ", "", s["title"])
            prev["minutes"] += s["minutes"]
            prev["topic_id"] = None
        else:
            out.append(dict(s))
    for s in out:
        s["minutes"] = max(15, round(s["minutes"] / 5) * 5)
    return out


def step_dates(exam_at: datetime, step: dict) -> tuple[datetime, datetime]:
    """(earliest start, latest end) for a step."""
    day = exam_at.replace(hour=0, minute=0)
    start = day - timedelta(days=step["first"])
    end = exam_at if step["last"] == 0 else day - timedelta(days=step["last"] - 1)
    return start, end
