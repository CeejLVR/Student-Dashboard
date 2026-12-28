import json
from datetime import datetime, timedelta

import pytest

from common.config import load_config
from common.db import connect
from study import anki, cards, exams, focus, planner, quiz, schema, stats, topics
from study.util import iso, parse_windows, prefs, save_prefs

NOW = datetime(2027, 2, 1, 9, 0)  # a Monday
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 40


@pytest.fixture
def db(tmp_path):
    cfg = load_config()
    cfg["paths"]["data_dir"] = str(tmp_path)
    conn = connect(tmp_path)
    schema.ensure(conn)
    conn.execute("INSERT INTO courses(id, name, code) VALUES (1, 'EE 202 Circuits', 'EE 202'), (2, 'CSE 341 Org', 'CSE 341')")
    conn.execute("INSERT INTO topics(id, course_id, name, week) VALUES (1, 1, 'Nodal analysis', 2), (2, 1, 'Thevenin equivalents', 3), "
                 "(3, 2, 'Caches', 5), (4, 2, 'Pipelining', 3)")
    conn.commit()
    yield conn, cfg
    conn.close()


def add(conn, cfg, front="q", back="a", **kw):
    return cards.save_note(conn, cfg, {"kind": "basic", "front": front, "back": back, "topic_id": 1, **kw}, now=NOW)


def test_schema_is_repeatable_and_adopts_old_cards(db):
    conn, _ = db
    conn.execute("INSERT INTO cards(topic_id, front, back, fsrs_state) VALUES (3, 'f', 'b', ?)", (json.dumps({"due": iso(NOW)}),))
    schema.ensure(conn)
    schema.ensure(conn)
    c = cards.queue(conn, {}, now=NOW)["cards"]
    assert [(x["front"], x["code"]) for x in c] == [("f", "CSE 341")]


def test_review_follows_the_button_and_undo_restores(db):
    conn, cfg = db
    cid = add(conn, cfg)["cards"][0]
    q = cards.queue(conn, {}, now=NOW)["cards"][0]
    assert q["next"][:3] == ["1m", "6m", "10m"]
    before = dict(conn.execute("SELECT * FROM cards WHERE id = ?", (cid,)).fetchone())
    r = cards.review(conn, cid, 4, 5, now=NOW)
    due = datetime.fromisoformat(r["due_at"])
    assert r["state"] == "review" and f"{(due - NOW).days}d" == q["next"][3]
    assert cards.queue(conn, {}, now=NOW)["cards"] == []
    assert cards.queue(conn, {}, now=due)["cards"]
    cards.undo(conn, r["review_id"])
    assert dict(conn.execute("SELECT * FROM cards WHERE id = ?", (cid,)).fetchone()) == before


def test_cram_does_not_move_schedule(db):
    conn, cfg = db
    cid = add(conn, cfg)["cards"][0]
    due = cards.review(conn, cid, 4, now=NOW)["due_at"]
    cards.review(conn, cid, 1, mode="cram", now=NOW)
    assert cards.get_card(conn, cid)["due_at"] == due


def test_cloze_cards_and_edit_keeps_progress(db):
    conn, cfg = db
    n = cards.save_note(conn, cfg, {"kind": "cloze", "front": "{{c1::IF}} then {{c2::ID::stage}}"}, now=NOW)
    a, b = (cards.get_card(conn, i) for i in n["cards"])
    assert a["front"] == "[…] then ID" and b["front"] == "IF then [stage]" and b["back"] == "IF then **ID**"
    cards.review(conn, a["id"], 4, now=NOW)
    n2 = cards.save_note(conn, cfg, {"front": "{{c1::IF}} only"}, n["id"], now=NOW)
    assert n2["cards"] == [a["id"]] and cards.get_card(conn, a["id"])["reps"] == 1
    with pytest.raises(ValueError):
        cards.save_note(conn, cfg, {"kind": "cloze", "front": "nothing hidden"})


