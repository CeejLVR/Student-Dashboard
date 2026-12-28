"""Practice questions, quizzes and the mistake log.

A quiz keeps a snapshot of its questions, so editing or deleting a question never changes old results.
Answers stay on the server until you answer (practice) or hand the quiz in (exam mode).
"""
from __future__ import annotations

import json
import math
import random
import re
import sqlite3
from datetime import datetime

from study import cards as cards_mod
from study.util import code_of, course_and_topic, iso, link, now_local, number, one_of, text

KINDS = ("choice", "truefalse", "numeric", "short", "worked")
CAUSES = {"unsorted": "Not sorted yet", "concept": "Didn't understand it", "forgot": "Forgot a fact or formula",
          "setup": "Set the problem up wrong", "careless": "Careless slip", "misread": "Misread the question",
          "time": "Ran out of time"}
SOURCES = ("quiz", "exam", "homework", "lab", "card", "other")
FIXED_AFTER = 2  # right answers in a row that close a mistake


# ---------------------------------------------------------------- checking answers

PREFIX = {"f": 1e-15, "p": 1e-12, "n": 1e-9, "u": 1e-6, "µ": 1e-6, "μ": 1e-6, "m": 1e-3, "k": 1e3, "K": 1e3,
          "M": 1e6, "G": 1e9, "T": 1e12}
UNITS = {"V", "A", "W", "F", "H", "Hz", "s", "J", "C", "B", "b", "g", "N", "Pa", "S", "VA", "Wb", "ohm", "rad", "eV",
         "bps", "b/s", "B/s", "m", "V/s", "A/m", "m/s", "%", "dB", "K"}
NUMBER = re.compile(r"[-+]?(?:\d{1,3}(?:,\d{3})+|\d+)?(?:\.\d+)?(?:[eE][-+]?\d+)?")


def parse_quantity(s) -> tuple[float, str] | None:
    """'4.7k' -> (4700, ''), '10 mA' -> (0.01, 'A'), '3/4', '0x1F', '2^10', '1.5e-3 s'. None if not a number."""
    s = str(s or "").strip().replace("−", "-").replace("Ω", "ohm").replace("Ω", "ohm")
    s = re.sub(r"\bohms\b", "ohm", s, flags=re.I)
    if re.fullmatch(r"[-+]?0[xX][0-9a-fA-F_]+|[-+]?0[bB][01_]+", s):
        return float(int(s, 0)), ""
    m = re.match(r"([-+]?\d+(?:\.\d+)?)\s*(/|\^|\*\*)\s*([-+]?\d+(?:\.\d+)?)\s*(.*)$", s)
    if m:
        a, b = float(m[1]), float(m[3])
        try:
            value = a / b if m[2] == "/" else a ** b
        except (ZeroDivisionError, OverflowError):
            return None
        rest = m[4]
        if isinstance(value, complex):
            return None
    else:
        m = NUMBER.match(s)
        if not m or not re.search(r"\d", m[0]):
            return None
        value, rest = float(m[0].replace(",", "")), s[m.end():]
        sci = re.match(r"\s*(?:x|×|\*)\s*10\s*\^\s*([-+]?\d+)", rest)
        if sci:
            value, rest = value * 10 ** int(sci[1]), rest[sci.end():]
    unit = rest.strip()
    if unit in PREFIX:                       # a bare 'k' or 'm' is a multiplier
        return value * PREFIX[unit], ""
    if unit in UNITS or not unit:
        return value, unit
    if unit[0] in PREFIX and unit[1:].strip() in UNITS:
        return value * PREFIX[unit[0]], unit[1:].strip()
    if unit == "cm":
        return value / 100, "m"
    return value, unit


def numeric_ok(given, answer, tolerance_pct: float | None) -> bool:
    g, a = parse_quantity(given), parse_quantity(answer)
    if not g or not a or not math.isfinite(g[0]):
        return False
    if g[1] and a[1] and g[1] != a[1]:       # a missing unit is forgiven, a wrong one is not
        return False
    tol = (1.0 if tolerance_pct is None else tolerance_pct) / 100
    return math.isclose(g[0], a[0], rel_tol=max(tol, 1e-9), abs_tol=1e-12 if a[0] else max(tol, 1e-9))


