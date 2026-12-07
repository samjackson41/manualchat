# Deployment

ManualChat runs two ways. Development runs on one machine (see `README.md`).
Deployment runs a stateless Cloud Run service, with GCS for files, Qdrant Cloud
for the chunk index, and Secret Manager for the keys. A static export of the
frontend is published on Firebase Hosting.
`DEPLOY_RUNBOOK_GCP.md` holds the copy-paste commands.

## What is deployed

Checked on 2026-12-06 with `gcloud run services describe`, `gcloud storage`
and calls to the live API.

| Part | Value |
|---|---|
| Project | `manualchat-516620` (number `761625447878`) |
| Compute | Cloud Run `manualchat-api`, region `us-east1` |
| Revision | `manualchat-api-00016-vox`, 100% of traffic, tag `staging` |
| URL | `https://manualchat-api-jox7caakiq-ue.a.run.app` |
| Tagged URL | `https://staging---manualchat-api-jox7caakiq-ue.a.run.app` |
| Image | `us-east1-docker.pkg.dev/manualchat-516620/cloud-run-source-deploy/manualchat-api:sha-c38bd09c…` |
| Files | `gs://manualchat-data`, `US-EAST1`, uniform bucket-level access on, public access prevention enforced |
| Search | Qdrant Cloud `us-east4`, v1.20.3, free tier, at `QDRANT_URL` (secret) |
| Secrets | `openrouter-api-key`, `qdrant-api-key`, `qdrant-url` |
| Runtime account | `manualchat-deploy@manualchat-516620.iam.gserviceaccount.com` |

The revision carries a `git-commit` label, so the running build can be traced to
a commit: `gcloud run revisions describe <revision> --format="value(metadata.labels)"`.

The bucket policy grants project-level roles only. Staged import uploads live
under `imports/`.

The service runs `--allow-unauthenticated`, but `backend/auth.py` gates every
API route (except `/health`) with a Firebase ID token whose verified email is
in `AUTH_ALLOWED_EMAILS`. `/health` is open:

```bash
curl https://manualchat-api-jox7caakiq-ue.a.run.app/health
# {"status":"ok","version":"0.1.0","checks":{"storage":"ok","qdrant":"ok"}}
```

`version` comes from `backend/version.py`. `backend/tests/test_version.py`
fails when it drifts from the repo `VERSION` file. The staging smoke test also
compares the served version against `VERSION`, so a promote cannot ship a
different build than the one staging tested.

Live environment variables: `STORAGE_BACKEND=gcs`, `GCS_BUCKET=manualchat-data`,
`GOOGLE_CLOUD_PROJECT=manualchat-516620`, `AUTH_ENABLED=true`,
`FIREBASE_PROJECT_ID=manualchat-516620`, `AUTH_ALLOWED_EMAILS` (the two
allowlisted Google emails), and `CORS_ORIGINS` (a comma-separated string, since
`backend/config.py` reads it as one; it holds the live origin and the staging
channel origin). `OPENROUTER_API_KEY`, `QDRANT_API_KEY`, and `QDRANT_URL` come
from Secret Manager.

### Loaded data

`GET /manuals` lists four manuals, all `ready`:

| Manual | Pages | Chunks | Vehicle |
|---|---|---|---|
| `Manual` | 56 | 121 | `de0e65e9…` (Demo) |
| `Johnson Owners Manual` | 56 | 121 | `adc9d910…` (Johnson Outboard) |
| `Operator Guide (90-175 hp)` | 56 | 121 | `adc9d910…` |
| `Service Manual (2002-2003)` | 375 | 1789 | `adc9d910…` |

`POST /chat` with `{"query": "What is the spark plug gap?", "vehicle_id":
"adc9d910-822c-41a7-96da-2399dac11b0e"}` returned this on 2026-12-03:

```json
{"reply":"The spark plug gap is 0.030 in. (0.8 mm) for Champion QL78YC plugs
[Page 31] (manual 46c1ff12-4432-490a-92d4-3ba882a1b891).",
 "model":"~deepseek/deepseek-flash-latest"}
```

Two runs gave different wording. The gap value, the page, and the manual id were
the same in both. A check on this question should assert "0.030 in." and
"Page 31", not the full sentence.

The Qdrant collection `manualchat_chunks` holds 2152 points, dimension 768, and
keyword payload indexes on `manual_id` and `vehicle_id`.

## Architecture