def test_siblings_wait_and_new_limit(db):
    conn, cfg = db
    cards.save_note(conn, cfg, {"kind": "reversed", "front": "x", "back": "y"}, now=NOW)
    assert len(cards.queue(conn, {}, now=NOW)["cards"]) == 1
    for i in range(5):
        add(conn, cfg, f"q{i}")
    save_prefs(conn, {"new_per_day": 3})
    assert cards.due_count(conn, None, NOW)["new"] == 3
    cards.review(conn, cards.queue(conn, {}, now=NOW)["cards"][0]["id"], 4, now=NOW)
    assert cards.due_count(conn, None, NOW)["new"] == 2


def test_image_cards_and_media_checks(db):
    conn, cfg = db
    name = cards.save_media(cfg, PNG)["name"]
    n = cards.save_note(conn, cfg, {"kind": "image", "image": name, "masks": [
        {"x": .1, "y": .1, "w": .2, "h": .1, "label": "ALU"}, {"x": .5, "y": .1, "w": .2, "h": .1, "label": "PC"}]})
    assert [cards.get_card(conn, i)["back"] for i in n["cards"]] == ["ALU", "PC"]
    with pytest.raises(ValueError):
        cards.save_media(cfg, b"<svg onload=alert(1)>")
    assert cards.media_path(cfg, "../studyhub.db") is None


def test_bulk_add(db):
    conn, cfg = db
    r = cards.bulk_add(conn, cfg, {"text": "KCL\tcurrents sum to zero\nKVL :: voltages sum to zero\nbad line\nThe {{c1::PC}} holds it",
                                   "course_id": 1})
    assert r == {"added": 3, "skipped_lines": [3]}


@pytest.mark.parametrize("given,answer,ok", [
    ("4700", "4.7k", True), ("4.7 kΩ", "4.7k ohm", True), ("0.01 A", "10 mA", True), ("10 mV", "10 mA", False), ("10", "10 V", True),
    ("3/4", "0.75", True), ("0x1F", "31", True), ("1.2e-3 s", "1.2 ms", True), ("5.2", "5", False), ("", "5", False), ("abc", "5", False)])
def test_numeric_answers(given, answer, ok):
    assert quiz.numeric_ok(given, answer, 1) is ok


def test_quiz_hides_answers_logs_and_clears_mistakes(db):
    conn, _ = db
    r = quiz.import_questions(conn, {"topic_id": 1, "text": "Pick b?\nA) a\n*B) b\nE: because\n\nR?\n= 4.7k ± 5%\n\nNo answer here"})
    assert r["added"] == 2 and len(r["problems"]) == 1
    z = quiz.build(conn, {"source": "questions", "count": 5}, seed=1)
    assert not any("answer" in i or "explanation" in i for i in z["items"])
    for pos, it in enumerate(z["items"]):
        given = [it["choices"].index("a")] if it["kind"] == "choice" else "4.8k"
        z = quiz.answer(conn, z["id"], {"pos": pos, "given": given})
    z = quiz.finish(conn, z["id"])
    assert z["score"] == 50
    m = quiz.mistakes(conn, {})["mistakes"]
    assert len(m) == 1 and m[0]["mine"] == "a" and m[0]["correct"].startswith("b")
    for _ in range(2):
        z = quiz.build(conn, {"source": "mistakes"})
        quiz.answer(conn, z["id"], {"pos": 0, "given": [z["items"][0]["choices"].index("b")]})
        quiz.finish(conn, z["id"])
    assert quiz.mistakes(conn, {})["counts"] == {"open": 0, "fixed": 1}


def test_exam_mode_counts_blanks(db):
    conn, _ = db
    quiz.import_questions(conn, {"text": "one\n= true\n\ntwo\n= true"})
    z = quiz.build(conn, {"mode": "exam", "source": "questions", "minutes": 10})
    z = quiz.answer(conn, z["id"], {"pos": 0, "given": "true"})
    assert z["items"][0]["correct"] is None and "answer" not in z["items"][0]
    assert quiz.finish(conn, z["id"])["score"] == 50


