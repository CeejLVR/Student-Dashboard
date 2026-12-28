# AnythingLLM API findings (Phase 1 "Early test" desk check)

Checked 2026-12-19 against AnythingLLM **v1.21.0**, source at commit
[`72c99d3`](https://github.com/Mintplex-Labs/anything-llm/tree/72c99d3bb500739e49d0801cd95c2a9bf7cab0d4)
(main, 2026-12-18). This is a reading of docs and source, not a hands-on test. Line
links point at that commit, so they stay valid when `main` moves.

## TL;DR

| Plan assumption | Verdict | Notes |
|---|---|---|
| Upload documents into a per-course workspace via API | **Yes** | `POST /v1/workspace/new`, then `POST /v1/document/upload` (or `/raw-text`) with `addToWorkspaces=<slug>` |
| Attach custom metadata (course, page, source link) | **Partly** | Only a fixed set of keys is kept: `title, docAuthor, description, docSource, chunkSource, url, published`. Arbitrary keys like `course` or `page` are dropped. |
| Page-level metadata for PDFs | **No, if you upload PDFs** | The PDF converter joins all pages into one text. Page numbers are lost. Work around it by sending **one raw-text document per page/slide**. |
| Chat responses return citations with metadata | **Yes** | `sources[]` in the chat response carries the stored fields plus `text` and `score`. The LLM itself only "sees" the `title` (and link-style `chunkSource`) in its context header. |
| Filter retrieval by metadata | **No** | The only scoping is the workspace (one vector namespace each) and document pinning. No where-clause on vector search via API. |
| Retrieval at semester scale | **Untested here, likely fine per course** | Default top-N is 4 chunks, 1000-char chunks, threshold 0.25. Rerank mode caps candidates at 50. Tune per workspace. |
| Ollama as LLM and embedder on Windows | **Yes** | Point both at `http://127.0.0.1:11434`. Set the context window explicitly; it defaults to 4096 if Ollama can't report one. |

## 1. Uploading into a per-course workspace

- Create the workspace: `POST /v1/workspace/new`
  ([workspace/index.js#L29](https://github.com/Mintplex-Labs/anything-llm/blob/72c99d3bb500739e49d0801cd95c2a9bf7cab0d4/server/endpoints/api/workspace/index.js#L29)).
  Per-workspace settings include `topN`, `similarityThreshold`, `chatMode`, `vectorSearchMode`
  and `queryRefusalResponse` ([schema.prisma](https://github.com/Mintplex-Labs/anything-llm/blob/72c99d3bb500739e49d0801cd95c2a9bf7cab0d4/server/prisma/schema.prisma)).
- Upload a file: `POST /v1/document/upload` (multipart: `file`, `addToWorkspaces`, `metadata` as a JSON string)
  ([document/index.js#L55-L189](https://github.com/Mintplex-Labs/anything-llm/blob/72c99d3bb500739e49d0801cd95c2a9bf7cab0d4/server/endpoints/api/document/index.js#L55-L189)).
  It parses the file, then embeds it into each listed workspace.
- Upload into a named folder: `POST /v1/document/upload/:folderName` (useful as `course-slug/`).
- Upload pre-extracted text: `POST /v1/document/raw-text` with `textContent` and `metadata`
  ([document/index.js#L533](https://github.com/Mintplex-Labs/anything-llm/blob/72c99d3bb500739e49d0801cd95c2a9bf7cab0d4/server/endpoints/api/document/index.js#L533)).
  **This is the one our pipeline should use**, because our watcher already produces text plus metadata.
- Attach or detach existing documents: `POST /v1/workspace/:slug/update-embeddings`.

## 2. Metadata: what survives

`GET /v1/document/metadata-schema` lists the accepted keys
([document/index.js#L880-L929](https://github.com/Mintplex-Labs/anything-llm/blob/72c99d3bb500739e49d0801cd95c2a9bf7cab0d4/server/endpoints/api/document/index.js#L880-L929)):

```
url, title, docAuthor, description, docSource, chunkSource, published (epoch ms)
```

The collector builds the stored document field by field from that list and ignores anything else
([processRawText/index.js](https://github.com/Mintplex-Labs/anything-llm/blob/72c99d3bb500739e49d0801cd95c2a9bf7cab0d4/collector/processRawText/index.js)).
Gotchas found in the source:

- `title` is **required** for raw text and is slugified (`"CS 101 Wk3 p12"` becomes `cs-101-wk3-p12.txt`).
- `url` is rewritten: an http(s) URL becomes `web://<lowercased url>.website`, anything else becomes
  `file://<slug>.txt`. **Do not put the original-file link in `url`**; it gets lowercased and wrapped.
- `docSource`, `description`, `docAuthor` and `chunkSource` are stored as given (strings).
- For uploaded PDFs, `published` is the file date and `url` is the local path. The PDF converter joins pages with
  blank lines, so page numbers are lost
  ([asPDF/index.js#L53-L90](https://github.com/Mintplex-Labs/anything-llm/blob/72c99d3bb500739e49d0801cd95c2a9bf7cab0d4/collector/processSingleFile/convert/asPDF/index.js#L53-L90)).
  A 2023 request for page numbers ([#392](https://github.com/Mintplex-Labs/anything-llm/issues/392)) is closed,
  and the current converter still drops them.

**Recommended mapping for our pipeline** (one raw-text document per page or slide):

| Our field | AnythingLLM key | Example |
|---|---|---|
| Human-readable cite | `title` | `CS101 · Week 3 · Lecture 5 slides · p.12` |
| Original file + page link | `docSource` | `file:///C:/Users/christian/.../lec05.pdf#page=12` or our app's viewer URL |
| Machine-readable tags | `description` | `{"course":"cs101","week":3,"page":12,"kind":"slides"}` (JSON string; we parse it back) |
| Original file name | `docAuthor` or `chunkSource` | `lec05.pdf` (avoid the `link://` prefix unless we want the LLM to quote it) |
| Capture date | `published` | epoch ms |

Every vector chunk stores all of these fields
([lance/index.js#L369-L436](https://github.com/Mintplex-Labs/anything-llm/blob/72c99d3bb500739e49d0801cd95c2a9bf7cab0d4/server/utils/vectorDbProviders/lance/index.js#L369-L436)),
so they come back on every citation.

One page per document also makes per-page chunks small, which helps precision. The cost is more documents
(a 40-slide deck becomes 40 entries in the document list).

## 3. Citations in chat responses

- `POST /v1/workspace/:slug/chat` (and `/stream-chat`) returns `textResponse` plus `sources[]`
  ([apiChatHandler.js#L480-L506](https://github.com/Mintplex-Labs/anything-llm/blob/72c99d3bb500739e49d0801cd95c2a9bf7cab0d4/server/utils/chats/apiChatHandler.js#L480-L506)).
  The swagger example shows only `title` and `chunk`, but the code returns the full stored metadata
  (`title, url, docSource, description, chunkSource, published, docAuthor`) plus `text` and `score`
  ([lance/index.js#L550-L560](https://github.com/Mintplex-Labs/anything-llm/blob/72c99d3bb500739e49d0801cd95c2a9bf7cab0d4/server/utils/vectorDbProviders/lance/index.js#L550-L560)).
- `sources` lists only chunks from the **current** search. Chunks back-filled from earlier turns are still given to the
  model but not listed (see the comment in apiChatHandler.js near L393). So an answer can draw on context that isn't in `sources`.
- What the LLM sees: each chunk gets a header built from `title`, `published` and a `link://`/`youtube://` `chunkSource`
  ([TextSplitter/index.js#L64-L94](https://github.com/Mintplex-Labs/anything-llm/blob/72c99d3bb500739e49d0801cd95c2a9bf7cab0d4/server/utils/TextSplitter/index.js#L64-L94)).
  That's why the readable cite should live in `title`: then the model can write "(CS101 Wk3 p.12)" inline.
- **"Cite or say not found"**: set the workspace `chatMode` to `query`. If no chunk passes the threshold, the API
  returns `queryRefusalResponse` without calling the LLM (apiChatHandler.js near L403-L408). This matches the plan's
  "reject answers without a citation" rule for free. It does not stop the model from answering loosely when weak chunks do pass.
- `POST /v1/workspace/:slug/vector-search` returns chunks with metadata and scores without calling the LLM
  ([workspace/index.js#L848-L962](https://github.com/Mintplex-Labs/anything-llm/blob/72c99d3bb500739e49d0801cd95c2a9bf7cab0d4/server/endpoints/api/workspace/index.js#L848-L962)).
  This is handy for a "search my notes" box and for retrieval tests.

## 4. Filtering by metadata

There is no metadata filter in the chat or vector-search API. The vector search does one nearest-neighbour query
on the workspace's namespace, then drops chunks below the threshold or belonging to pinned docs
([lance/index.js#L150-L258](https://github.com/Mintplex-Labs/anything-llm/blob/72c99d3bb500739e49d0801cd95c2a9bf7cab0d4/server/utils/vectorDbProviders/lance/index.js#L150-L258)).
The tools we do have:

- **Workspace = course** gives course-level scoping.
- **Threads** (`/v1/workspace/:slug/thread/...`) separate conversations, not documents.
- **Pinning** (`/v1/workspace/:slug/update-pin`) puts a whole document into every prompt. That works for "this assignment
  sheet", but it eats the context window, and 8 GB VRAM models have small windows.
- A filter like "week 3 only" or "slides, not readings" would need extra workspaces (for example `cs101-exam2`)
  or post-filtering `vector-search` results ourselves (parse `description` JSON and drop non-matches).

## 5. Scale and retrieval limits

- Defaults: chunk size 1000 characters, overlap 20, `topN` 4, `similarityThreshold` 0.25
  ([TextSplitter](https://github.com/Mintplex-Labs/anything-llm/blob/72c99d3bb500739e49d0801cd95c2a9bf7cab0d4/server/utils/TextSplitter/index.js),
  [systemSettings.js](https://github.com/Mintplex-Labs/anything-llm/blob/72c99d3bb500739e49d0801cd95c2a9bf7cab0d4/server/models/systemSettings.js)).
- `vectorSearchMode: "rerank"` fetches `min(50, max(10, topN, 10% of embeddings))` candidates and reranks them with a
  local model. The code comment notes about 5 s for 20 docs on an older Intel Mac
  ([lance/index.js#L140-L160](https://github.com/Mintplex-Labs/anything-llm/blob/72c99d3bb500739e49d0801cd95c2a9bf7cab0d4/server/utils/vectorDbProviders/lance/index.js#L140-L160)).
  With the 50 cap, recall on a big workspace depends on the first-stage embedding search.
- A semester course is roughly 500 to 3,000 pages. At around 1 to 3 chunks per page, that's up to about 10k chunks
  per workspace. That's small for LanceDB. The real risk is **quality, not capacity**: with only 4 chunks returned,
  similar-looking lecture slides crowd each other out. The "degrades past ~10,000 pages" claim in the plan could not be
  traced to AnythingLLM's docs or issues, so treat it as unverified.
- Open items upstream worth watching: no option to skip chunking for pre-chunked files
  ([#4528](https://github.com/Mintplex-Labs/anything-llm/issues/4528), open), and a cited-material side pane
  ([#3738](https://github.com/Mintplex-Labs/anything-llm/issues/3738), open).
- **Test to run on the PC:** load one full course and ask 20 questions with known answers (slide and page). Track
  hit@4 on `vector-search` with `topN` 4 and 8, default and rerank modes, before deciding anything.

## 6. Ollama wiring on Windows

- Install Ollama for Windows. It serves at `http://127.0.0.1:11434`. In AnythingLLM Desktop, choose **Ollama** as the
  LLM provider and as the embedder, with that base URL. This is the default in the UI
  ([constants.js](https://github.com/Mintplex-Labs/anything-llm/blob/72c99d3bb500739e49d0801cd95c2a9bf7cab0d4/frontend/src/utils/constants.js),
  [docs: Ollama embedder](https://docs.anythingllm.com/setup/embedder-configuration/local/ollama),
  [docs: Windows install](https://docs.anythingllm.com/installation-desktop/windows)).
  With Docker instead of Desktop, use `http://host.docker.internal:11434`
  ([.env.example](https://github.com/Mintplex-Labs/anything-llm/blob/72c99d3bb500739e49d0801cd95c2a9bf7cab0d4/server/.env.example)).
- Pick a real embedding model (for example `nomic-embed-text` or `bge-m3`), not a chat model; the docs warn about this.
  Embedding model choice can't be changed later without re-embedding everything.
- Context window: if Ollama can't report the model's window, AnythingLLM assumes **4096** tokens
  (`OLLAMA_MODEL_TOKEN_LIMIT`, [ollama/index.js#L182-L211](https://github.com/Mintplex-Labs/anything-llm/blob/72c99d3bb500739e49d0801cd95c2a9bf7cab0d4/server/utils/AiProviders/ollama/index.js#L182-L211)).
  Set it explicitly (8k is a safe start on 8 GB VRAM with a 7 to 8B Q4 model).
- Embedding batch size defaults to **1 chunk per request** (`OLLAMA_EMBEDDING_BATCH_SIZE`,
  [EmbeddingEngines/ollama/index.js#L18-L20](https://github.com/Mintplex-Labs/anything-llm/blob/72c99d3bb500739e49d0801cd95c2a9bf7cab0d4/server/utils/EmbeddingEngines/ollama/index.js#L18-L20)).
  Raise it (for example to 16) before bulk-loading a semester, or the first import will be slow.
- `OLLAMA_KEEP_ALIVE_TIMEOUT` controls how long the model stays in VRAM. That matters for the plan's "queue Whisper
  at idle" rule, because a resident chat model holds VRAM.

## Verdict

**Keep AnythingLLM as the prototype front end, but only as a thin layer over our own pipeline.** The API can do what
Phase 1 needs: per-course workspaces, raw-text upload, citations that return our metadata, and a built-in "no source,
no answer" mode. Two gaps decide how we use it. Custom metadata must be packed into the fixed fields (readable cite in
`title`, link in `docSource`, JSON tags in `description`). And PDFs must be sent one page per document, because page
numbers are otherwise lost. There is no metadata filtering, so per-week or per-type scoping and page thumbnails will
eventually push us to a custom UI. But that UI can call the same `vector-search` and `chat` endpoints, so building it
now would cost weeks for no Phase 1 gain. Re-check after a few weeks of real use, using the hit@4 test above.
