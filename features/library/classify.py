"""Work out which course a file belongs to, with a reason the user can check. No AI: course codes, course
names, syllabus topics, wording shared with material already filed, and past corrections."""
from __future__ import annotations

import json
import math
import re
import sqlite3
from collections import Counter

GENERAL = "General"   # home for anything that isn't course material (or isn't sorted yet)
STOP = set("""the and for are with this that from have not you your was were can will all any one two into than then
them they their its our has had but use using used each which when where what who how why also more most other some such
page lecture notes note chapter week homework slides slide final copy draft new version introduction course""".split())


def words(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-z][a-z0-9]{2,}", text.lower()) if w not in STOP]


def code_pattern(code: str) -> re.Pattern | None:
    m = re.match(r"\s*([A-Za-z]{2,4})\s*-?\s*(\d{3})", code or "")
    return re.compile(rf"(?<![A-Za-z]){m[1]}[\s_\-]*{m[2]}(?!\d)", re.I) if m else None


def suggest(conn: sqlite3.Connection, hint: str, text: str = "") -> dict:
    """`hint` is the file name with its folders (or a web page's title and site); `text` is its opening text.

    Returns {course_id, course, state: sure|guess|unsorted, reason, suggestions}.
    """
    courses = conn.execute("SELECT id, name, code FROM courses WHERE name != ?", (GENERAL,)).fetchall()
    if not courses:
        return {"course_id": None, "course": GENERAL, "state": "unsorted", "reason": "no courses yet", "suggestions": []}
    head = text[:4000]
    hint_words, text_words = set(words(re.sub(r"[_\-./\\]+", " ", hint))), Counter(words(text[:20000]))
    scores, reasons = {}, {}

    def add(cid, pts, why):
        scores[cid] = scores.get(cid, 0) + pts
        reasons.setdefault(cid, []).append((pts, why))

    df: Counter = Counter()
    profiles = {}
    for c in courses:
        rows = conn.execute("SELECT c.text FROM chunks c JOIN items i ON i.id = c.item_id WHERE i.course_id = ? "
                            "ORDER BY c.id DESC LIMIT 300", (c["id"],)).fetchall()
        profiles[c["id"]] = Counter(w for r in rows for w in words(r["text"]))
        df.update(profiles[c["id"]].keys())
    for c in courses:
        cid, pat = c["id"], code_pattern(c["code"] or c["name"])
        if pat:
            if pat.search(hint):
                add(cid, 6, f"“{pat.search(hint).group(0)}” is in the name")
            elif pat.search(head):
                add(cid, 3.5, f"mentions {pat.search(head).group(0)}")
        name = re.sub(r"^[A-Z]{2,4}\s*\d{3}\s*", "", c["name"])
        name_words = set(words(name))
        if name and name.lower() in f"{hint} {head}".lower():
            add(cid, 3.5, f"mentions “{name}”")
        elif name_words & hint_words:
            add(cid, 1.5 * len(name_words & hint_words), "name matches the course title")
        topics = [t["name"] for t in conn.execute("SELECT name FROM topics WHERE course_id = ?", (cid,))
                  if len(t["name"]) > 4 and t["name"].lower() in f"{hint} {text[:20000]}".lower()]
        if topics:
            add(cid, min(3, 1.5 * len(topics)), f"covers “{topics[0]}”")
        prof = profiles[cid]
        if text_words and prof:
            idf = lambda w: math.log(1 + len(courses) / df[w]) if df[w] else 0
            dot = sum(math.sqrt(n * prof[w]) * idf(w) ** 2 for w, n in text_words.items() if w in prof)
            na = math.sqrt(sum(n * (idf(w) or math.log(1 + len(courses))) ** 2 for w, n in text_words.items()))
            nb = math.sqrt(sum(n * idf(w) ** 2 for w, n in prof.items()))
            sim = dot / (na * nb) if na and nb else 0
            if sim > 0.12:
                add(cid, min(3, sim * 5), "reads like material already in this course")
    if hint_words:
        marks = ",".join("?" * len(hint_words))
        learned = conn.execute(f"SELECT token, course_id, n FROM lib_lessons WHERE token IN ({marks})",
                               list(hint_words)).fetchall()
        total = Counter()
        for r in learned:
            total[r["token"]] += r["n"]
        per = Counter()
        for r in learned:
            per[r["course_id"]] += 1.5 * r["n"] / total[r["token"]]
        for cid, pts in per.items():
            add(cid, min(5, pts), "you filed similar files here")
    ranked = sorted(scores.items(), key=lambda kv: -kv[1])
    names = {c["id"]: c["name"] for c in courses}
    out = [{"course_id": cid, "course": names[cid], "score": round(s, 1), "reason": max(reasons[cid])[1]}
           for cid, s in ranked if cid in names][:3]
    top = out[0]["score"] if out else 0
    margin = top - (out[1]["score"] if len(out) > 1 else 0)
    if top >= 3.4 and margin >= 1.2:
        state = "sure"
    elif top >= 1.4 and margin >= 0.4:
        state = "guess"
    else:
        return {"course_id": None, "course": GENERAL, "state": "unsorted", "reason": "no clear match", "suggestions": out}
    return {"course_id": out[0]["course_id"], "course": out[0]["course"], "state": state, "reason": out[0]["reason"],
            "suggestions": out}


def learn(conn: sqlite3.Connection, hint: str, course_id: int) -> None:
    """Remember a correction: the words in this file's name now point to this course."""
    for w in set(words(re.sub(r"[_\-./\\]+", " ", hint))):
        conn.execute("INSERT INTO lib_lessons(token, course_id) VALUES (?, ?) "
                     "ON CONFLICT(token, course_id) DO UPDATE SET n = n + 1", (w, course_id))


def dumps(s: dict) -> str:
    return json.dumps(s["suggestions"])
