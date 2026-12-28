"""Flashcards: notes that make cards, and spaced repetition through py-fsrs.

Card text is plain text with light markup the page renders: **bold**, `code`, ```blocks```,
$math$, and ![](media:file.png). Cloze notes use Anki's {{c1::answer::hint}}.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fsrs import Card, Rating, Scheduler, State

from study.util import code_of, course_and_topic, iso, now_local, number, one_of, parse_dt, prefs, text, to_utc

KINDS = ("basic", "reversed", "cloze", "image")
CLOZE = re.compile(r"\{\{c(\d{1,3})::(.*?)(?:::((?:(?!\}\}).)*?))?\}\}", re.S)
LEECH_LAPSES = 6
LEARN_AHEAD = timedelta(minutes=20)  # with nothing else left, show learning cards early (like Anki)
SCHED_COLUMNS = ("fsrs_state", "state", "due_at", "reps", "lapses", "suspended", "buried_until")
MEDIA_TYPES = {b"\x89PNG": ".png", b"\xff\xd8\xff": ".jpg", b"GIF8": ".gif", b"RIFF": ".webp"}
MAX_MEDIA = 12_000_000

SELECT = """SELECT k.*, n.kind, n.course_id, n.topic_id AS note_topic, n.deck, n.front AS note_front,
                   n.back AS note_back, n.tags, n.image, n.masks, t.name AS topic, co.name AS course, co.code
            FROM cards k JOIN study_notes n ON n.id = k.note_id
            LEFT JOIN topics t ON t.id = n.topic_id LEFT JOIN courses co ON co.id = n.course_id"""


# ---------------------------------------------------------------- media

def media_dir(cfg: dict) -> Path:
    return Path(cfg["paths"]["data_dir"]) / "study_media"


def save_media(cfg: dict, data: bytes) -> dict:
    """Store a picture by content hash. Only real raster images are accepted (never SVG or HTML)."""
    if len(data) > MAX_MEDIA:
        raise ValueError("picture is too large (max 12 MB)")
    ext = next((e for sig, e in MEDIA_TYPES.items() if data.startswith(sig)), None)
    if not ext or (ext == ".webp" and data[8:12] != b"WEBP"):
        raise ValueError("use a PNG, JPG, GIF or WebP picture")
    name = hashlib.sha256(data).hexdigest()[:24] + ext
    folder = media_dir(cfg)
    folder.mkdir(parents=True, exist_ok=True)
    if not (folder / name).exists():
        (folder / name).write_bytes(data)
    return {"name": name}


def media_path(cfg: dict, name: str) -> Path | None:
    if not re.fullmatch(r"[0-9a-f]{24}\.(png|jpg|gif|webp)", name or ""):
        return None
    p = media_dir(cfg) / name
    return p if p.is_file() else None


# ---------------------------------------------------------------- notes

def cloze_numbers(s: str) -> list[int]:
    return sorted({int(m[1]) for m in CLOZE.finditer(s)})


def cloze_side(s: str, n: int, answer: bool) -> str:
    """Text with cloze n hidden (or shown in bold) and every other cloze shown plainly."""
    def swap(m):
        if int(m[1]) != n:
            return m[2]
        return f"**{m[2]}**" if answer else f"[{m[3] or '…'}]"
    return CLOZE.sub(swap, s)


def _clean_masks(raw) -> list[dict]:
    if not isinstance(raw, list) or not raw:
        raise ValueError("draw at least one box on the picture")
    out = []
    for m in raw[:200]:
        box = {k: round(number((m or {}).get(k), f"box {k}", 0, 1), 5) for k in ("x", "y", "w", "h")}
        if box["w"] < 0.004 or box["h"] < 0.004:
            continue
        out.append({**box, "label": text(m.get("label"), "label", 200)})
    if not out:
        raise ValueError("draw at least one box on the picture")
    return out


def _faces(note: dict) -> dict[int, tuple[str, str]]:
    """ord -> (front, back) for every card the note should have."""
    kind, front, back = note["kind"], note["front"], note["back"]
    if kind == "basic":
        return {0: (front, back)}
    if kind == "reversed":
        return {0: (front, back), 1: (back, front)}
    if kind == "cloze":
        extra = f"\n\n{back}" if back else ""
        return {n: (cloze_side(front, n, False), cloze_side(front, n, True) + extra) for n in cloze_numbers(front)}
    title = front or "Name the hidden part"
    return {i: (title, m["label"] or back or "See the picture") for i, m in enumerate(json.loads(note["masks"]))}


def _note_fields(conn, cfg, data: dict) -> dict:
    kind = one_of(data.get("kind") or "basic", "card type", KINDS)
    course, topic = course_and_topic(conn, data)
    f = {"kind": kind, "course_id": course, "topic_id": topic, "deck": text(data.get("deck"), "deck", 300) or None,
         "front": text(data.get("front"), "front", required=kind != "image"),
         "back": text(data.get("back"), "back", required=kind in ("basic", "reversed")),
         "tags": " ".join(text(data.get("tags"), "tags", 500).replace(",", " ").split()), "image": None, "masks": None}
    if kind == "cloze" and not cloze_numbers(f["front"]):
        raise ValueError("a cloze card needs at least one {{c1::hidden part}}")
    if kind == "image":
        if not media_path(cfg, data.get("image")):
            raise ValueError("add a picture first")
        f["image"], f["masks"] = data["image"], json.dumps(_clean_masks(data.get("masks")))
    return f


def _sync_cards(conn, note_id: int, note: dict, now: datetime) -> list[int]:
    """Create, update or remove the note's cards; cards that stay keep their schedule."""
    faces = _faces(note)
    have = {r["ord"]: r["id"] for r in conn.execute("SELECT id, ord FROM cards WHERE note_id = ?", (note_id,))}
    ids = []
    for n, (front, back) in faces.items():
        if n in have:
            conn.execute("UPDATE cards SET front = ?, back = ?, topic_id = ? WHERE id = ?",
                         (front, back, note["topic_id"], have[n]))
            ids.append(have[n])
        else:
            ids.append(conn.execute("INSERT INTO cards(note_id, ord, topic_id, front, back, state, due_at, fsrs_state) "
                                    "VALUES (?, ?, ?, ?, ?, 'new', ?, ?)",
                                    (note_id, n, note["topic_id"], front, back, iso(now),
                                     json.dumps({"due": iso(now)}))).lastrowid)
    for n, cid in have.items():
        if n not in faces:
            conn.execute("DELETE FROM cards WHERE id = ?", (cid,))
    return ids


