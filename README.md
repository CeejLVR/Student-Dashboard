# Study Hub

A local-first study workspace: search all course material with citations, then (later phases)
track deadlines, chat about assignments, and plan study time. The full plan is in
[docs/study-hub-plan.md](docs/study-hub-plan.md); progress is in [STATUS.md](STATUS.md).

**Phase 1 (this code):** PDF and slide ingest into SQLite, plain-text exports with page links,
and a search command that returns cited results. It runs with no GPU and no Ollama (keyword
search); when Ollama is running it adds embedding search automatically.

## Windows: start with a double-click

Install Python 3.12 from python.org, then double-click **Start Study Hub.bat**. The first run sets
everything up; after that it opens in a few seconds. Close its window to stop the app.
**Add Study Hub to Desktop.bat** puts a shortcut on your desktop.

In the app: **Ctrl+K** searches everything and runs commands, **Alt+C** saves a quick thought from any
page, **Customise** on Today arranges its widgets, and **Settings > Backup and restore** makes and
restores backups (one is also made each day the app starts).

Adding a feature: [docs/feature-modules.md](docs/feature-modules.md).

## Manual setup

In PowerShell:

```powershell
git clone https://github.com/CeejLVR/Student-Dashboard.git
cd Student-Dashboard
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1        # if blocked: Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
pip install -r requirements.txt
```

### Try it in one minute (sample PDFs, no setup)

```powershell
python cli.py demo        # builds 5 sample PDFs in .\demo, indexes them, runs 3 searches
python -m pytest -q       # 18 tests
```

### Open the dashboard

```powershell
python cli.py serve --demo --open   # sample semester (4 courses), real database untouched
python cli.py serve --open          # your own database at http://127.0.0.1:8765
```

Pages: Today, Search (cited results with page thumbnails, opens the PDF at the page), Tracker
(deadlines, status, grade and "needed on final"), Chat (preview: sources only until Phase 3),
Study (flashcards, syllabus coverage gaps, today's plan) and Library (what is indexed, Ollama status).
To look at it from your phone on home Wi-Fi: `python cli.py serve --host 0.0.0.0`, then open
`http://<PC's IP>:8765`. There is no login, so only do this on a network you trust.
Screenshots: [docs/screenshots](docs/screenshots).

### Tracker: syllabi, deadlines, grades, Google Calendar (Phase 2)

On the Tracker page: **Import syllabus** reads a syllabus PDF with one cloud call (needs the cloud
switch on) and shows every date, weight, topic and the AI-use policy for review; nothing is saved
until you press **Save to tracker**. **+ Add** and clicking an item add, edit or delete by hand.
Each course card has a "needed on final" calculator and an AI-policy badge (gear icon to edit).
Calendar sync is one-way to a dedicated **School** Google calendar, with **Preview changes**, a
throwaway test calendar, and the real one unlocked after a clean test run.
Google setup: [docs/google-calendar-setup.md](docs/google-calendar-setup.md).

```powershell
python cli.py syllabus "CSE365 syllabus.pdf" --course "CSE 365 Computer Security"   # draft only
python cli.py syllabus --apply 1                                                    # after review
python cli.py calendar auth                       # once
python cli.py calendar sync --dry-run             # or --test, then --real
```

In `serve --demo`, syllabus parsing returns a canned answer (try `demo\Sample syllabus - CSE 365.pdf`)
and the calendar is a local mock file, so the whole flow works with no accounts.

### Index your own files

Put course material in one folder per course, e.g. `Courses\CSE 341\Lecture 03.pdf`.
The first sub-folder name becomes the course. Originals are only read, never changed.

```powershell
copy config\local.example.toml config\local.toml   # then edit the paths
python cli.py ingest "C:\path\to\Courses"           # or set library_dir and run: python cli.py ingest
python cli.py search "what is a load-use hazard"
python cli.py search "integrating factor" --course "MTH 306" --json
python cli.py status
```

Re-running `ingest` skips unchanged files (by SHA-256) and re-processes only edited ones.
Keep `data_dir` outside OneDrive or any synced folder, so derived files never sync back.

### Optional: embedding search with Ollama

Install Ollama from ollama.com, then:

```powershell
ollama pull bge-m3
python cli.py embed       # embeds every chunk that has no embedding yet
python cli.py search "why do branches slow the pipeline"   # now runs hybrid search
```

Model names live only in `config/settings.toml` (override in `config/local.toml`). Every chunk
records which embedding model made its vector, so changing the model means running `embed` again.

### Optional: Docling parser

For layout-heavy PDFs or `.pptx` files: `pip install docling` (large, pulls in PyTorch), set
`parser = "docling"` and add `".pptx"` to `extensions` in `config/local.toml`. Untested here.

## Layout

```
config/   settings.toml (models, paths, cloud switch default); local.toml is yours and git-ignored
common/   config loader, SQLite schema, Ollama embedding client
ingest/   parsers (PyMuPDF, Docling), chunking, plain-text export, pipeline
ask/      search (keyword BM25 + vector, merged)
tracker/  Phase 2        study/  Phase 5
data/     database, exports (git-ignored, rebuildable from originals)
docs/     project plan
tests/    fixture PDF generator and tests
```

## What the output looks like

`data/export/<course>/<file>-<hash>/p0002-0002.txt`:

```
Course: CSE 341 Computer Organization
Source: Lecture 03 - Pipelining.pdf, page 2
Link: file:///C:/.../Lecture%2003%20-%20Pipelining.pdf#page=2
---
Hazards
A data hazard occurs when ...
```

Each folder also has a `manifest.jsonl` with the same metadata, for a front end such as AnythingLLM.
