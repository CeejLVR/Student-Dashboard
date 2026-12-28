"""Jobs that run by themselves on chosen days, while Study Hub is open.

A schedule is off until you turn it on. Each run is an ordinary agent job (runner.start), so the cloud
switch, the agent's permissions, the activity log and undo all apply. If the time was missed because the
app was closed or the cloud switch was off, it runs once when it can later the same day, never the day after.
"""
from __future__ import annotations

import json
import re
import sys
import threading
from datetime import datetime

from common.db import connect
from features.agents import access, runner
from features.agents.db import clean, now

CHECK_EVERY_S = 30
SELECT = ("SELECT s.*, a.name AS agent, a.enabled AS agent_on, (SELECT status FROM agent_runs r WHERE r.id = s.last_run_id) "
          "AS last_status FROM agent_schedules s JOIN agents a ON a.id = s.agent_id ")


def _row(r) -> dict:
    return {**dict(r), "days": json.loads(r["days"]), "enabled": bool(r["enabled"]), "agent_on": bool(r["agent_on"])}


def list_all(conn) -> list[dict]:
    return [_row(r) for r in conn.execute(SELECT + "ORDER BY s.id")]


def get(conn, sid: int) -> dict:
    r = conn.execute(SELECT + "WHERE s.id = ?", (sid,)).fetchone()
    if not r:
        raise ValueError("no such schedule")
    return _row(r)


def save(conn, body: dict, sid: int | None = None, at: datetime | None = None) -> dict:
    at = at or datetime.now()
    old = get(conn, sid) if sid else {"enabled": False, "days": [6], "time": "18:00", "task": "", "agent_id": None}
    new = {**old, **{k: body[k] for k in ("agent_id", "task", "days", "time", "enabled") if k in body}}
    if not isinstance(new["agent_id"], int):
        raise ValueError("choose an agent")
    if access.get(conn, new["agent_id"])["kind"] != "resident":
        raise ValueError("Only agents that run inside Study Hub can have scheduled jobs.")
    task = clean(new["task"], "job", 8000)
    days = new["days"]
    if not isinstance(days, list) or not days or any(type(d) is not int or not 0 <= d <= 6 for d in days):
        raise ValueError("choose at least one day")
    if not isinstance(new["time"], str) or not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", new["time"]):
        raise ValueError("the time should look like 18:30")
    if not isinstance(new["enabled"], bool):
        raise ValueError("enabled must be true or false")
    days = sorted(set(days))
    # Turning it on, or moving it, after today's time has passed means the next day, not right now.
    last_day = old.get("last_day")
    if new["enabled"] and (not old["enabled"] or (days, new["time"]) != (old["days"], old["time"])):
        last_day = at.date().isoformat() if at.strftime("%H:%M") >= new["time"] else last_day
    values = (new["agent_id"], task, json.dumps(days), new["time"], int(new["enabled"]), last_day)
    if sid:
        conn.execute("UPDATE agent_schedules SET agent_id=?, task=?, days=?, time=?, enabled=?, last_day=?, problem=NULL "
                     "WHERE id=?", (*values, sid))
    else:
        sid = conn.execute("INSERT INTO agent_schedules(agent_id, task, days, time, enabled, last_day, created_at) "
                           "VALUES (?,?,?,?,?,?,?)", (*values, now())).lastrowid
    conn.commit()
    return get(conn, sid)


def delete(conn, sid: int) -> dict:
    get(conn, sid)
    conn.execute("DELETE FROM agent_schedules WHERE id = ?", (sid,))
    conn.commit()
    return {"deleted": sid}


def run_due(conn, cfg: dict, at: datetime | None = None) -> list[int]:
    """Start the first job that is due. Others wait their turn, since one job runs at a time."""
    at = at or datetime.now()
    today, started = at.date().isoformat(), []
    for s in list_all(conn):
        if not s["enabled"] or at.weekday() not in s["days"] or at.strftime("%H:%M") < s["time"] or s["last_day"] == today:
            continue
        # Claim today's run first, so it can't start twice.
        if not conn.execute("UPDATE agent_schedules SET last_day = ? WHERE id = ? AND last_day IS ? AND enabled = 1",
                            (today, s["id"], s["last_day"])).rowcount:
            conn.rollback()
            continue
        conn.commit()
        try:
            rid = runner.start(conn, cfg, s["agent_id"], s["task"])["id"]
        except ValueError as e:  # cloud off, agent paused or another job running: try again later today
            conn.rollback()
            conn.execute("UPDATE agent_schedules SET last_day = ?, problem = ? WHERE id = ?", (s["last_day"], str(e), s["id"]))
            conn.commit()
            continue
        conn.execute("UPDATE agent_schedules SET last_run_id = ?, problem = NULL WHERE id = ?", (rid, s["id"]))
        conn.commit()
        started.append(rid)
    return started


def start_clock(cfg: dict) -> threading.Event:
    """Check for due jobs in the background until the app closes. Returns an event that stops it."""
    stop = threading.Event()

    def loop():
        while not stop.wait(CHECK_EVERY_S):
            try:
                conn = connect(cfg["paths"]["data_dir"], init=False)
                try:
                    run_due(conn, cfg)
                finally:
                    conn.close()
            except Exception as e:  # a locked database or similar: the next check tries again
                print(f"Scheduled jobs: {e}", file=sys.stderr)

    threading.Thread(target=loop, daemon=True, name="agent-schedules").start()
    return stop
