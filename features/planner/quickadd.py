"""Turn one typed line into a task or event, with no AI.

    lab report fri 5pm #cse341 !high ~2h
    read ch 4 every mon until may 7
    study group thu 3-5pm

Understands dates, times, time ranges, repeats, !priority, ~length, #project or #course, @tag and
"start <date>" (the day to work on it). Text in "double quotes" is never interpreted. parse() reports
which characters it used, so the input box can show what was understood while typing.
"""
from __future__ import annotations

import re
import sqlite3
from datetime import date, datetime, timedelta

from features.planner import recur as R
from features.planner import util as U

_WD = {n: i for i, names in enumerate((
    ("monday", "mon"), ("tuesday", "tues", "tue"), ("wednesday", "weds", "wed"), ("thursday", "thurs", "thur", "thu"),
    ("friday", "fri"), ("saturday", "sat"), ("sunday", "sun"))) for n in names}
_MO = {n: i + 1 for i, names in enumerate((
    ("january", "jan"), ("february", "feb"), ("march", "mar"), ("april", "apr"), ("may",), ("june", "jun"),
    ("july", "jul"), ("august", "aug"), ("september", "sept", "sep"), ("october", "oct"), ("november", "nov"),
    ("december", "dec"))) for n in names}
_alt = lambda d: "|".join(sorted(d, key=len, reverse=True))
WD, MO = _alt(_WD), _alt(_MO)
_NUM = {"one": 1, "a": 1, "an": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
        "nine": 9, "ten": 10}
NUM = r"\d{1,3}|" + _alt(_NUM)
_n = lambda s: int(s) if s.isdigit() else _NUM[s.lower()]
I = re.I
USED = "\x00"


# ---------------------------------------------------------------- dates

def _weekday(m, today):
    return today + timedelta(days=(_WD[m["wd"].lower()] - today.weekday()) % 7)


def _next_weekday(m, today):  # "next fri" = Friday of next calendar week
    return U.monday(today) + timedelta(days=7 + _WD[m["wd"].lower()])


def _ymd(y, mo, d, today):
    """Without a year, take the coming one, unless the date was under a month ago."""
    if y:
        y = int(y)
        return date(y + 2000 if y < 100 else y, mo, d)
    try:
        got = date(today.year, mo, d)
    except ValueError:  # 29 Feb outside a leap year
        return date(today.year + 1, mo, d)
    return got if got >= today - timedelta(days=30) else date(today.year + 1, mo, d)


def _in(m, today):
    n, u = _n(m["n"]), m["u"].lower()
    if u.startswith("d"):
        return today + timedelta(days=n)
    if u.startswith("w"):
        return today + timedelta(weeks=n)
    return R._month_date(*R._add_months(today.year, today.month, n), {}, today)


def _dom(m, today):
    d = int(m["d"])
    y, mo = today.year, today.month
    for _ in range(12):
        try:
            got = date(y, mo, d)
            if got >= today:
                return got
        except ValueError:
            pass
        y, mo = R._add_months(y, mo, 1)
    raise ValueError


def _eom(m, today):
    return R._month_date(today.year, today.month, {"monthday": 31}, today)


_DATES = [(re.compile(rf"(?:{p})(?![\w'’-])", I), fn) for p, fn in [
    (r"\d{4}-\d{2}-\d{2}", lambda m, t: date.fromisoformat(m.group())),
    (rf"(?P<mo>{MO})\.?\s+(?P<d>\d{{1,2}})(?:st|nd|rd|th)?(?:,?\s+(?P<y>20\d\d))?",
     lambda m, t: _ymd(m["y"], _MO[m["mo"].lower()], int(m["d"]), t)),
    (rf"(?P<d>\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?(?P<mo>{MO})(?:,?\s+(?P<y>20\d\d))?",
     lambda m, t: _ymd(m["y"], _MO[m["mo"].lower()], int(m["d"]), t)),
    (r"(?P<mo>\d{1,2})/(?P<d>\d{1,2})(?:/(?P<y>\d{4}|\d{2}))?(?!/)",
     lambda m, t: _ymd(m["y"], int(m["mo"]), int(m["d"]), t)),
    (r"the\s+(?P<d>\d{1,2})(?:st|nd|rd|th)", _dom),
    (r"today|tod", lambda m, t: t),
    (r"tomorrow|tmrw|tmr|tmw", lambda m, t: t + timedelta(days=1)),
    (rf"next\s+(?P<wd>{WD})", _next_weekday),
    (rf"(?:this\s+)?(?P<wd>{WD})", _weekday),
    (rf"in\s+(?P<n>{NUM})\s+(?P<u>days?|weeks?|wks?|months?)", _in),
    (r"next\s+week", lambda m, t: U.monday(t) + timedelta(days=7)),
    (r"next\s+month", lambda m, t: date(*R._add_months(t.year, t.month, 1), 1)),
    (r"(?:this\s+)?weekend", lambda m, t: t if t.weekday() == 6 else t + timedelta(days=5 - t.weekday())
        if t.weekday() < 5 else t),
    (r"(?:the\s+)?end\s+of\s+(?:the\s+)?week|eow",
     lambda m, t: t + timedelta(days=(4 - t.weekday()) % 7)),
    (r"(?:the\s+)?end\s+of\s+(?:the\s+)?month|eom", _eom),
]]
_BEFORE = re.compile(r"(?:(?<=\s)|^)(?:(?:due|by|on|for|before)\s+)+$", I)


