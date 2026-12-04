# Task: reconcile ManualChat docs with the deployed reality

You are working in `/home/sam/dev/manualchat-workspace/manualchat`. The backend is
deployed and serving; several docs describe an older plan or plain wrong facts.
Your job is to make the docs true, delete what is out of date, and record what was
actually built. Do not change application behaviour except where a listed
discrepancy names a code fix. Do not re-plan the already-finished milestones.

## Ground truth (verified against the live deployment on 2026-12-03)

Deploy facts:

- Project `manualchat-516620`, number `761625447878`, region **`us-east1`** for Cloud
  Run and GCS. Service `manualchat-api`, live revision `manualchat-api-00004-bmg`,
  URL `https://manualchat-api-761625447878.us-east1.run.app`.
- Image `us-east1-docker.pkg.dev/manualchat-516620/cloud-run-source-deploy/manualchat-api:v2`.
- Qdrant Cloud cluster is in **`us-east4`**, not `us-east-1` and not `us-east1`:
  endpoint `https://f7dd9ce9-c4d6-4ff5-83a7-1dccf51d4f1a.us-east4-0.gcp.cloud.qdrant.io`.
  Cluster id `f7dd9ce9-c4d6-4ff5-83a7-1dccf51d4f1a`, v1.20.3, free tier.
- Secrets in Secret Manager: `openrouter-api-key`, `qdrant-api-key`, `qdrant-url`.
  `QDRANT_URL` env var is set inline (not from the secret) in the live revision; the
  `qdrant-url` secret also holds the corrected endpoint.
- Bucket `manualchat-data`: uniform bucket-level access on, public access prevention
  enforced, project-level IAM only. Staged import uploads live under `imports/`.
- Service runs private (`--no-allow-unauthenticated`); anonymous call returns 403.
- Live env vars: `STORAGE_BACKEND=gcs`, `GCS_BUCKET=manualchat-data`,
  `GOOGLE_CLOUD_PROJECT=manualchat-516620`, `QDRANT_URL`, plus the two secret refs.
  **`CORS_ORIGINS` is not set on the service** — it still has its localhost default.

Verified behaviour:

- `GET /health` → `{"status":"ok","checks":{"storage":"ok","qdrant":"ok"}}`.
- Four manuals loaded and indexed, all `ready`:

  | Manual | Pages | Chunks |
  |---|---|---|
  | Manual (Demo vehicle `de0e65e9`) | 56 | 121 |
  | Johnson Owners Manual (`adc9d910`) | 56 | 121 |
  | Operator Guide (90-175 hp) (`adc9d910`) | 56 | 121 |
  | Service Manual (2002-2003) (`adc9d910`) | 375 | 1789 |

- `POST /chat` with `{"query": "...", "vehicle_id": "adc9d910-..."}` returns a cited
  answer (verified: spark plug gap → "0.030 in. (0.8 mm)", citing page 31 of the
  375-page manual).
- Backend test suite: 139 passed (`pytest` from `backend/`, inside the dev image).

New code shipped since the docs were written (document it; it exists and is tested):

- `backend/retrieval.py` `_ensure_collection` creates **keyword payload indexes** on
  `vehicle_id` and `manual_id` on every startup. Reason: **Qdrant Cloud refuses a
  filter on an unindexed key**; self-hosted Qdrant does not, so this bug was invisible
  locally and made every import fail with an opaque 500. This is the single most
  important operational fact missing from the docs.
- `backend/rebuild_from_qdrant.py` — new. Rebuilds `chunks.json` + `vectors.npz` for a
  manual straight from the local Qdrant store, with no re-embedding. Point ids are
  deterministic (`uuid5(NAMESPACE_URL, f"{manual_id}:chunk:{i}")`), which is what makes
  this possible. Document it as the way to produce a zip for a manual that predates M2.
- `POST /manuals/import/staged-url?name=<file.zip>` → `{"url","gcs_path"}`. Starts a
  GCS resumable upload. Client PUTs the zip to `url`, then posts `gcs_path` to
  `POST /manuals/import`. Reason: **Cloud Run rejects request bodies over 32 MiB**, and
  a long scanned manual exports at 67 MB (the 375-page one). `gcs_path` is refused
  unless it starts with `imports/`, which stops it being used to read other bucket
  objects. The staged object is deleted only after a successful import.
- `POST /manuals/import` now accepts exactly one of `file` or `gcs_path`; neither or
  both → 400.
- Four new tests in `backend/tests/test_import_export.py`: staged round-trip,
  exactly-one-source, staging-prefix rejection, staged-url rejected without GCS.

Not done (keep these stated as open, do not describe as working):

- Firebase is **not** added to the project; `addFirebase` returns 403
  (`firebase.projects.create` propagation / permissions). Frontend is **not** deployed.
- R12 (IAP + email allowlist) is **not** implemented. IAP on Cloud Run needs a
  serverless load balancer in front of the service. `frontend/lib/api.ts` sends no
  `Authorization` header, so the browser app cannot call the private API at all.
  The app is not end-to-end usable in the browser yet.

