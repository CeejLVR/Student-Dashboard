# NOTES

Single source of truth for the project. Read this first. Full plan: docs/study-hub-plan.md.
Progress per phase: STATUS.md.

## Goal
Local study hub for Christian (UB CompEng junior, Windows, RTX 2060 Super 8 GB): cited search
over all course material, then tracker, chat, Supernote, study planner, audio (plan's Build order).

## Current phase
All features combined in PR 5 (2026-12-28), see STATUS.md. Phase 1 built (not yet run on real files). Phase 2 Tracker built in parallel (PR 4, tested with mock
cloud and mock calendar; not yet run against real Google or a real syllabus).

## Dashboard (web/)
- `python cli.py serve [--demo]` serves a local page at 127.0.0.1:8765. Stdlib http.server + plain
  HTML/CSS/JS in web/static (no Node, no build step, no new dependency). API in web/api.py.
- `--demo` builds demo/ (9 sample PDFs, 4 courses, assignments, exams, topics, cards, cloud spend,
  dates relative to today) via web/sample.py. Never writes to data/studyhub.db.
- Chat page is a Phase 3 stand-in: retrieval only, guide-first wording, no model call.
- Flashcard ratings and the plan are display-only until Phase 5 (py-fsrs).
- Settings page (#/settings): 8 themes, accent and per-course colours, density, text size, corners,
  sidebar labels/icons and side, page width, animations, tab show/hide/order, start page, Today sections,
  greeting name, export/import/reset. Stored as JSON in the `settings` table (key "ui") so phone and PC
  share them; localStorage caches it to avoid a theme flash. Front end validates values (web/static/app.js
  mergeSettings); server only checks it is an object under 20 KB.

## Hub and feature modules (2026-12-28)
- One big second-brain build; replaces the one-phase-at-a-time order. Local AI comes later.
- A feature = one folder in features/, found at start (common/features.py). No shared files to edit.
  Guide: docs/feature-modules.md. Core pages still live in app.js; a module can replace one by reusing its id.
- web/static/hub.js: registry, navigation, palette, capture, search page, Today widgets, backup screen.
  `route()` gives each page its own element, so a slow page can't draw over the next one.
- Database connections: tables are checked once per server start, then one plain connection per request.
- Requests: Host must be localhost, this PC's name or an IP (blocks DNS rebinding); anything that changes
  data must come from the app's own page (Origin / Sec-Fetch-Site) with a content type in POST_TYPES. A list of
  refused types is not enough: browsers also send csp-report and ping posts to other sites unasked.
- Backups: data/backups/*.zip, one automatic per day (last 7 kept), restore copies through SQLite's backup
  API (Windows can't replace an open file) and always makes a safety backup first. Tokens are not included.

## Key parameters (config/settings.toml)
- Embedding model `bge-m3` via Ollama; chat model placeholder `qwen3:8b` (Phase 3).
- Chunks: 1200 chars, 150 overlap, never across pages. top_k 5, cosine floor 0.35.
- Database: data/studyhub.db. Exports: data/export/<course>/<file>-<hash8>/.

## Decisions (and why)
- Plan's Decisions table is settled; do not reopen.
- Python packages common/, ingest/, ask/ added beside the plan's layout (ask = search view).
- Config in TOML (stdlib tomllib, no extra dependency); personal overrides in git-ignored config/local.toml.
- Keyword search uses SQLite FTS5 so search works with no GPU or Ollama; hybrid uses reciprocal-rank fusion.
- Ollama called over HTTP with stdlib urllib, so no client library to pin.
- Re-ingest updates the item row in place (never deletes it) so user-edited transcripts survive.
- Course = first sub-folder under the ingested folder, or `--course`. (Assumption: folders are per course.)
- Item date = file modified date until a better source exists.
- Ingest refuses a data_dir inside the source folder (derived files must not sync back).
- Cloud: no spending cap (Christian, 2026-12-19: he watches his own usage). One on/off switch in the
  dashboard (settings table key "cloud_enabled", overrides config cloud.enabled); every cloud job must
  check web/api.py cloud_enabled(). Usage is still logged to cloud_usage and shown as a readout.
- Cloud provider (Christian, 2026-12-19): default "claude_code" = headless `claude -p` on his PC using his
  Pro sign-in (no API key; counts against Pro limits). Optional "api" provider or "fallback to API" with
  ANTHROPIC_API_KEY (billed per use, needs `pip install anthropic`). All in common/cloud.py run().
  Claude Code call: `-p --output-format json --allowedTools Read --permission-mode dontAsk [--json-schema]`,
  cwd = scratch copy under data/cloud_scratch (originals never passed). Not `--bare`: bare mode ignores the
  subscription login. Without bare, his ~/.claude hooks/MCP load; scratch cwd keeps project config out.
  Claude Code calls log $0 (covered by plan); API calls log estimated cost. Prefer the native Claude Code
  installer (claude.exe) on Windows; an npm claude.cmd shim may mangle the --json-schema quoting.
- Dashboard uses stdlib http.server, not FastAPI/Flask: one user on localhost, zero installs. Swap if it grows.
- Schema v2 adds courses.code, assignments.kind/score, exams.score/location (added in place on connect).
  Grade weights are percent of the course grade; scores are percent.
- "Needed on final" assumes other ungraded work scores the current average.
- Topic coverage is computed live: keyword hits for the topic name in that course's chunks (0 = gap).
- Times are local wall-clock (PC is America/New_York); zoneinfo avoided (Windows needs tzdata).
  Calendar events carry timeZone America/New_York explicitly.
- Repo was empty; an initial commit (README + .gitignore) was pushed to main so PRs have a base.

## Phase 2 tracker (tracker/)
- store.py: CRUD + validation for courses (code, term, ai_policy, ai_policy_level), grade_categories,
  assignments, exams; needed_on_final(target). Dates: "YYYY-MM-DD" = all-day, "YYYY-MM-DDTHH:MM" = timed,
  local America/New_York wall time, no offset.
- syllabus.py: PDF text local (PyMuPDF, page markers) -> one cloud.run job "syllabus" with a JSON schema
  -> syllabus_drafts row (status pending). Same file hash + course is never sent twice. Review form edits
  the draft; apply_draft() saves in one transaction. Re-apply updates items with the same title in the
  course (no duplicates). Undated items are unticked by default; empty weights split evenly from their
  grade category (shown as "split" in review). Schema uses anyOf for nullables, no min/max (structured
  outputs don't support them). Scanned PDFs (no text) are refused before any cloud call.
- calendar_sync.py + gcal.py: one-way, app is source of truth. calendar_links (kind, item, calendar)
  -> event_id + body hash; unchanged = no API call; a private extended property studyhub_key is looked
  up before any insert (recovers lost links). Hand-deleted events are re-created; app deletes remove events.
  Modes dry_run / test / real; real refused until one clean full test sync (settings key
  calendar_test_passed). Scope calendar.app.created only (can't touch personal calendars); also refuses
  "primary" or non-@group calendar IDs. Calendar IDs in settings key calendar_ids.
- Events: timed assignment = 30 min block ending at due time, transparent; exam = start + duration
  (default 120), opaque; all-day end = next day (exclusive). Sent as wall time + timeZone so Google does DST.
- Config [calendar] in settings.toml. OAuth client at config/google_client_secret.json, token at
  data/google_token.json (both git-ignored). Setup: docs/google-calendar-setup.md.
- POSTs now require Content-Type application/json or application/pdf (blocks cross-site form posts).
- Demo (`serve --demo`): canned syllabus parse (web/sample.py demo_syllabus_runner), mock calendar file.
## Windows setup log (Christian's PC, 2026-12-19)
Windows 11 Pro, RTX 2060 Super 8 GB (driver 621.47), 48 GB RAM. Python 3.12.10, Ollama 0.40.24,
Claude Code 2.1.353 (native installer, not signed in yet).
- Works: venv + pinned requirements, 25/25 tests, `cli.py demo`, `cli.py serve --demo`, `embed` and hybrid
  search with bge-m3 (100% on GPU, about 0.7 GB).
- `python` on this PC is not 3.12: use `py -3.12` to make the venv, then `.venv\Scripts\python.exe`. Calling that
  path directly avoids Activate.ps1 and the execution-policy prompt.
- Two test_cloud.py tests failed on Windows only, because the fake `claude` was a `#!` script Windows cannot run.
  Fixed by building a small .exe with pip's bundled launcher. A .cmd wrapper would cut prompts at the first newline.
- The Claude Code installer does not add `%USERPROFILE%\.local\bin` to PATH, and common/cloud.py finds `claude`
  through PATH. Add it to PATH or set `[cloud] claude_code_path` in config/local.toml.
- `serve --demo` rebuilds demo/ without embeddings, so it is keyword-only until `embed` is run against demo/data.
- C: had about 7 GB free after setup. The Phase 3 chat model (about 5 GB) was not pulled; D: and E: have room
  (set OLLAMA_MODELS, move the existing models, restart Ollama).
- The repo and .venv sit under the OneDrive folder. OneDrive was not running during setup. Set data_dir outside it
  before indexing real files.

## Open issues
- `min_vector_score = 0.35` is too low for bge-m3: "quantum chromodynamics" on the demo data returns circuit
  lectures instead of "nothing found". Best-hit cosines on 15 demo passages: on-topic 0.45 to 0.58, off-topic 0.27 to
  0.39. Retune on a real course (0.42 would separate this tiny sample) before trusting "nothing found".
- Keyword search can rank a weak one-word match second (e.g. "load" in an EE page); embeddings should fix.
- Dashboard has no auth; keep it on 127.0.0.1 unless on a trusted network.
- Docling path written against Docling 2.x API but untested (needs PyTorch install).
- No OCR yet: pages with no text layer are counted and skipped.
- Files deleted from the library stay indexed until a prune command exists.
- If the repo lives under OneDrive, set data_dir outside it in config/local.toml.
- Google OAuth app in "Testing" status expires sign-in after 7 days; docs say publish it or re-auth.
- Syllabus parsing untested against real Claude Code `--json-schema` output; first real run should be watched.
- Recurring syllabus items ("quiz every Friday") are only listed when dates are written; else a warning.

## Next steps
See STATUS.md "Next".
