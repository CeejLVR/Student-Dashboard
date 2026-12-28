"""Study Hub command line.

  python cli.py status                       what is indexed, and whether Ollama is ready
  python cli.py ingest "D:\\Courses"          index every PDF (course = first sub-folder)
  python cli.py ingest file_dir --course "CSE 341"
  python cli.py embed                        add embeddings to chunks that lack them
  python cli.py search "what is a load-use hazard" [--course "CSE 341"] [--json]
  python cli.py demo                         build sample PDFs and run a search, no setup needed
  python cli.py serve [--demo] [--open]      local dashboard at http://127.0.0.1:8765
  python cli.py syllabus syllabus.pdf --course "CSE 365 Computer Security"   parse into a draft for review
  python cli.py syllabus --apply 3 [--file reviewed.json]                   save a reviewed draft
  python cli.py calendar auth                one-time Google sign-in (opens the browser)
  python cli.py calendar sync --dry-run | --test | --real
  python cli.py mcp --agent claude-code      connection for an agent (see docs/agents.md)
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
    from web.server import already_running, serve

    if already_running(f"http://127.0.0.1:{args.port}"):  # don't rebuild the demo under a running copy
        serve(cfg, host=args.host, port=args.port, open_browser=args.open)
        return
    if args.demo:
        from web.sample import build_demo

        base = Path(cfg["paths"]["data_dir"]).parent / "demo"
        build_demo(cfg, base).close()  # sets cfg data_dir to the demo database
        print(f"Demo semester built in {base} (your real database is untouched).")
    serve(cfg, host=args.host, port=args.port, open_browser=args.open)


def cmd_syllabus(conn, cfg, args) -> None:
    from common.cloud import CloudDisabled, CloudError
    from tracker import syllabus

    if args.apply:
        reviewed = json.loads(Path(args.file).read_text(encoding="utf-8")) if args.file else None
        print(json.dumps(syllabus.apply_draft(conn, args.apply, reviewed), indent=2))
        return
    if not args.pdf or not args.course:
        sys.exit("Give a syllabus PDF and --course, or --apply <draft id>")
    try:
        d = syllabus.parse_syllabus(conn, cfg, Path(args.pdf), args.course, force=args.force)
    except (CloudDisabled, CloudError, ValueError) as e:
        sys.exit(str(e))
    out = Path(cfg["paths"]["data_dir"]) / "syllabus_drafts" / f"draft-{d['id']}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(d["draft"], indent=2), encoding="utf-8")
    x = d["draft"]
    print(f"Draft {d['id']}{' (cached, no new cloud call)' if d.get('cached') else ''}: "
          f"{len(x['assignments'])} assignments, {len(x['exams'])} exams, {len(x['topics'])} topics, "
          f"{len(x['grade_categories'])} grade categories. AI policy: {x['course'].get('ai_policy_level')}.")
    for w in x["warnings"]:
        print(f"  ! {w}")
    print(f"Nothing is saved yet. Review it on the dashboard's Tracker page, or edit {out}\n"
          f"and run: python cli.py syllabus --apply {d['id']} --file \"{out}\"")


def cmd_calendar(conn, cfg, args) -> None:
    from tracker import calendar_sync

    if args.action == "auth":
        from tracker import gcal

        try:
            print(f"Signed in. Token saved to {gcal.authorize(cfg)}")
        except calendar_sync.CalendarError as e:
            sys.exit(str(e))
        return
    if args.action == "status":
        print(json.dumps(calendar_sync.status(conn, cfg), indent=2, default=str))
        return
    mode = "real" if args.real else "test" if args.test else "dry_run"
    try:
        r = calendar_sync.sync(conn, cfg, mode, allow_real_without_test=args.skip_test_check)
    except calendar_sync.CalendarError as e:
        sys.exit(str(e))
    print(f"{mode} -> {r['calendar_name']}: {r['created']} create, {r['updated']} update, {r['deleted']} delete, "
          f"{r['unchanged']} unchanged, {r['recovered']} re-linked, {len(r['errors'])} error(s)")
    for a in r["actions"][:40]:
        print(f"  {a['action']:9} {a['title']}  {a.get('when') or ''}")
    for e in r["errors"]:
        print(f"  ! {e}")


def cmd_mcp(conn, cfg, args) -> None:
    from features.agents.mcp_server import serve

    serve(cfg, args.agent, args.run)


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
    s = sub.add_parser("syllabus", help="parse a syllabus PDF into a draft (cloud), or apply a reviewed draft")
    s.add_argument("pdf", nargs="?")
    s.add_argument("--course", help="course name (created if new)")
    s.add_argument("--force", action="store_true", help="parse again even if this file was parsed before")
    s.add_argument("--apply", type=int, metavar="DRAFT_ID")
    s.add_argument("--file", help="reviewed draft JSON to apply (default: the draft as parsed)")
    s = sub.add_parser("calendar", help="Google Calendar: auth, status, sync")
    s.add_argument("action", choices=["auth", "status", "sync"])
    g = s.add_mutually_exclusive_group()
    g.add_argument("--dry-run", action="store_true", help="show what would change (default)")
    g.add_argument("--test", action="store_true", help="sync to the throwaway test calendar")
    g.add_argument("--real", action="store_true", help="sync to the School calendar")
    s.add_argument("--skip-test-check", action="store_true", help=argparse.SUPPRESS)
    s = sub.add_parser("mcp", help="connect an agent such as Claude Code (it starts this itself)")
    s.add_argument("--agent", default="claude-code", help="the agent's short name on the Agents page")
    s.add_argument("--data-dir", help="use this data folder instead of the configured one")
    s.add_argument("--run", type=int, help=argparse.SUPPRESS)
    args = p.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # Windows consoles/pipes default to cp1252

    cfg = load_config(args.config)
    if getattr(args, "data_dir", None):
        cfg["paths"]["data_dir"] = args.data_dir
    conn = connect(cfg["paths"]["data_dir"])
    {"status": cmd_status, "ingest": cmd_ingest, "embed": cmd_embed,
     "search": cmd_search, "demo": cmd_demo, "serve": cmd_serve, "syllabus": cmd_syllabus,
     "calendar": cmd_calendar, "mcp": cmd_mcp}[args.cmd](conn, cfg, args)


if __name__ == "__main__":
    main()