def save_note(conn, cfg, data: dict, note_id: int | None = None, now: datetime | None = None,
              commit: bool = True, guid: str | None = None) -> dict:
    now = now or now_local()
    if note_id is not None:
        old = conn.execute("SELECT * FROM study_notes WHERE id = ?", (note_id,)).fetchone()
        if not old:
            raise KeyError(f"card note {note_id}")
        merged = {**dict(old), "masks": json.loads(old["masks"] or "null"), **data}
        if "course_id" in data and "topic_id" not in data and data["course_id"] != old["course_id"]:
            merged["topic_id"] = None
        f = _note_fields(conn, cfg, merged)
        conn.execute(f"UPDATE study_notes SET {', '.join(k + ' = ?' for k in f)}, updated_at = ? WHERE id = ?",
                     [*f.values(), iso(now), note_id])
    else:
        f = _note_fields(conn, cfg, data)
        cols = [*f, "guid", "created_at", "updated_at"]
        note_id = conn.execute(f"INSERT INTO study_notes({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                               [*f.values(), guid, iso(now), iso(now)]).lastrowid
    ids = _sync_cards(conn, note_id, f, now)
    if commit:
        conn.commit()
    return {"id": note_id, "cards": ids, **f}


def get_note(conn, note_id: int) -> dict:
    r = conn.execute("SELECT * FROM study_notes WHERE id = ?", (note_id,)).fetchone()
    if not r:
        raise KeyError(f"card note {note_id}")
    return {**dict(r), "masks": json.loads(r["masks"] or "null")}


def delete_notes(conn, note_ids: list[int]) -> dict:
    n = 0
    for i in note_ids:
        n += conn.execute("DELETE FROM study_notes WHERE id = ?", (int(i),)).rowcount
    conn.commit()
    return {"deleted": n}


def bulk_add(conn, cfg, data: dict) -> dict:
    """One card per line: 'front <Tab> back', 'front :: back', or a cloze sentence. Also Quizlet/Anki text."""
    lines = text(data.get("text"), "text", 2_000_000, required=True).splitlines()
    now, added, skipped = now_local(), 0, []
    base = {k: data.get(k) for k in ("course_id", "topic_id", "tags", "deck")}
    try:
        for n, line in enumerate(lines, 1):
            line = line.strip("\r\n ")
            if not line.strip() or line.startswith("#"):
                continue
            if CLOZE.search(line):
                note = {"kind": "cloze", "front": line.split("\t")[0], "back": "".join(line.split("\t")[1:2])}
            else:
                front, sep, back = line.partition("\t") if "\t" in line else line.partition("::")
                if not sep or not front.strip() or not back.strip():
                    skipped.append(n)
                    continue
                note = {"kind": "basic", "front": front, "back": back.split("\t")[0] if "\t" in line else back}
            save_note(conn, cfg, {**base, **note}, now=now, commit=False)
            added += 1
    except Exception:
        conn.rollback()
        raise
    conn.commit()
    return {"added": added, "skipped_lines": skipped}


# ---------------------------------------------------------------- scheduling

def scheduler(conn) -> Scheduler:
    # Fuzz is off so the interval printed on each button is exactly what you get.
    return Scheduler(desired_retention=prefs(conn)["retention"], enable_fuzzing=False)


def load_fsrs(row) -> Card:
    s = json.loads(row["fsrs_state"] or "{}")
    if row["state"] == "new" or "stability" not in s:
        return Card(card_id=row["id"], due=datetime.now(timezone.utc))
    return Card(card_id=row["id"], state=State(s["state"]), step=s["step"], stability=s["stability"],
                difficulty=s["difficulty"], due=datetime.fromisoformat(s["due_utc"]),
                last_review=datetime.fromisoformat(s["last_review"]))


def dump_fsrs(c: Card) -> tuple[str, str]:
    """(JSON state, local due time). 'due' in the JSON stays local so other pages can read it."""
    due = iso(c.due.astimezone().replace(tzinfo=None))
    return json.dumps({"state": c.state.value, "step": c.step, "stability": c.stability, "difficulty": c.difficulty,
                       "due": due, "due_utc": c.due.isoformat(), "last_review": c.last_review.isoformat()}), due


def interval_text(delta: timedelta) -> str:
    m = delta.total_seconds() / 60
    if m < 60:
        return f"{max(1, round(m))}m"
    if m < 1440:
        return f"{round(m / 60)}h"
    d = round(m / 1440)
    return f"{d}d" if d < 60 else f"{d / 30.4:.1f}mo" if d < 365 else f"{d / 365:.1f}y"


def previews(sched: Scheduler, row, now: datetime) -> list[str]:
    at, card = to_utc(now), load_fsrs(row)
    return [interval_text(sched.review_card(card, r, at)[0].due - at) for r in Rating]


def review(conn, card_id: int, rating, seconds=0, mode: str = "review", now: datetime | None = None) -> dict:
    now = now or now_local()
    rating = int(number(rating, "rating", 1, 4))
    one_of(mode, "mode", ("review", "cram"))
    row = conn.execute("SELECT * FROM cards WHERE id = ?", (card_id,)).fetchone()
    if not row:
        raise KeyError(f"card {card_id}")
    prev = json.dumps({k: row[k] for k in SCHED_COLUMNS})
    seconds = min(300.0, number(seconds, "seconds", 0, 1e9, 0))  # walking away should not count as study
    leech = False
    if mode == "review":
        card, _ = scheduler(conn).review_card(load_fsrs(row), Rating(rating), to_utc(now))
        state, due = dump_fsrs(card)
        lapses = row["lapses"] + (rating == 1 and row["state"] == "review")
        leech = lapses > row["lapses"] and lapses >= LEECH_LAPSES and lapses % 3 == 0
        conn.execute("UPDATE cards SET fsrs_state = ?, state = ?, due_at = ?, reps = reps + 1, lapses = ? WHERE id = ?",
                     (state, card.state.name.lower(), due, lapses, card_id))
    rid = conn.execute("INSERT INTO study_reviews(card_id, at, rating, seconds, mode, was_new, prev) "
                       "VALUES (?, ?, ?, ?, ?, ?, ?)", (card_id, iso(now), rating, seconds, mode,
                                                        int(row["state"] == "new"), prev)).lastrowid
    conn.commit()
    after = conn.execute("SELECT state, due_at FROM cards WHERE id = ?", (card_id,)).fetchone()
    return {"review_id": rid, "leech": leech, **dict(after)}


def undo(conn, review_id: int) -> dict:
    """Take back a rating. Only the card's latest one, so history stays consistent."""
    r = conn.execute("SELECT * FROM study_reviews WHERE id = ?", (review_id,)).fetchone()
    if not r:
        raise KeyError(f"review {review_id}")
    if conn.execute("SELECT MAX(id) FROM study_reviews WHERE card_id = ?", (r["card_id"],)).fetchone()[0] != review_id:
        raise ValueError("that card has been reviewed again since")
    if r["mode"] == "review":
        prev = json.loads(r["prev"])
        conn.execute(f"UPDATE cards SET {', '.join(k + ' = ?' for k in prev)} WHERE id = ?",
                     [*prev.values(), r["card_id"]])
    conn.execute("DELETE FROM study_reviews WHERE id = ?", (review_id,))
    conn.commit()
    return get_card(conn, r["card_id"])


def card_action(conn, card_id: int, data: dict, now: datetime | None = None) -> dict:
    """suspended / flagged true or false, bury (until tomorrow), reset (forget the schedule)."""
    now = now or now_local()
    get_card(conn, card_id)
    for key in ("suspended", "flagged"):
        if key in data:
            conn.execute(f"UPDATE cards SET {key} = ? WHERE id = ?", (int(bool(data[key])), card_id))
    if data.get("bury"):
        conn.execute("UPDATE cards SET buried_until = ? WHERE id = ?",
                     ((now + timedelta(days=1)).date().isoformat(), card_id))
    if data.get("reset"):
        conn.execute("UPDATE cards SET state = 'new', due_at = ?, fsrs_state = ?, reps = 0, lapses = 0, "
                     "buried_until = NULL WHERE id = ?", (iso(now), json.dumps({"due": iso(now)}), card_id))
    conn.commit()
    return get_card(conn, card_id)


# ---------------------------------------------------------------- reading

def _card(row, sched: Scheduler | None = None, now: datetime | None = None) -> dict:
    d = {k: row[k] for k in ("id", "note_id", "ord", "front", "back", "state", "due_at", "reps", "lapses", "suspended",
                             "flagged", "kind", "course_id", "deck", "tags", "image", "topic", "course")}
    d.update(topic_id=row["note_topic"], code=code_of(row), masks=json.loads(row["masks"] or "null"),
             leech=row["lapses"] >= LEECH_LAPSES)
    if sched:
        d["next"] = previews(sched, row, now)
    return d


def get_card(conn, card_id: int) -> dict:
    row = conn.execute(SELECT + " WHERE k.id = ?", (card_id,)).fetchone()
    if not row:
        raise KeyError(f"card {card_id}")
    return _card(row)


def _where(f: dict) -> tuple[str, list]:
    """Shared filters: course_id, topic_id, deck, tag, exam topics."""
    sql, args = "", []
    for key, col in (("course_id", "n.course_id"), ("topic_id", "n.topic_id")):
        if f.get(key) not in (None, ""):
            sql += f" AND {col} = ?"
            args.append(int(f[key]))
    if f.get("deck"):
        sql += " AND n.deck = ?"
        args.append(f["deck"])
    if f.get("tag"):
        sql += " AND instr(' ' || n.tags || ' ', ?)"
        args.append(f" {f['tag']} ")
    if f.get("topic_ids"):
        ids = [int(i) for i in f["topic_ids"]]
        sql += f" AND n.topic_id IN ({','.join('?' * len(ids))})"
        args += ids
    return sql, args


def _active(now: datetime) -> tuple[str, list]:
    return " AND k.suspended = 0 AND (k.buried_until IS NULL OR k.buried_until <= ?)", [now.date().isoformat()]


def _new_left(conn, now: datetime, p: dict) -> int:
    done = conn.execute("SELECT COUNT(*) FROM study_reviews WHERE was_new = 1 AND mode = 'review' AND at >= ?",
                        (now.date().isoformat(),)).fetchone()[0]
    return max(0, p["new_per_day"] - done)


def _reviews_left(conn, now: datetime, p: dict) -> int:
    done = conn.execute("SELECT COUNT(DISTINCT card_id) FROM study_reviews WHERE was_new = 0 AND mode = 'review' AND at >= ? "
                        "AND json_extract(prev, '$.state') = 'review'", (now.date().isoformat(),)).fetchone()[0]
    return max(0, p["reviews_per_day"] - done)


def _spread(rows: list) -> list:
    """Interleave courses, and keep only one card per note so siblings don't give answers away."""
    seen, by_course = set(), {}
    for r in rows:
        if r["note_id"] not in seen:
            seen.add(r["note_id"])
            by_course.setdefault(r["course_id"], []).append(r)
    piles = list(by_course.values())
    total = max((len(p) for p in piles), default=0)
    keyed = [((i + 0.5) / len(p) * total, n, r) for n, p in enumerate(piles) for i, r in enumerate(p)]
    return [r for _, _, r in sorted(keyed, key=lambda x: x[:2])]


def due_rows(conn, filters: dict | None = None, now: datetime | None = None) -> dict:
    """Cards to show now: learning steps first, then due reviews, then new ones up to today's limit."""
    now, p = now or now_local(), prefs(conn)
    where, args = _where(filters or {})
    active, a2 = _active(now)
    base = SELECT + " WHERE 1=1" + where + active
    learning = conn.execute(base + " AND k.state IN ('learning', 'relearning') AND k.due_at <= ? ORDER BY k.due_at",
                            [*args, *a2, iso(now + LEARN_AHEAD)]).fetchall()
    end = (now + timedelta(days=1)).date().isoformat()
    review_ = conn.execute(base + " AND k.state = 'review' AND k.due_at < ? ORDER BY k.due_at",
                           [*args, *a2, end]).fetchall()
    new = conn.execute(base + " AND k.state = 'new' AND k.due_at < ? ORDER BY k.due_at, k.id",
                       [*args, *a2, end]).fetchall()
    # A sibling seen today waits until tomorrow.
    today = {r[0] for r in conn.execute("SELECT DISTINCT k.note_id FROM study_reviews r JOIN cards k ON k.id = r.card_id "
                                        "WHERE r.at >= ? AND r.mode = 'review'", (now.date().isoformat(),))}
    busy = today | {r["note_id"] for r in learning}
    review_ = _spread([r for r in review_ if r["note_id"] not in busy])[:_reviews_left(conn, now, p)]
    busy |= {r["note_id"] for r in review_}
    new = _spread([r for r in new if r["note_id"] not in busy])[:_new_left(conn, now, p)]
    return {"learning": learning, "review": review_, "new": new}


def due_count(conn, filters: dict | None = None, now: datetime | None = None) -> dict:
    d = {k: len(v) for k, v in due_rows(conn, filters, now).items()}
    return {**d, "total": sum(d.values())}


def queue(conn, filters: dict, mode: str = "review", now: datetime | None = None, limit: int = 40) -> dict:
    """The next cards to review. Cram mode shows every matching card, weakest first."""
    now, sched = now or now_local(), scheduler(conn)
    if mode == "cram":
        where, args = _where(filters)
        rows = conn.execute(SELECT + " WHERE k.suspended = 0" + where, args).fetchall()
        rows.sort(key=lambda r: recall(sched, r, now))
        return {"mode": mode, "cards": [_card(r) for r in rows[:300]], "counts": {"total": len(rows)}}
    d = due_rows(conn, filters, now)
    due_now = [r for r in d["learning"] if r["due_at"] <= iso(now)]
    later = [r for r in d["learning"] if r["due_at"] > iso(now)]
    # New cards are mixed in between reviews instead of piled at the end.
    mixed, new = [], list(d["new"])
    every = max(1, len(d["review"]) // len(new)) if new else 0
    for i, r in enumerate(d["review"], 1):
        mixed.append(r)
        if new and i % every == 0:
            mixed.append(new.pop(0))
    rows = [*due_now, *mixed, *new, *later]
    counts = {k: len(v) for k, v in d.items()}
    return {"mode": mode, "cards": [_card(r, sched, now) for r in rows[:limit]],
            "counts": {**counts, "total": len(rows)}}


def recall(sched: Scheduler, row, when: datetime) -> float:
    """Chance (0..1) that the card is remembered at `when`, by FSRS. New cards count as 0."""
    return 0.0 if row["state"] == "new" else float(sched.get_card_retrievability(load_fsrs(row), to_utc(when)))


def browse(conn, f: dict, now: datetime | None = None) -> dict:
    now = now or now_local()
    where, args = _where(f)
    if f.get("q"):
        where += " AND (n.front LIKE ? ESCAPE '\\' OR n.back LIKE ? ESCAPE '\\' OR n.tags LIKE ? ESCAPE '\\')"
        args += ["%" + re.sub(r"([%_\\])", r"\\\1", f["q"]) + "%"] * 3
    show = f.get("show") or "all"
    extra = {"all": "", "new": " AND k.state = 'new'", "leech": f" AND k.lapses >= {LEECH_LAPSES}",
             "suspended": " AND k.suspended = 1", "flagged": " AND k.flagged = 1",
             "due": " AND k.suspended = 0 AND k.state != 'new' AND k.due_at < '"
                    + (now + timedelta(days=1)).date().isoformat() + "'"}
    where += extra[one_of(show, "show", tuple(extra))]
    total = conn.execute(f"SELECT COUNT(*) FROM ({SELECT} WHERE 1=1{where})", args).fetchone()[0]
    offset = max(0, int(f.get("offset") or 0))
    rows = conn.execute(SELECT + f" WHERE 1=1{where} ORDER BY k.id DESC LIMIT 100 OFFSET ?", [*args, offset]).fetchall()
    return {"cards": [_card(r) for r in rows], "total": total, "offset": offset}


def decks(conn, now: datetime | None = None) -> dict:
    """Per-course (and per-topic) totals plus what is due, for the Cards tab."""
    now = now or now_local()
    due = due_rows(conn, None, now)
    due_by: dict = {}
    for kind, rows in due.items():
        for r in rows:
            for key in (("c", r["course_id"]), ("t", r["note_topic"])):
                due_by.setdefault(key, {"learning": 0, "review": 0, "new": 0})[kind] += 1
    zero = {"learning": 0, "review": 0, "new": 0}
    courses = [{"course_id": r["course_id"], "course": r["course"], "code": code_of(r), "cards": r["n"],
                "mature": r["mature"], "due": due_by.get(("c", r["course_id"]), zero), "topics": []}
               for r in conn.execute("""SELECT n.course_id, co.name AS course, co.code, COUNT(*) AS n,
                                        SUM(k.state = 'review' AND json_extract(k.fsrs_state, '$.stability') >= 21) AS mature
                                        FROM cards k JOIN study_notes n ON n.id = k.note_id
                                        LEFT JOIN courses co ON co.id = n.course_id
                                        GROUP BY n.course_id ORDER BY co.name IS NULL, co.name""")]
    index = {c["course_id"]: c for c in courses}
    for r in conn.execute("""SELECT n.course_id, n.topic_id, t.name, COUNT(*) AS n FROM cards k
                             JOIN study_notes n ON n.id = k.note_id JOIN topics t ON t.id = n.topic_id
                             GROUP BY n.course_id, n.topic_id ORDER BY t.week, t.name"""):
        index[r["course_id"]]["topics"].append({"topic_id": r["topic_id"], "name": r["name"], "cards": r["n"],
                                                "due": due_by.get(("t", r["topic_id"]), zero)})
    names = [dict(r) for r in conn.execute("SELECT n.deck, COUNT(*) AS cards FROM cards k JOIN study_notes n ON "
                                           "n.id = k.note_id WHERE n.deck IS NOT NULL GROUP BY n.deck ORDER BY n.deck")]
    tags = sorted({t for r in conn.execute("SELECT DISTINCT tags FROM study_notes WHERE tags != ''")
                   for t in r["tags"].split()})
    totals = {k: len(v) for k, v in due.items()}
    return {"courses": courses, "decks": names, "tags": tags, "due": {**totals, "total": sum(totals.values())}}