def _date_at(s: str, pos: int, today: date):
    """Longest date expression starting exactly at pos: (end, date, regex match) or None."""
    best = None
    for rx, fn in _DATES:
        m = rx.match(s, pos)
        if m and (not best or m.end() > best[0]):
            try:
                best = (m.end(), fn(m, today), m)
            except ValueError:
                pass
    return best


def _find_date(s: str, today: date):
    """Last date expression in s, as (start, end, date, is_bare_weekday)."""
    found, pos = None, 0
    for w in re.finditer(r"(?<![\w/'’-])\w", s):
        if w.start() < pos:
            continue
        got = _date_at(s, w.start(), today)
        # "about the sun", "a may 5 deadline": an article before a day name means it is a noun
        if not got or (re.search(r"\bthe\s+$", s[:w.start()], I) and got[2].groupdict().get("wd")):
            continue
        end, d, m = got
        pre = _BEFORE.search(s[:w.start()])
        bare = bool(m.groupdict().get("wd")) and not m.group().lower().startswith(("next", "this"))
        found, pos = (pre.start() if pre else w.start(), end, d, bare), end
    return found


# ---------------------------------------------------------------- times

_AP = r"(?:\s?(?P<{0}>[ap])\.?m\.?)"
_RANGE = re.compile(
    r"(?<![\w:/.$-])(?:from\s+|at\s+)?(?P<h1>\d{1,2})(?::(?P<m1>\d\d))?" + _AP.format("a1") +
    r"?\s?(?:-|–|to)\s?(?P<h2>\d{1,2})(?::(?P<m2>\d\d))?" + _AP.format("a2") + r"?(?![\w:/-])", I)
_TIME = re.compile(
    r"(?<![\w:/.$-])(?P<pre>(?:(?:at|by|before|@)\s*)*)(?:(?P<h>\d{1,2})(?::(?P<m>\d\d))?" + _AP.format("a") +
    r"?|(?P<w>noon|midnight|tonight|eod|end\s+of\s+day))(?![\w:/%-]|\.\d)", I)


def _hm(h, m, ap) -> tuple[int, int]:
    h, m = int(h), int(m or 0)
    if ap:
        if not 1 <= h <= 12:
            raise ValueError
        h = h % 12 + (12 if ap.lower() == "p" else 0)
    if h > 23 or m > 59:
        raise ValueError
    return h, m


def _find_range(s: str):
    for m in reversed(list(_RANGE.finditer(s))):
        # Need am/pm or minutes somewhere, or "from": "problems 3-5" is not a time.
        if not (m["a1"] or m["a2"] or m["m1"] or m["m2"] or m.group().lower().startswith("from")):
            continue
        try:
            a1, a2 = m["a1"], m["a2"]
            if a2 and not a1:  # 3-5pm, but 11-1pm starts in the morning
                a1 = a2
                if _hm(m["h1"], m["m1"], a1) >= _hm(m["h2"], m["m2"], a2):
                    a1 = "a" if a2.lower() == "p" else "p"
            elif not a1 and not a2 and int(m["h1"]) < 8 and int(m["h2"]) <= 12:
                a1 = a2 = "p"  # 2:30-4 on a student's calendar is the afternoon
            t1, t2 = _hm(m["h1"], m["m1"], a1), _hm(m["h2"], m["m2"], a2)
            if t2 <= t1 and not a2 and t2[0] < 12:
                t2 = (t2[0] + 12, t2[1])
            if t2 > t1:
                return m.start(), m.end(), t1, t2
        except ValueError:
            continue
    return None


