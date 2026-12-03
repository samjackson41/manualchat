# ManualChat GCP deploy runbook

Copy-paste notes for the deployment in `DEPLOYMENT.md`. Project
`manualchat-516620` (name ManualChat, number 761625447878). Cloud Run and GCS
use `us-east1`; Qdrant Cloud uses `us-east4`.

## What is deployed

Checked on 2026-12-03.

| Part | Service | Value |
|---|---|---|
| Compute | Cloud Run `manualchat-api` | `https://manualchat-api-761625447878.us-east1.run.app` |
| Revision | Cloud Run | `manualchat-api-00004-bmg` |
| Image | Artifact Registry | `us-east1-docker.pkg.dev/manualchat-516620/cloud-run-source-deploy/manualchat-api:v2` |
| Files | GCS `manualchat-data` | `US-EAST1`, uniform bucket-level access, public access prevention enforced |
| Search | Qdrant Cloud | `https://f7dd9ce9-c4d6-4ff5-83a7-1dccf51d4f1a.us-east4-0.gcp.cloud.qdrant.io` |
| Secrets | Secret Manager | `openrouter-api-key`, `qdrant-api-key`, `qdrant-url` |
| Deploy SA | IAM | `manualchat-deploy@manualchat-516620.iam.gserviceaccount.com` |

The Qdrant endpoint is not a secret. The Qdrant API key is. Read it from Secret
Manager when a command needs it, and never write it into a file:

```bash
gcloud secrets versions access latest --secret=qdrant-api-key --project manualchat-516620
```

The service runs private (`--no-allow-unauthenticated`). An anonymous call gets
403. Authenticated calls need an identity token:

```bash
TOKEN=$(gcloud auth print-identity-token)
curl -H "Authorization: Bearer $TOKEN" \
  https://manualchat-api-761625447878.us-east1.run.app/health
# {"status":"ok","checks":{"storage":"ok","qdrant":"ok"}}
```

## One-time setup (already done)

These ran once. They are here so a rebuild starts from the same state.

```bash
P=manualchat-516620
gcloud config set project $P

gcloud services enable run.googleapis.com cloudbuild.googleapis.com \
  artifactregistry.googleapis.com secretmanager.googleapis.com \
  storage.googleapis.com iamcredentials.googleapis.com --project $P

gcloud iam service-accounts create manualchat-deploy --project $P
for R in roles/run.admin roles/storage.admin \
         roles/secretmanager.secretAccessor \
         roles/artifactregistry.writer roles/cloudbuild.builds.editor; do
  gcloud projects add-iam-policy-binding $P --member \
    "serviceAccount:manualchat-deploy@$P.iam.gserviceaccount.com" \
    --role "$R" --condition=None
done

gcloud storage buckets create gs://manualchat-data --project $P \
  --location us-east1 --uniform-bucket-level-access
gcloud storage buckets update gs://manualchat-data \
  --public-access-prevention

gcloud secrets create openrouter-api-key --project $P --replication-policy=automatic
gcloud secrets create qdrant-api-key     --project $P --replication-policy=automatic
gcloud secrets create qdrant-url         --project $P --replication-policy=automatic
```

The bucket has uniform bucket-level access on, public access prevention
enforced, and project-level IAM only. Versioning is off.

Add the secret values, never on the command line history you keep:

```bash
printf '%s' "<value>" | gcloud secrets versions add openrouter-api-key --data-file=- --project $P
```

The Qdrant cluster is a Qdrant Cloud free-tier cluster in `us-east4`. Its
endpoint is not secret; its key is.

## Build and deploy the backend

Build the image on the local machine, push it, then deploy the image.

`gcloud builds list --project manualchat-516620` returns no build, which matches
a local build and push. `backend/Dockerfile` needs BuildKit for its
`RUN --mount=type=cache` line, so a Cloud Build worker is not a drop-in
replacement. That failure is unverified: no Cloud Build run exists to confirm
it.

Bump `TAG` on every deploy. `v2` is live and `v1` is the older image. Run this
to see the tags (`v1` is `sha256:a024b937…`, `v2` is `sha256:6a38033c…`):

```bash
gcloud artifacts docker tags list \
  us-east1-docker.pkg.dev/manualchat-516620/cloud-run-source-deploy/manualchat-api
```

A rebuild that keeps an old tag leaves a stale image under a name that looks
current:

```bash
P=manualchat-516620
TAG=v3                     # bump this tag on every deploy
IMG=us-east1-docker.pkg.dev/$P/cloud-run-source-deploy/manualchat-api:$TAG

docker build -f backend/Dockerfile -t $IMG backend
docker push $IMG

gcloud run deploy manualchat-api \
  --image $IMG \
  --region us-east1 \
  --memory 1Gi \
  --timeout 300 \
  --service-account manualchat-deploy@$P.iam.gserviceaccount.com \
  --update-secrets "OPENROUTER_API_KEY=openrouter-api-key:latest,QDRANT_API_KEY=qdrant-api-key:latest" \
  --set-env-vars "STORAGE_BACKEND=gcs,GCS_BUCKET=manualchat-data,GOOGLE_CLOUD_PROJECT=$P,QDRANT_URL=$(gcloud secrets versions access latest --secret=qdrant-url --project $P)" \
  --no-allow-unauthenticated \
  --project $P
```

