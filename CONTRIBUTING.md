# Contributing to ManualChat

Short-lived feature branches and pull requests into a protected `main`.
Squash-merge, so `main` stays one linear history.

## Branch strategy

- `main` is always runnable and is protected.
- Every change starts on a branch named by type:

  | Type | Pattern | Example |
  |---|---|---|
  | feature | `feat/<kebab-case>` | `feat/rag-retrieval` |
  | fix | `fix/<kebab-case>` | `fix/openrouter-400` |
  | chore | `chore/<kebab-case>` | `chore/git-workflow` |
  | docs | `docs/<kebab-case>` | `docs/decisions-note` |

- One branch holds one coherent change. Open the pull request early, as a
  draft, so there is always a place to review.

## Commits and pull requests

- Use Conventional Commit messages: `feat:`, `fix:`, `chore:`, `docs:`,
  `refactor:`, `test:`.
- Squash-merge each pull request, so `git log --oneline` on `main` reads like a
  changelog.
- If a change contradicts a ratified decision, say so in the pull request and
  update `DECISIONS.md`. Never diverge silently.

## Keep the pull request current as you work

- Commit one slice at a time, not once at the end of a session.
- Push after each commit. The head of the pull request must track the real
  work. A head that misses your latest work is stale, and merging it loses
  that work. Before you push, this check shows what is still local:

  ```bash
  git status -sb
  git log origin/<branch>..HEAD --oneline
  ```

  If either prints a commit, push, then make sure that CI on the pull request
  runs on the new commit.

## Work in a worktree

Do each change on its own branch, in its own worktree under
`.claude/worktrees/`, which is git-ignored. The main checkout stays on `main`
and stays clean.

```bash
git worktree add .claude/worktrees/<topic> -b <type>/<topic>
# work, commit, push, open the pull request
```

Close the worktree when its pull request merges:

```bash
git switch main && git pull --ff-only
git worktree remove .claude/worktrees/<topic>
git branch -d <type>/<topic>
git worktree prune
```

`git worktree remove` fails on uncommitted work, so commit it first.
`git branch -d` refuses an unmerged branch, which is the check you want. If the
change wrote data outside git, such as `graphify-out/`, copy it to the main
checkout before you remove the tree.

## Run and test

Use the Makefile (`make help` lists all targets). The backend runs on :8000 and
the frontend on :3000, each in its own terminal. `README.md` has the steps.

The test suite needs the `ingest` and `dev` groups, because the ingest tests
import Docling:

```bash
cd backend
uv sync --frozen --group ingest --group dev
uv run --no-sync pytest -q
```

## Secrets

Secrets come from the environment and never enter the repository. There is no
`.env` file. Pass a key at run time, for example:

```bash
OPENROUTER_API_KEY=sk-or-... docker compose up backend
