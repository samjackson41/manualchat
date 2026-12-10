# Progress

## What works

- Backend: FastAPI serves `/health`, `/models`, and `/chat`. A chat reply runs
  through the LangGraph agent.

- Manual upload: `POST /manuals` stores an uploaded PDF and a record of it.
  `GET /manuals` and `GET /manuals/{id}` read them back. An upload whose content
  matches an existing manual of the same vehicle is refused.

- Ingest: an upload converts the PDF in the background and marks the manual
  `processing`. When the conversion finishes, the manual is `ready`. While it
  works, the upload dialog shows a progress bar and a time estimate.

- Retrieval: a ready manual is chunked and indexed into Qdrant. Development
  uses the embedded local store, which needs no server or credentials; the
  deployed service uses Qdrant Cloud. A search reranks its results and returns
  a score from 0 to 1.

- Ingest speed: indexing is CPU-bound, not memory-bound, so more RAM does not
  make it faster. Measured on the 375-page Rhino manual, the indexing stage is
  now ~1.8x faster and conversion ~1.1x faster, at the same peak memory of
  under 2 GB on the 15 GB box. End to end that is roughly a quarter less wall
  clock, because conversion still dominates. Two changes did it (DECISIONS R10,
  D15). Chunks now embed shortest-first, so a batch no longer pads every short
  chunk to its longest neighbour, which alone took embedding from 1.46 to 2.99
  chunks/s. The embed batch went from 64 to 128 for another ~1.4x at flat
  memory; together the two gave 1.72 to 3.04 chunks/s, 1.8x. Docling threads
  went from 2 to 6 and its batch from 1 to 4, which took conversion from 3.07
  to 2.78 s/page.

- Vehicle profiles: `GET/POST /vehicles` and `PATCH/DELETE /vehicles/{id}`
  create, rename, and delete vehicles. A chat can be scoped to one vehicle.

- Code graph: `make graph` rebuilds a graphify knowledge graph of the code and
  docs into `graphify-out/`, which is git-ignored. Agents query it with
  `graphify query`, `path`, and `explain` instead of grepping.

- Manual management: `PATCH /manuals/{id}` enables, disables, or renames a
  manual, and `DELETE /manuals/{id}` removes it. A delete is permanent. Search
  skips the chunks of a disabled manual. The vehicle dialog shows each manual's
  description, status, page count, and chunk count, with an enable switch, a
  rename behind a pencil icon on the title, and a two-step delete.

- Agent graph: the agent runs a supervisor, worker, and synthesize topology.
  The supervisor decides whether the worker keeps searching the manual or the
  graph writes the answer. The worker runs the tool loop over a calculator,
  `search_manual`, `extract_specs`, and `get_page_text`. `search_manual`
  returns reranked chunks with page citations, `get_page_text` returns the full
  text of a page, and `extract_specs` returns the matching rows from the
  manual's tables.

- Grounding: the agent answers only from the manual. Every claim and step
  carries a `[Page N] (manual <manual_id>)` citation, so a click opens the right
  manual. When the manual holds no answer, the agent says so. When the manual
  gives conflicting values, the agent shows each one with its own citation.

- Streaming: `POST /chat/stream` sends the answer as Server-Sent Events. The
  worker emits a `tool_call` event before each tool runs and a `tool_result`
  event after, then the answer streams one token at a time and a final done
  event ends the stream.

- Page thumbnails: `GET /manuals/{id}/thumbnails/{page}` renders one page of the
  stored PDF as a PNG.

- Automated evals: `backend/eval/` scores a 16-question set with an LLM judge.
  On the 56-page `pl.pdf` the run passed 16/16, with citation precision 0.95 to
  1.00 and no fabricated out-of-scope answers.

- Frontend chat: a Next.js chat built on assistant-ui. It shows messages and
  markdown, and regenerates a reply. The answer forms token by token as the
  stream arrives, and each agent tool call shows its name, arguments, and
  result while it runs. A sidebar keeps the chat history in the browser across
  reloads. History is scoped per vehicle: each vehicle keeps its own threads,
  and the sidebar shows a "<Vehicle Name> Chat History" header.

