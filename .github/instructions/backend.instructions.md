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
- When you change the LangGraph graph, an agent tool, or the graph state
  (`backend/agent/graph.py`, `backend/tools.py`), update the Mermaid diagram and
  tables on the wiki `Home` page in the same change. The wiki is the companion
  `manualchat.wiki` repo, checked out next to this one as `../manualchat.wiki/`,
  and the page file is `../manualchat.wiki/Home.md`.
- Before you finish, run:
  `cd backend && uv run python -m compileall -q agent api config.py llm.py __init__.py && uv run pytest`