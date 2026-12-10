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

## Decisions

`DECISIONS.md` holds the ratified decisions. Keep it current.
