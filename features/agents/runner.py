"""Give a resident agent a job. It runs Claude Code in the background with only Study Hub's own tools.

ENGINES is the place for a local model later: add a function with the same shape and let agents pick it.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

from common import cloud
from common.db import connect
from features.agents import access
from features.agents.db import clean, now

ROOT = Path(__file__).resolve().parents[2]
RUNNING: dict[int, subprocess.Popen] = {}
LOCK = threading.Lock()


def server_command(cfg: dict, key: str, run_id: int | None = None) -> list[str]:
    """How an agent app starts the connection to this database."""
    cmd = [sys.executable, str(ROOT / "cli.py"), "mcp", "--agent", key,
           "--data-dir", str(Path(cfg["paths"]["data_dir"]).resolve())]
    return cmd + (["--run", str(run_id)] if run_id else [])


def claude_code(cfg: dict, agent: dict, task: str, run_id: int, work: Path) -> dict:
    st = cloud.claude_code_status(cfg)
    if not st["ready"]:
        raise cloud.CloudError(st["message"])
    mcp = server_command(cfg, agent["key"], run_id)
    conf = work / "mcp.json"
    conf.write_text(json.dumps({"mcpServers": {"study-hub": {"command": mcp[0], "args": mcp[1:]}}}), encoding="utf-8")
    c = cfg.get("cloud", {})
    # No built-in tools (files, shell, web): the job can only do what this agent is allowed to in Study Hub.
    cmd = [st["path"], "-p", "--output-format", "json", "--mcp-config", str(conf), "--strict-mcp-config",
           "--tools", "", "--allowedTools", "mcp__study-hub", "--permission-mode", "dontAsk", "--append-system-prompt",
           "You are an agent inside the user's Study Hub. Call start_here first. Finish with a short plain summary."]
    if c.get("claude_code_model"):
        cmd += ["--model", c["claude_code_model"]]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            encoding="utf-8", cwd=work)
    RUNNING[run_id] = proc
    try:
        out, err = proc.communicate(task, timeout=c.get("timeout_s", 600))
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.communicate()
        raise cloud.CloudError("The job took too long and was stopped.")
    try:
        data = json.loads(out)
    except ValueError:
        raise cloud.CloudError((err or out or "no output").strip()[:300])
    if data.get("is_error") or proc.returncode:
        raise cloud.CloudError(str(data.get("result") or err or "Claude Code reported an error")[:300])
    use = data.get("usage") or {}
    return {"text": data.get("result") or "", "model": next(iter(data.get("modelUsage") or {}), None),
            "in": int(use.get("input_tokens") or 0), "out": int(use.get("output_tokens") or 0)}


ENGINES = {"cloud": claude_code}


def start(conn, cfg: dict, agent_id: int, task: str) -> dict:
    agent = access.get(conn, agent_id)
    task = clean(task, "task", 8000)
    if agent["runs_on"] not in ENGINES:
        raise ValueError("Local models aren't connected yet, so this agent can't run jobs.")
    try:
        access.check_open(conn, cfg, agent)
    except access.Denied as e:
        raise ValueError(str(e))
    with LOCK:
        settle(conn)
        if conn.execute("SELECT 1 FROM agent_runs WHERE status = 'running'").fetchone():
            raise ValueError("Another job is running. Wait for it or stop it first.")
        rid = conn.execute("INSERT INTO agent_runs(agent_id, task, status, started_at) VALUES (?,?,'running',?)",
                           (agent_id, task, now())).lastrowid
        conn.commit()
        RUNNING[rid] = None
    threading.Thread(target=_work, args=(cfg, agent, task, rid), daemon=True).start()
    return {"id": rid}


def _work(cfg, agent, task, rid) -> None:
    base = Path(cfg["paths"]["data_dir"]).resolve() / "cloud_scratch"
    base.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="agent-", dir=base))
    status, result, error, model = "failed", None, None, None
    conn = connect(cfg["paths"]["data_dir"])
    try:
        r = ENGINES[agent["runs_on"]](cfg, agent, task, rid, work)
        status, result, model = "done", r["text"], r["model"]
        cloud.log_usage(conn, "agent job", cloud.CloudResult(text="", provider="claude_code", model=model,
                                                             input_tokens=r["in"], output_tokens=r["out"]))
    except Exception as e:
        error = str(e)[:500] or e.__class__.__name__
    finally:
        conn.execute("UPDATE agent_runs SET status=?, result=?, error=?, model=?, ended_at=? WHERE id=? AND status='running'",
                     (status, result, error, model, now(), rid))
        conn.commit()
        conn.close()
        RUNNING.pop(rid, None)
        shutil.rmtree(work, ignore_errors=True)


def stop(conn, run_id: int) -> dict:
    n = conn.execute("UPDATE agent_runs SET status='stopped', ended_at=? WHERE id=? AND status='running'",
                     (now(), run_id)).rowcount
    conn.commit()
    proc = RUNNING.get(run_id)
    if proc and proc.poll() is None:
        proc.kill()
    return {"stopped": bool(n)}


def settle(conn) -> None:
    """Jobs left over from a closed app can't still be running."""
    for r in conn.execute("SELECT id FROM agent_runs WHERE status = 'running'").fetchall():
        if r["id"] not in RUNNING:
            conn.execute("UPDATE agent_runs SET status='stopped', error='Study Hub was closed', ended_at=? WHERE id=?",
                         (now(), r["id"]))
    conn.commit()
