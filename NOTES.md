# NOTES

Single source of truth for the project. Read this first. Full plan: docs/study-hub-plan.md.
Progress per phase: STATUS.md.

## Goal
Local study hub for Christian (UB CompEng junior, Windows, RTX 2080 Super 8 GB): cited search
over all course material, then tracker, chat, Supernote, study planner, audio (plan's Build order).

## Current phase
Phase 1, Library and search. Custom ingest + search CLI exists; not yet run on real files.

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
- Repo was empty; an initial commit (README + .gitignore) was pushed to main so PRs have a base.

## Open issues
- Docling path written against Docling 2.x API but untested (needs PyTorch install).
- No OCR yet: pages with no text layer are counted and skipped.
- Files deleted from the library stay indexed until a prune command exists.
- If the repo lives under OneDrive, set data_dir outside it in config/local.toml.

## Next steps
See STATUS.md "Next".
