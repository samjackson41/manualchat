---
name: Backend
description: Rules for changes under backend/ (Python, FastAPI, LangGraph, uv).
applyTo: "**/backend/**"
---

# Backend

- Config is env vars only via pydantic-settings. Reuse `get_settings()` from
  `backend/config.py`. No `.env` file.
- One LangGraph node does one job. Model calls go only in `backend/llm.py`.
- Add deps with `uv add` from `backend/`. Commit `backend/uv.lock`.
- Tests live in `backend/tests/` and run with pytest. Prefer end-to-end tests
  (through the API/graph, stubbing only `llm.chat`) over unit tests. Keep tests
  small and human-readable.
- When you change the LangGraph graph, an agent tool, or the graph state, update
  the graph-shape wiki `Home` page (Mermaid diagram and tables) in the same
  change. The page is `../manualchat.wiki/Home.md`, in the companion
  `manualchat.wiki` repo checked out next to this one.
- Before you finish, run:
  `cd backend && uv run python -m compileall -q agent api config.py llm.py __init__.py && uv run pytest`