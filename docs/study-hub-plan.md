# Study Hub project plan

Dec 19, 2026 · @Christian

## Project brief for Claude

Read this section first: it states who the project is for, what to build, how to work, and where to start.

**Who and what.** Christian is a Computer Engineering junior at the University at Buffalo, building a personal study tool for the coming semester. He is comfortable with hardware and software and will run and tinker with the code himself. The machine is a Windows PC with an RTX 2080 Super (8 GB VRAM). The notes come from a Supernote Nomad, and deadlines live in Notion Calendar, which reads from Google Calendar.

**Goal.** One local app that searches all course material with citations, chats with him about assignments, tracks deadlines and grades, and plans study time from the syllabus.

**How to work on this project**

- Reuse open-source software before writing new code, and avoid spending effort re-solving problems a maintained library already handles. The Reuse versus build section lists what to reuse and what to write.
- Local models do most of the work. Use the Claude API only for the jobs listed in Models and routing, with a visible cloud marker and a monthly spending cap.
- Prefer sensible defaults over exhaustive model comparisons. Model choices live in one config file, and a small built-in test compares them quickly.
- Every AI answer cites a source page, slide, or audio timestamp, or says it found nothing.
- Chat is guide-first for graded work: explain, check reasoning, and point to lecture material instead of handing over finished answers.
- Never modify original files. The search index must be rebuildable from them.
- Ask before any large build, and build in the order given in Build order. Read the Cautions and token-saving rules section before starting.

**Current status.** Planning is complete and no code exists yet. Phase 1 starts with the early test described under Reuse versus build.

**Suggested repository layout**

```text
study-hub/
  config/        models, cloud caps, folder paths
  ingest/        watcher plus converters (Supernote, PDF, audio)
  tracker/       syllabus parser, assignments, calendar sync
  study/         planner, flashcards
  data/          SQLite database and caches (never the originals)
  docs/          this plan
```

**First tasks for a new session**

1. Install Ollama and AnythingLLM on the Windows PC and confirm a local model answers questions over one sample PDF.
2. Test whether AnythingLLM accepts uploaded files with course and page metadata through its API.
3. Set up the synced folder and confirm a `.note` file converts to page images.

## Cautions and token-saving rules

Most wasted effort on this project will come from a few predictable mistakes, listed here so a session can avoid them.

**Context and token waste**

- Keep bulk data out of the conversation. Process PDFs, transcripts, and logs with scripts, write results to files, and show only a short head or a count.
- Do not use Claude for work a local tool already does, such as parsing, embedding, or transcription. Use Claude for judgment, not conversion.
- Do not reopen decisions in the Decisions made table. Research only what is still open.
- Test on a small fixture, such as one course with five files, before running anything on the full corpus.
- Make small edits to existing files instead of rewriting them whole.
- After two or three failed attempts at the same fix, stop and report what was tried instead of looping.
- Keep one session per module, and record progress in a `STATUS.md` file so a new session can resume without rereading everything. Point to plan sections by name instead of pasting them.
- Pin dependency versions and use one virtual environment. Large installs such as CUDA builds of PyTorch should happen once.

**Cloud cost**

- Check the cache by file hash before every cloud call, and never send the same page twice.
- Before any batch cloud job, print the page count and estimated cost, and stop if it exceeds the monthly cap.
- Log every cloud call with job type, tokens, and cost in the `cloud_usage` table.

**GPU and Windows**

- The 8 GB card cannot hold the chat model, the embedding model, and Whisper at once. Run them in sequence through a job queue and unload models when idle.
- The RTX 2080 Super is an older architecture. Some libraries default to settings it may not support, such as bfloat16 or FlashAttention 2, so use float16 or quantized builds and verify before assuming a model will load.
- Watch Windows quirks: backslash paths, long path limits, and line endings in scripts.

**Files and sync**

- Never write derived files into the synced Supernote folder. They would sync back to the device and clutter it. Keep outputs in a separate data folder.
- Wait until a file’s size stops changing before processing it, because sync can deliver partial files.
- Never delete or overwrite original files. Ask before any destructive operation.
- Keep API keys in environment variables or a git-ignored config file, never in the repository or this document.

