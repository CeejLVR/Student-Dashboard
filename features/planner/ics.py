"""Read .ics calendars (Google secret link, Brightspace, Outlook, a downloaded file). Read-only: the app
never sends anything back. Times are converted to this PC's local time."""
from __future__ import annotations

import re
import urllib.request
from datetime import date, datetime, timedelta, timezone

from features.planner import recur as R
from features.planner import util as U

MAX_BYTES = 8_000_000
MAX_EVENTS = 5000
_DAYS = {"MO": 0, "TU": 1, "WE": 2, "TH": 3, "FR": 4, "SA": 5, "SU": 6}


def fetch(url: str, timeout: float = 15) -> str:
    url = clean_url(url)
    req = urllib.request.Request(url, headers={"User-Agent": "StudyHub/1.0", "Accept": "text/calendar, */*"})
    with urllib.request.urlopen(req, timeout=timeout) as res:
        raw = res.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("that calendar is too large")
    return raw.decode("utf-8", "replace")


def clean_url(url: str) -> str:
    url = str(url or "").strip()
    url = re.sub(r"^webcals?://", "https://", url, flags=re.I)
    if not re.match(r"^https?://[^\s/]+", url, re.I) or len(url) > 2000:
        raise ValueError("paste a calendar link that starts with https:// or webcal://")
    return url


def _unescape(v: str) -> str:
    return re.sub(r"\\([nN,;\\])", lambda m: "\n" if m[1] in "nN" else m[1], v).strip()


def _when(value: str, params: dict) -> tuple[datetime, bool]:
    """(local wall-clock time, is_all_day)"""
    value = value.strip()
    if len(value) == 8:
        return datetime.strptime(value, "%Y%m%d"), True
    d = datetime.strptime(value.rstrip("Z")[:15], "%Y%m%dT%H%M%S")
    if value.endswith("Z"):
        return d.replace(tzinfo=timezone.utc).astimezone().replace(tzinfo=None), False
    tzid = (params.get("TZID") or "").strip('"')
    if tzid:
        try:
            from zoneinfo import ZoneInfo

            return d.replace(tzinfo=ZoneInfo(tzid)).astimezone().replace(tzinfo=None), False
        except Exception:  # Windows without tzdata, or an Outlook zone name: assume it is already local
            pass
    return d, False


def _duration(v: str) -> timedelta:
    m = re.match(r"P(?:(\d+)W)?(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?", v or "")
    w, d, h, mi, s = (int(x or 0) for x in m.groups()) if m else (0, 0, 0, 0, 0)
    return timedelta(weeks=w, days=d, hours=h, minutes=mi, seconds=s)


def _rule(v: str) -> dict | None:
    p = dict(x.split("=", 1) for x in v.upper().split(";") if "=" in x)
    rule: dict = {"freq": p.get("FREQ", "").lower(), "interval": p.get("INTERVAL", 1)}
    if rule["freq"] not in R.FREQS:
        return None
    by = re.findall(r"(-?\d+)?(MO|TU|WE|TH|FR|SA|SU)", p.get("BYDAY", ""))
    if by and rule["freq"] in ("daily", "weekly"):
        rule["freq"], rule["days"] = "weekly", [_DAYS[d] for _, d in by]
    elif by and rule["freq"] == "monthly" and (by[0][0] or p.get("BYSETPOS")):
        rule["nth"] = [int(by[0][0] or p["BYSETPOS"].split(",")[0]), _DAYS[by[0][1]]]
    if p.get("BYMONTHDAY", "").isdigit():
        rule["monthday"] = p["BYMONTHDAY"]
    if p.get("COUNT"):
        rule["count"] = p["COUNT"]
    if p.get("UNTIL"):
        rule["until"] = _when(p["UNTIL"], {})[0].date().isoformat()
    try:
        return R.clean(rule)
    except (ValueError, TypeError):
        return None


def parse(text: str) -> list[dict]:
    """Events as rows for plan_feed_events. Broken or cancelled entries are left out."""
    if "BEGIN:VCALENDAR" not in text[:5000].upper():
        raise ValueError("that isn't a calendar file")
    lines = re.sub(r"\r?\n[ \t]", "", text).splitlines()
    events, cur, depth = [], None, 0
    for line in lines:
        up = line.strip().upper()
        if up == "BEGIN:VEVENT":
            cur, depth = {"EXDATE": []}, 0
        elif cur is not None and up.startswith("BEGIN:"):
            depth += 1  # an alarm inside the event has its own fields
        elif up == "END:VEVENT" and cur is not None:
            events.append(cur)
            cur = None
        elif cur is not None and up.startswith("END:"):
            depth -= 1
        elif cur is not None and not depth:
            m = re.match(r'([A-Za-z-]+)((?:;[^:;"=]+=(?:"[^"]*"|[^:;"]*))*):(.*)', line)
            if m:
                params = dict(x.split("=", 1) for x in re.findall(r';([^=;]+=(?:"[^"]*"|[^;]*))', m[2]))
                params = {k.upper(): v for k, v in params.items()}
                if m[1].upper() == "EXDATE":
                    cur["EXDATE"] += [(v, params) for v in m[3].split(",")]
                else:
                    cur.setdefault(m[1].upper(), (m[3], params))
    out, moved = [], {}
    for e in events:
        try:
            if e.get("STATUS", ("",))[0].upper() == "CANCELLED" and "RECURRENCE-ID" not in e:
                continue
            uid = e.get("UID", ("",))[0]
            if "RECURRENCE-ID" in e:  # one changed or cancelled meeting of a series
                moved.setdefault(uid, set()).add(_when(*e["RECURRENCE-ID"])[0].date().isoformat())
                if e.get("STATUS", ("",))[0].upper() == "CANCELLED":
                    continue
            start, all_day = _when(*e["DTSTART"])
            if "DTEND" in e:
                end = _when(*e["DTEND"])[0]
            elif "DURATION" in e:
                end = start + _duration(e["DURATION"][0])
            else:
                end = start + timedelta(days=1 if all_day else 0)
            if all_day:  # stored with an inclusive last day
                s, t = start.date().isoformat(), max(start, end - timedelta(days=1)).date().isoformat()
            else:
                s, t = U.iso(start), U.iso(max(start, end))
            rule = _rule(e["RRULE"][0]) if "RRULE" in e and "RECURRENCE-ID" not in e else None
            out.append({"uid": uid[:300], "title": (_unescape(e.get("SUMMARY", ("",))[0]) or "Busy")[:300],
                        "start_at": s, "end_at": t, "location": _unescape(e.get("LOCATION", ("",))[0])[:300] or None,
                        "notes": _unescape(e.get("DESCRIPTION", ("",))[0])[:2000] or None, "recur": rule,
                        "skips": [_when(v, p)[0].date().isoformat() for v, p in e["EXDATE"] if v.strip()]})
        except (KeyError, ValueError, OverflowError, OSError):
            continue
    for e in out:
        if e["recur"]:
            e["skips"] = sorted(set(e["skips"]) | moved.get(e["uid"], set()))
    return out[:MAX_EVENTS]
