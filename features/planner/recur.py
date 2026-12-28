"""Repeat rules shared by tasks, events and imported calendars.

A rule is a dict:
  freq      daily, weekly, monthly, yearly
  interval  every N of them (default 1)
  days      weekly: weekdays, 0 = Monday (default: the first date's weekday)
  monthday  monthly: day of the month, clamped to short months (default: the first date's day)
  nth       monthly: [2, 1] = second Tuesday, [-1, 4] = last Friday
  until     last date allowed;  count: how many in total
  after_done  tasks only: count the gap from the day it was finished, not from the due date
"""
from __future__ import annotations

import calendar
from datetime import date, timedelta
from typing import Iterator

FREQS = ("daily", "weekly", "monthly", "yearly")
_FULL = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
MAX_STEPS = 30_000


def clean(rule) -> dict | None:
    if not rule:
        return None
    if not isinstance(rule, dict) or rule.get("freq") not in FREQS:
        raise ValueError(f"repeat must be one of {', '.join(FREQS)}")
    out: dict = {"freq": rule["freq"], "interval": max(1, min(365, int(rule.get("interval") or 1)))}
    if out["freq"] == "weekly" and rule.get("days"):
        days = sorted({int(d) for d in rule["days"]})
        if any(not 0 <= d <= 6 for d in days):
            raise ValueError("repeat days must be 0 (Mon) to 6 (Sun)")
        out["days"] = days
    if out["freq"] == "monthly":
        if rule.get("nth"):
            n, wd = (int(x) for x in rule["nth"])
            if n == 0 or not -5 <= n <= 5 or not 0 <= wd <= 6:
                raise ValueError("repeat week of the month is not valid")
            out["nth"] = [n, wd]
        elif rule.get("monthday"):
            md = int(rule["monthday"])
            if not 1 <= md <= 31:
                raise ValueError("repeat day of the month must be 1 to 31")
            out["monthday"] = md
    if rule.get("until"):
        out["until"] = date.fromisoformat(str(rule["until"])[:10]).isoformat()
    if rule.get("count"):
        out["count"] = max(1, int(rule["count"]))
    if rule.get("after_done"):
        out["after_done"] = True
    return out


def _add_months(year: int, month: int, n: int) -> tuple[int, int]:
    m = year * 12 + month - 1 + n
    return m // 12, m % 12 + 1


def _month_date(year: int, month: int, rule: dict, anchor: date) -> date | None:
    last = calendar.monthrange(year, month)[1]
    if rule.get("nth"):
        n, wd = rule["nth"]
        days = [d for d in range(1, last + 1) if date(year, month, d).weekday() == wd]
        try:
            return date(year, month, days[n - 1 if n > 0 else n])
        except IndexError:
            return None
    return date(year, month, min(rule.get("monthday") or anchor.day, last))


def _raw(rule: dict, anchor: date) -> Iterator[date]:
    step = rule.get("interval", 1)
    for k in range(MAX_STEPS):
        try:
            if rule["freq"] == "daily":
                yield anchor + timedelta(days=k * step)
            elif rule["freq"] == "weekly":
                start = anchor - timedelta(days=anchor.weekday()) + timedelta(weeks=k * step)
                for d in rule.get("days") or [anchor.weekday()]:
                    yield start + timedelta(days=d)
            elif rule["freq"] == "monthly":
                d = _month_date(*_add_months(anchor.year, anchor.month, k * step), rule, anchor)
                if d:
                    yield d
            else:
                y = anchor.year + k * step
                yield date(y, anchor.month, min(anchor.day, calendar.monthrange(y, anchor.month)[1]))
        except (OverflowError, ValueError):  # past year 9999
            return


def occurrences(rule: dict | None, anchor: date, lo: date, hi: date) -> list[date]:
    """Dates from lo to hi (inclusive) for something that first happens on anchor."""
    if not rule:
        return [anchor] if lo <= anchor <= hi else []
    until = date.fromisoformat(rule["until"]) if rule.get("until") else None
    out, n = [], 0
    for d in _raw(rule, anchor):
        if d < anchor:
            continue
        if d > hi or (until and d > until):
            break
        n += 1
        if rule.get("count") and n > rule["count"]:
            break
        if d >= lo:
            out.append(d)
    return out


def next_after(rule: dict, due: date, today: date) -> date | None:
    """Next date for a repeating task finished today: after its due date and never already in the past."""
    if rule.get("after_done"):
        due = today
        base = {**rule}
        if base["freq"] == "monthly" and not base.get("nth"):
            base.pop("monthday", None)
        rule = base
    until = date.fromisoformat(rule["until"]) if rule.get("until") else None
    for d in _raw(rule, due):
        if until and d > until:
            return None
        if d > due and d >= today:
            return d
    return None


def describe(rule: dict | None) -> str:
    if not rule:
        return ""
    n, freq = rule.get("interval", 1), rule["freq"]
    unit = {"daily": "day", "weekly": "week", "monthly": "month", "yearly": "year"}[freq]
    s = f"every {unit}" if n == 1 else f"every {n} {unit}s"
    days = rule.get("days") or []
    if freq == "weekly" and days:
        if days == [0, 1, 2, 3, 4]:
            names = "weekday"
        elif len(days) == 1:
            names = _FULL[days[0]]
        else:
            names = ", ".join(_FULL[d][:3] for d in days)
        s = f"every {names}" if n == 1 else f"{s} on {names}"
    if freq == "monthly" and rule.get("nth"):
        k, wd = rule["nth"]
        s += f" on the {'last' if k < 0 else ('first', 'second', 'third', 'fourth', 'fifth')[k - 1]} {_FULL[wd]}"
    elif freq == "monthly" and rule.get("monthday"):
        s += f" on day {rule['monthday']}"
    if rule.get("after_done"):
        s += " after it's done"
    if rule.get("until"):
        u = date.fromisoformat(rule["until"])
        s += f" until {u.strftime('%b')} {u.day}"
    return s
