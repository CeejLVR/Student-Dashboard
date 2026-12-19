"""Syllabus parsing (plan: Tracker > Syllabus parsing) with a review step before anything is saved.

1. parse_syllabus(): text comes out of the PDF locally (PyMuPDF), then one cloud job
   (common/cloud.run, job type "syllabus") turns it into structured dates, weights, topics and the
   AI-use policy. The result is stored as a *draft*. Nothing touches assignments or exams yet.
   The same file (by SHA-256) is never sent twice: an existing draft is returned instead.
2. The dashboard (or `cli.py syllabus --apply`) shows the draft for review and edit.
3. apply_draft() saves the reviewed version. Re-applying updates items with the same title in the
   same course instead of duplicating them.

The original PDF is only read.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import date
from pathlib import Path
from typing import Callable

from common import cloud
from tracker import store

MAX_CHARS = 80_000  # a long syllabus is ~15k; this keeps a pasted textbook from going out by mistake

# Nullable fields use anyOf (listed as supported for structured outputs); no min/max constraints,
# which structured outputs do not support. Ranges are checked in normalise() / store instead.
_str = {"anyOf": [{"type": "string"}, {"type": "null"}]}
_num = {"anyOf": [{"type": "number"}, {"type": "null"}]}
_int = {"anyOf": [{"type": "integer"}, {"type": "null"}]}


def _obj(props: dict) -> dict:
    return {"type": "object", "additionalProperties": False, "properties": props, "required": list(props)}


SCHEMA = _obj({
    "course": _obj({"code": _str, "name": _str, "term": _str,
                    "ai_policy": _str,
                    "ai_policy_level": {"type": "string", "enum": list(store.POLICY_LEVELS)},
                    "ai_policy_page": _int}),
    "grade_categories": {"type": "array", "items": _obj({
        "name": {"type": "string"}, "weight": {"type": "number"}, "drop_lowest": _int, "page": _int})},
    "assignments": {"type": "array", "items": _obj({
        "title": {"type": "string"}, "kind": {"type": "string", "enum": list(store.KINDS)},
        "category": _str, "due": _str, "weight": _num, "description": _str, "page": _int})},
    "exams": {"type": "array", "items": _obj({
        "title": {"type": "string"}, "date": _str, "duration_min": _int, "weight": _num, "category": _str,
        "location": _str, "topics": _str, "page": _int})},
    "topics": {"type": "array", "items": _obj({"week": _int, "name": {"type": "string"}, "page": _int})},
    "warnings": {"type": "array", "items": {"type": "string"}},
})

SYSTEM = ("You extract structured course data from a university syllabus. Use only what the text says. "
          "Never invent a date, weight or policy. When something is missing, ambiguous or 'TBD', leave the field "
          "null and add a short warning. Every item carries the page number (from the === Page N === markers) "
          "where you found it.")


def prompt_for(course_name: str, today: date) -> str:
    return (
        f"Course: {course_name}. Today is {today.isoformat()}. The syllabus text is on stdin, with page markers.\n"
        "Return JSON matching the schema:\n"
        "- Dates are local time in America/New_York, no time zone suffix. Use YYYY-MM-DDTHH:MM when a time is "
        "given (11:59 pm -> T23:59), YYYY-MM-DD when only a day is given. When the year is not written, use the "
        "term's year (the next occurrence on or after today if the term is unclear).\n"
        "- grade_categories: the grading breakdown in percent of the final grade (e.g. Homework 20).\n"
        "- assignments: every dated deliverable. weight = percent of the final grade for this one item if the "
        "syllabus states it, else null (it will be split from its category). category = matching grade "
        "category name. Recurring items (\"weekly quizzes every Friday\") become one item per date only when "
        "the dates are listed; otherwise add a warning instead.\n"
        "- exams: midterms and the final. Put 'Final' in the final exam's title.\n"
        "- topics: the week-by-week schedule of lecture topics.\n"
        "- course.ai_policy: the syllabus's rules on AI tools (ChatGPT, Copilot, generative AI), quoted or "
        "closely summarised in at most 3 sentences; ai_policy_level = allowed, limited, prohibited, or "
        "unstated when the syllabus says nothing."
    )


def pdf_text(path: Path) -> tuple[str, int]:
    import pymupdf

    parts = []
    with pymupdf.open(path) as doc:
        n = doc.page_count
        for i, page in enumerate(doc, start=1):
            parts.append(f"=== Page {i} ===\n{page.get_text().strip()}")
    return "\n\n".join(parts), n


Runner = Callable[..., cloud.CloudResult]


def parse_syllabus(conn: sqlite3.Connection, cfg: dict, pdf: Path, course_name: str, *,
                   file_name: str | None = None, force: bool = False, runner: Runner | None = None,
                   today: date | None = None) -> dict:
    """Parse one syllabus PDF into a pending draft. Raises cloud.CloudDisabled / cloud.CloudError."""
    course_name = store._text(course_name, "course", 200, required=True)
    data = Path(pdf).read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    if not force:
        row = conn.execute("SELECT id FROM syllabus_drafts WHERE sha256 = ? AND course_name = ? AND status != "
                           "'discarded' ORDER BY id DESC LIMIT 1", (sha, course_name)).fetchone()
        if row:
            d = get_draft(conn, row["id"])
            d["cached"] = True
            return d
    text, pages = pdf_text(Path(pdf))
    if len(text.replace("=", "").strip()) < 200:
        raise ValueError("This PDF has almost no text layer (scanned?). OCR it first, or type the dates in.")
    if len(text) > MAX_CHARS:
        raise ValueError(f"This PDF has {len(text):,} characters of text; a syllabus is usually under "
                         f"{MAX_CHARS:,}. Is it the right file?")
    run = runner or cloud.run
    result = run(conn, cfg, "syllabus", prompt_for(course_name, today or date.today()),
                 schema=SCHEMA, system=SYSTEM, stdin_text=text)
    parsed = result.structured
    if not isinstance(parsed, dict):
        raise cloud.CloudError("the model returned no structured syllabus data")
    parsed = normalise(parsed)
    parsed["pages"] = pages
    cur = conn.execute("INSERT INTO syllabus_drafts(course_name, file_name, sha256, draft, provider, model) "
                       "VALUES (?, ?, ?, ?, ?, ?)", (course_name, file_name or Path(pdf).name, sha,
                                                     json.dumps(parsed), result.provider, result.model))
    conn.commit()
    d = get_draft(conn, cur.lastrowid)
    d["cached"] = False
    return d


def normalise(p: dict) -> dict:
    """Fill missing keys and flag dates that do not parse, so the review form always has every field."""
    out = {"course": dict(p.get("course") or {}), "grade_categories": [], "assignments": [], "exams": [],
           "topics": [], "warnings": [str(w) for w in (p.get("warnings") or [])]}
    out["course"].setdefault("ai_policy_level", "unstated")
    for c in p.get("grade_categories") or []:
        out["grade_categories"].append({"name": c.get("name"), "weight": c.get("weight"),
                                        "drop_lowest": c.get("drop_lowest") or 0, "page": c.get("page")})
    for a in p.get("assignments") or []:
        item = {k: a.get(k) for k in ("title", "kind", "category", "due", "weight", "description", "page")}
        item["kind"] = item["kind"] if item["kind"] in store.KINDS else "other"
        item["include"] = True
        _check_date(item, "due", out["warnings"])
        out["assignments"].append(item)
    for e in p.get("exams") or []:
        item = {k: e.get(k) for k in ("title", "date", "duration_min", "weight", "category", "location", "topics",
                                      "page")}
        item["include"] = True
        _check_date(item, "date", out["warnings"])
        out["exams"].append(item)
    for t in p.get("topics") or []:
        out["topics"].append({"week": t.get("week"), "name": t.get("name"), "page": t.get("page"), "include": True})
    # Shown in the review form, so a split that looks wrong (one listed lab carrying all of "Labs") is caught.
    fill_weights(out["grade_categories"], out["assignments"] + out["exams"])
    return out


def fill_weights(cats: list[dict], items: list[dict]) -> None:
    """Give items with no weight an even share of their grade category (what is left after fixed weights)."""
    cat_w = {str(c["name"]).lower(): c["weight"] for c in cats if c.get("name") and c.get("weight") is not None}
    groups: dict[str, list] = {}
    for it in items:
        if it.get("category") and (it.get("include", True)):
            groups.setdefault(str(it["category"]).lower(), []).append(it)
    for name, group in groups.items():
        if name not in cat_w:
            continue
        free = [i for i in group if i.get("weight") is None]
        if free:
            fixed = sum(i["weight"] for i in group if i.get("weight") is not None)
            share = round(max(0.0, cat_w[name] - fixed) / len(free), 2)
            for i in free:
                i["weight"] = share
                i["weight_from_category"] = True


def _check_date(item: dict, key: str, warnings: list) -> None:
    try:
        item[key] = store.clean_when(item.get(key), key, required=False)
    except ValueError:
        warnings.append(f"Could not read the date \"{item.get(key)}\" for {item.get('title')}; fill it in.")
        item[key] = None
    if not item[key]:
        item["include"] = False  # nothing undated is saved unless the reviewer adds a date


def get_draft(conn: sqlite3.Connection, draft_id: int) -> dict:
    row = conn.execute("SELECT * FROM syllabus_drafts WHERE id = ?", (draft_id,)).fetchone()
    if not row:
        raise KeyError(f"draft {draft_id}")
    d = dict(row)
    d["draft"] = json.loads(d["draft"])
    return d


def list_drafts(conn: sqlite3.Connection, status: str = "pending") -> list[dict]:
    rows = conn.execute("SELECT id, course_name, file_name, status, created_at FROM syllabus_drafts "
                        "WHERE status = ? ORDER BY id DESC", (status,)).fetchall()
    return [dict(r) for r in rows]


def discard_draft(conn: sqlite3.Connection, draft_id: int) -> dict:
    cur = conn.execute("UPDATE syllabus_drafts SET status = 'discarded' WHERE id = ? AND status = 'pending'",
                       (draft_id,))
    if cur.rowcount == 0:
        raise KeyError(f"pending draft {draft_id}")
    conn.commit()
    return {"discarded": draft_id}


def apply_draft(conn: sqlite3.Connection, draft_id: int, reviewed: dict | None = None) -> dict:
    """Save the reviewed draft. `reviewed` is the edited draft from the review form (else the stored one).

    Items with include = false are skipped. Weights left empty are split evenly from their grade
    category. An item whose title already exists in the course is updated, not duplicated.
    Everything happens in one transaction: a validation error saves nothing.
    """
    row = get_draft(conn, draft_id)
    if row["status"] != "pending":
        raise ValueError(f"draft {draft_id} is already {row['status']}")
    d = normalise_reviewed(reviewed if reviewed is not None else row["draft"])
    c = d["course"]
    counts = {"assignments_added": 0, "assignments_updated": 0, "exams_added": 0, "exams_updated": 0,
              "topics_added": 0, "categories": 0}
    try:
        crow = conn.execute("SELECT id FROM courses WHERE name = ?", (row["course_name"],)).fetchone()
        course_fields = {k: c.get(k) for k in ("code", "term", "ai_policy", "ai_policy_level") if c.get(k)}
        if crow:
            course_id = crow["id"]
            if course_fields:
                store.save_course_nocommit(conn, course_fields, course_id)
        else:
            course_id = store.save_course_nocommit(conn, {"name": row["course_name"], **course_fields})
        conn.execute("UPDATE courses SET syllabus_path = ? WHERE id = ?", (row["file_name"], course_id))

        cats = [x for x in d["grade_categories"] if x.get("name") and x.get("weight") is not None]
        if cats:
            store.set_categories(conn, course_id, cats)
            counts["categories"] = len(cats)

        chosen = [("assignment", a) for a in d["assignments"] if a.get("include")] + \
                 [("exam", e) for e in d["exams"] if e.get("include")]
        fill_weights(cats, [it for _, it in chosen])

        for kind, it in chosen:
            when_key, col = ("due", "due_at") if kind == "assignment" else ("date", "exam_at")
            if not it.get(when_key):
                raise ValueError(f"\"{it.get('title')}\" has no date. Add one or untick it.")
            data = {"course_id": course_id, "title": it.get("title"), col: it[when_key], "weight": it.get("weight"),
                    "category": it.get("category"), "source": f"syllabus:{draft_id}"}
            if kind == "assignment":
                data.update(kind=it.get("kind") or "other", description=it.get("description"))
            else:
                data.update(location=it.get("location"), topics=it.get("topics"), duration_min=it.get("duration_min"))
            table = "assignments" if kind == "assignment" else "exams"
            existing = conn.execute(f"SELECT id FROM {table} WHERE course_id = ? AND lower(title) = lower(?)",
                                    (course_id, str(it.get("title") or "").strip())).fetchone()
            if existing:
                data.pop("course_id")
                table_, fields_fn = store.TABLES[kind]
                f = fields_fn(conn, data, creating=False)
                conn.execute(f"UPDATE {table_} SET {', '.join(k + ' = ?' for k in f)} WHERE id = ?",
                             [*f.values(), existing["id"]])
                counts[f"{table}_updated"] += 1
            else:
                store.create_item(conn, kind, data, commit=False)
                counts[f"{table}_added"] += 1

        for t in d["topics"]:
            if not t.get("include") or not t.get("name"):
                continue
            if not conn.execute("SELECT 1 FROM topics WHERE course_id = ? AND lower(name) = lower(?)",
                                (course_id, t["name"])).fetchone():
                conn.execute("INSERT INTO topics(course_id, name, week) VALUES (?, ?, ?)",
                             (course_id, str(t["name"])[:200], t.get("week")))
                counts["topics_added"] += 1
        conn.execute("UPDATE syllabus_drafts SET status = 'applied', applied_at = datetime('now'), draft = ? "
                     "WHERE id = ?", (json.dumps(d), draft_id))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return {"course_id": course_id, **counts}


def normalise_reviewed(d) -> dict:
    if not isinstance(d, dict):
        raise ValueError("reviewed draft must be a JSON object")
    out = {"course": d.get("course") or {}, "warnings": d.get("warnings") or []}
    for key in ("grade_categories", "assignments", "exams", "topics"):
        v = d.get(key) or []
        if not isinstance(v, list) or not all(isinstance(x, dict) for x in v):
            raise ValueError(f"{key} must be a list of objects")
        out[key] = [dict(x) for x in v]
    for x in out["grade_categories"]:
        x["weight"] = store._pct(x.get("weight"), f"{x.get('name')} weight")
    for x in out["assignments"] + out["exams"]:
        x["weight"] = store._pct(x.get("weight"), f"{x.get('title')} weight")
    return out