def _find_time(s: str):
    for m in reversed(list(_TIME.finditer(s))):
        if m["w"]:
            w = re.sub(r"\s+", " ", m["w"].lower())
            t = {"noon": (12, 0), "midnight": (23, 59), "tonight": (20, 0), "eod": (23, 59), "end of day": (23, 59)}[w]
            return m.start(), m.end(), t, w in ("tonight", "eod", "end of day")
        at = re.search(r"\bat\b|@", m["pre"] or "", I)
        if not (m["a"] or m["m"] or at):  # a bare number is not a time
            continue
        try:
            h, mi = _hm(m["h"], m["m"], m["a"])
        except ValueError:
            continue
        if at and not m["a"] and not m["m"] and 1 <= h <= 7:  # "at 5" means 5 pm
            h += 12
        return m.start(), m.end(), (h, mi), False
    return None


# ---------------------------------------------------------------- repeats

_EVERY = re.compile(
    r"(?<![\w-])(?:every|each)\s+(?:"
    rf"(?P<wds>(?:{WD})s?(?:\s*(?:,|and|&|/|\s)\s*(?:and\s+)?(?:{WD})s?)*)"
    r"|(?P<wkd>weekdays?|school\s+days?)|(?P<wke>weekends?)"
    rf"|(?P<other>other\s+)?(?:(?P<n>{NUM})\s+)?(?P<u>days?|weeks?|months?|years?)"
    rf"(?:\s+on\s+(?:the\s+)?(?:(?P<md>\d{{1,2}})(?:st|nd|rd|th)?|(?P<on>(?:{WD})s?(?:\s*(?:,|and|&)\s*(?:{WD})s?)*)))?"
    rf"|(?P<other2>other\s+)(?P<owd>{WD})"
    r")(?![\w-])", I)
_WORD = re.compile(r"(?<![\w-])(daily|weekdays|weekly|biweekly|monthly|yearly|annually)(?![\w-])", I)
_AFTER = re.compile(r"\s+after\s+(?:it'?s\s+|i(?:'m|\s+am)\s+)?(?:done|finished|completion)\b", I)


def _names(s: str) -> list[int]:
    return sorted({_WD[x.lower()] for x in re.findall(rf"({WD})s?\b", s, I)})


def _find_recur(s: str):
    rule = None
    m = None
    for m in reversed(list(_EVERY.finditer(s))):
        if m["wds"]:
            rule = {"freq": "weekly", "days": _names(m["wds"])}
        elif m["owd"]:
            rule = {"freq": "weekly", "interval": 2, "days": [_WD[m["owd"].lower()]]}
        elif m["wkd"]:
            rule = {"freq": "weekly", "days": [0, 1, 2, 3, 4]}
        elif m["wke"]:
            rule = {"freq": "weekly", "days": [5, 6]}
        else:
            n = 2 if m["other"] else _n(m["n"]) if m["n"] else 1
            unit = m["u"].lower().rstrip("s")
            rule = {"freq": {"day": "daily", "week": "weekly", "month": "monthly", "year": "yearly"}[unit],
                    "interval": max(1, n)}
            if m["md"] and unit == "month" and 1 <= int(m["md"]) <= 31:
                rule["monthday"] = int(m["md"])
            if m["on"] and unit == "week":
                rule["days"] = _names(m["on"])
        break
    if not rule:
        m = _WORD.search(s)
        # "Daily Mix playlist": one-word forms count only at the end or before another detail
        if not m or not re.match(rf"\s*($|{USED}|at\b|until\b|\d|on\b|start|[#@!~])", s[m.end():], I):
            return None
        w = m.group().lower()
        rule = {"daily": {"freq": "daily"}, "weekdays": {"freq": "weekly", "days": [0, 1, 2, 3, 4]},
                "weekly": {"freq": "weekly"}, "biweekly": {"freq": "weekly", "interval": 2},
                "monthly": {"freq": "monthly"}}.get(w, {"freq": "yearly"})
    end = m.end()
    a = _AFTER.match(s, end)
    if a:
        rule["after_done"] = True
        end = a.end()
    return m.start(), end, R.clean(rule)


