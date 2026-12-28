# Status

Updated 2026-12-28.

| Phase | State |
| --- | --- |
| 1. Library and search | Custom pipeline built and tested on fixtures. AnythingLLM early test is a separate thread. Not yet run on real course files. |
| 2. Tracker | Built (PR 4): syllabus drafts + review, CRUD, grade calculator, AI policy, one-way Google Calendar sync with dry-run/test/real. Tested with mocks (15 tests). Not yet run on a real syllabus or Google account. |
| 3. Chat | Not started |
| 4. Supernote | Not started (transcripts table exists, with user_edited flag) |
| 5. Study | Not started (tables exist) |
| 6. Audio | Not started (chunks have ts_start/ts_end) |

## Second brain build (2026-12-28)

Hub, done: feature modules (docs/feature-modules.md), Ctrl+K palette, quick capture (Alt+C), search across
everything, arrangeable Today widgets, grouped navigation, backup/restore/export, Windows launcher.
Tested on Linux with Chromium at desktop and phone widths; the .bat files have not been run on Windows yet.
All 12 feature modules are combined: 180 passed, 2 skipped, a click-through of all 22 pages at desktop and phone widths, with
sample data and with an empty database, and a clean install of requirements.txt. Per-part hand-off notes: docs/handoff/*.txt.

### Features combined

| Feature | State |
| --- | --- |
| Agents and memory (PR 6) | Combined |
| Library: imports, reader, highlights, clips, reading list (PR 7) | Combined |
| Notes and inbox (PR 8) | Combined |
| Planner: tasks, projects, calendar, habits, goals, review (PR 9) | Combined |
| Study: spaced-repetition cards, quizzes, mistakes, focus timer, planner, Anki import and export (PR 12) | Combined |
| Tools: engineering toolbox, formulas, grades and GPA, launcher, money, internships (PR 10) | Combined |

Second round, also combined: study plan works around classes, real math on cards, Anki progress (PR 14); highlights to
flashcards and notes (PR 15); class editing and reminders (PR 16); scheduled agent jobs, off by default (PR 17);
starting PC programs from the launcher, function plotter, MIPS tool (PR 18); learned time estimates (PR 19); notes linked
to tasks, library, cards and tracker (PR 20); search fixes (PR 21); review fixes (PR 22): other websites can't trigger
actions, restore checks everything before it changes anything, failed agent suggestions are kept.

Left out or not done: local AI (deferred on purpose), written answers in Chat (still sources only), anything on
real course files, and any run of the launcher on Windows. Supernote import is optional (requirements-optional.txt).

## Dashboard (front end)

Done: local web dashboard (`python cli.py serve`), Today / Search / Tracker / Chat / Study / Library
pages, phone layout, demo semester, 7 API and HTTP tests. Tracker, chat and study panels read the
plan's tables; their real logic (syllabus parsing, calendar sync, LLM chat, FSRS) is still per phase.

## Phase 1 detail

Done:
- SQLite schema for all ten plan tables plus FTS5 keyword index (`common/db.py`).
- PDF ingest with PyMuPDF, Docling behind `parser = "docling"` (`ingest/`).
- SHA-256 skip of unchanged files; changed files re-chunked in place; half-synced files skipped.
- One page per chunk boundary, so each chunk cites one page; scanned pages flagged for OCR.
- Plain-text export per chunk with course, source, page and `file:///...#page=N` link.
- `cli.py search`: keyword (BM25), vector (Ollama), hybrid (reciprocal-rank fusion); says "nothing found".
- 11 pytest tests on generated PDFs, including "originals unchanged".

Phase 2 next (needs Christian):
- Google Cloud OAuth setup (docs/google-calendar-setup.md), `python cli.py calendar auth`.
- Import one real syllabus with the cloud switch on; check the review screen against the PDF.
- Sync to the test calendar, check in Notion Calendar, edit an item, resync (no duplicates), then --real.

Next:
- Run `python cli.py ingest` on one real course (about five files) and check citations.
- `ollama pull bge-m3`, `python cli.py embed`, and compare hybrid vs keyword results.
- Decide whether AnythingLLM consumes `data/export` (depends on the AnythingLLM test thread).
- OCR for scanned pages (PyMuPDF + Tesseract, or Docling) once a real scanned file shows up.
