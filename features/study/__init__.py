"""The Study feature: routes, agent actions, search and demo data. The logic lives in the study/ package."""
from __future__ import annotations

from datetime import timedelta

from common.features import Feature, NotFound, Response
from study import anki, cards, exams, focus, planner, quiz, schema, stats, topics
from study.util import iso, prefs, save_prefs

feature = Feature("study", title="Study", icon="study", files=["study_media"])


@feature.migrate
def migrate(conn):
    schema.ensure(conn)


def _day(ctx):
    return ctx.now.replace(hour=0, minute=0, second=0)


# ---------------------------------------------------------------- the page

@feature.get()
def home(ctx):
    """Everything the Plan tab needs. Also keeps the fields the old Study page had."""
    today = _day(ctx)
    week_end = today + timedelta(days=prefs(ctx.conn)["horizon_days"])
    schema.adopt_loose_cards(ctx.conn)
    return {"sessions": planner.with_clashes(ctx.conn, planner.sessions(ctx.conn, today, week_end), ctx.now), "due": cards.due_count(ctx.conn, None, ctx.now),
            "exams": exams.upcoming(ctx.conn, ctx.now), "focus": focus.current(ctx.conn, ctx.now),
            "week": stats.week(ctx.conn, ctx.now), "streak": stats.streak(ctx.conn, ctx.now),
            "work": [{k: (iso(v) if k in ("due", "from") else v) for k, v in w.items()}
                     for w in planner.assignment_work(ctx.conn, ctx.now)]}


@feature.get("lists")
def lists(ctx):
    """Courses, topics, assignments and preferences for the pickers."""
    return {"topics": [dict(r) for r in ctx.conn.execute("SELECT id, name, week, course_id FROM topics ORDER BY course_id, week, id")],
            "courses": [dict(r) for r in ctx.conn.execute("SELECT id, name, code FROM courses ORDER BY name")],
            "assignments": [dict(r) for r in ctx.conn.execute("SELECT id, title, course_id FROM assignments WHERE "
                            "COALESCE(status, 'todo') IN ('todo', 'in_progress') ORDER BY due_at")],
            "causes": quiz.CAUSES, "levels": topics.LEVELS, "prefs": prefs(ctx.conn)}


@feature.post("prefs")
def set_prefs(ctx):
    return save_prefs(ctx.conn, ctx.body)


# ---------------------------------------------------------------- flashcards

@feature.get("decks")
def deck_list(ctx):
    schema.adopt_loose_cards(ctx.conn)
    return cards.decks(ctx.conn, ctx.now)


@feature.get("queue")
def card_queue(ctx):
    f = dict(ctx.query)
    if f.get("exam_id"):
        exam = exams._row(ctx.conn, int(f["exam_id"]))
        f["topic_ids"] = exams.exam_topic_ids(ctx.conn, exam)[0]
        f["course_id"] = exam["course_id"]
    return cards.queue(ctx.conn, f, "cram" if f.get("mode") == "cram" else "review", ctx.now)


@feature.get("cards")
def card_list(ctx):
    return cards.browse(ctx.conn, ctx.query, ctx.now)


@feature.post("notes")
def note_new(ctx):
    return cards.save_note(ctx.conn, ctx.cfg, ctx.body)


@feature.get("notes/<int:id>")
def note_get(ctx, id):
    return cards.get_note(ctx.conn, id)


@feature.post("notes/<int:id>")
def note_edit(ctx, id):
    return cards.save_note(ctx.conn, ctx.cfg, ctx.body, id)


@feature.delete("notes/<int:id>")
def note_delete(ctx, id):
    return cards.delete_notes(ctx.conn, [id])


@feature.post("notes/bulk", limit=3_000_000)
def note_bulk(ctx):
    return cards.bulk_add(ctx.conn, ctx.cfg, ctx.body)


@feature.post("cards/<int:id>")
def card_change(ctx, id):
    return cards.card_action(ctx.conn, id, ctx.body, ctx.now)


@feature.post("cards/<int:id>/review")
def card_review(ctx, id):
    return cards.review(ctx.conn, id, ctx.body.get("rating"), ctx.body.get("seconds", 0), ctx.body.get("mode", "review"), ctx.now)


@feature.post("reviews/<int:id>/undo")
def review_undo(ctx, id):
    return cards.undo(ctx.conn, id)


@feature.post("media", raw=True, limit=cards.MAX_MEDIA + 1)
def media_add(ctx):
    return cards.save_media(ctx.cfg, ctx.body)


