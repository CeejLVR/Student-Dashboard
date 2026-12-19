import json
import stat
import sys

import pytest

from common import cloud
from common.config import load_config
from common.db import connect

FAKE = """#!{py}
import json, os, sys
args = sys.argv[1:]
if args == ["--version"]:
    print("2.1.999 (Claude Code)"); sys.exit(0)
mode = os.environ.get("FAKE_CLAUDE", "ok")
if mode == "signed_out":
    print(json.dumps({{"type": "result", "subtype": "success", "is_error": True, "result": "Not logged in"}})); sys.exit(1)
files = sorted(os.listdir("."))
out = {{"type": "result", "subtype": "success", "is_error": False, "result": "saw " + ",".join(files),
       "total_cost_usd": 0.05, "usage": {{"input_tokens": 1200, "output_tokens": 80}},
       "modelUsage": {{"claude-opus-5-5": {{}}}}, "args": args}}
if "--json-schema" in args:
    out["structured_output"] = {{"title": "ok"}}
print(json.dumps(out))
"""


@pytest.fixture
def env(tmp_path, monkeypatch):
    exe = tmp_path / "claude"
    exe.write_text(FAKE.format(py=sys.executable))
    exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    cfg = load_config()
    cfg["paths"]["data_dir"] = str(tmp_path / "data")
    cfg["cloud"]["claude_code_path"] = str(exe)
    conn = connect(cfg["paths"]["data_dir"])
    img = tmp_path / "orig.png"
    img.write_bytes(b"\x89PNG fake")
    yield cfg, conn, img, monkeypatch
    conn.close()


def test_off_by_default_and_refuses(env):
    cfg, conn, img, _ = env
    with pytest.raises(cloud.CloudDisabled):
        cloud.run(conn, cfg, "handwriting", "transcribe")


def test_claude_code_runs_with_copied_image_and_logs_zero_cost(env):
    cfg, conn, img, _ = env
    cloud._set(conn, "cloud_enabled", True)
    before = img.read_bytes()
    r = cloud.run(conn, cfg, "handwriting", "transcribe", images=[img], schema={"type": "object"})
    assert r.provider == "claude_code" and r.text == "saw page1.png" and r.structured == {"title": "ok"}
    assert img.read_bytes() == before  # original untouched, only a scratch copy was read
    row = conn.execute("SELECT provider, cost_usd, input_tokens FROM cloud_usage").fetchone()
    assert tuple(row) == ("claude_code", 0.0, 1200)
    assert not any((cloud.Path(cfg["paths"]["data_dir"]) / "cloud_scratch").iterdir())  # scratch cleaned


def test_failure_without_fallback_raises(env):
    cfg, conn, img, mp = env
    cloud._set(conn, "cloud_enabled", True)
    mp.setenv("FAKE_CLAUDE", "signed_out")
    with pytest.raises(cloud.CloudError, match="Not logged in"):
        cloud.run(conn, cfg, "syllabus", "parse")
    assert conn.execute("SELECT COUNT(*) FROM cloud_usage").fetchone()[0] == 0


def test_fallback_to_api_is_tried(env):
    cfg, conn, img, mp = env
    cloud._set(conn, "cloud_enabled", True)
    cloud.save_provider_prefs(conn, "claude_code", True)
    mp.setenv("FAKE_CLAUDE", "signed_out")
    called = {}

    def fake_api(cfg, prompt, **kw):
        called["yes"] = True
        return cloud.CloudResult(text="api", provider="api", model="claude-opus-5-5", cost_usd=0.02)

    mp.setattr(cloud, "_run_api", fake_api)
    r = cloud.run(conn, cfg, "syllabus", "parse")
    assert called and r.provider == "api" and "used the API instead" in r.notes[0]
    assert conn.execute("SELECT cost_usd FROM cloud_usage").fetchone()[0] == 0.02


def test_prefs_validate(env):
    cfg, conn, _, _ = env
    assert cloud.provider_prefs(conn, cfg) == {"provider": "claude_code", "fallback_to_api": False}
    with pytest.raises(ValueError):
        cloud.save_provider_prefs(conn, "openai", False)