| Part | Service | Purpose |
|---|---|---|
| Compute | Cloud Run (`us-east1`) | Runs the backend API. |
| Files | GCS (`us-east1`) | Holds the PDF, page text, tables, and records. |
| Search index | Qdrant Cloud (`us-east4`) | Holds the embedded chunks. |
| Secrets | Secret Manager | Holds the OpenRouter key, the Qdrant key, and the Qdrant URL. |
| Frontend | Firebase Hosting (`manualchat-516620.web.app`) | Serves the static export. |

The service is stateless. No manual, vehicle, or index lives in the container.
`/health` checks GCS and Qdrant.

Ingest is the expensive step. It converts a PDF with Docling and embeds the
chunks. The serving image leaves out Docling and torchvision, so it cannot
ingest. A user ingests on a machine, then imports the zip.

## Payload indexes (required on Qdrant Cloud)

`backend/retrieval.py` `_ensure_collection` creates keyword payload indexes on
`vehicle_id` and `manual_id` on every import and every index run: `upsert_vectors`
calls it each time. There is no startup hook, so the service starting is not
enough to create them.

A query always filters on `vehicle_id` and adds `manual_id` when the chat is
scoped to one manual. A delete and a re-index filter on `manual_id`. Qdrant
Cloud refuses a filter on an unindexed key. Self-hosted Qdrant does not. The bug
is therefore invisible in local development, and on the cloud it made every
import fail with an opaque 500. `create_payload_index` is a no-op when the index
exists, so the call also repairs a collection made before the indexes were added.

Both facts were checked against the live cluster on 2026-12-03. A filter on an
unindexed key fails, and the same filter on `vehicle_id` succeeds:

```
POST /collections/manualchat_chunks/points/scroll  key=section_name
{"status":{"error":"Bad request: Index required but not found for
 \"section_name\" of one of the following types: [keyword]..."}}
POST /collections/manualchat_chunks/points/scroll  key=vehicle_id
{"result":{"points":[{"id":"0007f7e2-..."}]},"status":"ok"}
```

Two `PUT /collections/manualchat_chunks/index` calls with the same body both
returned `200`, which confirms the call is idempotent. The live collection
confirms the indexes: `payload_schema ['manual_id', 'vehicle_id']` from
`GET /collections/manualchat_chunks`.

## Milestone 1: cloud-ready serving (done)

The backend reads files from a storage backend, not the local disk. A slim
serving image serves. The CORS list is a configuration value.

| File | Change |
|---|---|
| `backend/pyproject.toml` | `docling` and `torchvision` sit in the `ingest` group. `google-cloud-storage` added. `torch` and `sentence-transformers` stay for query embedding. |
| `backend/config.py` | `storage_backend`, `gcs_bucket`, and `cors_origins`. |
| `backend/storage.py` | A `StorageBackend` protocol. Local disk and GCS backends behind the same function names. Object keys such as `manuals/{id}/source.pdf`. |
| `backend/slicer.py`, `thumbnails.py`, `tools.py` | Read `source.pdf`, page text, and tables from the storage backend. |
| `backend/retrieval.py` | `qdrant_health` for `/health`. `_ensure_collection` adds the payload indexes. |
| `backend/api/main.py` | CORS list from `cors_origins`. `/health` checks GCS and Qdrant. |
| `backend/Dockerfile` | Slim serving image. Multi-stage, non-root, uvicorn on `$PORT`. |
| `backend/Dockerfile.dev` | The full image, with ingest and hot reload. Docker Compose uses it. |

## Milestone 2: zip import (done)

An export step packages a processed manual. Two import routes load it without
re-embedding.

| File | Change |
|---|---|
| `backend/export.py` | `python -m backend.export <manual_id> [out.zip]` writes the zip. The zip holds `manual.json`, `ingest.json`, `source.pdf`, `page_text/`, `tables.json`, `chunks.json`, `vectors.npz`, and `manifest.json`. |
| `backend/rebuild_from_qdrant.py` | New. `python -m backend.rebuild_from_qdrant <manual_id>` rebuilds `chunks.json` and `vectors.npz` from the local Qdrant store, with no re-embedding. Point ids are deterministic (`uuid5(NAMESPACE_URL, f"{manual_id}:chunk:{i}")`), which makes the rebuild possible. Use it to produce a zip for a manual that predates M2. |
| `backend/retrieval.py` | `upsert_vectors` stores the uploaded vectors. |
| `backend/api/main.py` | `POST /manuals/import` takes `file` or `gcs_path`, exactly one. `POST /manuals/import/staged-url?name=<file.zip>` starts a resumable GCS upload and returns `{"url", "gcs_path"}`. |
| `backend/schemas.py` | `ImportManifest`: `manual_id`, `page_count`, `chunk_count`, `vector_dim`, `embed_model`, `files`. |
| `backend/tests/test_import_export.py` | Round-trip, rejection, staged round-trip, exactly-one-source, staging-prefix, staged-url-without-GCS. |

