"""Study Hub command line.

  python cli.py status                       what is indexed, and whether Ollama is ready
  python cli.py ingest "D:\\Courses"          index every PDF (course = first sub-folder)
  python cli.py ingest file_dir --course "CSE 341"
  python cli.py embed                        add embeddings to chunks that lack them
  python cli.py search "what is a load-use hazard" [--course "CSE 341"] [--json]
  python cli.py demo                         build sample PDFs and run a search, no setup needed
  python cli.py serve [--demo] [--open]      local dashboard at http://127.0.0.1:8765
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

from ask.search import search
from common.config import load_config
from common.db import connect
from common.embed import EmbedError, OllamaEmbedder
from ingest.pipeline import embed_pending, ingest_folder

NOT_FOUND = "Nothing found in your indexed material for that question."


def print_results(results, method: str, as_json: bool) -> None:
    if as_json:
        print(json.dumps({"method": method, "results": [r.to_dict() for r in results]}, indent=2))
        return
    if not results:
        print(NOT_FOUND)
        return
    print(f"({method} search)")
    for r in results:
        print(f"\n[{r.rank}] {r.citation()}   score {r.score}")
        print(f"    {r.snippet}")
        print(f"    {r.link}")


def cmd_status(conn, cfg, args) -> None:
    rows = conn.execute("""
        SELECT co.name, COUNT(DISTINCT i.id) AS files, COUNT(c.id) AS chunks,
               SUM(c.embed_model = ?) AS embedded
        FROM courses co LEFT JOIN items i ON i.course_id = co.id LEFT JOIN chunks c ON c.item_id = i.id
        GROUP BY co.id ORDER BY co.name""", (cfg["models"]["embedding"],)).fetchall()
    print(f"Database: {Path(cfg['paths']['data_dir']) / 'studyhub.db'}")
    if not rows:
        print("Nothing indexed yet. Run: python cli.py ingest <folder>")
    for r in rows:
        print(f"  {r['name']}: {r['files']} file(s), {r['chunks']} chunk(s), {r['embedded'] or 0} embedded")
    print(OllamaEmbedder.from_config(cfg).status()[1])


def cmd_ingest(conn, cfg, args) -> None:
    folder = args.folder or cfg["paths"]["library_dir"]
    if not folder:
        sys.exit("Give a folder, or set paths.library_dir in config/local.toml")
    if args.parser:
        cfg["ingest"]["parser"] = args.parser
    embedder = None if args.no_embed else OllamaEmbedder.from_config(cfg)
    report = ingest_folder(conn, cfg, Path(folder), course=args.course, embedder=embedder, force=args.force)
    print(report.summary())


def cmd_embed(conn, cfg, args) -> None:
    embedder = OllamaEmbedder.from_config(cfg)
    ok, msg = embedder.status()
    if not ok:
        sys.exit(msg)
    try:
        print(f"Embedded {embed_pending(conn, embedder)} chunk(s) with {embedder.model}.")
    except EmbedError as e:
        sys.exit(str(e))


def cmd_search(conn, cfg, args) -> None:
    results, method = search(conn, cfg, args.query, course=args.course, k=args.k, mode=args.mode)
    print_results(results, method, args.json)


def cmd_demo(conn, cfg, args) -> None:
    from tests.fixtures import build_library

    base = Path(cfg["paths"]["data_dir"]).parent / "demo"
    shutil.rmtree(base, ignore_errors=True)
    src = build_library(base / "library")
    cfg["paths"]["data_dir"] = str(base / "data")
    cfg["ingest"]["stable_wait_s"] = 0
    demo_conn = connect(cfg["paths"]["data_dir"])
    print(f"Sample PDFs written to {src}\n")
    print(ingest_folder(demo_conn, cfg, src, embedder=OllamaEmbedder.from_config(cfg)).summary())
    for q in ["what is a load-use hazard", "how do I solve a linear first-order equation",
              "quantum chromodynamics"]:
        print(f"\n=== {q}")
        print_results(*search(demo_conn, cfg, q, k=2), as_json=False)


def cmd_serve(conn, cfg, args) -> None:
    from web.server import serve

    if args.demo:
        from web.sample import build_demo

        base = Path(cfg["paths"]["data_dir"]).parent / "demo"
        build_demo(cfg, base).close()  # sets cfg data_dir to the demo database
        print(f"Demo semester built in {base} (your real database is untouched).")
    serve(cfg, host=args.host, port=args.port, open_browser=args.open)


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="Study Hub: local course-material search")
    p.add_argument("--config", type=Path, help="settings file (default config/settings.toml)")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    s = sub.add_parser("ingest")
    s.add_argument("folder", nargs="?")
    s.add_argument("--course", help="course name for every file (default: first sub-folder name)")
    s.add_argument("--force", action="store_true", help="re-process files even if unchanged")
    s.add_argument("--no-embed", action="store_true", help="skip embeddings (keyword search only)")
    s.add_argument("--parser", choices=["pymupdf", "docling"])
    sub.add_parser("embed")
    s = sub.add_parser("search")
    s.add_argument("query")
    s.add_argument("--course")
    s.add_argument("-k", type=int)
    s.add_argument("--mode", choices=["auto", "keyword", "vector", "hybrid"])
    s.add_argument("--json", action="store_true")
    sub.add_parser("demo")
    s = sub.add_parser("serve", help="run the local web dashboard")
    s.add_argument("--demo", action="store_true", help="use a sample semester instead of your database")
    s.add_argument("--host", default="127.0.0.1", help="0.0.0.0 to reach it from your phone on home Wi-Fi")
    s.add_argument("--port", type=int, default=8765)
    s.add_argument("--open", action="store_true", help="open the browser")
    args = p.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # Windows consoles/pipes default to cp1252

    cfg = load_config(args.config)
    conn = connect(cfg["paths"]["data_dir"])
    {"status": cmd_status, "ingest": cmd_ingest, "embed": cmd_embed,
     "search": cmd_search, "demo": cmd_demo, "serve": cmd_serve}[args.cmd](conn, cfg, args)


if __name__ == "__main__":
    main()