def test_focus_timer_pause_and_forgotten(db):
    conn, _ = db
    focus.start(conn, {"minutes": 25, "topic_id": 1}, NOW)
    with pytest.raises(ValueError):
        focus.start(conn, {}, NOW)
    focus.change(conn, {"action": "pause"}, NOW + timedelta(minutes=10))
    focus.change(conn, {"action": "resume"}, NOW + timedelta(minutes=30))
    r = focus.change(conn, {"action": "finish"}, NOW + timedelta(minutes=35))
    assert r["logged"]["minutes"] == 15 and r["logged"]["code"] == "EE 202"
    focus.start(conn, {"minutes": 25}, NOW)
    assert focus.current(conn, NOW + timedelta(hours=9)) is None
    assert focus.recent(conn)[0]["minutes"] == 25


def test_exam_topics_match_text():
    ts = [{"id": 1, "name": "Caches", "week": 5}, {"id": 2, "name": "Pipelining", "week": 3}]
    assert exams.match_topics("Pipeline, cache, quantum", ts) == ([2, 1], ["quantum"])
    assert exams.match_topics("Weeks 1-3", ts) == ([2], [])
    assert exams.match_topics("Everything", ts) == ([1, 2], [])


def _work(conn):
    conn.execute("INSERT INTO assignments(id, course_id, title, due_at, weight, kind, status, progress) VALUES "
                 "(1, 1, 'HW', '2027-02-02', 5, 'homework', 'todo', 0), (2, 1, 'Later', '2027-02-12T23:59', 5, 'homework', 'todo', 0), "
                 "(3, 1, 'Done', '2027-02-02', 5, 'homework', 'submitted', 1)")
    conn.execute("INSERT INTO exams(id, course_id, title, exam_at, weight, topics) VALUES (1, 2, 'Midterm', '2027-02-08T18:00', 25, 'Caches, pipelining')")
    conn.commit()


def test_plan_orders_by_deadline_respects_windows_and_locks(db):
    conn, _ = db
    _work(conn)
    r = planner.replan(conn, NOW)
    s = planner.sessions(conn, NOW, NOW + timedelta(days=14))
    assert r["made"] == len(s) and s[0]["assignment_id"] == 1
    assert not any(x["assignment_id"] == 3 for x in s)
    assert all(x["planned_end"] <= "2027-02-02T23:59" for x in s if x["assignment_id"] == 1)
    assert all(x["planned_end"] <= "2027-02-08T18:00:00" for x in s if x["exam_id"] == 1) and any(x["exam_id"] for x in s)
    for a, b in zip(s, s[1:]):
        assert a["planned_end"] <= b["planned_start"]
    for x in s:
        d = datetime.fromisoformat(x["planned_start"])
        e = datetime.fromisoformat(x["planned_end"])
        assert any(a <= d.hour * 60 + d.minute and e.hour * 60 + e.minute <= b
                   for a, b in parse_windows(prefs(conn)["windows"][str(d.weekday())]))
    moved = planner.save_session(conn, {"start": "2027-02-03T07:00", "minutes": 40}, s[1]["id"])
    planner.replan(conn, NOW)
    s2 = planner.sessions(conn, NOW, NOW + timedelta(days=14))
    assert [x for x in s2 if x["id"] == moved["id"]][0]["planned_start"] == "2027-02-03T07:00:00"
    total = lambda rows: sum(datetime.fromisoformat(x["planned_end"]).timestamp() - datetime.fromisoformat(x["planned_start"]).timestamp()
                             for x in rows if x["assignment_id"] == 1) / 60
    assert total(s2) <= 185


def test_plan_reports_what_does_not_fit(db):
    conn, _ = db
    _work(conn)
    save_prefs(conn, {"windows": {str(i): "" for i in range(7)}})
    r = planner.replan(conn, NOW)
    assert r["made"] == 0 and {x["title"] for x in r["short"]} == {"HW", "Later", "Midterm"}