### The manifest

`ImportManifest` holds a SHA-256 per stored file, `page_count`, `chunk_count`,
`vector_dim`, one `embed_model` string, and `files`. The import refuses a zip
when the model name differs, `vector_dim` is not 768, the chunk count does not
match the vectors, a file hash differs, or `source.pdf` does not open. The page
count is recorded, not checked. There is no revision field, so the check is a
name match, not a revision pin (R13).

### Staged uploads

Cloud Run rejects a request body over 32 MiB. The 375-page scanned manual
exports at about 67 MB. Its `source.pdf` alone is 62,788,551 bytes, so `file=`
cannot carry it.

```bash
gcloud storage ls -l gs://manualchat-data/manuals/46c1ff12-4432-490a-92d4-3ba882a1b891/source.pdf
# 62788551  ...  source.pdf
```

1. `POST /manuals/import/staged-url?name=<file.zip>` returns `{"url",
   "gcs_path"}`. `url` is a GCS resumable-upload session; `gcs_path` starts with
   `imports/`.
2. The client PUTs the zip bytes to `url`.
3. `POST /manuals/import` with `gcs_path` and `vehicle_id`.

`gcs_path` is refused unless it starts with `imports/`, so it cannot read other
bucket objects. The staged object is deleted only after a successful import.
The steps are in `DEPLOY_RUNBOOK_GCP.md`.

## Milestone 3: online ingest job (not started)

Move ingest to a Cloud Run Job that writes the same zip to GCS. The serving
service then imports it. No job exists. A `backend/Dockerfile.ingest` and a
Cloud Run Job are the work.

## One-time setup (already done)

`DEPLOY_RUNBOOK_GCP.md` holds the commands. The project has `run`, `cloudbuild`,
`artifactregistry`, `secretmanager`, `storage`, and `iamcredentials` enabled.

```bash
gcloud projects get-iam-policy manualchat-516620 \
  --flatten="bindings[].members" \
  --filter="bindings.members:manualchat-deploy@" \
  --format="value(bindings.role)"
# roles/artifactregistry.writer
# roles/cloudbuild.builds.editor
# roles/run.admin
# roles/secretmanager.secretAccessor
# roles/storage.admin
```

The bucket has uniform bucket-level access on, public access prevention
enforced, and project-level IAM only. Versioning is off. The three secrets hold
the OpenRouter key, the Qdrant key, and the Qdrant endpoint.

The image is built and pushed from the local machine.
`gcloud builds list --project manualchat-516620` returns no build, which matches
that. `backend/Dockerfile` needs BuildKit for its `RUN --mount=type=cache` line,
so do not switch to a Cloud Build worker without checking that line first. That
failure is unverified: no Cloud Build run exists to confirm it.

## Access control (Firebase Auth, R12 alternative)

IAP cannot protect Firebase Hosting (it is a GCP external load balancer
feature), so R12 is implemented as Firebase Auth instead: Google **and**
Email/Password sign-in mint a Firebase ID token, `frontend/lib/api.ts` sends it
as a Bearer header, and `backend/auth.py` verifies it (`aud` =
`FIREBASE_PROJECT_ID`) then checks the email against `AUTH_ALLOWED_EMAILS`. The
gate is off unless `AUTH_ENABLED=true`.

**Decision (chosen 2026-12-04, user sign-off).** The Cloud Run service runs
`--allow-unauthenticated`, so Google's fronting IAM lets every request through
and `backend/auth.py` is the sole gate. IAM `roles/run.invoker` is granted to
`allUsers`. Verified on the live revision:

| Caller | Token | `/models` |
|---|---|---|
| anonymous | — | 401 (app-layer gate) |
| browser | Firebase ID token, non-allowlisted email | 401 `email is not allowed` |
| browser | Firebase ID token, allowlisted email | 200 |
| `gcloud` | identity token (Firebase JWT, not identity token) | 401 (gate rejects) |

