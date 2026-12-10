---
applyTo: "**"
---

# ManualChat: repository instructions for Copilot

The rules come from `AGENTS.md` and the scoped files in `.github/instructions/`.
Two Copilot-specific pointers:

- `make status` shows whether the backend and frontend run, and whether the code
  and Docker images are current. Use it instead of probing ports by hand.
- Run the check named in the matching `.github/instructions/` file, and report
  its output.