@feature.get("media/<name>")
def media_get(ctx, name):
    p = cards.media_path(ctx.cfg, name)
    if not p:
        raise NotFound("picture not found")
    kind = {".jpg": "jpeg"}.get(p.suffix, p.suffix[1:])
    return Response(p.read_bytes(), f"image/{kind}", headers={"Cache-Control": "max-age=31536000, immutable"})


@feature.post("anki", upload=True, limit=2_000_000_000)
def anki_import(ctx):
    return anki.import_apkg(ctx.conn, ctx.cfg, ctx.upload, ctx.query)


@feature.get("anki")
def anki_export(ctx):
    body, name = anki.export_apkg(ctx.conn, ctx.cfg, int(ctx.query.get("course_id") or 0) or None)
    return Response.download(body, name)


# ---------------------------------------------------------------- questions, quizzes, mistakes

@feature.get("questions")
def question_list(ctx):
    return {"questions": quiz.questions(ctx.conn, ctx.query)}


@feature.post("questions")
def question_new(ctx):
    return quiz.save_question(ctx.conn, ctx.body)


@feature.post("questions/import")
def question_import(ctx):
    return quiz.import_questions(ctx.conn, ctx.body)


@feature.post("questions/<int:id>")
def question_edit(ctx, id):
    return quiz.save_question(ctx.conn, ctx.body, id)


@feature.delete("questions/<int:id>")
def question_delete(ctx, id):
    return quiz.delete_question(ctx.conn, id)


@feature.get("quizzes")
def quiz_list(ctx):
    return {"quizzes": quiz.quizzes(ctx.conn)}


@feature.post("quizzes")
def quiz_new(ctx):
    return quiz.build(ctx.conn, ctx.body)


@feature.get("quizzes/<int:id>")
def quiz_get(ctx, id):
    return quiz.get_quiz(ctx.conn, id)


@feature.post("quizzes/<int:id>/answer")
def quiz_answer(ctx, id):
    return quiz.answer(ctx.conn, id, ctx.body)


@feature.post("quizzes/<int:id>/finish")
def quiz_finish(ctx, id):
    return quiz.finish(ctx.conn, id)


@feature.delete("quizzes/<int:id>")
def quiz_delete(ctx, id):
    return quiz.delete_quiz(ctx.conn, id)


@feature.get("mistakes")
def mistake_list(ctx):
    return quiz.mistakes(ctx.conn, ctx.query)


@feature.post("mistakes")
def mistake_new(ctx):
    return quiz.save_mistake(ctx.conn, ctx.body)


@feature.post("mistakes/<int:id>")
def mistake_edit(ctx, id):
    return quiz.save_mistake(ctx.conn, ctx.body, id)


@feature.delete("mistakes/<int:id>")
def mistake_delete(ctx, id):
    return quiz.delete_mistake(ctx.conn, id)


# ---------------------------------------------------------------- focus timer

@feature.get("focus")
def focus_get(ctx):
    return {"active": focus.current(ctx.conn, ctx.now), "recent": focus.recent(ctx.conn)}


@feature.post("focus")
def focus_start(ctx):
    return {"active": focus.start(ctx.conn, ctx.body)}


@feature.post("focus/active")
def focus_change(ctx):
    return focus.change(ctx.conn, ctx.body)


@feature.post("focus/log")
def focus_log(ctx):
    return focus.log(ctx.conn, ctx.body)


@feature.delete("focus/<int:id>")
def focus_delete(ctx, id):
    return focus.log(ctx.conn, {"delete": True}, id)


# ---------------------------------------------------------------- planner

@feature.post("plan")
def plan_build(ctx):
    return planner.replan(ctx.conn)


@feature.post("sessions")
def session_new(ctx):
    return planner.save_session(ctx.conn, ctx.body)


@feature.post("sessions/<int:id>")
def session_edit(ctx, id):
    return planner.save_session(ctx.conn, ctx.body, id)


@feature.delete("sessions/<int:id>")
def session_delete(ctx, id):
    return planner.save_session(ctx.conn, {"delete": True}, id)


@feature.post("assignments/<int:id>/minutes")
def assignment_minutes(ctx, id):
    return planner.set_assignment_minutes(ctx.conn, id, ctx.body.get("minutes"))


# ---------------------------------------------------------------- topics, exams, stats

@feature.get("topics")
def topic_list(ctx):
    return {"topics": topics.topics(ctx.conn, int(ctx.query.get("course_id") or 0) or None)}