def _plain(s: str) -> str:
    return re.sub(r"[^\w+\-*/^=<>]+", " ", str(s or "").lower()).strip()


def check(item: dict, given) -> bool | None:
    """True, False, or None when only you can judge it."""
    kind = item["kind"]
    if kind == "choice":
        picked = given if isinstance(given, list) else [given]
        return sorted(int(i) for i in picked if i is not None) == sorted(item["answer"])
    if kind == "truefalse":
        return str(given).lower() == item["answer"]
    if kind == "numeric":
        return numeric_ok(given, item["answer"], item.get("tolerance"))
    if kind == "short":
        return _plain(given) in [_plain(a) for a in item["answer"].split("|")]
    return None


# ---------------------------------------------------------------- question bank

def _fields(conn, data: dict) -> dict:
    kind = one_of(data.get("kind"), "question type", KINDS)
    course, topic = course_and_topic(conn, data)
    f = {"kind": kind, "course_id": course, "topic_id": topic, "prompt": text(data.get("prompt"), "question", required=True),
         "choices": None, "answer": None, "tolerance": None, "explanation": text(data.get("explanation"), "explanation")}
    answer = data.get("answer")
    if kind == "choice":
        raw = data.get("choices") or []
        if not isinstance(raw, list):
            raise ValueError("choices must be a list")
        keep = [(i, text(c, "choice", 2000)) for i, c in enumerate(raw) if str(c or "").strip()]
        right = {int(i) for i in (answer if isinstance(answer, list) else [answer]) if i is not None}
        f["choices"] = json.dumps([c for _, c in keep])
        picked = [n for n, (i, _) in enumerate(keep) if i in right]
        if len(keep) < 2 or not picked:
            raise ValueError("give at least two choices and mark the right one")
        f["answer"] = json.dumps(picked)
    elif kind == "truefalse":
        f["answer"] = one_of(str(answer).lower(), "answer", ("true", "false"))
    else:
        f["answer"] = text(answer, "answer", required=True)
        if kind == "numeric":
            if parse_quantity(f["answer"]) is None:
                raise ValueError("the answer must start with a number, like 4.7k or 10 mA")
            f["tolerance"] = number(data.get("tolerance"), "tolerance", 0, 100, 1.0)
    return f


def save_question(conn, data: dict, question_id: int | None = None, commit: bool = True) -> dict:
    if question_id is not None:
        old = _question(conn, question_id)
        data = {**old, **data}
    f = _fields(conn, data)
    if question_id is None:
        f["created_at"] = iso(now_local())
        question_id = conn.execute(f"INSERT INTO study_questions({', '.join(f)}) VALUES ({', '.join('?' * len(f))})",
                                   list(f.values())).lastrowid
    else:
        conn.execute(f"UPDATE study_questions SET {', '.join(k + ' = ?' for k in f)} WHERE id = ?",
                     [*f.values(), question_id])
    if commit:
        conn.commit()
    return _question(conn, question_id)


def delete_question(conn, question_id: int) -> dict:
    _question(conn, question_id)
    conn.execute("DELETE FROM study_questions WHERE id = ?", (question_id,))
    conn.commit()
    return {"deleted": True}


Q_SELECT = """SELECT q.*, t.name AS topic, co.name AS course, co.code,
                (SELECT COUNT(*) FROM study_answers a WHERE a.question_id = q.id AND a.correct IS NOT NULL) AS tries,
                (SELECT COALESCE(SUM(a.correct), 0) FROM study_answers a WHERE a.question_id = q.id) AS hits,
                (SELECT MAX(a.at) FROM study_answers a WHERE a.question_id = q.id) AS last_at,
                EXISTS(SELECT 1 FROM study_mistakes m WHERE m.question_id = q.id AND m.status = 'open') AS open_mistake
              FROM study_questions q LEFT JOIN topics t ON t.id = q.topic_id
              LEFT JOIN courses co ON co.id = q.course_id"""