**Calendar**

- Test sync against a throwaway calendar before touching the real School calendar, and never write to personal calendars.
- Always look up the stored event ID before creating an event, to prevent duplicates.
- Set the time zone explicitly (America/New\_York) and test all-day events and the daylight-saving change.
- Show parsed syllabus dates to the user for review before saving them.

**Data and answers**

- Re-ingesting a file must not overwrite a transcript the user has edited. Check the edited flag first.
- Store the embedding model name with every chunk. Changing models means re-embedding, so plan that as a deliberate rebuild.
- Reject answers that lack a citation. Test this with questions whose answer is not in the notes.

**Assumptions to verify, not trust**

- AnythingLLM’s upload API and metadata support. Check its current documentation before designing around it.
- Unofficial Supernote Cloud clients can break without notice, so rely on folder sync instead.
- Version-specific details of Docling, sn2md, and Ollama change often, so read the installed version’s documentation before writing code against it.

**Scope**

- Follow Build order and finish each phase before starting the next. Features listed as deferred stay deferred until the first four phases work.

## Overview

Study Hub is a local-first app that makes everything captured for a semester searchable in one place and ties it to the assignments and exams it supports.

It indexes Supernote handwritten notes, lecture slides and PDFs, textbook chapters, and lecture audio. Every item belongs to a course, and every answer cites its source page, slide, or audio timestamp. A tracker module manages deadlines and syncs them to Google Calendar, so they appear in Notion Calendar. A chat mode helps with assignments in a guide-first tutoring style.

The app runs on a Windows PC with an RTX 2080 Super (8 GB VRAM). Local models handle most work. The Claude API handles handwriting transcription and tasks that need a long context window.

## Decisions made

These choices are settled and shape every module.

| Area | Decision |
| --- | --- |
| Hardware | Windows PC, RTX 2080 Super, 8 GB VRAM |
| Privacy | Search and indexing stay local. Cloud models are allowed only for handwriting transcription and long-context jobs, with a visible marker and a monthly spending cap |
| Content | Supernote notes, slides and PDFs, textbooks, lecture audio |
| Interface | Local web page first, desktop window later, study tools included |
| Calendar | A dedicated School calendar in Google Calendar, written by the app and shown in Notion Calendar |
| Source of truth | The app owns assignment data. The calendar is a copy |
| Ask experience | Both a search-and-summary view and a course-aware chat |
| Tutoring style | Guide-first by default, not finished answers for graded work |
| Study planner | Driven by syllabus topics and deadlines first, then by what the material covers |
| Model approach | Sensible defaults, one config file, and a small built-in test for comparing models quickly |

## Architecture

*Diagram: Only handwriting, syllabus and long-summary jobs leave the PC (system architecture · local app, cloud services)*

Files flow into the watcher, which builds the local index that Ask, chat, the tracker, and the study tools all read. Only handwriting transcription, syllabus parsing, and long summaries call the Claude API, and assignments reach Notion Calendar through the School calendar in Google Calendar.

## Reuse versus build

The rule: reuse anything generic with a stable interface, and build what depends on his courses, deadlines, and habits.

| Piece | Decision | Tool or approach |
| --- | --- | --- |
| Model runtime | Reuse | Ollama |
| Slide and PDF parsing | Reuse | Docling, with PyMuPDF for clean text PDFs |
| Supernote conversion | Reuse | sn2md and `supernotelib`, pointed at a cloud vision model |
| Audio transcription | Reuse | faster-whisper, or Whishper for a ready-made interface |
| Flashcard scheduling | Reuse | py-fsrs, or export cards to Anki |
| Calendar access | Reuse | Google’s official Calendar client library |
| Embeddings and storage | Reuse | A small embedding model with SQLite or Chroma |
| Search and chat front end | Reuse first, replace if needed | AnythingLLM, one workspace per course |
| Ingestion pipeline and metadata | Build | Watcher that turns every file into text plus course, week, and source-page metadata |
| Tracker and syllabus parsing | Build | No existing tool combines syllabus extraction, grade weights, and calendar sync |
| Study planner | Build | Ranks by deadline and weight, then matches syllabus topics against captured notes |
| Assignment-aware chat context | Build | Loads an assignment and its related notes into the chat |

