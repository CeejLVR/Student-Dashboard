import base64
import io
import json
import os
import zipfile
from pathlib import Path

import pymupdf
import pytest
from PIL import Image

from common import cloud
from common.config import load_config
from common.db import connect, get_or_create_course
from common.features import Ctx
from features import library as lib
from features.library import clip, importer, watch
from features.library.convert import ConvertError, convert
from tests.fixtures import make_pdf

HAZARDS = "A data hazard occurs when an instruction needs a result still in the pipeline. Forwarding avoids most stalls."


@pytest.fixture
def ctx(tmp_path):
    cfg = load_config()
    cfg["paths"]["data_dir"] = str(tmp_path / "data")
    cfg["library"] = {"office": "builtin", "watch": False}
    conn = connect(tmp_path / "data")
    for name in ("CSE 341 Computer Organization", "MTH 306 Differential Equations"):
        get_or_create_course(conn, name)
    conn.commit()
    yield Ctx(conn, cfg, feature="library")
    conn.close()


def put(ctx, name, data: bytes, folder="", **kw):
    tmp = importer.root(ctx.cfg) / "incoming" / "x"
    tmp.parent.mkdir(parents=True, exist_ok=True)
    tmp.write_bytes(data)
    return importer.add_upload(ctx.conn, ctx.cfg, name, tmp, folder=folder, **kw)


def pdf(pages, tmp_path):
    make_pdf(tmp_path / "made.pdf", pages)
    return (tmp_path / "made.pdf").read_bytes()


def note_file(pages, ids, texts):
    """A minimal Supernote file: RLE page bitmaps plus the device's recognised text."""
    out = bytearray(b"noteSN_FILE_VER_20230015")

    def block(data: bytes) -> int:
        at = len(out)
        out.extend(len(data).to_bytes(4, "little") + data)
        return at

    header = block(b"<FILE_TYPE:NOTE><APPLY_EQUIPMENT:N6><FILE_RECOGN_TYPE:1>")
    addrs = []
    for dark, pid, text in zip(pages, ids, texts):
        total, bits = 1404 * 1872, bytearray()
        for color, n in ((0x61, dark * 0x4000), (0x62, total - dark * 0x4000)):
            while n >= 0x4000:
                bits += bytes([color, 0xFF])
                n -= 0x4000
            while n:
                step = min(n, 128)
                bits += bytes([color, step - 1])
                n -= step
        bitmap = block(bytes(bits))
        rec = block(base64.b64encode(json.dumps({"elements": [{"type": "Text", "label": text}]}).encode())) if text else 0
        layer = block(f"<LAYERTYPE:NOTE><LAYERPROTOCOL:RATTA_RLE><LAYERNAME:MAINLAYER><LAYERBITMAP:{bitmap}>".encode())
        addrs.append(block((f"<PAGESTYLE:style_white><MAINLAYER:{layer}><LAYER1:0><LAYER2:0><LAYER3:0><BGLAYER:0><LAYERSEQ:MAINLAYER>"
                            '<LAYERINFO:[{"layerId"#0,"isVisible"#true}]>'
                            f"<PAGEID:{pid}><RECOGNTEXT:{rec}>").encode()))
    footer = block((f"<FILE_FEATURE:{header}>" + "".join(f"<PAGE{i}:{a}>" for i, a in enumerate(addrs, 1))).encode())
    out.extend(b"tail" + footer.to_bytes(4, "little"))
    return bytes(out)


def test_upload_sorts_by_code_and_is_searchable(ctx, tmp_path):
    data = pdf([HAZARDS], tmp_path)
    r = put(ctx, "cse341_lec3.pdf", data)[0]
    assert r["course"].startswith("CSE 341") and r["state"] == "sure"
    assert ctx.conn.execute("SELECT COUNT(*) FROM chunks_fts WHERE chunks_fts MATCH 'forwarding'").fetchone()[0] == 1
    assert put(ctx, "again.pdf", data)[0]["duplicate"]
    stored = ctx.conn.execute("SELECT path FROM items").fetchone()["path"]
    assert open(stored, "rb").read() == data


