"""Study statistics: time, streak, card retention, what is coming, and where confidence is misplaced."""
from __future__ import annotations

from datetime import datetime, timedelta

from study import cards as cards_mod
from study import topics as topics_mod
from study.util import code_of, now_local, prefs

# Card reviews done while a timer was running are already inside its minutes.
LOOSE_REVIEWS = ("SELECT substr(r.at, 1, 10) AS day, SUM(r.seconds) / 60.0 AS m, n.course_id FROM study_reviews r "
                 "JOIN cards k ON k.id = r.card_id JOIN study_notes n ON n.id = k.note_id WHERE r.at >= ? "
                 "AND NOT EXISTS (SELECT 1 FROM study_focus f WHERE f.source = 'timer' AND r.at >= f.started_at "
                 "AND r.at <= COALESCE(f.ended_at, '9999')) GROUP BY day, n.course_id")


def minutes_by_day(conn, since: str) -> dict:
    """{day: {course_id or None: minutes}} from the timer plus card reviews outside it."""
    out: dict = {}
    timed = conn.execute("SELECT substr(started_at, 1, 10) AS day, SUM(minutes) AS m, course_id FROM study_focus "
                         "WHERE started_at >= ? AND ended_at IS NOT NULL GROUP BY day, course_id", (since,)).fetchall()
    for r in [*timed, *conn.execute(LOOSE_REVIEWS, (since,))]:
        d = out.setdefault(r["day"], {})
        d[r["course_id"]] = d.get(r["course_id"], 0) + (r["m"] or 0)
    return out


def streak(conn, now: datetime) -> dict:
    """Days in a row with any studying. Today only counts once you start, and never breaks the streak."""
    days = {r[0] for r in conn.execute("SELECT substr(at, 1, 10) FROM study_reviews UNION SELECT substr(at, 1, 10) FROM "
                                       "study_answers UNION SELECT substr(started_at, 1, 10) FROM study_focus WHERE minutes >= 5")}
    d = now.date()
    done_today = d.isoformat() in days
    if not done_today:
        d -= timedelta(days=1)
    n = 0
    while d.isoformat() in days:
        n, d = n + 1, d - timedelta(days=1)
    best = run = 0
    prev = None
    for day in sorted(days):
        cur = datetime.fromisoformat(day).date()
        run = run + 1 if prev and (cur - prev).days == 1 else 1
        best, prev = max(best, run), cur
    return {"days": n, "best": best, "today": done_today}


def week(conn, now: datetime) -> dict:
    """This week's hours (Monday start) against the goals."""
    p = prefs(conn)
    monday = (now - timedelta(days=now.weekday())).date()
    totals: dict = {}
    for by in minutes_by_day(conn, monday.isoformat()).values():
        for c, m in by.items():
            totals[c] = totals.get(c, 0) + m
    courses = [{"course_id": r["id"], "course": r["course"], "code": code_of(r), "minutes": round(totals.get(r["id"], 0)),
                "goal_hours": p["course_goals"].get(str(r["id"]))}
               for r in conn.execute("SELECT id, name AS course, code FROM courses ORDER BY name")]
    return {"minutes": round(sum(totals.values())), "goal_hours": p["weekly_goal_hours"], "courses": courses,
            "other": round(totals.get(None, 0))}


def stats(conn, now: datetime | None = None) -> dict:
    now = now or now_local()
    start = (now - timedelta(days=now.weekday() + 7 * 25)).date()      # 26 weeks, Monday first
    by_day = minutes_by_day(conn, start.isoformat())
    reviews = {r["d"]: r["n"] for r in conn.execute("SELECT substr(at, 1, 10) AS d, COUNT(*) AS n FROM study_reviews "
                                                    "WHERE at >= ? GROUP BY d", (start.isoformat(),))}
    days = []
    for i in range((now.date() - start).days + 1):
        d = (start + timedelta(days=i)).isoformat()
        days.append({"day": d, "minutes": round(sum(by_day.get(d, {}).values())), "reviews": reviews.get(d, 0)})
    recent = [{"day": x["day"], "minutes": x["minutes"],
               "courses": {str(c or 0): round(m) for c, m in by_day.get(x["day"], {}).items() if m >= 0.5}} for x in days[-14:]]
    month = (now - timedelta(days=30)).isoformat()
    kept = conn.execute("SELECT COUNT(*) AS n, SUM(rating > 1) AS ok FROM study_reviews WHERE mode = 'review' AND at >= ? "
                        "AND json_extract(prev, '$.state') = 'review'", (month,)).fetchone()
    today = now.replace(hour=0, minute=0, second=0)
    ahead = [0] * 14
    for r in conn.execute("SELECT substr(due_at, 1, 10) AS d, COUNT(*) AS n FROM cards WHERE state != 'new' AND suspended = 0 "
                          "AND due_at IS NOT NULL GROUP BY d"):
        i = max(0, (datetime.fromisoformat(r["d"]) - today).days)
        if i < 14:
            ahead[i] += r["n"]
    states = {r["state"]: r["n"] for r in conn.execute("SELECT state, COUNT(*) AS n FROM cards WHERE suspended = 0 GROUP BY state")}
    ts = [t for t in topics_mod.topics(conn, coverage=False)]
    tested = sorted((t for t in ts if t["answered"] >= 3), key=lambda t: t["quiz"])
    leeches = [cards_mod._card(r) for r in conn.execute(cards_mod.SELECT + " WHERE k.lapses >= ? ORDER BY k.lapses DESC LIMIT 8",
                                                        (cards_mod.LEECH_LAPSES,))]
    quizzes = [dict(r) for r in conn.execute("SELECT title, score, finished_at FROM study_quizzes WHERE score IS NOT NULL "
                                             "ORDER BY finished_at DESC LIMIT 12")][::-1]
    return {"streak": streak(conn, now), "week": week(conn, now), "days": days, "recent": recent,
            "retention": {"reviews": kept["n"], "rate": round(100 * kept["ok"] / kept["n"], 1) if kept["n"] else None,
                          "target": round(prefs(conn)["retention"] * 100)},
            "forecast": [{"day": (today + timedelta(days=i)).date().isoformat(), "cards": n} for i, n in enumerate(ahead)],
            "states": states, "weak_topics": tested[:6], "leeches": leeches, "quizzes": quizzes,
            "overconfident": [t for t in ts if "rated higher than your quiz results" in t["flags"]]}