def _as_question(r: sqlite3.Row) -> dict:
    d = dict(r)
    d["code"] = code_of(r)
    if d["kind"] == "choice":
        d["choices"], d["answer"] = json.loads(d["choices"]), json.loads(d["answer"])
    return d


def _question(conn, question_id: int) -> dict:
    r = conn.execute(Q_SELECT + " WHERE q.id = ?", (question_id,)).fetchone()
    if not r:
        raise KeyError(f"question {question_id}")
    return _as_question(r)


def questions(conn, f: dict) -> list[dict]:
    where, args = " WHERE 1=1", []
    for key in ("course_id", "topic_id"):
        if f.get(key) not in (None, ""):
            where += f" AND q.{key} = ?"
            args.append(int(f[key]))
    if f.get("q"):
        where += " AND instr(lower(q.prompt), lower(?))"
        args.append(f["q"])
    return [_as_question(r) for r in conn.execute(Q_SELECT + where + " ORDER BY q.id DESC LIMIT 500", args)]


def import_questions(conn, data: dict) -> dict:
    """Paste many questions, separated by blank lines:

        What does a load-use hazard need?          The answer to ...?
        A) nothing                                 = 4.7k ± 5%        (numeric; = true, = words also work)
        *B) one stall                              E: why
        E: the value arrives after MEM
    """
    base = {"course_id": data.get("course_id"), "topic_id": data.get("topic_id")}
    added, problems = 0, []
    blocks = [b for b in re.split(r"\n\s*\n", text(data.get("text"), "text", 500_000, required=True).replace("\r", "")) if b.strip()]
    for n, block in enumerate(blocks, 1):
        prompt, choices, right, answer, why = [], [], [], None, []
        for line in block.splitlines():
            c = re.match(r"\s*(\*?)\s*([A-Ha-h])[).]\s+(.+)", line)
            if c:
                if c[1]:
                    right.append(len(choices))
                choices.append(c[3])
            elif re.match(r"\s*=\s*\S", line):
                answer = line.split("=", 1)[1].strip()
            elif re.match(r"\s*E\s*:", line):
                why.append(line.split(":", 1)[1].strip())
            elif why:
                why.append(line)
            else:
                prompt.append(re.sub(r"^\s*(Q\s*\d*\s*[:.]|\d+[.)])\s+", "", line))
        q = {**base, "prompt": "\n".join(prompt), "explanation": "\n".join(why)}
        if choices:
            q.update(kind="choice", choices=choices, answer=right)
        elif answer and answer.lower() in ("true", "false"):
            q.update(kind="truefalse", answer=answer.lower())
        elif answer:
            tol = re.search(r"\s*(?:±|\+/-)\s*([\d.]+)\s*%\s*$", answer)
            bare = answer[: tol.start()] if tol else answer
            quantity = parse_quantity(bare)
            known = quantity and (not quantity[1] or quantity[1] in UNITS)
            q.update(kind="numeric" if known else "short", answer=bare, tolerance=tol[1] if tol else None)
        else:
            q["kind"] = "choice"
            problems.append(f"Question {n}: no answer found")
            continue
        try:
            save_question(conn, q, commit=False)
            added += 1
        except ValueError as e:
            problems.append(f"Question {n}: {e}")
    conn.commit()
    return {"added": added, "problems": problems}


# ---------------------------------------------------------------- quizzes

def _item(q: dict, rng: random.Random) -> dict:
    d = {k: q.get(k) for k in ("kind", "prompt", "choices", "answer", "tolerance", "explanation", "topic_id",
                               "topic", "course_id", "course", "code", "image", "masks", "ord")}
    d["question_id"], d["card_id"] = q.get("id"), q.get("card_id")
    if d["kind"] == "choice":
        order = list(range(len(d["choices"])))
        rng.shuffle(order)
        d["choices"] = [q["choices"][i] for i in order]
        d["answer"] = [n for n, i in enumerate(order) if i in q["answer"]]
    return d


