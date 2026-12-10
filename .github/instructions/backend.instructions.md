---
name: Backend
description: Rules for changes under backend/ (Python, FastAPI, LangGraph, uv).
applyTo: "**/backend/**"
---

# Backend

- Configuration comes from environment variables through pydantic-settings. Set
  it through `get_settings()` in `backend/config.py`. There is no `.env` file.
- One LangGraph node does one job. Model calls go only in `backend/llm.py`.
- Add a dependency with `uv add` from `backend/`. Commit `backend/uv.lock`.
- Write tests in `backend/tests/` and run them with pytest. Test through the
  API or the graph, and stub only `llm.chat`. Keep each test small.
- When you change the LangGraph graph, an agent tool, or the graph state
  (`backend/agent/graph.py`, `backend/tools.py`), update the Mermaid diagram and
  tables on the wiki `Home` page in the same change. The wiki is the companion
  `manualchat.wiki` repo, checked out next to this one as `../manualchat.wiki/`,
  and the page file is `../manualchat.wiki/Home.md`.
- Before you finish, run:
  `cd backend && uv run python -m compileall -q -x '\.venv' . && uv run pytest`
