"""Problems found when the combined app was reviewed: each test failed before its fix."""
import io
import json
import zipfile

import pytest

from common import cloud
from common.config import load_config
from common.db import connect
from features.agents import access, changes
from features.agents.tools import Session
from features.hub import backup
from features.notes import store
from tests.test_hub import example, site  # noqa: F401  (fixtures)


@pytest.fixture
def cfg(tmp_path):
    c = load_config()
    c["paths"]["data_dir"] = str(tmp_path / "data")
    return c


@pytest.fixture
def conn(cfg):
    c = connect(cfg["paths"]["data_dir"])
    cloud._set(c, "cloud_enabled", True)
    yield c
    c.close()


def agent(conn, cfg, level):
    s = Session(conn, cfg, "claude-code")
    access.save(conn, {"access": {**s.agent["access"], "notes": level}}, s.agent["id"])
    return s


@pytest.mark.parametrize("headers", [
    {"Content-Type": "application/csp-report"},   # sent by a page's report-uri, with no CORS check
    {"Content-Type": "text/ping"},                # sent by <a ping>
    {"Origin": "https://evil.example"},
    {"Origin": "null"},
    {"Origin": "http://127.0.0.1:3000"},          # another program on this PC
    {"Sec-Fetch-Site": "cross-site"},
])
def test_other_sites_cannot_trigger_actions(site, headers):  # noqa: F811
    note = site("/api/notes", {"title": "Keep", "body": "me"})[1]
    status, _ = site(f"/api/notes/{note['id']}/trash", {"csp-report": {}}, headers=headers)
    assert status in (403, 415)
    assert site(f"/api/notes/{note['id']}")[1]["trashed_at"] is None


def test_own_page_can_still_post_and_cannot_be_framed(site):  # noqa: F811
    import urllib.request

    base = site.base
    ok = {"Origin": base, "Sec-Fetch-Site": "same-origin"}
    assert site("/api/notes", {"title": "Mine", "body": ""}, headers=ok)[0] == 200
    with urllib.request.urlopen(base + "/") as r:
        assert "frame-ancestors 'self'" in r.headers["Content-Security-Policy"]


def _backup_bytes(conn, data_dir):
    folder = data_dir / "note_files"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "a").write_bytes(b"OLD-FILE-A" * 50)
    (folder / "b").write_bytes(b"OLD-FILE-B" * 50)
    return backup.create(conn, data_dir, "manual")


def test_damaged_file_in_a_backup_changes_nothing(conn, cfg, tmp_path):
    data = tmp_path / "data"
    store.create_note(conn, "Before", "x")
    path = _backup_bytes(conn, data)
    # Store the attachments uncompressed and flip a byte in the second one, so only its checksum is wrong.
    buf = io.BytesIO()
    with zipfile.ZipFile(path) as old, zipfile.ZipFile(buf, "w") as new:
        for n in old.namelist():
            new.writestr(n, old.read(n))
    path.write_bytes(buf.getvalue().replace(b"OLD-FILE-B", b"BAD-FILE-B", 1))
    store.create_note(conn, "After", "newer work")
    (data / "note_files" / "a").write_bytes(b"current")
    with pytest.raises(ValueError, match="nothing was changed"):
        backup.restore(conn, data, path)
    assert store.find_note(conn, "After")
    assert (data / "note_files" / "a").read_bytes() == b"current"


def test_one_locked_file_does_not_leave_a_restore_half_done(conn, cfg, tmp_path, monkeypatch):
    """Windows refuses to replace a file that is open. The rest must still be restored, and be reported."""
    data = tmp_path / "data"
    path = _backup_bytes(conn, data)
    (data / "note_files" / "a").write_bytes(b"current")
    (data / "note_files" / "b").unlink()
    real = backup.os.replace

    def replace(src, dst):
        if str(dst).endswith("a"):
            raise PermissionError("in use")
        return real(src, dst)

    monkeypatch.setattr(backup.os, "replace", replace)
    r = backup.restore(conn, data, path)
    assert r["skipped"] == ["note_files/a"] and r["files"] == 1
    assert (data / "note_files" / "b").read_bytes() == b"OLD-FILE-B" * 50
    assert (data / "note_files" / "a").read_bytes() == b"current"


def test_a_suggestion_that_fails_stays_waiting(conn, cfg):
    s = agent(conn, cfg, "suggest")
    n = store.create_note(conn, "Lab", "first")
    assert s.call("notes__update", {"id": n["id"], "rev": n["rev"], "body": "agent text"})[1]
    store.update_note(conn, n["id"], body="my newer text")
    cid = conn.execute("SELECT id FROM agent_changes").fetchone()["id"]
    with pytest.raises(Exception, match="changed somewhere else"):
        changes.decide(conn, cfg, cid, True)
    assert changes.get(conn, cid)["status"] == "pending"
    assert store.get_note(conn, n["id"])["body"] == "my newer text"


def test_agents_cannot_sign_their_work_as_you(conn, cfg):
    s = agent(conn, cfg, "write")
    assert s.call("notes__create", {"title": "Signed", "body": "x", "author": "me"})[1]
    assert store.find_note(conn, "Signed")["author"] != "me"
    assert json.loads(changes.get(conn, 1)["payload"])["author"] == s.agent["name"]


def test_an_answered_suggestion_cannot_be_reopened(conn, cfg):
    s = agent(conn, cfg, "suggest")
    s.call("notes__create", {"title": "Once", "body": "x"})
    changes.decide(conn, cfg, 1, True)
    conn.execute("UPDATE agent_changes SET result = NULL")  # what forgetting a memory does
    conn.commit()
    with pytest.raises(ValueError, match="already applied"):
        changes.decide(conn, cfg, 1, True)
    assert changes.get(conn, 1)["status"] == "applied"