CORS allows the live origin and the staging channel origin, nothing else:
`CORS_ORIGINS=https://manualchat-516620.web.app,https://manualchat-516620--staging-gtoeff13.web.app`.
A preflight from either origin gets 200 with the right `access-control-*`
headers, and any other origin is refused. The staging origin changes whenever
the preview channel is deleted and recreated, so `deploy-staging` reads the
channel URL first and puts it in the revision's `CORS_ORIGINS`. A manual deploy
does not do that step; see [Frontend (deployed)](#frontend-deployed).

## Frontend (deployed)

The static export is published on Firebase Hosting.

| Part | Value |
|---|---|
| Live URL | `https://manualchat-516620.web.app` |
| Staging URL | `https://manualchat-516620--staging-gtoeff13.web.app` (preview channel, 30-day expiry) |
| Config | `frontend/firebase.json` (public `out`, cleanUrls, SPA rewrite, `X-Frame-Options: DENY`) |
| Build | `next build` with `output: "export"`; `frontend/out` is the artifact |
| Deploy | `frontend/deploy.sh [--channel CHANNEL]` (default `staging`) |
| Env | `frontend/.env.example` (all values public-by-design; no secret in the bundle) |

### Environments

| Environment | Frontend | Backend |
|---|---|---|
| Production | `https://manualchat-516620.web.app`, channel `live` | 100% traffic on the promoted revision |
| Staging | `https://manualchat-516620--<suffix>.web.app`, channel `staging` | `--no-traffic --tag staging` revision |

Staging uses a Firebase preview channel, so its URL gets a random suffix and
expires after 30 days. A push to `main` resets the pointer. Do not hardcode the
suffix anywhere except `CORS_ORIGINS`, which `deploy-staging` rewrites on each
run.

### Deploying by hand

`.github/workflows/deploy.yml` runs on a push to `main` and deploys staging
automatically. It does not run on a feature branch, so to preview a branch,
build and deploy it yourself:

```bash
cd frontend
GOOGLE_APPLICATION_CREDENTIALS=$HOME/.config/gcloud/application_default_credentials.json \
NEXT_PUBLIC_BACKEND_URL=https://manualchat-api-jox7caakiq-ue.a.run.app \
./deploy.sh --channel staging
```

`deploy.sh` exports the public `NEXT_PUBLIC_FIREBASE_*` values before it builds,
and it needs an identity with Firebase Hosting access. Application Default
Credentials from `gcloud auth application-default login` work.

**Build with those values set.** They are inlined at build time. An export built
without them has no Firebase config, so the auth bridge never starts, every API
call goes out anonymous, and the backend answers 401. FastAPI does not attach
CORS headers to a 401, so the browser reports the 401 as a CORS failure. The app
looks misconfigured; the cause is a build made without the env. If a staging
deploy throws CORS errors, check the export first:

```bash
# Run from the repo root. A match means the Firebase config is inlined.
grep -rl "AIzaSy" frontend/out/_next/static/chunks/
```

### CI/CD: staging then manual promotion

`.github/workflows/deploy.yml` builds the backend image and the frontend export
once, deploys both to staging, tests staging, and stops. A human promotes the
tested pair to production.

| Step | Trigger | What happens |
|---|---|---|
| staging | push to `main`, or `workflow_dispatch` with `target=staging` | New revision at `--no-traffic --tag staging`; Firebase channel `staging` |
| smoke test | after staging | `/health` must be 200 and `/models` must be 401 without a token; `/health` version must equal `VERSION` |
| production | `workflow_dispatch` with `target=production` | Traffic moves to the staged revision; channel `staging` cloned to `live`; the commit is tagged `vX.Y.Z` |

Promotion reuses the artifact staging already tested; it does not rebuild. The
smoke test blocks a promote when staging fails. Auth is Workload Identity
Federation: GitHub presents an OIDC token, and `gha-deploy` impersonates the
runtime service account. No service-account key exists.

## Not done

| Item | State |
|---|---|
| Milestone 3 | Online ingest job on Cloud Run (not started). |

## Tests

The suite runs inside the dev image, because the ingest tests import Docling.
Run from `backend/`: the image also bakes a copy of `pyproject.toml` at `/app`,
and that copy is older than the `ingest` group.

```bash
docker compose run --rm backend sh -c \
  'cd backend && uv sync --frozen --group ingest --group dev && uv run --no-sync pytest -q'
# 145 passed, 1 deselected
```

## Ratified deployment decisions

`DECISIONS.md` holds the rows. R1 gives the regions, R11 the Qdrant tier, R12
the access model, R13 the embedding check, R14 the payload indexes, and R15 the
staged upload.