## Discrepancies to fix

Fix each. Where a file is not named, find every doc that asserts it.

1. **Qdrant region is wrong in three places per file.** `DECISIONS.md` R1, R11 and the
   trailing note "R1 names Qdrant Cloud in us-east-1"; `DEPLOYMENT.md` architecture
   table, step 5, and the ratified-decisions list. All say `us-east-1`. Reality is
   `us-east4`. Correct R11 (the ratified decision) to `us-east4`. For R1, either correct
   Qdrant to `us-east4` or split the region into "GCP `us-east1`, Qdrant `us-east4`" —
   pick one and be consistent across every doc. Preserve the Cloud Run/GCS `us-east1`.
2. **R13 overclaims the manifest.** It says the manifest records "the model and
   revision". The manifest (`backend/schemas.py` `ImportManifest`) records
   `manual_id, page_count, chunk_count, vector_dim, embed_model, files` — one
   `embed_model` string, **no revision field**, and there is no revision pinning in the
   code. Either implement revision pinning or reword R13 to match what is built. Prefer
   rewording and saying plainly that only the model name is checked.
3. **`DEPLOYMENT.md` step 11 is now incomplete.** It documents only the `file=` upload.
   Add the staged-upload path for zips over 32 MiB, or point to the runbook section.
   (A partial edit was already attempted here — verify it reads correctly and is
   consistent with the runbook.)
4. **`frontend/firebase.json` + `.firebaserc` exist but the runbook still presents
   `firebase deploy` as the next simple step.** Make the blocked-on-console state
   explicit and unambiguous.
5. **`CORS_ORIGINS` is unset on the deployed service.** Every doc treats it as
   configured ("A deployment sets the frontend origin here" in README). Note the real
   state, and note that the origin cannot be set until the frontend host exists.
6. **The runbook's deploy command builds tag `:v1`**; the live image is `:v2`. Fix the
   tag in the runbook so a copy-paste does not silently deploy a stale image, and add a
   line that the tag must be bumped per deploy.
7. **The runbook's Qdrant row reads `` `<secret-hidden>` ``** — a literal placeholder
   that leaked from terminal output, not a real value. Replace with the endpoint
   (non-secret) and point to Secret Manager for the key. Do not write any secret value
   into a doc.
8. **`PROGRESS.md` and `README.md` describe deployment only as M1 packaging.**
   `PROGRESS.md` line ~119 says the import path exists but not that it is deployed,
   index-hardened, or that either manual loading route works. Update both to state the
   deployed, verified state above.
9. **Stale `us-east-1` copies under `.claude/worktrees/`** exist. Do not edit worktrees;
   instead confirm whether they are tracked. If tracked, note it; if untracked, leave
   them alone and say so.

Also sweep every doc for other out-of-date statements about the deployment — including
`README.md`, `CONTRIBUTING.md`, `IMPLEMENTATION.md`, `SPECIFICATION.md`,
`DEPLOY_RUNBOOK_GCP.md`, `DEPLOYMENT.md`, `PROGRESS.md`, `DECISIONS.md`, `AGENTS.md`.
Report anything you could not resolve.

## What to write

- **`DEPLOYMENT.md`**: turn it into an accurate record. Keep the architecture and
  milestone structure, but fold in everything above: the real region, the payload-index
  requirement and why it is a cloud-only failure mode, both import routes, the M1/M2/M3
  status, and a short "what is actually deployed" section matching the ground truth.
  Remove or rewrite any step that no longer matches the deployed config (for example,
  any instruction implying `--source backend` works, or that the frontend is live).
- **`DEPLOY_RUNBOOK_GCP.md`**: operational and copy-paste correct. Fix items 4–7.
- **`PROGRESS.md` / `README.md`**: state deployed state truthfully in one short
  section each; delete contradictory older claims rather than leaving both.
- **`DECISIONS.md`**: correct R1/R11, reword R13. Do not invent new decisions; if a
  real new decision is implied (payload indexes, staged uploads), add it as a short
  new row with a clear id, and say so in your report.

## Rules

- Delete out-of-date text rather than appending a correction beside it. A doc that
  says both the old and the new thing is still wrong.
- Cite a command or an observed output for every factual claim you add. If you cannot
  verify it, do not assert it — mark it as unverified instead.
- Never put a secret value, token, API key or signed upload URL into any doc.
- Keep the house style already in these docs: short declarative sentences, "the X
  does Y", no marketing language, tables for itemised facts.
- Verify code claims against the code, not against these notes. If a note here is
  wrong, fix the note and say so in your report.
- Run `pytest` from `backend/` inside the dev image and confirm 139+ tests still pass
  after any code edit.

## Report back

Give: a table of `file → what was stale → what it now says`; any new decision rows
added; anything you could not resolve and why; and confirmation that tests pass. Do not
commit or push unless asked.