**Front end strategy.** Start with AnythingLLM as a prototype because it gives working search and chat quickly. Keep ingestion in the custom pipeline, which writes plain text files with metadata and a link to each original page. That keeps the front end swappable. If AnythingLLM’s limits on filters, page thumbnails, or assignment context become a problem after a few weeks of real use, replace only the front end with a small custom interface.

**Early test.** Before committing, confirm that AnythingLLM can take uploaded documents with metadata through its API, that answers cite the right source, and that retrieval stays good on a realistic semester of material. One comparison claims the major local RAG apps degrade past roughly 10,000 pages, so test with a full course.

**Reference projects**

- [AnythingLLM](https://github.com/Mintplex-Labs/anything-llm): local document chat with workspaces
- [sn2md](https://github.com/dsummersl/sn2md): Supernote `.note` to Markdown through an LLM
- [Docling](https://github.com/docling-project/docling): document conversion for RAG
- [Whishper](https://github.com/pluja/whishper): local transcription with a web interface
- [py-fsrs](https://github.com/open-spaced-repetition/py-fsrs): spaced repetition scheduler

## Modules

Four modules share one codebase and one database, and each works on its own.

### Library

Ingests and indexes all material. Each item records its course, date, source type, and a link to the original file, which is never modified.

- **Watcher:** monitors a synced folder and processes new or changed files automatically.
- **Supernote pipeline:** converts `.note` files to page images, transcribes them with a cloud vision model, and caches the text. Transcripts are editable, and edits persist.
- **PDFs and slides:** extract text directly. OCR runs only on scanned pages.
- **Audio:** local Whisper transcription with timestamps, queued as a background job.

### Ask

Two views over the same index.

- **Search view:** a question returns a short cited summary and the source snippets, with a thumbnail of the original handwritten page.
- **Chat view:** a conversation tied to a course and optionally to one assignment. Opening an assignment loads its description, due date, and related notes and slides. Replies guide the reasoning and point to lecture material instead of handing over finished answers.
- **Citations required:** every answer cites a source or says it found nothing.

### Tracker

Assignments, exams, and readings for each course.

- **Syllabus parsing:** extracts due dates, exam dates, and grading weights from syllabus PDFs once per course, using a cloud model. The parsed result is reviewed by the user before it is saved.
- **Google Calendar sync:** one-way from app to a dedicated School calendar. Each assignment stores its calendar event ID, so edits update the event and never duplicate it.
- **Grade tracking:** weights and scores, with a calculator for the score needed on a final.
- **AI-policy flag:** records each course’s AI-use rules from the syllabus and shows them in the app.

### Study

- **Planner:** orders daily study by deadline and grade weight first, then fills in topics from the syllabus schedule matched against captured material. Gaps, meaning syllabus topics with little or no notes, are flagged.
- **Flashcards and practice questions:** generated from a chosen course and date range, with spaced repetition so weak topics return.
- **Optional calendar blocks:** planned sessions can be added to the School calendar.

## Models and routing

Local models handle every high-volume or private job, and the Claude API handles the few jobs where local models fall short.

**Local defaults on the 8 GB GPU** (model families; exact versions are set in the config file):

- **Chat and Q&A:** a 7–8B instruction model at 4-bit quantization through Ollama. The weights take about 5 GB, which leaves room for roughly 8–16k tokens of context.
- **Embeddings:** a small embedding model such as bge-m3 or a Qwen embedding model.
- **Speech-to-text:** Whisper large-v3-turbo through faster-whisper.
- **VRAM scheduling:** the chat model and Whisper do not run at the same time. Transcription jobs queue for when chat is idle, such as overnight.

**Routing by job**

| Job | Runs on | Reason |
| --- | --- | --- |
| Search, Q&A, tutoring on a few passages | Local | Short context, frequent use, private |
| Embeddings and indexing | Local | High volume |
| Lecture audio transcription | Local | High volume, private |
| Handwriting transcription | Cloud vision model | Large accuracy gap over local models |
| Whole-course or multi-deck summaries | Cloud, or local map-reduce on request | Needs a long context window |
| Syllabus parsing | Cloud, once per course | Small, one-time, accuracy matters |
| Hard multi-step derivations | Cloud, on request | Small local models struggle |

**Guardrails on cloud use**

- Cloud use is opt-in per job type.
- Every response that used the cloud carries a visible marker.
- A monthly spending cap, enforced by the app.
- Results are cached, so the same page or summary is never paid for twice.
- A switch forces fully local mode.

**Model comparison:** the app includes a built-in test of about 20 questions drawn from the user’s own notes with known answers. A new model scores itself in a few minutes, and the choice rests on those results.

## Data model

One SQLite database holds everything except the original files, and the search index can be rebuilt from the files at any time.

| Table | Holds | Key links |
| --- | --- | --- |
| courses | Name, term, syllabus file, AI-use policy | Parent of all other tables |
| items | One row per source file: type, date, path, hash | Belongs to a course |
| chunks | Text passages with page or timestamp, embedding, source image link | Belongs to an item |
| transcripts | Cached handwriting and audio transcripts, with a user-edited flag | Belongs to an item |
| assignments | Title, due date, weight, status, progress, calendar event ID | Belongs to a course |
| exams | Date, weight, covered topics | Belongs to a course |
| topics | Syllabus topics with week and coverage | Belongs to a course |
| study\_sessions | Planned and completed study blocks | Links to topics and assignments |
| cards | Flashcards with spaced-repetition state | Links to chunks and topics |
| cloud\_usage | Date, job type, tokens, cost | Used for the spending cap |

Original files are never modified. File hashes let the watcher skip unchanged files and re-process only what changed.

## Build order

Six phases, each usable on its own, with the tracker early so semester deadlines drive the rest.

| Phase | Delivers | Done when |
| --- | --- | --- |
| 1. Library and search | Early AnythingLLM test, then PDF and slide ingest through the custom pipeline, cited answers | A question about a real course returns the right slide with a citation |
| 2. Tracker | Syllabus parsing, assignments and exams, Google Calendar sync | Parsed dates appear in Notion Calendar with no duplicates after edits |
| 3. Chat | Course-aware chat tied to assignments, guide-first tutoring | Chat answers from a course’s material and cites it |
| 4. Supernote | Watcher, `.note` conversion, cloud transcription, editable transcripts | A new note on the device is searchable without manual steps |
| 5. Study | Planner, flashcards, practice questions, spaced repetition | Daily plan matches deadlines and syllabus topics |
| 6. Audio and voice | Local lecture transcription, then optional voice chat | A recorded lecture is searchable by timestamp |

- Phase 1 comes first because every other phase builds on the index.
- Two-way calendar sync, a mobile app, multi-device access, and sharing are deferred.

## Risks and open questions

**Risks**

| Risk | Mitigation |
| --- | --- |
| Handwriting transcription errors hide notes from search | Keep the page image beside every result, make transcripts editable, and cache fixes |
| Supernote Cloud has no official API, and community clients may break | Sync through Dropbox or Google Drive and have the app watch a local folder |
| Local 7–8B model gives wrong answers | Require a citation or an explicit “not found”, and offer a cloud retry on request |
| 8 GB VRAM cannot run chat and Whisper together | Queue transcription for idle time |
| Cloud costs grow unnoticed | Monthly cap, per-job opt-in, cached results |
| AI help conflicts with a course’s academic-integrity rules | Guide-first tutoring and a visible per-course AI-policy flag from the syllabus |
| Private notes leave the machine | Only handwriting, syllabus, and long-summary jobs use the cloud, each with a marker, plus a fully local switch |

**Open questions**

- [ ] Which cloud vision model handles handwriting, and what is the monthly cost cap?
- [ ] Which sync service carries Supernote files: Dropbox or Google Drive?
- [ ] Are course folders named consistently enough to infer the course automatically?
- [ ] Is lecture audio recorded on a phone or on the Supernote?
- [ ] Does each course’s syllabus state a policy on AI tools?