# ---------------------------------------------------------------- everything else

_PRIO = re.compile(r"(?:(?<=\s)|(?<=\x00)|^)(?:!(?P<w>high|urgent|medium|med|low|[1-3])|(?P<b>!{1,3})|p(?P<p>[1-3]))(?=\s|\x00|$)", I)
_EST = re.compile(r"(?:(?<=\s)|(?<=\x00)|^)(?:~\s?|for\s+)(?:(?P<h>\d+(?:\.\d+)?)\s?(?:hours?|hrs?|hr|h)(?:\s?(?P<hm>\d{1,2})\s?(?:minutes?|mins?|m)?)?"
                  r"|(?P<m>\d{1,3})\s?(?:minutes?|mins?|m))(?=\s|\x00|$|[,.])", I)
_HASH = re.compile(r"(?:(?<=\s)|(?<=\x00)|^)(?P<k>[#@])(?:\"(?P<q>[^\"]+)\"|(?P<t>[^\W\d_]?[\w./&+-]*\w))")
_squash = lambda s: re.sub(r"[^a-z0-9]", "", (s or "").lower())


def _match_name(key: str, rows: list[dict], fields) -> dict | None:
    """Exact match on any field, else the only row that starts with it."""
    key = _squash(key)
    if not key:
        return None
    for r in rows:
        if any(_squash(r.get(f)) == key for f in fields):
            return r
    hits = [r for r in rows if any(_squash(r.get(f)).startswith(key) for f in fields)] if len(key) > 1 else []
    return hits[0] if len(hits) == 1 else None


