from datetime import datetime

import pytest

from common import cloud
from common.config import load_config
from common.db import connect
from features.agents import access, changes, runner, schedule

SUN = datetime(2027, 1, 3, 18, 5)  # a Sunday, just after the ready-made time


@pytest.fixture
def env(tmp_path, monkeypatch):
    cfg = load_config()
    cfg["paths"]["data_dir"] = str(tmp_path / "data")
    conn = connect(cfg["paths"]["data_dir"])
    cloud._set(conn, "cloud_enabled", True)
    monkeypatch.setattr(runner, "_work", lambda *a: None)  # record the job without calling Claude
    yield conn, cfg
    runner.RUNNING.clear()
    conn.close()


def finish(conn):
    conn.execute("UPDATE agent_runs SET status = 'done'")
    conn.commit()


def test_off_until_turned_on(env):
    conn, cfg = env
    s = schedule.list_all(conn)[0]
    assert s["agent"] == "Librarian" and not s["enabled"]
    assert schedule.run_due(conn, cfg, SUN) == []
    new = schedule.save(conn, {"agent_id": s["agent_id"], "task": "Tidy"})
    assert not new["enabled"]


def test_runs_once_on_its_day_then_next_week(env):
    conn, cfg = env
    schedule.save(conn, {"enabled": True}, 1, datetime(2027, 1, 2, 9, 0))
    assert schedule.run_due(conn, cfg, datetime(2027, 1, 2, 19, 0)) == []   # Saturday
    assert schedule.run_due(conn, cfg, datetime(2027, 1, 3, 17, 59)) == []  # too early
    assert len(schedule.run_due(conn, cfg, SUN)) == 1
    finish(conn)
    assert schedule.run_due(conn, cfg, SUN.replace(hour=23)) == []
    assert len(schedule.run_due(conn, cfg, SUN.replace(day=10))) == 1


def test_turning_on_late_waits_for_the_next_day(env):
    conn, cfg = env
    schedule.save(conn, {"enabled": True}, 1, SUN)
    assert schedule.run_due(conn, cfg, SUN) == []
    schedule.save(conn, {"time": "17:00"}, 1, SUN)
    assert schedule.run_due(conn, cfg, SUN) == []
    assert len(schedule.run_due(conn, cfg, SUN.replace(day=10))) == 1


def test_cloud_switch_and_pause_hold_it_back(env):
    conn, cfg = env
    schedule.save(conn, {"enabled": True}, 1, datetime(2027, 1, 2, 9, 0))
    cloud._set(conn, "cloud_enabled", False)
    assert schedule.run_due(conn, cfg, SUN) == []
    assert "switched off" in schedule.get(conn, 1)["problem"]
    cloud._set(conn, "cloud_enabled", True)
    agent = schedule.get(conn, 1)["agent_id"]
    access.save(conn, {"enabled": False}, agent)
    assert schedule.run_due(conn, cfg, SUN) == []
    assert "paused" in schedule.get(conn, 1)["problem"]
    access.save(conn, {"enabled": True}, agent)
    assert len(schedule.run_due(conn, cfg, SUN)) == 1  # still the same day
    assert schedule.get(conn, 1)["problem"] is None


def test_one_job_at_a_time(env):
    conn, cfg = env
    early = datetime(2027, 1, 2, 9, 0)
    schedule.save(conn, {"enabled": True}, 1, early)
    schedule.save(conn, {"agent_id": 3, "task": "Quiz me", "days": [6], "time": "18:00", "enabled": True}, None, early)
    assert len(schedule.run_due(conn, cfg, SUN)) == 1
    finish(conn)
    assert len(schedule.run_due(conn, cfg, SUN)) == 1


def test_bad_input_and_agents_cannot_reach_schedules(env):
    conn, _ = env
    for bad in ({"days": []}, {"days": [7]}, {"time": "25:00"}, {"task": " "}, {"enabled": 1}, {"agent_id": 1}):
        with pytest.raises(ValueError):
            schedule.save(conn, bad, 1)
    assert "agent_schedules" not in changes._tables(conn)