def _from_cards(conn, where: str, args: list, rng: random.Random) -> list[dict]:
    """Quiz items made from flashcards: four choices when there are enough similar answers, else recall."""
    rows = conn.execute(cards_mod.SELECT + " WHERE k.suspended = 0" + where, args).fetchall()
    # Wrong choices come from other answers in the same course, same topic first.
    pool = conn.execute(cards_mod.SELECT + " WHERE n.kind = 'basic'").fetchall()
    out = []
    for r in rows:
        base = {"prompt": r["front"], "topic_id": r["note_topic"], "topic": r["topic"], "course_id": r["course_id"],
                "course": r["course"], "code": code_of(r), "card_id": r["id"], "explanation": ""}
        others = [p for p in pool if p["course_id"] == r["course_id"] and p["back"].strip().lower() != r["back"].strip().lower()
                  and len(p["back"]) <= 160]
        rng.shuffle(others)
        others.sort(key=lambda p: p["note_topic"] != r["note_topic"])
        wrong = list(dict.fromkeys(p["back"] for p in others))[:3]
        if r["kind"] == "basic" and len(r["back"]) <= 160 and len(wrong) == 3:
            out.append({**base, "kind": "choice", "choices": [r["back"], *wrong], "answer": [0]})
        else:
            out.append({**base, "kind": "worked", "answer": r["back"], "image": r["image"], "ord": r["ord"],
                        "masks": json.loads(r["masks"]) if r["masks"] else None})
    return out


def build(conn, data: dict, seed: int | None = None) -> dict:
    """Start a quiz. Unseen and often-missed questions come first; the order is then shuffled."""
    rng = random.Random(seed)
    mode = one_of(data.get("mode") or "practice", "mode", ("practice", "exam"))
    source = one_of(data.get("source") or "both", "source", ("questions", "cards", "both", "mistakes"))
    count = int(number(data.get("count"), "number of questions", 1, 100, 10))
    minutes = number(data.get("minutes"), "minutes", 1, 600, 0) if mode == "exam" else 0
    course = link(conn, "courses", data.get("course_id"), "course")
    topics = [t for t in (link(conn, "topics", t, "topic") for t in data.get("topic_ids") or []) if t]
    where, args = "", []
    if course:
        where, args = " AND {}.course_id = ?", [course]
    if topics:
        where += f" AND {{}}.topic_id IN ({','.join('?' * len(topics))})"
        args = [*args, *topics]
    picked: list[dict] = []
    if source != "cards":
        rows = [_as_question(r) for r in conn.execute(Q_SELECT + " WHERE 1=1" + where.replace("{}", "q"), args)]
        if source == "mistakes":
            rows = [q for q in rows if q["open_mistake"]]
        rng.shuffle(rows)
        rows.sort(key=lambda q: (q["hits"] + 0.5) / (q["tries"] + 1) if q["tries"] else 0.4)
        picked = rows[:count]
    if source in ("cards", "both") and len(picked) < count:
        more = _from_cards(conn, where.replace("{}", "n"), args, rng)
        rng.shuffle(more)
        picked += more[: count - len(picked)]
    if not picked:
        raise ValueError("No open mistakes with a question to retry here." if source == "mistakes" else
                         "Nothing to ask yet. Add a few questions or flashcards for this choice first.")
    rng.shuffle(picked)
    items = [_item(q, rng) for q in picked]
    name = conn.execute("SELECT name, code, name AS course FROM courses WHERE id = ?", (course,)).fetchone() if course else None
    title = text(data.get("title"), "title", 120) or " ".join(filter(None, [
        code_of(name) if name else "Mixed", {"mistakes": "mistake retry"}.get(source, "timed exam" if mode == "exam" else "practice")]))
    qid = conn.execute("INSERT INTO study_quizzes(title, course_id, config, items, started_at) VALUES (?, ?, ?, ?, ?)",
                       (title, course, json.dumps({"mode": mode, "source": source, "minutes": minutes}),
                        json.dumps(items), iso(now_local()))).lastrowid
    conn.commit()
    return get_quiz(conn, qid)


