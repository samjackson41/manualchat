---
applyTo: "**"
---

# ManualChat: repository instructions for Copilot

The repository is a grounded repair-manual assistant: a FastAPI and LangGraph
backend, a Next.js frontend, and OpenRouter models. The rules that always apply:

- Every tunable value lives in config (`DECISIONS.md` P1). Never hardcode it.
- Never commit or print a secret, key, token, or `.env` file.
- Read `README.md`, `DECISIONS.md`, and `PROGRESS.md` at the start of a task.
  They hold the current state, the plan, and the ratified decisions.
- Write docs and pull-request descriptions in plain English per the
  `simple-english` skill (`.github/skills/simple-english/SKILL.md`).
- Use Conventional Commit messages, one small change at a time.
- Run the checks named in the matching `.github/instructions/` file, and report
  their output.
- `make status` tells you whether the backend and frontend are running and
  whether the code and Docker images are current. Use it instead of probing
  ports or reading git by hand.
- When a change touches the LangGraph graph or the agent tools, update the
  Mermaid diagram and tables in the wiki `Home` page in the same change. The
  wiki is checked out next to this repo as `../manualchat.wiki/`, and the page
  file is `../manualchat.wiki/Home.md`.
- Do each change on its own branch, in its own worktree. Close the worktree when
  the pull request merges. See `CONTRIBUTING.md`.
