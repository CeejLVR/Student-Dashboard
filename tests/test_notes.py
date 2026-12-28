import base64
import io
import zipfile
from datetime import datetime

import pytest

from common.db import connect, get_or_create_course
from features.notes import files, inbox, routes, schema, store, templates
from features.notes import markdown as md


@pytest.fixture
def cfg(tmp_path):
    return {"paths": {"data_dir": str(tmp_path / "data")}}


@pytest.fixture
def conn(cfg):
    c = connect(cfg["paths"]["data_dir"])
    schema.ensure(c)
    cid = get_or_create_course(c, "CSE 341 Computer Organization")
    c.execute("UPDATE courses SET code = 'CSE 341' WHERE id = ?", (cid,))
    c.commit()
    yield c
    c.close()


def test_links_and_tags_ignore_code_and_math():
    text = "[[A|x]] #Real/Sub $a#b$ `[[no]] #no`\n```c\n#include <x.h>\n[[no]]\n```\n[[source:5#page=3]] http://x/#frag"
    assert [(ln.kind, ln.target, ln.alias, ln.page) for ln in md.links(text)] == [("note", "A", "x", None), ("source", "5", None, 3)]
    assert md.tags(text) == ["real/sub"]


def test_backlinks_follow_create_rename_and_trash(conn):
    a = store.create_note(conn, "A", "see [[Cache Misses]] and [[cache misses#Types|types]]")
    assert store.outgoing(conn, a["id"])[0]["id"] is None
    b = store.create_note(conn, "Cache misses", "text")
    assert [x["id"] for x in store.backlinks(conn, b["id"])] == [a["id"]]
    store.update_note(conn, b["id"], title="Miss types")
    assert store.get_note(conn, a["id"])["body"] == "see [[Miss types]] and [[Miss types#Types|types]]"
    assert store.backlinks(conn, b["id"])
    store.trash_note(conn, b["id"])
    assert store.health(conn)["broken_links"][0]["target"] == "Miss types"
    store.restore_note(conn, b["id"])
    assert not store.health(conn)["broken_links"]


def test_titles_stay_unique(conn):
    assert [store.create_note(conn, "Same")["title"] for _ in range(3)] == ["Same", "Same (2)", "Same (3)"]
    a, b = store.create_note(conn, "Gone"), None
    store.trash_note(conn, a["id"])
    b = store.create_note(conn, "Gone")
    assert b["title"] == "Gone" and store.restore_note(conn, a["id"])["title"] == "Gone (2)"


def test_stale_save_is_refused_and_history_names_the_author(conn):
    n = store.create_note(conn, "N", "mine")
    store.update_note(conn, n["id"], body="mine\nagent line", author="librarian", base_rev=n["rev"])
    with pytest.raises(store.StaleNote):
        store.update_note(conn, n["id"], body="lost", base_rev=n["rev"])
    v = store.versions(conn, n["id"])
    assert [x["author"] for x in v] == ["me"]
    back = store.restore_version(conn, n["id"], v[0]["id"])
    assert back["body"] == "mine"
    assert store.versions(conn, n["id"])[0]["author"] == "librarian"  # restoring can itself be undone


def test_typing_does_not_flood_history_but_big_cuts_are_kept(conn):
    n = store.create_note(conn, "N", "start")
    for i in range(10):
        store.update_note(conn, n["id"], body="x" * (400 + i))
    assert len(store.versions(conn, n["id"])) == 1
    store.update_note(conn, n["id"], body="")
    assert len(store.versions(conn, n["id"])) == 2


def test_append_under_heading_and_search(conn):
    n = store.create_note(conn, "N", "## One\na\n\n## Two\nb\n")
    assert store.append_to_note(conn, n["id"], "- c", heading="one")["body"] == "## One\na\n- c\n\n## Two\nb\n"
    store.create_note(conn, "Hazards", "pipeline stalls #cpu/pipe", course="CSE 341")
    assert [r["title"] for r in store.search(conn, "stall")] == ["Hazards"]
    assert [r["title"] for r in store.search(conn, "pipel #cpu")] == ["Hazards"]
    assert store.search(conn, 'weird " query* (') == []


def test_mentions_can_be_linked(conn):
    t = store.create_note(conn, "Load-use hazard")
    s = store.create_note(conn, "S", "A load-use  hazard needs `load-use hazard` a stall")
    assert store.mentions(conn, t["id"])[0]["id"] == s["id"]
    assert "[[Load-use hazard|load-use  hazard]]" in store.link_mention(conn, s["id"], t["id"])["body"]
    assert not store.mentions(conn, t["id"])