def _quiz_row(conn, quiz_id: int):
    r = conn.execute("SELECT * FROM study_quizzes WHERE id = ?", (quiz_id,)).fetchone()
    if not r:
        raise KeyError(f"quiz {quiz_id}")
    return r


def get_quiz(conn, quiz_id: int) -> dict:
    r = _quiz_row(conn, quiz_id)
    cfg, items = json.loads(r["config"]), json.loads(r["items"])
    given = {a["pos"]: a for a in conn.execute("SELECT * FROM study_answers WHERE quiz_id = ?", (quiz_id,))}
    out = []
    for pos, it in enumerate(items):
        a = given.get(pos)
        show = r["finished_at"] or (a and cfg["mode"] == "practice")
        d = {k: v for k, v in it.items() if show or k not in ("answer", "explanation", "tolerance", "masks")}
        if it["kind"] == "choice":
            d["multi"] = len(it["answer"]) > 1
        if it.get("masks") and not show:     # the boxes are needed to draw the question, their labels are not
            d["masks"] = [{k: m[k] for k in ("x", "y", "w", "h")} for m in it["masks"]]
        d["given"] = json.loads(a["given"]) if a else None
        d["answered"] = a is not None
        d["correct"] = (None if a is None or a["correct"] is None else bool(a["correct"])) if show else None
        out.append(d)
    return {"id": r["id"], "title": r["title"], "course_id": r["course_id"], **cfg, "started_at": r["started_at"],
            "finished_at": r["finished_at"], "score": r["score"], "items": out}


def answer(conn, quiz_id: int, data: dict) -> dict:
    """Record an answer, or (with `correct`) your own verdict on one that was already given."""
    r = _quiz_row(conn, quiz_id)
    mode, items = json.loads(r["config"])["mode"], json.loads(r["items"])
    pos = int(number(data.get("pos"), "question", 0, len(items) - 1))
    it = items[pos]
    old = conn.execute("SELECT * FROM study_answers WHERE quiz_id = ? AND pos = ?", (quiz_id, pos)).fetchone()
    if "correct" in data:
        if not old:
            raise ValueError("answer the question first")
        if it["kind"] not in ("worked", "short"):
            raise ValueError("only written answers can be marked by you")
        conn.execute("UPDATE study_answers SET correct = ? WHERE id = ?", (int(bool(data["correct"])), old["id"]))
        if r["finished_at"]:
            _log(conn, it, json.loads(old["given"]), bool(data["correct"]), was=old["correct"])
            _score(conn, quiz_id)
    else:
        if r["finished_at"]:
            raise ValueError("this quiz is finished")
        if old and mode == "practice":
            raise ValueError("already answered")
        ok = check(it, data.get("given"))
        qid = it["question_id"] if it["question_id"] and conn.execute(
            "SELECT 1 FROM study_questions WHERE id = ?", (it["question_id"],)).fetchone() else None
        tid = it["topic_id"] if it["topic_id"] and conn.execute(
            "SELECT 1 FROM topics WHERE id = ?", (it["topic_id"],)).fetchone() else None
        conn.execute("INSERT OR REPLACE INTO study_answers(quiz_id, pos, question_id, topic_id, given, correct, at) "
                     "VALUES (?, ?, ?, ?, ?, ?, ?)", (quiz_id, pos, qid, tid, json.dumps(data.get("given")),
                                                      None if ok is None else int(ok), iso(now_local())))
    conn.commit()
    return get_quiz(conn, quiz_id)


def _score(conn, quiz_id: int) -> None:
    r = _quiz_row(conn, quiz_id)
    marks = [a["correct"] for a in conn.execute("SELECT correct FROM study_answers WHERE quiz_id = ?", (quiz_id,))]
    # Exam mode counts blanks as wrong; practice only counts what you answered.
    total = len(json.loads(r["items"])) if json.loads(r["config"])["mode"] == "exam" else len([m for m in marks if m is not None])
    conn.execute("UPDATE study_quizzes SET score = ? WHERE id = ?",
                 (round(100 * sum(m or 0 for m in marks) / total, 1) if total else None, quiz_id))