def parse(conn: sqlite3.Connection, line: str, now: datetime | None = None) -> dict:
    now = now or U.now_local()
    today = now.date()
    line = re.sub(r"[\x00-\x1f]", " ", str(line or ""))[:500]
    s, spans = line, []

    def use(a: int, b: int, kind: str, label: str) -> None:
        nonlocal s
        # Leave surrounding spaces out of the highlighted part.
        while a < b and line[a] == " ":
            a += 1
        while b > a and line[b - 1] == " ":
            b -= 1
        spans.append({"start": a, "end": b, "kind": kind, "label": label})
        s = s[:a] + USED * (b - a) + s[b:]

    quoted = {}
    for m in re.finditer(r"(?<![#@\w])\"([^\"]+)\"", s):  # hide quoted text from every rule below
        quoted[m.start()] = m[1]
        s = s[:m.start()] + "\x01" * (m.end() - m.start()) + s[m.end():]

    out = {"text": line, "title": "", "due_at": None, "plan_on": None, "end_at": None, "est_min": None, "priority": 0,
           "tags": [], "project_id": None, "project": None, "course_id": None, "course": None, "recur": None}

    # #project, #course or #tag, and @tag
    courses = U.courses(conn)
    projects = [dict(r) for r in conn.execute(
        "SELECT id, name, course_id FROM plan_projects WHERE status IN ('active', 'paused') ORDER BY sort")]
    by_id = {c["id"]: c for c in courses}
    for m in list(_HASH.finditer(s)):
        key = m["q"] or m["t"]
        p = _match_name(key, projects, ("name",)) if m["k"] == "#" else None
        c = _match_name(key, courses, ("code", "name")) if m["k"] == "#" and not p else None
        if m["k"] == "#" and not (p or c) and key.isdigit():  # "problem #3"
            continue
        if p and not out["project_id"]:
            out["project_id"], out["project"] = p["id"], p["name"]
            if p["course_id"] and not out["course_id"]:
                out["course_id"], out["course"] = p["course_id"], by_id[p["course_id"]]["code"]
            use(m.start(), m.end(), "project", p["name"])
        elif c:
            out["course_id"], out["course"] = c["id"], c["code"]
            use(m.start(), m.end(), "course", c["code"])
        else:
            out["tags"].append(key.lower())
            use(m.start(), m.end(), "tag", key.lower())
    if not out["course_id"]:  # a course code typed plainly at either end: "CSE 341 lab report"
        for c in courses:
            code = re.escape(c["code"] or "").replace(r"\ ", r"\s?")
            m = code and re.search(rf"^\s*{code}(?=\s|:)[:\s]*|\s{code}\s*$", s, I)
            if m and s.replace(m.group(), "").strip():
                out["course_id"], out["course"] = c["id"], c["code"]
                use(m.start(), m.end(), "course", c["code"])
                break

    m = _PRIO.search(s)
    if m:
        w = (m["w"] or "").lower()
        # p1 is the most important, as in other task apps; !1 to !3 count the same way
        out["priority"] = (len(m["b"]) if m["b"] else 4 - int(m["p"]) if m["p"] else 4 - int(w) if w.isdigit()
                           else {"high": 3, "urgent": 3, "medium": 2, "med": 2, "low": 1}[w])
        use(m.start(), m.end(), "priority", ("", "Low", "Medium", "High")[out["priority"]])
    m = _EST.search(s)
    if m:
        mins = round(float(m["h"]) * 60) + int(m["hm"] or 0) if m["h"] else int(m["m"])
        if 0 < mins <= 6000:
            out["est_min"] = mins
            use(m.start(), m.end(), "est", f"{mins // 60}h {mins % 60}m" if mins >= 60 and mins % 60 else
                f"{mins // 60}h" if mins >= 60 else f"{mins}m")

    got = _find_recur(s)
    rule = got[2] if got else None
    if got:
        use(got[0], got[1], "recur", R.describe(rule))
    start_on = None
    for word, key in ((r"until|til|till|through", "until"), (r"starting|start|from|do\s+on", "start")):
        for m in re.finditer(rf"(?<![\w-])(?:{word})\s+(?:on\s+)?", s, I):
            d = _date_at(s, m.end(), today)
            if not d or (key == "until" and not rule):
                continue
            if key == "until":
                rule["until"] = d[1].isoformat()
            else:
                start_on = d[1]
            use(m.start(), d[0], "recur" if key == "until" else "plan", f"{key} {d[1].strftime('%b')} {d[1].day}")
            break

    # Times first, so "5pm" is gone before "dec 5" style dates are looked for; ranges before single times.
    rng = _find_range(s)
    tm = None if rng else _find_time(s)
    clock = rng[2] if rng else tm[2] if tm else None
    if rng:
        use(rng[0], rng[1], "time", f"{_fmt(rng[2])} to {_fmt(rng[3])}")
    elif tm:
        use(tm[0], tm[1], "time", _fmt(tm[2]))
    passed = bool(clock) and clock <= (now.hour, now.minute)
    found = _find_date(s, today)
    d = None
    if found:
        d = found[2]
        if found[3] and d == today and (not clock or passed):
            d += timedelta(days=7)  # "fri" typed on a Friday means next Friday, unless today's time is still ahead
        use(found[0], found[1], "date", _fmt_day(d))
    if rule:
        first = d or start_on or today
        if rule.get("days") or rule.get("monthday"):
            nxt = R.occurrences({**rule, "until": None, "interval": 1}, first, first, first + timedelta(days=62))
            first = nxt[0] if nxt else first
        if first == today and passed and not d:
            first = R.next_after({k: v for k, v in rule.items() if k != "after_done"}, first, today) or first
        d = first
    elif start_on:
        out["plan_on"] = start_on.isoformat()
    if clock and not d:
        d = today if not passed or (tm and tm[3]) else today + timedelta(days=1)
    if d:
        out["due_at"] = f"{d.isoformat()}T{clock[0]:02d}:{clock[1]:02d}" if clock else d.isoformat()
        if rng:
            out["end_at"] = f"{d.isoformat()}T{rng[3][0]:02d}:{rng[3][1]:02d}"
    out["recur"], out["recur_text"] = rule, R.describe(rule)

    title, i = "", 0
    while i < len(s):
        if i in quoted:
            title += quoted[i]
            i += len(quoted[i]) + 2
            continue
        title += " " if s[i] == USED else s[i]
        i += 1
    title = re.sub(r"\s+", " ", title).strip(" ,;-–")
    title = re.sub(r"\s+(?:due|by|on|at|for|before)$", "", title, flags=I)
    out["title"] = title[:1].upper() + title[1:]
    out["spans"] = sorted(spans, key=lambda x: x["start"])
    return out


def _fmt(t: tuple[int, int]) -> str:
    return f"{t[0] % 12 or 12}{f':{t[1]:02d}' if t[1] else ''} {'AM' if t[0] < 12 else 'PM'}"


def _fmt_day(d: date) -> str:
    return f"{d.strftime('%a, %b')} {d.day}"