def test_unsure_files_wait_for_a_course_and_corrections_teach(ctx):
    r = put(ctx, "zeta worksheet 1.txt", b"Nothing in particular here at all.")[0]
    assert r["course"] == "General" and r["state"] == "unsorted"
    math = ctx.conn.execute("SELECT id FROM courses WHERE name LIKE 'MTH%'").fetchone()["id"]
    ctx.body = {"ids": [r["item_id"]], "course_id": math}
    lib.change_items(ctx)
    assert put(ctx, "zeta worksheet 2.txt", b"Another plain page.")[0]["course"].startswith("MTH 306")


def test_every_type_becomes_pages(ctx):
    from pptx import Presentation

    p = Presentation()
    s = p.slides.add_slide(p.slide_layouts[1])
    s.shapes.title.text, s.placeholders[1].text = "Cache mapping", "Direct mapped uses index bits"
    s.notes_slide.notes_text_frame.text = "Mention associativity"
    buf = io.BytesIO()
    p.save(buf)
    png = io.BytesIO()
    Image.new("RGBA", (300, 200), (0, 120, 120, 90)).save(png, "PNG")
    files = {"deck.pptx": buf.getvalue(), "n.md": b"# Heading\n\n| a | b |\n|---|---|\n| 1 | 2 |", "p.png": png.getvalue(),
             "t.txt": "caf\u00e9 notes".encode("cp1252"), "x.v": b"module x;\n    assign a = b;\nendmodule", "w.html": b"<title>Page</title><p>Body text</p>"}
    z = io.BytesIO()
    with zipfile.ZipFile(z, "w") as f:
        for k, v in files.items():
            f.writestr(f"week 1/{k}", v)
        f.writestr("../../evil.exe", b"no")
    got = put(ctx, "UBlearns.zip", z.getvalue())
    assert len(got) == 6 and not [g for g in got if g.get("error")]
    text = {r["path"].replace("\\", "/").split("/")[-1]: " ".join(t for _, t in importer.page_texts(ctx.conn, r["id"]))
            for r in ctx.conn.execute("SELECT id, path FROM items")}
    assert "Direct mapped" in text["deck.pptx"] and "Mention associativity" in text["deck.pptx"]
    assert "Heading" in text["n.md"] and "caf\u00e9" in text["t.txt"] and "assign a = b" in text["x.v"]
    for i in lib.list_items(ctx)["items"]:
        assert lib.page_image(ctx, i["id"], 1).body[:4] == b"\x89PNG"
    assert put(ctx, "a.exe", b"MZ")[0]["error"] and put(ctx, "broken.pdf", b"nope")[0]["error"]


def test_highlights_search_export_and_survive_a_changed_file(ctx, tmp_path):
    folder = tmp_path / "Courses" / "CSE 341"
    folder.mkdir(parents=True)
    f = folder / "notes.pdf"
    make_pdf(f, [HAZARDS, "Caches exploit locality in programs, both temporal and spatial locality."])
    watch.add_folder(ctx.conn, ctx.cfg, str(tmp_path / "Courses"))
    pending = {}
    assert watch.scan(ctx.conn, ctx.cfg, pending)["waiting"] == 1  # first look only notes the size
    assert watch.scan(ctx.conn, ctx.cfg, pending)["added"] == 1
    item = lib.list_items(ctx)["items"][0]
    assert item["course"].startswith("CSE 341") and item["sort_state"] == "manual"
    ctx.body = {"page": 2, "rects": [[0.1, 0.1, 0.9, 0.2]], "quote": "Caches exploit locality", "comment": "exam topic"}
    h = lib.add_highlight(ctx, item["id"])
    hit = lib.search(ctx, "exam topic", 5)[0]
    assert hit["url"] == f"#/library/{item['id']}?page=2&hl={h['id']}"
    assert b"exam topic" in (lib.export_highlights(ctx).body.encode())
    make_pdf(f, ["A new first page with enough words on it to count as text.", HAZARDS,
                 "Caches exploit locality in programs, both temporal and spatial locality."])
    watch.scan(ctx.conn, ctx.cfg, pending), watch.scan(ctx.conn, ctx.cfg, pending)
    mark = lib.open_item(ctx, item["id"])["marks"][0]
    assert mark["page"] == 3 and not mark["detached"]
    f.rename(folder / "renamed.pdf")
    watch.scan(ctx.conn, ctx.cfg, pending), watch.scan(ctx.conn, ctx.cfg, pending)
    items = lib.list_items(ctx)["items"]
    assert len(items) == 1 and items[0]["name"] == "renamed.pdf" and items[0]["highlights"] == 1
    lib.remove(ctx, item["id"])
    assert (folder / "renamed.pdf").exists()
    watch.scan(ctx.conn, ctx.cfg, pending), watch.scan(ctx.conn, ctx.cfg, pending)
    assert not lib.list_items(ctx)["items"]  # removed stays removed