def test_topics_flag_overconfidence_and_survive_delete(db):
    conn, cfg = db
    add(conn, cfg)
    quiz.import_questions(conn, {"topic_id": 1, "text": "\n\n".join(f"q{i}\n= true" for i in range(4))})
    z = quiz.build(conn, {"source": "questions"})
    for i in range(4):
        quiz.answer(conn, z["id"], {"pos": i, "given": "false"})
    topics.rate(conn, 1, 5)
    t = topics.topics(conn, 1)[0]
    assert "rated higher than your quiz results" in t["flags"] and t["quiz"] == 0
    assert stats.stats(conn)["overconfident"][0]["id"] == 1
    planner.save_session(conn, {"topic_id": 1, "start": "2027-02-03T07:00"})
    topics.delete_topic(conn, 1)
    assert conn.execute("SELECT COUNT(*) FROM cards").fetchone()[0] == 1


def test_topic_bulk(db):
    conn, _ = db
    assert topics.bulk_add(conn, 1, "Week 4: Op amps\n5. Filters\nNodal analysis\n- Bode plots")["added"] == 3


def test_stats_streak_and_no_double_count(db):
    conn, cfg = db
    cid = add(conn, cfg)["cards"][0]
    for d in (3, 2, 1):
        focus.log(conn, {"minutes": 30, "course_id": 1, "started_at": iso(NOW - timedelta(days=d))})
    focus.start(conn, {"minutes": 25, "course_id": 1}, NOW)
    cards.review(conn, cid, 3, 120, now=NOW + timedelta(minutes=5))
    focus.change(conn, {"action": "finish"}, NOW + timedelta(minutes=25))
    s = stats.stats(conn, NOW + timedelta(hours=1))
    assert s["streak"]["days"] == 4 and s["days"][-1]["minutes"] == 25 and s["days"][-1]["reviews"] == 1


def test_anki_round_trip(db, tmp_path):
    conn, cfg = db
    name = cards.save_media(cfg, PNG)["name"]
    add(conn, cfg, f"**bold** a < b $x^2$ ![](media:{name})", "line1\nline2")
    cards.save_note(conn, cfg, {"kind": "cloze", "front": "The {{c1::PC}} and {{c2::IR}}", "course_id": 1})
    cards.save_note(conn, cfg, {"kind": "reversed", "front": "a", "back": "b", "course_id": 1})
    learned = conn.execute("SELECT id FROM cards WHERE front LIKE 'The [%'").fetchone()[0]
    cards.review(conn, learned, 4, now=NOW)
    due = cards.get_card(conn, learned)["due_at"]
    body, _ = anki.export_apkg(conn, cfg)
    f = tmp_path / "d.apkg"
    f.write_bytes(body)
    conn.execute("DELETE FROM study_notes")
    r = anki.import_apkg(conn, cfg, f, {"course_id": 2})
    assert (r["added"], r["cards"], r["pictures"]) == (3, 5, 1)
    fronts = [x["note_front"] for x in conn.execute(cards.SELECT + " ORDER BY k.id")]
    assert fronts[0] == f"**bold** a < b $x^2$ ![](media:{name})" and "The {{c1::PC}} and {{c2::IR}}" in fronts
    back = cards.browse(conn, {"q": "PC"})["cards"]
    assert r["with_progress"] == 1
    kept = next(c for c in back if c["state"] == "review")
    assert kept["ord"] == 1 and kept["due_at"][:10] in (due[:10], iso(datetime.fromisoformat(due) - timedelta(days=1))[:10])
    assert anki.import_apkg(conn, cfg, f, {"course_id": 2})["already_here"] == 3


