# ManualChat

A grounded repair-manual assistant. The backend is FastAPI with a LangGraph
graph. The frontend is Next.js. The models come from OpenRouter.

## Read these first

Read `README.md`, `PROGRESS.md`, and `DECISIONS.md` at the start of every task.
They hold the current state, the plan, and the ratified decisions.

## The assistant runs with auto-approve

Plan first, then make one small change at a time. Commit each step with a
Conventional Commit message and push it right away. `CONTRIBUTING.md` explains
why ("Keep the PR current as you work"). After each step, run the cheapest
check that proves the change works and report the command and the output.

Pushing your own feature branch and updating its open pull request is part of
the workflow. Do it without waiting for permission. Ask first before you
force-push, delete a branch, a commit, or data, or open a pull request that was
not requested. Work only inside this repo.

## Rules

- Every tunable value lives in config. Never hardcode it (DECISIONS P1).
- Never read or print a secret, key, token, or `.env` file. There is no `.env`
  file in this repo. Secrets come from the environment or a secret store.
- Write a comment only when the code cannot say it. Move anything longer into
  the docstring or the file header.
- Write docs and pull request descriptions in plain English.
- Update `PROGRESS.md` when the work changes what works, what is left, or a
  known problem.
- One change per branch and worktree. Close the worktree when its pull request
  merges. See `CONTRIBUTING.md`.

## Code graph

`make graph` rebuilds a graphify knowledge graph into `graphify-out/`, which is
git-ignored. Query it before a broad search:

- `graphify query "<question>"`
- `graphify path "<A>" "<B>"`
- `graphify explain "<concept>"`

## Where the rules apply

These rules cover the whole repo. `.github/instructions/` holds the scoped rules
for `**/backend/**`, `**/frontend/**`, and `**/*.md`. The backend check and the
wiki-update rule are in `backend.instructions.md`.