The live revision sets `QDRANT_URL` inline with the same endpoint the
`qdrant-url` secret holds; the command above reads it from the secret. Either
source works, and the two values match (checked with `gcloud run services
describe`).

`GOOGLE_CLOUD_PROJECT` is set on the live revision. Keep it: the
`google-cloud-storage` client reads the project from the environment.

`CORS_ORIGINS` is not set on the service, so it keeps the `localhost` default.
Do not add it until a frontend host exists, and then set it to that exact
origin.

## Load a manual (zip import)

Ingest happens on a machine with Docling. The deployed image cannot ingest.

1. On the ingest machine, export a zip. A manual that predates M2 has no
   `chunks.json` or `vectors.npz`, so rebuild those from the local Qdrant store
   first. The rebuild does not re-embed, because point ids are deterministic:

   ```bash
   python -m backend.rebuild_from_qdrant <manual_id>
   python -m backend.export <manual_id> <manual_id>.zip
   ```

2. The target vehicle must exist on the service. Create it, or reuse one:

   ```bash
   TOKEN=$(gcloud auth print-identity-token)
   curl -X POST -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
     -d '{"display_name":"Demo"}' \
     https://manualchat-api-761625447878.us-east1.run.app/vehicles
   ```

   The call returns a server-generated `vehicle_id`. Use that id for the
   import.

3. Small zip, up to 32 MiB (the Cloud Run request-body cap): post the file.

   ```bash
   curl -X POST -H "Authorization: Bearer $TOKEN" \
     -F "file=@<manual_id>.zip" -F "vehicle_id=<uuid>" \
     https://manualchat-api-761625447878.us-east1.run.app/manuals/import
   ```

4. Large zip. The 375-page scanned manual exports at 67 MB, over the cap. Ask
   for a resumable upload URL, PUT the zip to it, then import by `gcs_path`:

   ```bash
   RESP=$(curl -s -X POST -H "Authorization: Bearer $TOKEN" \
     "https://manualchat-api-761625447878.us-east1.run.app/manuals/import/staged-url?name=manual.zip")
   URL=$(echo "$RESP" | python3 -c 'import json,sys; print(json.load(sys.stdin)["url"])')
   GCS_PATH=$(echo "$RESP" | python3 -c 'import json,sys; print(json.load(sys.stdin)["gcs_path"])')

   curl -X PUT -H "Content-Type: application/zip" --data-binary @<manual_id>.zip "$URL"

   curl -X POST -H "Authorization: Bearer $TOKEN" \
     -F "gcs_path=$GCS_PATH" -F "vehicle_id=<uuid>" \
     https://manualchat-api-761625447878.us-east1.run.app/manuals/import
   ```

   `gcs_path` must start with `imports/`; anything else is refused. The staged
   object is deleted once the import succeeds. Do not copy the upload `URL`
   into a doc or a ticket: it is a signed, short-lived grant.

The import refuses a zip whose file hashes, chunk count, vector dimension, or
embedding model name do not match the manifest, or whose `source.pdf` does not
open. The page count is recorded, not checked. Only the model name is compared:
there is no revision pin (DECISIONS R13).

`POST /manuals/import` takes exactly one of `file` or `gcs_path`. Neither, or
both, returns 400.

## Frontend (blocked, not deployed)

Nothing is published. Firebase is not added to the project.

`firebase projects:list` answers "No projects found" and `addFirebase` returns
403, so enabling the API did not attach the project. `frontend/firebase.json`
and `frontend/.firebaserc` exist and name `manualchat-516620`, but the project
is not a Firebase project, so a hosting deploy has no target.

Adding Firebase cannot be done from the CLI with the current permissions. It
needs one console step: Project settings, then Add Firebase to this project.
Whether `firebase deploy` then works is **unverified**; it has not been tried.

A build runs:

```bash
cd frontend
NEXT_PUBLIC_BACKEND_URL=https://manualchat-api-761625447878.us-east1.run.app npm run build
```

The app is a static export (`frontend/next.config.mjs` sets
`output: "export"`). `frontend/out/` holds a build. Nothing serves it.

## Access control (R12, not implemented)

The API is private, so the service is not open to the public. Identity-Aware
Proxy with an email allowlist is not built.

IAP on Cloud Run needs a serverless load balancer in front of the service, then
`gcloud beta run services update manualchat-api --iap` (Google's path; not run
here). The `compute` API is not enabled, so no load balancer exists.

`frontend/lib/api.ts` can attach a Bearer token through `setAuthToken`, but no
sign-in flow calls it, so the browser app cannot call the private API, with or
without IAP. A browser build needs an Identity Platform sign-in that mints an
ID token, or a proxy that attaches the IAP assertion.

The backend answers only to a `gcloud` identity token.