def finish(conn, quiz_id: int) -> dict:
    r = _quiz_row(conn, quiz_id)
    if not r["finished_at"]:
        exam = json.loads(r["config"])["mode"] == "exam"
        given = {a["pos"]: a for a in conn.execute("SELECT * FROM study_answers WHERE quiz_id = ?", (quiz_id,))}
        for pos, it in enumerate(json.loads(r["items"])):
            a = given.get(pos)
            if a and a["correct"] is not None:
                _log(conn, it, json.loads(a["given"]), bool(a["correct"]))
            elif exam and not a:
                _log(conn, it, None, False)
        conn.execute("UPDATE study_quizzes SET finished_at = ? WHERE id = ?", (iso(now_local()), quiz_id))
        _score(conn, quiz_id)
        conn.commit()
    return get_quiz(conn, quiz_id)


def delete_quiz(conn, quiz_id: int) -> dict:
    _quiz_row(conn, quiz_id)
    conn.execute("DELETE FROM study_quizzes WHERE id = ?", (quiz_id,))
    conn.commit()
    return {"deleted": True}


def quizzes(conn) -> list[dict]:
    rows = conn.execute("SELECT q.id, q.title, q.config, q.started_at, q.finished_at, q.score, "
                        "json_array_length(q.items) AS total, co.name AS course, co.code, "
                        "(SELECT COUNT(*) FROM study_answers a WHERE a.quiz_id = q.id) AS answered "
                        "FROM study_quizzes q LEFT JOIN courses co ON co.id = q.course_id ORDER BY q.id DESC LIMIT 30")
    return [{**{k: r[k] for k in ("id", "title", "started_at", "finished_at", "score", "total", "answered", "course")},
             "code": code_of(r), **json.loads(r["config"])} for r in rows]


# ---------------------------------------------------------------- mistake log

def _answer_text(it: dict, given) -> str:
    if given is None:
        return ""
    if it["kind"] == "choice":
        picked = given if isinstance(given, list) else [given]
        return "; ".join(it["choices"][int(i)] for i in picked if i is not None and 0 <= int(i) < len(it["choices"]))
    return str(given)


def _log(conn, it: dict, given, correct: bool, was=None) -> None:
    """Update the mistake log after a quiz answer. `was` is the earlier verdict when one is being changed."""
    now = iso(now_local())
    key = ("question_id = ?", it["question_id"]) if it["question_id"] else ("question_id IS NULL AND source = 'card' AND prompt = ?", it["prompt"])
    row = conn.execute(f"SELECT * FROM study_mistakes WHERE {key[0]} ORDER BY id DESC LIMIT 1", (key[1],)).fetchone()
    if was is not None and bool(was) == correct:
        return
    if correct:
        if not row:
            return
        if was == 0 and row["times"] == 1:   # it was only logged because of the verdict now taken back
            conn.execute("DELETE FROM study_mistakes WHERE id = ?", (row["id"],))
            return
        streak = row["streak"] + 1
        conn.execute("UPDATE study_mistakes SET streak = ?, status = ?, updated_at = ? WHERE id = ?",
                     (streak, "fixed" if streak >= FIXED_AFTER else row["status"], now, row["id"]))
        return
    mine = _answer_text(it, given)
    if row:
        conn.execute("UPDATE study_mistakes SET times = times + 1, streak = 0, status = 'open', mine = ?, updated_at = ? "
                     "WHERE id = ?", (mine, now, row["id"]))
        return
    right = _answer_text(it, it["answer"])
    ids = {}
    for col, table in (("question_id", "study_questions"), ("topic_id", "topics"), ("course_id", "courses")):
        ids[col] = it[col] if it[col] and conn.execute(f"SELECT 1 FROM {table} WHERE id = ?", (it[col],)).fetchone() else None
    conn.execute("INSERT INTO study_mistakes(course_id, topic_id, question_id, source, prompt, mine, correct, created_at, "
                 "updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                 (ids["course_id"], ids["topic_id"], ids["question_id"], "quiz" if it["question_id"] else "card", it["prompt"], mine,
                  right + (f"\n\n{it['explanation']}" if it["explanation"] else ""), now, now))