@feature.post("topics")
def topic_new(ctx):
    return topics.save_topic(ctx.conn, ctx.body)


@feature.post("topics/bulk")
def topic_bulk(ctx):
    return topics.bulk_add(ctx.conn, ctx.body.get("course_id"), ctx.body.get("text"))


@feature.get("topics/<int:id>")
def topic_get(ctx, id):
    return topics.detail(ctx.conn, id)


@feature.post("topics/<int:id>")
def topic_edit(ctx, id):
    return topics.save_topic(ctx.conn, ctx.body, id)


@feature.delete("topics/<int:id>")
def topic_delete(ctx, id):
    return topics.delete_topic(ctx.conn, id)


@feature.post("topics/<int:id>/confidence")
def topic_rate(ctx, id):
    return topics.rate(ctx.conn, id, ctx.body.get("level"))


@feature.post("topics/<int:id>/recall")
def topic_recall(ctx, id):
    return topics.save_recall(ctx.conn, id, ctx.body.get("text"))


@feature.get("exams")
def exam_list(ctx):
    return {"exams": exams.upcoming(ctx.conn, ctx.now, coverage=True)}


@feature.post("exams/<int:id>")
def exam_edit(ctx, id):
    return exams.save(ctx.conn, id, ctx.body)


@feature.get("stats")
def stats_get(ctx):
    return stats.stats(ctx.conn, ctx.now)


# ---------------------------------------------------------------- search and agents

@feature.search
def search(ctx, q, limit):
    out = [{"title": c["front"][:90], "snippet": c["back"][:160], "meta": f"Flashcard {c['code']}".strip(), "icon": "cards",
            "url": f"#/study/cards?note={c['note_id']}"} for c in cards.browse(ctx.conn, {"q": q}, ctx.now)["cards"][:limit]]
    rows = ctx.conn.execute("SELECT id, prompt, correct, status FROM study_mistakes WHERE instr(lower(prompt || ' ' || fix), lower(?)) "
                            "ORDER BY updated_at DESC LIMIT ?", (q, limit)).fetchall()
    out += [{"title": r["prompt"][:90], "snippet": r["correct"][:160], "meta": "Mistake log", "icon": "alert",
             "url": f"#/study/mistakes?status={r['status']}"} for r in rows]
    return out[:limit]


_REF = {"course_id": {"type": "integer"}, "topic_id": {"type": "integer"}}


@feature.tool("overview", "What to study now: today's plan, cards due, upcoming exams with readiness, and open work.")
def tool_overview(ctx):
    d = home(ctx)
    d["sessions"] = [s for s in d["sessions"] if s["planned_start"][:10] == ctx.now.date().isoformat()]
    return d


@feature.tool("topics", "List syllabus topics with ids, confidence, readiness and gaps.", {"course_id": {"type": "integer"}})
def tool_topics(ctx, course_id=None):
    return {"topics": topics.topics(ctx.conn, course_id)}


@feature.tool("add_card", "Make a flashcard. kind: basic, reversed, or cloze (front holds {{c1::hidden}} text).",
              {"kind": {"type": "string"}, "front": {"type": "string"}, "back": {"type": "string"},
               "tags": {"type": "string"}, **_REF}, required=["front"], writes=True)
def tool_add_card(ctx, **args):
    return cards.save_note(ctx.conn, ctx.cfg, args)


@feature.tool("add_question", "Add a practice question. kind: choice (choices list, answer = list of right indexes), "
              "truefalse, numeric (answer like 4.7k, tolerance in percent), short, or worked.",
              {"kind": {"type": "string"}, "prompt": {"type": "string"}, "choices": {"type": "array", "items": {"type": "string"}},
               "answer": {}, "tolerance": {"type": "number"}, "explanation": {"type": "string"}, **_REF},
              required=["kind", "prompt", "answer"], writes=True)
def tool_add_question(ctx, **args):
    return quiz.save_question(ctx.conn, args)


@feature.tool("mistakes", "Read the open mistake log, with the most common causes.", {"course_id": {"type": "integer"}})
def tool_mistakes(ctx, course_id=None):
    return quiz.mistakes(ctx.conn, {"course_id": course_id})


@feature.tool("replan", "Rebuild the study plan from deadlines, grade weights and weak topics.", writes=True)
def tool_replan(ctx):
    return planner.replan(ctx.conn)


@feature.demo
def demo(ctx):
    from features.study.demo import seed

    seed(ctx)