- Vehicle and upload dialogs: a vehicle selector feeds a manual-upload button
  and a manual-viewer toggle. The selector can add a vehicle, and rename and
  delete sit behind a pencil icon. The manage vehicle dialog is 32rem wide.
  A long manual name truncates and a long ID wraps, so each button stays
  inside the dialog. The upload dialog has its own vehicle picker. It lists the
  chosen vehicle's manuals and their ingest status. A guard stops a quick double
  click from starting an ingest twice. Closing the dialog during an ingest keeps
  the run in view:
  the Upload manual button reopens the progress panel, and a toast below the top
  bar does the same.

- Manual viewer: each `[Page N]` in a reply is a clickable badge. Clicking one
  opens the viewer beside the chat at the cited page in the manual the citation
  names, with selectable text and zoom. The manual selector opens a wide
  dropdown that shows a long name, and dragging the pane right past its minimum
  snaps it closed.

- Whole-manual view: a `View whole manual` button in the viewer opens the
  manual's stored PDF. Pages mount one at a time as the reader scrolls, so a
  large manual stays responsive.

- Viewer caching: the viewer caches the PDF bytes it has downloaded. The page
  endpoints answer with an `ETag`, so a matching request returns `304`.

- Themes: a light and dark theme toggle sits in the top bar. On first visit the
  theme follows the operating system, then the stored choice wins.

- Docker Compose: runs the backend and the frontend in two terminals. Uploads,
  vehicle profiles, and the search index persist on the host.

- Manual commands: `python -m backend.ingest <manual_id>` reruns the ingest
  pipeline by hand, and `python -m backend.retrieval <manual_id>` indexes a
  manual and prints the ranked chunks for a query.

- Git workflow: Conventional Commits, feature branches, squash merges.

- Repo hygiene: the spike experiments live outside this repo at
  `/home/sam/dev/spikes/fj40ocr`, and `/spike/` is git-ignored.
  `SPIKE_FINDINGS.md` stays tracked.

- Dev coding assistant: VS Code Copilot Chat with OpenRouter models (the
  OpenRouter Maestro extension, model `deepseek/deepseek-v4-pro-0813`). The
  agent files live in this repo: `AGENTS.md`,
  `.github/copilot-instructions.md`, and `.github/instructions/`.
  `.github/workflows/ci.yml` and `.github/PULL_REQUEST_TEMPLATE.md` stay
  tracked too.
- Monitoring (MVP+1): LangSmith traces every OpenRouter model call
  (`backend/tracing.py`, wired into `backend/llm.py`). One `llm` run per call
  records the model slug, the token usage, the wall-clock latency, and any
  error. Tracing is off until `LANGSMITH_TRACING=true` and
  `LANGSMITH_API_KEY` are both set; a failed post is swallowed, so an
  unreachable LangSmith never breaks the chat (DECISIONS O1).

- Deployment (DEPLOYMENT M1 and M2): the backend runs on Cloud Run, revision
  `manualchat-api-00004-bmg`, at
  `https://manualchat-api-761625447878.us-east1.run.app`. Files are in GCS
  `manualchat-data`; the chunk index is a Qdrant Cloud cluster in `us-east4`.
  The service is private: an anonymous call gets 403, and a call with a
  `gcloud` identity token answers. `/health` reports storage and Qdrant `ok`.

- Both import routes work. `POST /manuals/import` takes a zip with `file=` up
  to 32 MiB, or a `gcs_path` under `imports/` for a larger zip.
  `POST /manuals/import/staged-url` returns the resumable upload URL and the
  `imports/` object name. Four manuals are loaded and indexed, all `ready`:
  three 56-page manuals (121 chunks each) and the 375-page service manual (1789
  chunks). `POST /chat` returns a cited answer; the spark-plug-gap question
  gives "0.030 in. (0.8 mm)" citing page 31.

- Index hardening. `_ensure_collection` creates keyword payload indexes on
  `vehicle_id` and `manual_id` on every import and index run (`upsert_vectors`
  calls it). Qdrant Cloud refuses a filter on an unindexed key; self-hosted
  Qdrant does not, so the bug was invisible locally and made every cloud import
  fail with a 500 (DECISIONS R14).