def test_anki_new_format_with_progress(db, tmp_path):
    import sqlite3
    import zipfile

    import zstandard
    conn, cfg = db
    p = tmp_path / "c.db"
    d = sqlite3.connect(p)
    d.executescript("""CREATE TABLE col(crt); INSERT INTO col VALUES (1700000000);
      CREATE TABLE notetypes(id, name, config); INSERT INTO notetypes VALUES (5, 'Basic', x'');
      CREATE TABLE fields(ntid, ord, name); INSERT INTO fields VALUES (5, 0, 'Front'), (5, 1, 'Back');
      CREATE TABLE templates(ntid, ord); INSERT INTO templates VALUES (5, 0);
      CREATE TABLE decks(id, name); INSERT INTO decks VALUES (9, 'A' || char(31) || 'B');
      CREATE TABLE notes(id, guid, mid, tags, flds); INSERT INTO notes VALUES (1, 'g1', 5, ' t1 ', 'Q<br><img src="a b.png">' || char(31) || 'A');
      CREATE TABLE cards(nid, did, odid, ord, type, queue, due, odue, ivl, factor, reps, lapses, data);
      INSERT INTO cards VALUES (1, 9, 0, 0, 2, 2, 1200, 0, 40, 2500, 7, 1, '{"s": 41.5, "d": 6.1}');""")
    d.commit()
    d.close()
    z = zstandard.ZstdCompressor()
    entry = b"\x0a\x07a b.png"
    with zipfile.ZipFile(tmp_path / "n.apkg", "w") as f:
        f.writestr("collection.anki21b", z.compress(p.read_bytes()))
        f.writestr("media", z.compress(b"\x0a" + bytes([len(entry)]) + entry))
        f.writestr("0", z.compress(PNG))
    r = anki.import_apkg(conn, cfg, tmp_path / "n.apkg", {})
    assert r["added"] == r["with_progress"] == r["pictures"] == 1
    row = conn.execute("SELECT * FROM cards").fetchone()
    assert row["state"] == "review" and json.loads(row["fsrs_state"])["stability"] == 41.5
    c = cards.browse(conn, {})["cards"][0]
    assert c["deck"] == "A::B" and c["tags"] == "t1" and "media:" in c["front"]


def test_plan_avoids_classes_and_flags_later_clashes(db):
    conn, _ = db
    from features.planner import calendar
    _work(conn)
    calendar.save_class(conn, {"title": "Lecture", "days": [0, 1, 2, 3, 4], "start_time": "16:00", "end_time": "17:15"})
    planner.replan(conn, NOW)
    s = planner.sessions(conn, NOW, NOW + timedelta(days=14))
    weekdays = [x for x in s if datetime.fromisoformat(x["planned_start"]).weekday() < 5]
    assert weekdays and all(not ("16:00" <= x["planned_start"][11:16] < "17:25" or "16:00" < x["planned_end"][11:16] <= "17:15") for x in weekdays)
    assert not any(x.get("clash") for x in planner.with_clashes(conn, s, NOW))
    first = s[0]
    calendar.save_event(conn, {"title": "Dentist", "start_at": first["planned_start"][:16], "end_at": first["planned_end"][:16]})
    assert planner.with_clashes(conn, planner.sessions(conn, NOW, NOW + timedelta(days=14)), NOW)[0]["clash"] == "Dentist"
    planner.replan(conn, NOW)
    assert planner.sessions(conn, NOW, NOW + timedelta(days=14))[0]["planned_start"] >= first["planned_end"]


def test_estimates_learn_from_finished_work(db):
    conn, _ = db
    conn.execute("INSERT INTO assignments(id, course_id, title, due_at, kind, status) VALUES (1, 1, 'a', '2027-01-01', 'homework', 'graded'), "
                 "(2, 1, 'b', '2027-01-08', 'homework', 'submitted'), (3, 1, 'c', '2027-02-05', 'homework', 'todo'), (4, 2, 'd', '2027-02-05', 'homework', 'todo')")
    focus.log(conn, {"assignment_id": 1, "minutes": 70})
    assert planner.assignment_work(conn, NOW)[0]["estimate"] == 180
    focus.log(conn, {"assignment_id": 2, "minutes": 90})
    work = {w["assignment_id"]: w for w in planner.assignment_work(conn, NOW)}
    assert work[3]["estimate"] == 80 and work[3]["learned"] and work[4]["estimate"] == 180


def test_plan_starts_on_five_minute_marks(db):
    conn, _ = db
    _work(conn)
    planner.replan(conn, datetime(2027, 2, 1, 16, 22, 41))
    assert planner.sessions(conn, NOW, NOW + timedelta(days=1))[0]["planned_start"] == "2027-02-01T16:25:00"
