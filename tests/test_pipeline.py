import hashlib
import shutil
from pathlib import Path

import numpy as np
import pytest

from ask.search import search
from common.config import load_config
from common.db import connect
from ingest.chunking import chunk_page
from ingest.pipeline import embed_pending, ingest_folder
from tests.fixtures import build_library, make_pdf


class FakeEmbedder:
    """Deterministic bag-of-words embedder so vector search is testable without Ollama."""
    model = "fake-embed"
    VOCAB = ["hazard", "pipeline", "stall", "cache", "miss", "memory", "equation", "integrating",
             "separable", "branch", "forwarding", "linear"]

    def status(self):
        return True, "fake ready"

    def available(self):
        return True

    def embed(self, texts):
        m = np.array([[t.lower().count(w) for w in self.VOCAB] for t in texts], dtype=np.float32) + 1e-3
        return m / np.linalg.norm(m, axis=1, keepdims=True)


def digests(root: Path) -> dict:
    return {p: (hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns)
            for p in root.rglob("*") if p.is_file()}


@pytest.fixture
def env(tmp_path):
    cfg = load_config()
    cfg["paths"]["data_dir"] = str(tmp_path / "data")
    cfg["ingest"]["stable_wait_s"] = 0
    lib = build_library(tmp_path / "library")
    conn = connect(cfg["paths"]["data_dir"])
    yield cfg, conn, lib
    conn.close()


def test_ingest_counts_courses_and_ocr_flag(env):
    cfg, conn, lib = env
    r = ingest_folder(conn, cfg, lib)
    assert len(r.ingested) == 5 and not r.errors
    assert r.ocr_pages == 1  # blank page in Week 2 Notes
    courses = {row["name"] for row in conn.execute("SELECT name FROM courses")}
    assert courses == {"CSE 341 Computer Organization", "MTH 306 Differential Equations"}
    assert conn.execute("SELECT COUNT(*) FROM chunks WHERE page IS NULL").fetchone()[0] == 0


def test_originals_never_modified(env):
    cfg, conn, lib = env
    before = digests(lib)
    ingest_folder(conn, cfg, lib, embedder=FakeEmbedder())
    ingest_folder(conn, cfg, lib, force=True)
    assert digests(lib) == before  # same files, same bytes, same mtimes, nothing added


def test_unchanged_files_skipped_and_changed_reingested(env):
    cfg, conn, lib = env
    ingest_folder(conn, cfg, lib)
    r = ingest_folder(conn, cfg, lib)
    assert len(r.skipped) == 5 and not r.ingested

    hw = lib / "CSE 341 Computer Organization" / "Homework 2.pdf"
    make_pdf(hw, ["Homework 2 revised\nProblem 1 now asks about write-back caches and dirty bits."])
    r = ingest_folder(conn, cfg, lib)
    assert r.ingested == [str(hw.resolve())] and len(r.skipped) == 4
    texts = [row[0] for row in conn.execute(
        "SELECT c.text FROM chunks c JOIN items i ON i.id = c.item_id WHERE i.path = ?", (str(hw.resolve()),))]
    assert len(texts) == 1 and "dirty bits" in texts[0]
    assert conn.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 5


def test_reingest_keeps_user_edited_transcripts(env):
    cfg, conn, lib = env
    ingest_folder(conn, cfg, lib)
    item = conn.execute("SELECT id, path FROM items LIMIT 1").fetchone()
    conn.execute("INSERT INTO transcripts(item_id, page, text, user_edited) VALUES (?, 1, 'my fix', 1)", (item["id"],))
    conn.commit()
    ingest_folder(conn, cfg, lib, force=True)
    assert conn.execute("SELECT text FROM transcripts WHERE user_edited = 1").fetchone()[0] == "my fix"


def test_export_files_have_course_page_and_link(env):
    cfg, conn, lib = env
    ingest_folder(conn, cfg, lib)
    row = conn.execute("""SELECT c.export_path, c.page FROM chunks c JOIN items i ON i.id = c.item_id
                          WHERE i.path LIKE '%Pipelining%' AND c.page = 2""").fetchone()
    text = Path(row["export_path"]).read_text(encoding="utf-8")
    assert text.startswith("Course: CSE 341 Computer Organization\nSource: Lecture 03 - Pipelining.pdf, page 2\n")
    assert "Link: file://" in text and text.split("\n")[2].endswith("#page=2")
    assert (Path(row["export_path"]).parent / "manifest.jsonl").exists()
    assert Path(row["export_path"]).resolve().is_relative_to(Path(cfg["paths"]["data_dir"]).resolve())


def test_keyword_search_cites_right_page(env):
    cfg, conn, lib = env
    ingest_folder(conn, cfg, lib)
    results, method = search(conn, cfg, "what is a load-use hazard", mode="keyword")
    assert method == "keyword"
    top = results[0]
    assert top.source_name == "Lecture 03 - Pipelining.pdf" and top.page == 2
    assert top.link.endswith("#page=2") and "CSE 341" in top.citation()


def test_course_filter_and_not_found(env):
    cfg, conn, lib = env
    ingest_folder(conn, cfg, lib)
    results, _ = search(conn, cfg, "equation", course="CSE 341 Computer Organization", mode="keyword")
    assert results == []
    results, _ = search(conn, cfg, "quantum chromodynamics", mode="keyword")
    assert results == []


def test_vector_and_hybrid_search_with_fake_embedder(env):
    cfg, conn, lib = env
    emb = FakeEmbedder()
    r = ingest_folder(conn, cfg, lib, embedder=emb)
    assert r.embedded == r.chunks > 0
    assert conn.execute("SELECT COUNT(*) FROM chunks WHERE embed_model = 'fake-embed'").fetchone()[0] == r.chunks
    results, method = search(conn, cfg, "integrating factor linear equation", mode="auto", embedder=emb)
    assert method == "hybrid" and results[0].source_name == "Week 3 Notes.pdf"
    results, method = search(conn, cfg, "cache miss memory", mode="vector", embedder=emb)
    assert method == "vector" and results[0].source_name == "Lecture 05 - Caches.pdf"
    assert embed_pending(conn, emb) == 0  # nothing left to embed


def test_refuses_data_dir_inside_source(env, tmp_path):
    cfg, conn, lib = env
    cfg["paths"]["data_dir"] = str(lib / "derived")
    with pytest.raises(ValueError, match="inside the source folder"):
        ingest_folder(conn, cfg, lib)


def test_bad_file_does_not_stop_run(env):
    cfg, conn, lib = env
    (lib / "CSE 341 Computer Organization" / "broken.pdf").write_bytes(b"not a pdf at all")
    r = ingest_folder(conn, cfg, lib)
    assert len(r.ingested) == 5 and len(r.errors) == 1


def test_chunking_respects_size_and_overlap():
    text = " ".join(f"Sentence number {i} about pipelines." for i in range(200))
    chunks = chunk_page(text, size=300, overlap=50)
    assert len(chunks) > 5 and all(len(c) <= 360 for c in chunks)
    assert chunks[0][-20:].split()[-1] in chunks[1]  # overlap carries words forward
    assert chunk_page("   \n\n  ") == []