def save_mistake(conn, data: dict, mistake_id: int | None = None) -> dict:
    old = {}
    if mistake_id is not None:
        r = conn.execute("SELECT * FROM study_mistakes WHERE id = ?", (mistake_id,)).fetchone()
        if not r:
            raise KeyError(f"mistake {mistake_id}")
        old = dict(r)
    d = {"source": "other", "cause": "unsorted", "status": "open", **old, **data}
    course, topic = course_and_topic(conn, d)
    f = {"course_id": course, "topic_id": topic, "source": one_of(d["source"], "source", SOURCES),
         "prompt": text(d.get("prompt"), "what went wrong", required=True), "mine": text(d.get("mine"), "your answer"),
         "correct": text(d.get("correct"), "right answer"), "cause": one_of(d["cause"], "cause", tuple(CAUSES)),
         "fix": text(d.get("fix"), "fix", 4000), "status": one_of(d["status"], "status", ("open", "fixed")),
         "updated_at": iso(now_local())}
    if mistake_id is None:
        f["created_at"] = f["updated_at"]
        mistake_id = conn.execute(f"INSERT INTO study_mistakes({', '.join(f)}) VALUES ({', '.join('?' * len(f))})",
                                  list(f.values())).lastrowid
    else:
        conn.execute(f"UPDATE study_mistakes SET {', '.join(k + ' = ?' for k in f)} WHERE id = ?", [*f.values(), mistake_id])
    conn.commit()
    return dict(conn.execute("SELECT * FROM study_mistakes WHERE id = ?", (mistake_id,)).fetchone())


def delete_mistake(conn, mistake_id: int) -> dict:
    if not conn.execute("DELETE FROM study_mistakes WHERE id = ?", (mistake_id,)).rowcount:
        raise KeyError(f"mistake {mistake_id}")
    conn.commit()
    return {"deleted": True}


def mistakes(conn, f: dict) -> dict:
    where, args = " WHERE 1=1", []
    if f.get("course_id"):
        where, args = where + " AND m.course_id = ?", [int(f["course_id"])]
    # "What keeps going wrong" looks at everything logged, open or fixed.
    causes = [dict(r) for r in conn.execute("SELECT m.cause, SUM(m.times) AS n FROM study_mistakes m" + where
                                            + " AND m.cause != 'unsorted' GROUP BY m.cause ORDER BY n DESC", args)]
    spots = [dict(r) for r in conn.execute(
        "SELECT t.id AS topic_id, t.name AS topic, co.name AS course, SUM(m.times) AS n FROM study_mistakes m "
        "JOIN topics t ON t.id = m.topic_id JOIN courses co ON co.id = t.course_id" + where
        + " AND m.status = 'open' GROUP BY t.id ORDER BY n DESC LIMIT 5", args)]
    counts = {r["status"]: r["n"] for r in conn.execute("SELECT m.status, COUNT(*) AS n FROM study_mistakes m" + where
                                                        + " GROUP BY m.status", args)}
    status = f.get("status") or "open"
    if status != "all":
        where, args = where + " AND m.status = ?", [*args, status]
    if f.get("cause"):
        where, args = where + " AND m.cause = ?", [*args, f["cause"]]
    rows = conn.execute("SELECT m.*, t.name AS topic, co.name AS course, co.code FROM study_mistakes m "
                        "LEFT JOIN topics t ON t.id = m.topic_id LEFT JOIN courses co ON co.id = m.course_id" + where
                        + " ORDER BY m.updated_at DESC, m.id DESC LIMIT 300", args).fetchall()
    return {"mistakes": [{**dict(r), "code": code_of(r)} for r in rows], "causes": causes, "spots": spots,
            "counts": {"open": counts.get("open", 0), "fixed": counts.get("fixed", 0)}, "cause_labels": CAUSES}
