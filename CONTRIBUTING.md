# Contributing to ManualChat

Short-lived **feature branches + pull requests** into a **protected `main`**.
Squash-merge so `main` stays one linear, reviewable history.

## Branch strategy (GitHub Flow)

- `main` is always runnable and is protected (see "Branch protection").
- Every change starts on a branch named by type:

  | Type     | Branch pattern      | Example              |
  |----------|---------------------|----------------------|
  | feature  | `feat/<kebab-case>` | `feat/rag-retrieval` |
  | fix      | `fix/<kebab-case>`  | `fix/openrouter-400` |
  | chore    | `chore/<kebab-case>`| `chore/git-workflow` |
  | docs     | `docs/<kebab-case>` | `docs/decisions-note`|

- One branch = one coherent change. Open the PR **early** (draft is fine) so
  there's always a review surface.

## Commit + PR conventions

- Commits follow [Conventional Commits](https://www.conventionalcommits.org/):
  `feat:`, `fix:`, `chore:`, `docs:`, `refactor:`, `test:`.
- PRs are **squash-merged** into a single Conventional-Commit message, so `main`
  reads like a changelog via `git log --oneline`.
- If a change contradicts a ratified decision, flag it in the PR body **and**
  update `DECISIONS.md` — never silently diverge.

## Branch protection (set up once on GitHub)

Settings → Branches → *Add branch protection rule* for `main`:

1. Require a pull request before merging (dismiss stale reviews on new commits).
2. Require approvals → **1** (mentor review or careful self-review is fine for a
   solo capstone).
3. Require **squash** merge (linear history).

## Day-to-day workflow

```bash
git checkout main && git pull
git worktree add .claude/worktrees/rag-retrieval -b feat/rag-retrieval
cd .claude/worktrees/rag-retrieval
# ... tinker, commit incrementally ...
git push -u origin feat/rag-retrieval
# open the PR, get a review, squash-merge, delete the branch
```

## Isolate each change in a worktree

Do each change on its own branch, in its own worktree, under
`.claude/worktrees/`. The main checkout stays on `main` and stays clean. The
`.claude/worktrees/` folder is git-ignored, so the worktrees never enter git.

1. Cut the worktree from the latest `main`:
   `git worktree add .claude/worktrees/<topic> -b <type>/<topic>`
2. Do all the work and commits in that folder.
3. Push the branch and open the pull request.
4. Close the worktree when the pull request merges, as the next section says.

## Close a worktree when its work is done

Close the worktree as soon as its pull request merges. Do not leave it, and do
not reuse it for the next change. A merged worktree that stays on disk hides
stale work, holds a branch name, and fills the disk. Close it in one pass:

```bash
cd <repo-root>
git switch main && git pull --ff-only
git worktree remove .claude/worktrees/<topic>   # fails if the tree is dirty
git branch -d <type>/<topic>                    # -d refuses an unmerged branch
git worktree prune
git worktree list                               # should show only the main checkout
```

Rules for the close-out:

- Close the worktree only after the pull request merges. `git branch -d`
  refuses a branch that is not merged, which is the check you want.
- If `git worktree remove` fails, the tree holds uncommitted work. Commit it,
  or move it to the pull request, then remove the tree. Never `--force` it
  away without looking first.
- If the change produced data outside git, move that data to where it belongs
  before you remove the tree. For example, a knowledge-graph rebuild writes
  `graphify-out/`, which is git-ignored, so copy it to the main checkout.
- The branch name is free after the merge, so a later change starts from a new
  branch and a new worktree.
- A change that outlives one pull request keeps its worktree until the last
  pull request merges.

## Run & test

See `README.md`, or use the Makefile (`make help` for all targets):

- Terminal 1: `make backend`  (FastAPI on :8000)
- Terminal 2: `make frontend` (Next.js on :3000)

The test suite runs from `backend/` and needs the `ingest` and `dev` groups,
because the ingest tests import Docling:

```bash
cd backend
uv sync --frozen --group ingest --group dev
uv run --no-sync pytest -q     # 145 passed, 1 deselected
```

## Secrets

Never commit `OPENROUTER_API_KEY` (or any key/token). It is supplied at runtime:

```bash
OPENROUTER_API_KEY=sk-or-... docker compose up backend
```

`Makefile.local` and `.env` are git-ignored by design.
