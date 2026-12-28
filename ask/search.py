"""Local search with citations. Keyword (SQLite FTS5 / BM25) always works; vector search
via Ollama embeddings is added when available, and the two are merged (hybrid).

Every result carries course, file, page and a link to the original page. An empty result
list means "nothing found"; callers must say so rather than guess.
"""
from __future__ import annotations

import re
import sqlite3
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np

from common.db import has_fts5
from common.embed import EmbedError, OllamaEmbedder, from_blob

STOPWORDS = set("""a an and are as at be by can do does for from how i in is it of on or the
that this to was what when where which who why will with you your about into than then there
these those my me we our""".split())


@dataclass
class Result:
    rank: int
    score: float
    method: str
    course: str
    source: str
    source_name: str
    page: int | None
    snippet: str
    link: str
    export_path: str | None
    chunk_id: int

    def citation(self) -> str:
        return f"{self.course} · {self.source_name}, p.{self.page}"

    def to_dict(self) -> dict:
        return asdict(self)


def terms(query: str) -> list[str]:
    words = re.findall(r"[A-Za-z0-9]+", query.lower())
    return [w for w in words if w not in STOPWORDS] or words


def _course_clause(course: str | None, args: list) -> str:
    if not course:
        return ""
    args.append(course)
    return " AND co.name = ? COLLATE NOCASE"


BASE = """SELECT c.id, c.text, c.page, c.source_link, c.export_path, i.path, co.name AS course
          FROM chunks c JOIN items i ON i.id = c.item_id JOIN courses co ON co.id = i.course_id"""


def keyword_search(conn: sqlite3.Connection, query: str, course: str | None, k: int) -> list[tuple[sqlite3.Row, float]]:
    words = terms(query)
    if not words:
        return []
    args: list = []
    if has_fts5(conn):
        match = " OR ".join(f'"{w}"' for w in words)
        args.append(match)
        sql = (BASE.replace("FROM chunks c", "FROM chunks_fts f JOIN chunks c ON c.id = f.rowid")
               + " WHERE chunks_fts MATCH ?" + _course_clause(course, args)
               + " ORDER BY bm25(chunks_fts) LIMIT ?")
        args.append(k)
        sql = sql.replace("SELECT c.id", "SELECT bm25(chunks_fts) AS s, c.id")
        return [(r, -r["s"]) for r in conn.execute(sql, args).fetchall()]
    # Fallback for SQLite builds without FTS5: count term hits.
    rows = conn.execute(BASE + " WHERE 1=1" + _course_clause(course, args), args).fetchall()
    scored = [(r, float(sum(r["text"].lower().count(w) for w in words))) for r in rows]
    return sorted([s for s in scored if s[1] > 0], key=lambda s: -s[1])[:k]


def vector_search(conn, embedder: OllamaEmbedder, query: str, course: str | None, k: int,
                  min_score: float) -> list[tuple[sqlite3.Row, float]]:
    args: list = [embedder.model]
    rows = conn.execute(BASE.replace("SELECT c.id", "SELECT c.embedding, c.id")
                        + " WHERE c.embed_model = ?" + _course_clause(course, args), args).fetchall()
    if not rows:
        return []
    q = embedder.embed([query])[0]
    matrix = np.vstack([from_blob(r["embedding"]) for r in rows])
    scores = matrix @ q
    order = np.argsort(-scores)[:k]
    return [(rows[i], float(scores[i])) for i in order if scores[i] >= min_score]


def rrf(lists: list[list[tuple[sqlite3.Row, float]]], k: int, c: int = 60) -> list[tuple[sqlite3.Row, float]]:
    """Reciprocal-rank fusion: robust way to merge BM25 and cosine rankings."""
    scores: dict[int, float] = {}
    rows: dict[int, sqlite3.Row] = {}
    for lst in lists:
        for rank, (row, _) in enumerate(lst):
            scores[row["id"]] = scores.get(row["id"], 0) + 1 / (c + rank + 1)
            rows[row["id"]] = row
    best = sorted(scores, key=lambda i: -scores[i])[:k]
    return [(rows[i], scores[i]) for i in best]


def snippet(text: str, words: list[str], width: int = 320) -> str:
    low = text.lower()
    hits = [low.find(w) for w in words if low.find(w) != -1]
    start = max(0, min(hits) - width // 3) if hits else 0
    s = re.sub(r"\s+", " ", text[start : start + width]).strip()
    return ("…" if start else "") + s + ("…" if start + width < len(text) else "")


def search(conn: sqlite3.Connection, cfg: dict, query: str, course: str | None = None, k: int | None = None,
           mode: str | None = None, embedder: OllamaEmbedder | None = None) -> tuple[list[Result], str]:
    """Return (results, method_used). method_used is keyword, vector or hybrid."""
    scfg = cfg["search"]
    k = k or scfg["top_k"]
    mode = mode or scfg["mode"]
    have_vectors = False
    if mode in ("auto", "vector", "hybrid"):
        embedder = embedder or OllamaEmbedder.from_config(cfg)
        have_vectors = conn.execute("SELECT 1 FROM chunks WHERE embed_model = ? LIMIT 1",
                                    (embedder.model,)).fetchone() is not None and embedder.available()
        if mode == "vector" and not have_vectors:
            raise RuntimeError("Vector search needs Ollama running and chunks embedded (python cli.py embed).")
    method = "hybrid" if (mode in ("auto", "hybrid") and have_vectors) else ("vector" if mode == "vector" else "keyword")

    pool = max(k * 4, 20)
    try:
        if method == "keyword":
            hits = keyword_search(conn, query, course, k)
        elif method == "vector":
            hits = vector_search(conn, embedder, query, course, k, scfg["min_vector_score"])
        else:
            hits = rrf([keyword_search(conn, query, course, pool),
                        vector_search(conn, embedder, query, course, pool, scfg["min_vector_score"])], k)
    except EmbedError:
        method, hits = "keyword", keyword_search(conn, query, course, k)

    if method == "keyword" and hits:
        # Drop weak keyword matches (e.g. one common word) relative to the best hit.
        top = hits[0][1]
        hits = [h for h in hits if h[1] >= top * scfg.get("min_relative_keyword_score", 0.25)]

    words = terms(query)
    results = [
        Result(rank=n, score=round(score, 4), method=method, course=row["course"], source=row["path"],
               source_name=Path(row["path"]).name, page=row["page"], snippet=snippet(row["text"], words),
               link=row["source_link"], export_path=row["export_path"], chunk_id=row["id"])
        for n, (row, score) in enumerate(hits, start=1)
    ]
    return results, method
