"""Cloud model calls for the few jobs the plan sends off the PC (handwriting, syllabus, long summaries).

Two providers, chosen in Settings (or config/settings.toml [cloud] provider):

  claude_code  Default. Runs Claude Code headless (`claude -p`) on this PC, so calls use the
               Claude plan you are signed in to (Pro). Counts against the plan's usage limits.
  api          Anthropic API with an API key (ANTHROPIC_API_KEY, or `ant auth login`). Billed per
               use to the Console account. Needs `pip install anthropic`.

With "fallback to API" on, a Claude Code failure (not installed, signed out, usage limit) retries
once on the API. Nothing runs unless the cloud switch is on. Every call is logged to cloud_usage.
Originals are never touched: images are copied into a scratch folder first.
"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

PROVIDERS = ("claude_code", "api")
PROVIDER_KEY = "cloud_provider"


class CloudDisabled(RuntimeError):
    """The cloud switch is off. Callers must fall back to local work or tell the user."""


class CloudError(RuntimeError):
    pass


@dataclass
class CloudResult:
    text: str
    provider: str
    model: str | None
    structured: dict | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0          # API: real estimate. Claude Code: what the call would cost on the API.
    notes: list[str] = field(default_factory=list)


# ---------------------------------------------------------------- settings

def _setting(conn: sqlite3.Connection, key: str):
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return json.loads(row["value"]) if row else None


def _set(conn: sqlite3.Connection, key: str, value) -> None:
    conn.execute("INSERT INTO settings(key, value, updated_at) VALUES (?, ?, datetime('now')) "
                 "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
                 (key, json.dumps(value)))
    conn.commit()


def enabled(conn: sqlite3.Connection, cfg: dict) -> bool:
    v = _setting(conn, "cloud_enabled")
    return bool(cfg.get("cloud", {}).get("enabled")) if v is None else bool(v)


def provider_prefs(conn: sqlite3.Connection, cfg: dict) -> dict:
    c = cfg.get("cloud", {})
    saved = _setting(conn, PROVIDER_KEY) or {}
    provider = saved.get("provider", c.get("provider", "claude_code"))
    return {"provider": provider if provider in PROVIDERS else "claude_code",
            "fallback_to_api": bool(saved.get("fallback_to_api", c.get("fallback_to_api", False)))}


def save_provider_prefs(conn: sqlite3.Connection, provider: str, fallback_to_api: bool) -> None:
    if provider not in PROVIDERS:
        raise ValueError(f"provider must be one of {PROVIDERS}")
    if not isinstance(fallback_to_api, bool):
        raise ValueError("fallback_to_api must be true or false")
    _set(conn, PROVIDER_KEY, {"provider": provider, "fallback_to_api": fallback_to_api})


# ---------------------------------------------------------------- status

def claude_code_status(cfg: dict) -> dict:
    exe = cfg.get("cloud", {}).get("claude_code_path") or shutil.which("claude")
    if not exe:
        return {"ready": False, "message": "Claude Code not found. Install it, run `claude` once and sign in."}
    try:
        out = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=15)
        version = (out.stdout or out.stderr).strip().splitlines()[0] if (out.stdout or out.stderr) else "?"
    except (OSError, subprocess.SubprocessError) as e:
        return {"ready": False, "message": f"Claude Code did not start ({e.__class__.__name__})."}
    # Sign-in is only proven by a real call; a missing login shows up as is_error on the first job.
    return {"ready": True, "message": f"Claude Code {version} found. Uses your Claude plan sign-in.", "path": exe}


def api_status() -> dict:
    try:
        import anthropic  # noqa: F401
    except ImportError:
        return {"ready": False, "message": "API fallback needs `pip install anthropic`."}
    if os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"):
        return {"ready": True, "message": "API key found in the environment."}
    return {"ready": True, "message": "No ANTHROPIC_API_KEY set; the SDK will try an `ant auth login` profile."}


def status(conn: sqlite3.Connection, cfg: dict, probe: bool = True) -> dict:
    prefs = provider_prefs(conn, cfg)
    out = {**prefs, "enabled": enabled(conn, cfg)}
    if probe:
        out["claude_code"] = claude_code_status(cfg)
        out["api"] = api_status()
    return out


# ---------------------------------------------------------------- calls

def run(conn: sqlite3.Connection, cfg: dict, job_type: str, prompt: str, *, images: list[Path] = (),
        schema: dict | None = None, system: str | None = None, stdin_text: str | None = None) -> CloudResult:
    """Run one cloud job with the chosen provider and log it. Raises CloudDisabled or CloudError."""
    if not enabled(conn, cfg):
        raise CloudDisabled("Cloud models are off. Turn them on in Settings to run this job.")
    prefs = provider_prefs(conn, cfg)
    order = [prefs["provider"]]
    if prefs["provider"] == "claude_code" and prefs["fallback_to_api"]:
        order.append("api")
    errors = []
    for provider in order:
        try:
            fn = _run_claude_code if provider == "claude_code" else _run_api
            result = fn(cfg, prompt, images=list(images), schema=schema, system=system, stdin_text=stdin_text)
            if errors:
                result.notes.append(f"Claude Code failed ({errors[-1]}); used the API instead.")
            log_usage(conn, job_type, result)
            return result
        except CloudError as e:
            errors.append(str(e))
    raise CloudError("; ".join(errors))


def log_usage(conn: sqlite3.Connection, job_type: str, r: CloudResult) -> None:
    # Claude Code calls are covered by the plan, so they log $0 spend; tokens are still recorded.
    cost = r.cost_usd if r.provider == "api" else 0.0
    conn.execute("INSERT INTO cloud_usage(job_type, model, provider, input_tokens, output_tokens, cost_usd) "
                 "VALUES (?, ?, ?, ?, ?, ?)", (job_type, r.model, r.provider, r.input_tokens, r.output_tokens, cost))
    conn.commit()


def _scratch(cfg: dict, images: list[Path]) -> tuple[Path, list[str]]:
    """Copy images into an empty scratch folder (outside any synced folder) and return relative names."""
    base = Path(cfg["paths"]["data_dir"]) / "cloud_scratch"
    base.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="job-", dir=base))
    names = []
    for i, img in enumerate(images):
        name = f"page{i + 1}{Path(img).suffix.lower() or '.png'}"
        shutil.copyfile(img, work / name)
        names.append(name)
    return work, names


def _run_claude_code(cfg: dict, prompt: str, *, images, schema, system, stdin_text) -> CloudResult:
    c = cfg.get("cloud", {})
    st = claude_code_status(cfg)
    if not st["ready"]:
        raise CloudError(st["message"])
    work, names = _scratch(cfg, images)
    try:
        if names:
            prompt += "\n\nRead these image files in the current folder: " + ", ".join(names)
        cmd = [st["path"], "-p", prompt, "--output-format", "json",
               # Read-only: Claude may read files in the scratch folder; everything that would prompt is denied.
               "--allowedTools", "Read", "--permission-mode", "dontAsk"]
        if c.get("claude_code_model"):
            cmd += ["--model", c["claude_code_model"]]
        if system:
            cmd += ["--append-system-prompt", system]
        if schema:
            cmd += ["--json-schema", json.dumps(schema)]
        try:
            proc = subprocess.run(cmd, input=stdin_text, capture_output=True, text=True, encoding="utf-8",
                                  cwd=work, timeout=c.get("timeout_s", 600))
        except subprocess.TimeoutExpired:
            raise CloudError("Claude Code timed out")
        except OSError as e:
            raise CloudError(f"Claude Code did not start ({e})")
        try:
            data = json.loads(proc.stdout)
        except ValueError:
            raise CloudError((proc.stderr or proc.stdout or "no output").strip()[:300])
        if data.get("is_error") or proc.returncode != 0:
            raise CloudError(str(data.get("result") or proc.stderr or "Claude Code reported an error")[:300])
        if schema and "structured_output" not in data:
            raise CloudError("Claude Code returned no structured output")
        usage = data.get("usage") or {}
        model = next(iter(data.get("modelUsage") or {}), None) or c.get("claude_code_model")
        return CloudResult(text=data.get("result") or "", provider="claude_code", model=model,
                           structured=data.get("structured_output"),
                           input_tokens=int(usage.get("input_tokens") or 0),
                           output_tokens=int(usage.get("output_tokens") or 0),
                           cost_usd=float(data.get("total_cost_usd") or 0))
    finally:
        shutil.rmtree(work, ignore_errors=True)  # only the scratch copy made above


MEDIA = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp", ".gif": "image/gif"}
PRICES = {"claude-opus-5-5": (4.0, 20.0), "claude-sonnet-5-5": (2.0, 10.0), "claude-haiku-5-5": (0.10, 0.50)}


def _run_api(cfg: dict, prompt: str, *, images, schema, system, stdin_text) -> CloudResult:
    import base64

    try:
        import anthropic
    except ImportError:
        raise CloudError("the API fallback needs `pip install anthropic`")
    c = cfg.get("cloud", {})
    model = c.get("api_model", "claude-opus-5-5")
    content = []
    for img in images:
        data = base64.standard_b64encode(Path(img).read_bytes()).decode()
        content.append({"type": "image", "source": {"type": "base64",
                                                    "media_type": MEDIA.get(Path(img).suffix.lower(), "image/png"),
                                                    "data": data}})
    content.append({"type": "text", "text": prompt + (f"\n\n{stdin_text}" if stdin_text else "")})
    kwargs = dict(model=model, max_tokens=16000, messages=[{"role": "user", "content": content}],
                  betas=["server-side-fallback-2026-07-01"], fallbacks="default")
    if system:
        kwargs["system"] = system
    if schema:
        kwargs["output_config"] = {"format": {"type": "json_schema", "schema": schema}}
    try:
        resp = anthropic.Anthropic().beta.messages.create(**kwargs)
    except anthropic.AuthenticationError:
        raise CloudError("API key missing or invalid")
    except anthropic.RateLimitError:
        raise CloudError("API rate limit; try again later")
    except anthropic.APIStatusError as e:
        raise CloudError(f"API error {e.status_code}: {e.message}")
    except anthropic.APIConnectionError:
        raise CloudError("could not reach the Anthropic API")
    if resp.stop_reason == "refusal":
        raise CloudError("the model declined this request")
    text = "".join(b.text for b in resp.content if b.type == "text")
    structured = None
    if schema:
        try:
            structured = json.loads(text)
        except ValueError:
            raise CloudError("API returned invalid JSON for the schema")
    pin, pout = PRICES.get(resp.model, PRICES["claude-opus-5-5"])
    tin, tout = resp.usage.input_tokens, resp.usage.output_tokens
    return CloudResult(text=text, provider="api", model=resp.model, structured=structured, input_tokens=tin,
                       output_tokens=tout, cost_usd=round((tin * pin + tout * pout) / 1e6, 4))