def test_daily_template_todos_and_cards(conn):
    d = store.daily_note(conn, "2027-02-03")
    assert d["title"] == "2027-02-03" and store.daily_note(conn, "2027-02-03")["id"] == d["id"]
    n = store.create_note(conn, course="CSE 341", template="lecture")
    assert n["title"].startswith("CSE 341 lecture") and "[[course:" in n["body"]
    n = store.create_note(conn, "T", "- [ ] do it\nWhat is AMAT? :: hit + miss")
    assert [t["text"] for t in store.open_todos(conn)] == ["do it"]
    store.set_todo(conn, n["id"], 0, True, text="do it")
    assert not store.open_todos(conn) and store.cards(conn)[0]["back"] == "hit + miss"


def test_template_edit_reset_delete(conn):
    t = templates.get_template(conn, "lab")
    assert templates.save_template(conn, t["id"], {"body": "x"})["edited"]
    assert not templates.save_template(conn, t["id"], {"reset": True})["edited"]
    templates.save_template(conn, t["id"], {"delete": True})
    assert "lab" not in {x["key"] for x in templates.list_templates(conn)}


def test_export_reimports(conn, cfg):
    f = files.save_file(conn, cfg, "a b.png", "image/png", base64.b64encode(b"img").decode())
    cid = conn.execute("SELECT id FROM courses").fetchone()[0]
    store.create_note(conn, "What: is/this?", f"[[course:{cid}]] [[Other]] {f['markdown']}", course=cid)
    z = zipfile.ZipFile(io.BytesIO(files.export_zip(conn, cfg)))
    name = next(n for n in z.namelist() if n.endswith(".md"))
    text = z.read(name).decode()
    assert name == "CSE 341/What- is-this-.md" and "\n\nCSE 341 [[Other]] ![a b.png](../attachments/" in text
    n = files.import_markdown(conn, "x.md", '---\ntitle: "New"\ntags: [exam, cpu]\ncourse: CSE 341\n---\nbody')
    assert n["title"] == "New" and n["tags"] == ["cpu", "exam"] and n["course_id"] == cid
    assert files.import_markdown(conn, "x.md", '---\ntitle: "New"\ntags: [exam, cpu]\n---\nbody')["skipped"]


@pytest.mark.parametrize("text,want", [
    ("hw due friday 5pm", "2027-02-05T17:00"), ("tomorrow", "2027-02-04"), ("jan 12", "2028-01-12"),
    ("2/10 at 11:59", "2027-02-10T23:59"), ("in 2 weeks", "2027-02-17"), ("cache lines", None), ("13/45", None)])
def test_dates_in_plain_words(text, want):
    assert inbox.parse_when(text, datetime(2027, 2, 3, 12)) == want  # a Wednesday


def test_inbox_sort_and_undo(conn, cfg):
    i = inbox.capture(conn, "CSE 341 homework 5 due tomorrow")
    item = inbox.list_items(conn)["items"][0]
    assert item["suggest"]["to"] == "assignment"
    done = inbox.sort_item(conn, cfg, i["id"], "assignment")
    assert conn.execute("SELECT COUNT(*) FROM assignments").fetchone()[0] == 1 and inbox.count(conn) == 0
    inbox.undo_sort(conn, cfg, i["id"])
    assert conn.execute("SELECT COUNT(*) FROM assignments").fetchone()[0] == 0 and inbox.count(conn) == 1
    done = inbox.sort_item(conn, cfg, i["id"], "daily")
    nid = done["result"]["id"]
    assert "- CSE 341 homework 5" in store.get_note(conn, nid)["body"]
    inbox.undo_sort(conn, cfg, i["id"])
    assert "homework 5" not in store.get_note(conn, nid)["body"]


def test_api_conflict_returns_the_newer_note(conn, cfg):
    call = lambda m, path, body=None, q=None: routes.handle(conn, cfg, m, path.split("/"), q or {}, body or {})
    n = call("POST", "notes", {"title": "N", "body": "a"})
    call("POST", f"notes/{n['id']}", {"body": "b", "base_rev": 1})
    r = call("POST", f"notes/{n['id']}", {"body": "c", "base_rev": 1})
    assert r["conflict"] and r["note"]["body"] == "b"
    assert call("GET", "notes/graph")["nodes"] and call("GET", "notes/nope") is None