def test_watch_refuses_the_data_folder(ctx, tmp_path):
    with pytest.raises(ValueError):
        watch.add_folder(ctx.conn, ctx.cfg, str(tmp_path))


def test_supernote_pages_transcripts_and_edits(ctx, tmp_path):
    pytest.importorskip("supernotelib")
    r = put(ctx, "week3.note", note_file([10, 20], ["P1", "P2"], ["kirchhoff current law", ""]))[0]
    assert "error" not in r and r["pages"] == 2
    i = r["item_id"]
    assert lib.find(Ctx(ctx.conn, ctx.cfg, query={"q": "Kirchhoff"}), i)["hits"][0]["page"] == 1
    ctx.body = {}
    with pytest.raises(ValueError):  # cloud switch is off
        lib.transcribe(ctx, i)
    ctx.body = {"text": "my corrected text"}
    lib.edit_transcript(ctx, i, 1)
    calls = []

    def runner(conn, cfg, job, prompt, images=(), schema=None):
        calls.append(len(images))
        return cloud.CloudResult("", "claude_code", "m", structured={"pages": [{"page": n + 1, "text": f"mesh {n}"} for n in range(len(images))]})

    view = lib._view(ctx.conn, i)
    assert lib.handwriting.transcribe(ctx.conn, ctx.cfg, i, view, [1, 2], runner) == {"done": 1, "cached": 0, "skipped": 1}
    assert lib.handwriting.transcribe(ctx.conn, ctx.cfg, i, view, [2], runner)["cached"] == 1 and calls == [1]
    # The note gains a page in front on the device: text follows its page, and the edit is kept.
    path = ctx.conn.execute("SELECT path FROM items WHERE id = ?", (i,)).fetchone()["path"]
    open(path, "wb").write(note_file([5, 10, 20], ["P0", "P1", "P2"], ["new page", "kirchhoff current law", ""]))
    importer.index_file(ctx.conn, ctx.cfg, path)
    t = lib.open_item(ctx, i)["transcripts"]
    assert (t[1]["text"], t[2]["text"], t[3]["text"]) == ("new page", "my corrected text", "mesh 0") and t[2]["edited"]


def test_clip_keeps_article_and_reads_later(ctx):
    page = "<html><head><title>Cache lines</title></head><body><nav>Menu</nav><article><h1>Cache lines</h1>" + \
           "<p>Computer organization explains why cache lines matter for speed in real programs today.</p>" * 6 + "</article></body></html>"
    ctx.body = {"url": "https://Example.com/a?utm_source=x&id=2", "html": page, "read_later": True, "tags": ["perf"]}
    r = lib.save_clip(ctx)
    i = lib.list_items(ctx)["items"][0]
    assert i["source_url"] == "https://example.com/a?id=2" and i["title"] == "Cache lines"
    assert i["status"] == "to_read" and i["tags"] == ["perf"]
    ctx.body = {"url": "https://example.com/a?id=2", "html": page}
    assert lib.save_clip(ctx)["duplicate"]
    ctx.body = {"page": 1}
    lib.read_page(ctx, r["item_id"])
    assert lib.list_items(ctx)["items"][0]["status"] == "reading"
    for bad in ("http://127.0.0.1:8765/", "http://192.168.1.1/", "file:///etc/passwd"):
        with pytest.raises(ValueError):
            clip.save(ctx.conn, ctx.cfg, bad)