- `python -m backend.rebuild_from_qdrant <manual_id>` rebuilds `chunks.json`
  and `vectors.npz` from the local Qdrant store with no re-embedding, so an
  older manual can still make a zip.

- Deployed-app smoke test: `scripts/smoke.py` runs on demand (`make smoke`, or
  the *E2E smoke (on demand)* workflow). It checks health and version, reads
  `/manuals` and `/vehicles` with a Firebase token, checks the viewer PDF path
  (a small manual streams bytes, one over 30 MiB returns a signed storage URL),
  then asks the spark-plug question and asserts `0.030` on a grounding page,
  then runs a quality regression: a second, multi-tool question that must answer
  with a page and not crash. It signs in as the dedicated
  `manualchat-smoke@example.com` account (DECISIONS T5, T6). Verified against
  the deployed revision `00038-kuf` on 2026-12-09: every check passed.

## What is left

- The RAG pipeline: expand the 16-question eval set and tune the LLM judge.
  The ingest stage (Task 1), chunking and indexing (Task 3), retrieval behind
  the tools (Task 4), and the automated eval (Task 7) are complete.
- The chunk-size and overlap sweep (DECISIONS D10, D11). The eval scores one
  configuration today.
- The online ingest job (DEPLOYMENT M3). Ingest stays local.
- Deferred work (DECISIONS Deferred): the structured `AgentAnswer`, the spec
  ledger, and the scanned-manual OCR path.
- Answer features: a reference index at the end of each answer,
  cross-reference links to other pages that mention the topic, a
  simple-index mode with no written answer, and whole-manual keyword search.
- Opt-in tools: `web_search` (default off) and a speculation mode. Both must
  mark their answer as outside the manual.
- Figure grounding. The index holds page text only, so the agent cannot cite
  the manual's diagrams.
- Parts-manual support, including online part-number search as part of the
  web-search opt-in.
- Memory: the summary field, the compaction node, and a checkpointer per
  `MEMORY_DESIGN.md`.
- CI lint and format checks. The workflow runs a syntax check, `pytest`, the
  frontend type check, and the frontend build (`.github/workflows/ci.yml`).
  It runs no linter and no formatter.

### Viewer backlog

- Note that the page count is the PDF page index, not the printed number.
- MVP+1: a page-number offset, and a pane that works on a phone.
- In-manual search (find on page).

### Frontend backlog

- Stream the model-weight loading the way the terminal shows it.
- Rename a chat session.
- Tooltips on the edit, theme, and upload buttons.
- A collapsible threads sidebar.
- After a vehicle is added, open the upload dialog for that vehicle.
- A small account profile in the bottom-left of the sidebar: shows which Google
  account is signed in, and lets the user sign out / sign in again.

## Known problems

- Signed-in browser tests on staging and live now list all three ready manuals
  for Johnson Outboard. The large 375-page manual renders through an IAM-signed
  Cloud Storage URL, and live chat returns a cited answer without browser errors.
  The backend is revision `00038-kuf`. A fresh profile still selects Demo by
  default; that vehicle has no manuals.
- A two-search chat on staging answered correctly but took 77.6 seconds.
  Single-search turns took 18–30 seconds. This remains a performance issue.
- DeepSeek `-latest` slugs need the `~` prefix, or OpenRouter returns 400.
  This is recorded in the `README.md` "Deviations" section and in
  `DECISIONS.md`.

- Chat memory overran the 1 GiB Cloud Run limit. The smoke test reproduced it
  on staging (revision `manualchat-api-00022-xik`, commit `42cff79`): asking on
  the 1789-chunk manual logged `Memory limit of 1024 MiB exceeded` at 1042-1113
  MiB, and the two-search quality question died every run. The service now runs
  at `--memory 2Gi --concurrency 8`, bounds the rerank batch, pins inference
  threads to the CPU quota, and gates concurrent chats; an oversize PDF is
  served through a signed GCS URL. The full smoke test passes against revision
  `00038-kuf`. Chat latency is still a separate performance issue.

## Decisions

`DECISIONS.md` holds the ratified decisions. Keep it current.
