---
applyTo: "**"
---

# ManualChat: repository instructions for Copilot

The rules that always apply are in `AGENTS.md`; the scoped rules are in
`.github/instructions/`. Two Copilot-specific pointers:

- `make status` tells you whether the backend and frontend are running and
  whether the code and Docker images are current. Use it instead of probing
  ports or reading git by hand.
- Run the checks named in the matching `.github/instructions/` file, and report
  their output.