def test_iphone_photos(ctx, tmp_path):
    heif = pytest.importorskip("pillow_heif")
    heif.register_heif_opener()
    Image.new("RGB", (400, 300), "navy").save(tmp_path / "x.heic")
    r = put(ctx, "board.heic", (tmp_path / "x.heic").read_bytes())[0]
    assert "error" not in r and r["pages"] == 1


def test_marked_area_becomes_a_picture(ctx, tmp_path):
    i = put(ctx, "a.pdf", pdf([HAZARDS], tmp_path))[0]["item_id"]
    ctx.body = {"page": 1, "kind": "area", "rects": [[0.1, 0.1, 0.5, 0.3]]}
    h = lib.add_highlight(ctx, i)
    W, H = lib.open_item(ctx, i)["sizes"][0]
    pic = Image.open(io.BytesIO(lib.highlight_image(ctx, h["id"]).body))
    assert pic.width / pic.height == pytest.approx(0.4 * W / (0.2 * H), rel=0.02)


def test_related_pages_come_from_other_files(ctx, tmp_path):
    a = put(ctx, "a.pdf", pdf([HAZARDS], tmp_path))[0]["item_id"]
    b = put(ctx, "b.txt", b"Pipeline hazard review: forwarding removes stalls when an instruction needs a result.")[0]["item_id"]
    put(ctx, "c.txt", b"Laplace transforms turn derivatives into algebra.")
    got = lib.related(Ctx(ctx.conn, ctx.cfg, query={"page": "1"}), a)["pages"]
    assert [r["item_id"] for r in got] == [b]


def test_command_line_files_keep_their_text_when_moved(ctx, tmp_path):
    from ingest.pipeline import ingest_folder

    folder = tmp_path / "Old" / "CSE 341 Computer Organization"
    folder.mkdir(parents=True)
    make_pdf(folder / "one.pdf", [HAZARDS])
    make_pdf(folder / "gone.pdf", ["Branch prediction guesses the outcome of a branch early."])
    ctx.cfg["ingest"]["stable_wait_s"] = 0
    ingest_folder(ctx.conn, ctx.cfg, tmp_path / "Old")
    importer.adopt(ctx.conn)
    (folder / "gone.pdf").unlink()
    ids = [i["id"] for i in lib.list_items(ctx)["items"]]
    math = ctx.conn.execute("SELECT id FROM courses WHERE name LIKE 'MTH%'").fetchone()["id"]
    ctx.body = {"ids": ids, "course_id": math}
    lib.change_items(ctx)
    for word in ("forwarding", "prediction"):
        assert ctx.conn.execute("SELECT COUNT(*) FROM chunks_fts WHERE chunks_fts MATCH ?", (word,)).fetchone()[0] == 1


def test_joined_letters_are_searchable(ctx):
    put(ctx, "o.md", b"Office hours: this fixes the efficient workflow")
    for word in ("office", "fixes", "efficient", "workflow"):
        assert ctx.conn.execute("SELECT COUNT(*) FROM chunks_fts WHERE chunks_fts MATCH ?", (word,)).fetchone()[0] == 1


@pytest.mark.skipif(not Path("/proc/self/fd").exists(), reason="needs /proc to list open files")
@pytest.mark.parametrize("name", ["broken.pdf", "broken.epub"])
def test_broken_files_are_closed_before_the_error_is_handled(tmp_path, name):
    # Windows can't delete a file that is still open, so a failed import would leave its copy behind.
    path = tmp_path / name
    path.write_bytes(b"not really a document")
    try:
        convert(path, "0" * 64, tmp_path / "views")
    except ConvertError:
        held = [os.readlink(f) for f in Path("/proc/self/fd").iterdir() if os.path.islink(f)]
        assert str(path) not in held
    else:
        pytest.fail("a broken file should not convert")


def test_a_broken_upload_leaves_no_copy(ctx):
    assert put(ctx, "broken.pdf", b"nope")[0]["error"]
    assert not list((importer.root(ctx.cfg) / "files").iterdir())
