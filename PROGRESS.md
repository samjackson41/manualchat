# Progress

## What works

- Backend: FastAPI serves `/health`, `/models`, `/chat`, and `/chat/stream`.
  A chat reply runs through the LangGraph agent.
- Manifests: you create a vehicle and upload its PDF manual. An upload whose
  content matches an existing manual of the same vehicle is refused. Ingest
  runs in the background and marks the manual `ready`. A manual can be enabled,
  disabled, renamed, or deleted.
- Retrieval: a ready manual is chunked and indexed into Qdrant, then searched
  with a rerank pass. Development uses the embedded local store. The deployed
  service uses Qdrant Cloud.
- Agent: a supervisor, a retrieval worker, and a synthesize step. The worker
  runs a calculator and three manual tools: `search_manual` (reranked chunks
  with page citations), `get_page_text`, and `extract_specs` (table rows).
- Grounding: the agent answers only from the manual. Every claim carries a
  `[Page N] (manual <manual_id>)` citation that opens the cited page. When the
  manual holds no answer, the agent says so.
- Frontend: a Next.js chat on assistant-ui. It streams the answer token by
  token, shows each tool call as it runs, and keeps chat history per vehicle in
  the browser.
- Manual viewer: a citation badge opens the cited page beside the chat, with
  selectable text and zoom. A whole-manual view loads pages as the reader
  scrolls, so a large manual stays responsive.
- Upload progress: the upload dialog shows a bar and a time estimate, and a
  toast reports a run that continues after the dialog closes.
- Evals: `backend/eval/` scores a 16-question set with an LLM judge, and
  reports the pass rate, the citation precision, and the fabricated count.
- Deployment: the backend runs on Cloud Run, files live in GCS, and the index
  lives in Qdrant Cloud. Every route except `/health` requires a Firebase ID
  token from an allowed email. A static export of the frontend is published on
  Firebase Hosting.
- Tracing: LangSmith records each OpenRouter call when `LANGSMITH_TRACING=true`
  and `LANGSMITH_API_KEY` are set.

- Deployed-app smoke test: `scripts/smoke.py` runs on demand (`make smoke`, or
  the *E2E smoke (on demand)* workflow). It checks health and version, reads
  `/manuals` and `/vehicles` with a Firebase token, checks the viewer PDF path
  (a small manual streams bytes, one over 30 MiB returns a signed storage URL),
  then asks the spark-plug question and asserts `0.030` on a grounding page,
  then runs a quality regression: a second, multi-tool question that must answer
  with a page and not crash. It signs in as the dedicated
  `manualchat-smoke@example.com` account (DECISIONS T5, T6). Verified against
  the deployed revision `00038-kuf` on 2026-12-09: every check passed.

- Honest loading states. The service scales to zero and its first request after
  idle loads the models, so `/vehicles` and `/manuals` can take tens of seconds.
  Every list now tells loading, empty, content, and failure apart, so a slow
  start shows a spinner and, after ten seconds, a "still starting up" hint.
  Loads retry three times with backoff before showing an inline error with a
  Retry control. "Empty" is only ever shown after a successful empty response,
  never as the stand-in for a wait or a failure. Measured through a real
  scale-to-zero: 47 s of spinner and hint, zero seconds of "No vehicles yet",
  then content. An attempt that outlives its own 45 s budget now spends an
  attempt and retries; treating it as a cancellation had ended the load and
  put the bare empty pane back.

## What is left

- Chat history across devices: history lives only in the browser
  `localStorage`, scoped per vehicle. A signed-in user on a second device, or
  after clearing browser data, starts empty. Persist threads on the backend and
  load them per signed-in user.
- Retrieval tuning: the eval scores one chunk-size and overlap setting. Sweep
  the values against the eval.
- Online ingest: ingest stays local (DEPLOYMENT M3).
- Answer features: a reference index at the end of each answer, cross-reference
  links, a simple-index mode with no written answer, and whole-manual search.
- Opt-in tools: `web_search` and a speculation mode. Both must mark an answer
  that comes from outside the manual.
- Figure grounding: the index holds page text only, so the agent cannot cite a
  diagram.
- Parts-manual support, and memory (summary, compaction, checkpointer) per
  `MEMORY_DESIGN.md`.
- Frontend: rename a chat thread, a collapsible sidebar, tooltips, and an
  account profile with sign-out.
- CI runs a syntax check, pytest, the frontend type check, and the frontend
  build. It has no linter and no formatter.

## Known problems

- Chat latency is high. On staging a two-search turn took about 78 seconds, and
  a single-search turn takes 18 to 30 seconds.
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
