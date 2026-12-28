"""Data for the dashboard. Each function returns plain dicts ready for JSON.

Everything reads the one SQLite database (common/db.py). The only writes are assignment
status/progress edits made from the Tracker page; original files are only ever read.
"""
from __future__ import annotations

import json
import re
import sqlite3
from datetime import date, datetime, timedelta
from pathlib import Path

from ask.search import keyword_search, search, terms
from common import cloud as cloud_mod
from common.embed import OllamaEmbedder
from tracker import calendar_sync, store
from tracker import syllabus as syllabus_mod

NOT_FOUND = "Nothing found in your indexed material for that question."
GRADE_TARGETS = (90, 80)  # "score needed on the final" is shown for these course percentages
STATUSES = store.STATUSES


def _now() -> datetime:
    # Local wall-clock time. The PC is set to America/New_York; zoneinfo is avoided because
    # Windows Python has no tz database without the extra tzdata package.
    return datetime.now().replace(microsecond=0)


def _dt(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        return datetime.fromisoformat(s)
    except ValueError:
        return None


def _code_from_name(name: str) -> str:
    m = re.match(r"([A-Z]{2,4}\s?\d{3})", name)
    return m.group(1) if m else name[:10]


def _course_code(row: sqlite3.Row) -> str:
    keys = row.keys()
    if "code" in keys and row["code"]:
        return row["code"]
    return _code_from_name(row["name"] if "name" in keys else row["course"])


def courses(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute("""
        SELECT co.*, COUNT(DISTINCT i.id) AS files, COALESCE(SUM(i.page_count), 0) AS pages
        FROM courses co LEFT JOIN items i ON i.course_id = co.id
        GROUP BY co.id ORDER BY co.name""").fetchall()
    out = []
    for r in rows:
        out.append({"id": r["id"], "name": r["name"], "code": _course_code(r), "term": r["term"],
                    "ai_policy": r["ai_policy"], "ai_policy_level": r["ai_policy_level"] or "unstated", "files": r["files"], "pages": r["pages"],
                    "grade": grade_summary(conn, r["id"])})
    return out


def grade_summary(conn: sqlite3.Connection, course_id: int) -> dict:
    """Weighted current grade and the score needed on the final for each target.

    Weights are percent of the course grade. Ungraded work other than the final is assumed
    to score the current average, which is the usual back-of-envelope assumption.
    """
    graded = list(conn.execute("SELECT weight, score FROM assignments WHERE course_id = ? AND score IS NOT NULL "
                               "AND weight IS NOT NULL UNION ALL SELECT weight, score FROM exams WHERE course_id = ? "
                               "AND score IS NOT NULL AND weight IS NOT NULL", (course_id, course_id)))
    done_w = sum(r["weight"] for r in graded)
    if not done_w:
        return {"current": None, "graded_weight": 0, "final": None}
    earned = sum(r["weight"] * r["score"] for r in graded)
    current = earned / done_w
    final = conn.execute("SELECT title, weight, exam_at FROM exams WHERE course_id = ? AND score IS NULL AND "
                         "title LIKE '%final%' ORDER BY exam_at LIMIT 1", (course_id,)).fetchone()
    final_info = None
    if final and final["weight"]:
        total_w = conn.execute("SELECT COALESCE((SELECT SUM(weight) FROM assignments WHERE course_id = ?), 0) + "
                               "COALESCE((SELECT SUM(weight) FROM exams WHERE course_id = ?), 0)",
                               (course_id, course_id)).fetchone()[0]
        other_w = max(0.0, total_w - done_w - final["weight"])
        needed = {}
        for t in GRADE_TARGETS:
            need = (t * total_w - earned - other_w * current) / final["weight"]
            needed[str(t)] = round(need, 1)
        final_info = {"title": final["title"], "weight": final["weight"], "needed": needed}
    return {"current": round(current, 1), "graded_weight": round(done_w, 1), "final": final_info}


def deadlines(conn: sqlite3.Connection, now: datetime, days_ahead: int = 21, include_past_open: bool = True) -> list[dict]:
    """Assignments and exams due in the window, plus overdue open assignments."""
    end = (now + timedelta(days=days_ahead)).isoformat()
    rows = conn.execute("""
        SELECT 'assignment' AS type, a.id, a.title, a.due_at AS at, a.weight, a.status, a.progress, a.kind,
               a.score, co.id AS course_id, co.name AS course, co.code
        FROM assignments a JOIN courses co ON co.id = a.course_id
        WHERE a.due_at <= ? AND (a.due_at >= ? OR (? AND a.status IN ('todo', 'in_progress')))
        UNION ALL
        SELECT 'exam', e.id, e.title, e.exam_at, e.weight, NULL, NULL, 'exam', e.score,
               co.id, co.name, co.code
        FROM exams e JOIN courses co ON co.id = e.course_id
        WHERE e.exam_at <= ? AND e.exam_at >= ?
        ORDER BY at""", (end, now.isoformat(), int(include_past_open), end, now.isoformat())).fetchall()
    return [_deadline(r, now) for r in rows]


def _deadline(r: sqlite3.Row, now: datetime) -> dict:
    at = _dt(r["at"])
    d = dict(r)
    d["code"] = r["code"] or _code_from_name(r["course"])
    d["days_left"] = (at.date() - now.date()).days if at else None
    d["overdue"] = bool(at and at < now and r["status"] in ("todo", "in_progress"))
    return d


def tracker(conn: sqlite3.Connection, now: datetime | None = None) -> dict:
    now = now or _now()
    out = []
    for c in courses(conn):
        a = conn.execute("""SELECT 'assignment' AS type, a.id, a.title, a.due_at AS at, a.weight, a.status,
                            a.progress, a.kind, a.score, a.description, a.calendar_event_id, a.category,
                            a.source, co.id AS course_id,
                            co.name AS course, co.code
                            FROM assignments a JOIN courses co ON co.id = a.course_id
                            WHERE a.course_id = ? ORDER BY a.due_at""", (c["id"],)).fetchall()
        e = conn.execute("""SELECT 'exam' AS type, e.id, e.title, e.exam_at AS at, e.weight, NULL AS status,
                            NULL AS progress, 'exam' AS kind, e.score, e.topics AS description, e.location,
                            e.calendar_event_id, e.category, e.source, e.duration_min, co.id AS course_id, co.name AS course, co.code
                            FROM exams e JOIN courses co ON co.id = e.course_id
                            WHERE e.course_id = ? ORDER BY e.exam_at""", (c["id"],)).fetchall()
        if c["name"] == "General" and not (a or e):
            continue  # where the library keeps files that aren't for a course
        items = sorted([_deadline(r, now) for r in [*a, *e]], key=lambda d: d["at"] or "")
        out.append({**c, "items": items, "categories": store.categories(conn, c["id"])})
    return {"courses": out, "statuses": STATUSES, "kinds": store.KINDS, "policy_levels": store.POLICY_LEVELS,
            "drafts": syllabus_mod.list_drafts(conn)}


def update_assignment(conn: sqlite3.Connection, assignment_id: int, changes: dict) -> dict:
    return store.update_item(conn, "assignment", assignment_id, changes)


# ---- Phase 2 tracker: add/edit/delete, grade calculator, syllabus drafts, calendar sync

def save_item(conn: sqlite3.Connection, kind: str, item_id: int | None, body: dict) -> dict:
    if kind not in store.TABLES:
        raise KeyError(kind)
    if body.get("delete"):
        return store.delete_item(conn, kind, item_id)
    if item_id is None:
        return store.create_item(conn, kind, body)
    return store.update_item(conn, kind, item_id, body)


def save_course(conn: sqlite3.Connection, course_id: int | None, body: dict) -> dict:
    return store.save_course(conn, body, course_id)


def grade_needed(conn: sqlite3.Connection, course_id: int, target) -> dict:
    return store.needed_on_final(conn, course_id, target)


def syllabus_parse(conn, cfg, pdf_bytes: bytes, course: str, file_name: str, runner=None) -> dict:
    """Save the uploaded PDF under data/syllabi (by hash) and parse it into a draft for review."""
    import hashlib

    if pdf_bytes[:4] != b"%PDF":
        raise ValueError("that file is not a PDF")
    folder = Path(cfg["paths"]["data_dir"]) / "syllabi"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{hashlib.sha256(pdf_bytes).hexdigest()[:16]}.pdf"
    if not path.exists():
        path.write_bytes(pdf_bytes)
    try:
        return syllabus_mod.parse_syllabus(conn, cfg, path, course, file_name=Path(file_name or "syllabus.pdf").name,
                                           runner=runner)
    except (cloud_mod.CloudDisabled, cloud_mod.CloudError) as e:
        raise ValueError(str(e))


def calendar_status(conn, cfg) -> dict:
    return calendar_sync.status(conn, cfg)


def calendar_run(conn, cfg, body: dict, backend=None) -> dict:
    mode = body.get("mode", "dry_run")
    try:
        return calendar_sync.sync(conn, cfg, mode, backend=backend, course_id=body.get("course_id") or None)
    except calendar_sync.CalendarError as e:
        raise ValueError(str(e))


def topic_coverage(conn: sqlite3.Connection, course_id: int | None = None) -> list[dict]:
    """Syllabus topics with how many indexed passages mention them. Zero passages = a gap."""
    args: list = []
    where = ""
    if course_id:
        where, args = "WHERE t.course_id = ?", [course_id]
    rows = conn.execute(f"""SELECT t.*, co.name AS course, co.code FROM topics t
                            JOIN courses co ON co.id = t.course_id {where} ORDER BY co.name, t.week""",
                        args).fetchall()
    out = []
    for t in rows:
        hits = keyword_search(conn, t["name"], t["course"], 8)
        if hits:  # same relative cut as search, so one common word does not count as coverage
            top = hits[0][1]
            hits = [h for h in hits if h[1] >= top * 0.5]
        n = len(hits)
        out.append({"id": t["id"], "name": t["name"], "week": t["week"], "course": t["course"],
                    "code": t["code"] or _code_from_name(t["course"]), "passages": n,
                    "level": "gap" if n == 0 else ("thin" if n < 2 else "good")})
    return out


def study(conn: sqlite3.Connection, now: datetime | None = None) -> dict:
    now = now or _now()
    day_start = now.replace(hour=0, minute=0, second=0)
    day_end = day_start + timedelta(days=1)
    plan = conn.execute("""
        SELECT s.*, t.name AS topic, a.title AS assignment, COALESCE(c1.name, c2.name) AS course,
               COALESCE(c1.code, c2.code) AS code
        FROM study_sessions s
        LEFT JOIN topics t ON t.id = s.topic_id LEFT JOIN courses c1 ON c1.id = t.course_id
        LEFT JOIN assignments a ON a.id = s.assignment_id LEFT JOIN courses c2 ON c2.id = a.course_id
        WHERE s.planned_start >= ? AND s.planned_start < ? ORDER BY s.planned_start""",
                        (day_start.isoformat(), day_end.isoformat())).fetchall()
    cards = conn.execute("""SELECT k.id, k.front, k.back, k.fsrs_state, t.name AS topic, co.name AS course, co.code
                            FROM cards k LEFT JOIN topics t ON t.id = k.topic_id
                            LEFT JOIN courses co ON co.id = t.course_id ORDER BY k.id""").fetchall()
    due = []
    for k in cards:
        state = json.loads(k["fsrs_state"] or "{}")
        due_at = _dt(state.get("due"))
        if due_at is None or due_at <= now:
            due.append({**dict(k), "fsrs_state": state})
    return {"plan": [dict(r) for r in plan], "topics": topic_coverage(conn),
            "cards_due": due, "cards_total": len(cards)}


def cloud_enabled(conn: sqlite3.Connection, cfg: dict) -> bool:
    """The one switch every cloud job must check (common/cloud.run checks it too)."""
    return cloud_mod.enabled(conn, cfg)


def set_cloud(conn: sqlite3.Connection, cfg: dict, changes: dict) -> dict:
    """Change the on/off switch and/or the provider. Any subset of enabled, provider, fallback_to_api."""
    if not changes:
        raise ValueError("nothing to change")
    if "enabled" in changes:
        if not isinstance(changes["enabled"], bool):
            raise ValueError("enabled must be true or false")
        cloud_mod._set(conn, "cloud_enabled", changes["enabled"])
    if "provider" in changes or "fallback_to_api" in changes:
        prefs = cloud_mod.provider_prefs(conn, cfg)
        cloud_mod.save_provider_prefs(conn, changes.get("provider", prefs["provider"]),
                                      changes.get("fallback_to_api", prefs["fallback_to_api"]))
    return cloud(conn, cfg)


def set_cloud_enabled(conn: sqlite3.Connection, cfg: dict, enabled) -> dict:
    return set_cloud(conn, cfg, {"enabled": enabled})


def cloud_status(conn: sqlite3.Connection, cfg: dict) -> dict:
    """Provider readiness (runs `claude --version`), for the Settings page only."""
    return {**cloud(conn, cfg), **cloud_mod.status(conn, cfg)}


def cloud(conn: sqlite3.Connection, cfg: dict, now: datetime | None = None) -> dict:
    """On/off state plus this month's logged usage (a readout only; nothing is capped)."""
    now = now or _now()
    month = now.strftime("%Y-%m")
    rows = conn.execute("SELECT job_type, COALESCE(provider, 'api') AS provider, COUNT(*) AS calls, "
                        "SUM(cost_usd) AS cost FROM cloud_usage WHERE substr(at, 1, 7) = ? "
                        "GROUP BY job_type, provider ORDER BY calls DESC", (month,)).fetchall()
    by_provider = {p: sum(r["calls"] for r in rows if r["provider"] == p) for p in cloud_mod.PROVIDERS}
    return {"enabled": cloud_enabled(conn, cfg), **cloud_mod.provider_prefs(conn, cfg),
            "calls": sum(r["calls"] for r in rows), "calls_by_provider": by_provider,
            # Only API calls cost money; Claude Code calls are covered by the Claude plan.
            "spent_usd": round(sum(r["cost"] or 0 for r in rows if r["provider"] == "api"), 2),
            "by_job": [dict(r) for r in rows]}


def library(conn: sqlite3.Connection, cfg: dict) -> dict:
    rows = conn.execute("""SELECT i.id, i.type, i.path, i.page_count, i.item_date, i.status, i.error, i.ocr_pages,
                           i.parser, co.name AS course, co.code,
                           (SELECT COUNT(*) FROM chunks c WHERE c.item_id = i.id) AS chunks,
                           (SELECT COUNT(*) FROM chunks c WHERE c.item_id = i.id AND c.embed_model = ?) AS embedded
                           FROM items i JOIN courses co ON co.id = i.course_id ORDER BY co.name, i.path""",
                        (cfg["models"]["embedding"],)).fetchall()
    items = []
    for r in rows:
        d = dict(r)
        d["name"] = Path(r["path"]).name
        d["ocr_pages"] = json.loads(r["ocr_pages"] or "[]")
        items.append(d)
    ok, msg = OllamaEmbedder.from_config(cfg).status()
    return {"items": items, "ollama": {"ready": ok, "message": msg, "embedding_model": cfg["models"]["embedding"],
                                       "chat_model": cfg["models"]["chat"]}}


def overview(conn: sqlite3.Connection, cfg: dict, now: datetime | None = None) -> dict:
    now = now or _now()
    counts = conn.execute("""SELECT (SELECT COUNT(*) FROM items) AS files,
                                    (SELECT COALESCE(SUM(page_count), 0) FROM items) AS pages,
                                    (SELECT COUNT(*) FROM chunks) AS chunks""").fetchone()
    upcoming = deadlines(conn, now, days_ahead=14)
    week = [d for d in upcoming if d["days_left"] is not None and d["days_left"] <= 7 and d["status"] != "graded"
            and d["status"] != "submitted"]
    s = study(conn, now)
    return {"now": now.isoformat(), "counts": dict(counts), "courses": courses(conn), "upcoming": upcoming,
            "due_this_week": len(week), "plan": s["plan"], "cards_due": len(s["cards_due"]),
            "gaps": [t for t in s["topics"] if t["level"] == "gap"], "cloud": cloud(conn, cfg, now)}


def search_api(conn: sqlite3.Connection, cfg: dict, query: str, course: str | None = None,
               mode: str | None = None, k: int | None = None) -> dict:
    query = (query or "").strip()
    if not query:
        return {"query": query, "results": [], "method": None, "message": "Type a question or keywords."}
    results, method = search(conn, cfg, query, course=course or None, k=k, mode=mode)
    ids = {r.chunk_id for r in results}
    item_of = {}
    if ids:
        q = f"SELECT id, item_id FROM chunks WHERE id IN ({','.join('?' * len(ids))})"
        item_of = {r["id"]: r["item_id"] for r in conn.execute(q, list(ids))}
    out = []
    for r in results:
        d = r.to_dict()
        item_id = item_of.get(r.chunk_id)
        d["item_id"] = item_id
        d["citation"] = r.citation()
        d["open_url"] = f"/files/{item_id}#page={r.page or 1}"
        d["thumb_url"] = f"/thumb/{item_id}/{r.page or 1}.png"
        out.append(d)
    return {"query": query, "terms": terms(query), "method": method, "results": out,
            "message": None if out else NOT_FOUND}


def chat_preview(conn: sqlite3.Connection, cfg: dict, message: str, course: str | None = None,
                 assignment_id: int | None = None) -> dict:
    """Phase 3 stand-in: no model yet, so the reply is retrieval only, shaped guide-first.

    It never writes an answer. It points to where the material covers the question, which is
    the same behaviour the real tutor must keep for graded work.
    """
    assignment = None
    if assignment_id:
        row = conn.execute("SELECT a.*, co.name AS course FROM assignments a JOIN courses co ON co.id = a.course_id "
                           "WHERE a.id = ?", (assignment_id,)).fetchone()
        if row:
            assignment = dict(row)
            course = course or row["course"]
    found = search_api(conn, cfg, message, course=course, k=3)
    if not found["results"]:
        text = (f"{NOT_FOUND} Try other keywords, or check that this course's files are ingested. "
                "I won't guess without a source.")
    else:
        first = found["results"][0]
        text = ("Here's where your material covers this. Read these first, then tell me how you'd "
                f"approach it and I'll check your reasoning. Start with {first['citation']}.")
    return {"reply": text, "sources": found["results"], "assignment": assignment, "course": course,
            "mode": "preview", "local": True}


# ---- Dashboard settings (theme, layout, tabs). The front end owns the shape; the server only
# checks it is a small JSON object, so new options need no server change.
SETTINGS_KEY = "ui"
MAX_SETTINGS_BYTES = 20_000


def get_settings(conn: sqlite3.Connection) -> dict:
    row = conn.execute("SELECT value, updated_at FROM settings WHERE key = ?", (SETTINGS_KEY,)).fetchone()
    return {"settings": json.loads(row["value"]) if row else {}, "updated_at": row["updated_at"] if row else None}


def save_settings(conn: sqlite3.Connection, settings) -> dict:
    if not isinstance(settings, dict):
        raise ValueError("settings must be a JSON object")
    blob = json.dumps(settings, separators=(",", ":"))
    if len(blob) > MAX_SETTINGS_BYTES:
        raise ValueError("settings too large")
    conn.execute("INSERT INTO settings(key, value, updated_at) VALUES (?, ?, datetime('now')) "
                 "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
                 (SETTINGS_KEY, blob))
    conn.commit()
    return get_settings(conn)
