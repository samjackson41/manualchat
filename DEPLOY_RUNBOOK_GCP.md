# ManualChat GCP deploy runbook

Copy-paste notes for the deployment in `DEPLOYMENT.md`. Project
`manualchat-516620` (name ManualChat, number 761625447878). Cloud Run and GCS
use `us-east1`; Qdrant Cloud uses `us-east4`.

## What is deployed

Checked on 2026-12-03.

| Part | Service | Value |
|---|---|---|
| Compute | Cloud Run `manualchat-api` | `https://manualchat-api-jox7caakiq-ue.a.run.app` |
| Staging URL | Cloud Run tag | `--tag staging` → `https://staging---manualchat-api-jox7caakiq-ue.a.run.app` (0% traffic) |
| Image | Artifact Registry | `us-east1-docker.pkg.dev/manualchat-516620/cloud-run-source-deploy/manualchat-api:sha-<git-sha>` |
| Files | GCS `manualchat-data` | `US-EAST1`, uniform bucket-level access, public access prevention enforced |
| Search | Qdrant Cloud | `<QDRANT_URL>` |
| Secrets | Secret Manager | `openrouter-api-key`, `qdrant-api-key`, `qdrant-url` |
| Runtime SA | IAM | `manualchat-deploy@manualchat-516620.iam.gserviceaccount.com` |
| CI/CD SA | IAM | `gha-deploy@manualchat-516620.iam.gserviceaccount.com` (WIF only, no key) |

The Qdrant endpoint is not a secret. The Qdrant API key is. Read it from Secret
Manager when a command needs it, and never write it into a file:

```bash
gcloud secrets versions access latest --secret=qdrant-api-key --project manualchat-516620
```

The service runs `--allow-unauthenticated` on purpose. `backend/auth.py` is then
the only gate: it needs a Firebase ID token whose email is on the allowlist.
An anonymous call gets 401 on every route except `/health`:

```bash
curl -i https://manualchat-api-jox7caakiq-ue.a.run.app/models   # 401
curl -i https://manualchat-api-jox7caakiq-ue.a.run.app/health   # 200 {"status":"ok",...}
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

# Large manuals use short-lived GCS URLs. Cloud Run signs these through IAM,
# without a service-account key. Limit impersonation to the runtime SA itself.
gcloud iam service-accounts add-iam-policy-binding \
  manualchat-deploy@$P.iam.gserviceaccount.com \
  --member serviceAccount:manualchat-deploy@$P.iam.gserviceaccount.com \
  --role roles/iam.serviceAccountTokenCreator --project $P

gcloud storage buckets create gs://manualchat-data --project $P \
  --location us-east1 --uniform-bucket-level-access
gcloud storage buckets update gs://manualchat-data \
  --public-access-prevention

# Signed PDF URLs are fetched by the browser. Storage needs CORS as well as the
# API; permit reads only from the app's live and staging frontend origins.
gcloud storage buckets update gs://manualchat-data --cors-file=<(
  printf '%s\n' '[{"origin":["https://manualchat-516620.web.app","https://manualchat-516620--staging-gtoeff13.web.app"],"method":["GET"],"responseHeader":["Content-Length","Content-Type","ETag"],"maxAgeSeconds":3600}]'
)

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

CI tags every image with the full git SHA, so an image name always identifies
its source commit. Keep that convention here: a stale image can then never
masquerade as a current one.

```bash
gcloud artifacts docker tags list \
  us-east1-docker.pkg.dev/manualchat-516620/cloud-run-source-deploy/manualchat-api
```

For a manual build, tag with the commit you are building:

```bash
P=manualchat-516620
TAG=sha-$(git rev-parse HEAD)
IMG=us-east1-docker.pkg.dev/$P/cloud-run-source-deploy/manualchat-api:$TAG

docker build -f backend/Dockerfile -t $IMG backend
docker push $IMG

gcloud run deploy manualchat-api \
  --image $IMG \
  --region us-east1 \
  --memory 2Gi \
  --concurrency 8 \
  --timeout 300 \
  --service-account manualchat-deploy@$P.iam.gserviceaccount.com \
  --update-secrets "OPENROUTER_API_KEY=openrouter-api-key:latest,QDRANT_API_KEY=qdrant-api-key:latest,QDRANT_URL=qdrant-url:latest" \
  --set-env-vars "STORAGE_BACKEND=gcs,GCS_BUCKET=manualchat-data,GOOGLE_CLOUD_PROJECT=$P,AUTH_ENABLED=true,FIREBASE_PROJECT_ID=$P,AUTH_ALLOWED_EMAILS=sfjax4102@gmail.com,sfjaxspam@gmail.com,manualchat-test@manualchat-516620.iam.gserviceaccount.com,CORS_ORIGINS=https://manualchat-516620.web.app" \
  --allow-unauthenticated \
  --project $P
```

All three secrets arrive through `--update-secrets`, so no value is written
into a shell history or a repository file.

This is the emergency path. Normal deploys go through GitHub Actions, which
tags the revision instead of sending traffic to it (see "CI/CD" below).

`GOOGLE_CLOUD_PROJECT` is set on the live revision. Keep it: the
`google-cloud-storage` client reads the project from the environment.

`--allow-unauthenticated` is intentional (gives `roles/run.invoker` to
`allUsers`): `backend/auth.py` is then the sole gate, and only an allowed email
gets through. `CORS_ORIGINS` is a comma-separated string in `backend/config.py`
(a plain URL string is fine; writing it as JSON is not).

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

## Frontend (deployed to Firebase Hosting)

The static export is served at `https://manualchat-516620.web.app`.

CI deploys it (see "CI/CD" below). To deploy by hand, you need a local
credential, and no service-account key is required — your own `gcloud` login is
enough, because firebase-tools falls back to Application Default Credentials:

```bash
gcloud auth application-default login
cd frontend
./deploy.sh               # staging channel (default)
./deploy.sh --channel live
```

`deploy.sh` runs `npm run build` with the public Firebase web-app config and
the backend URL baked in, then `firebase-tools deploy --only hosting`. The
`NEXT_PUBLIC_*` values are public-by-design (see `frontend/lib/firebase.ts` and
`frontend/.env.example`); no secret reaches the bundle. `frontend/firebase.json`
sets the SPA rewrite, `cleanUrls`, and `X-Frame-Options: DENY`.

## CI/CD: staging then manual promotion

`.github/workflows/deploy.yml` builds each artifact once and moves pointers
instead of rebuilding. `ci.yml` still runs lint/tests on pull requests.

| Stage | Trigger | Effect |
|---|---|---|
| version | push to `main` | reads `VERSION`, fails if it is not `MAJOR.MINOR.PATCH` |
| build | push to `main` | image `sha-<git-sha>` pushed; `out/` uploaded as an artifact |
| staging | same run, automatic | Firebase channel `staging`, then a new revision `--no-traffic --tag staging` whose `CORS_ORIGINS` includes that channel's URL |
| smoke | same run, automatic | `/health` must be 200 **and** `/models` must be 401 **and** `/health` must report the `VERSION` value (liveness, auth, version only) |
| production | `workflow_dispatch` → `production` | traffic to the staged revision; channel `staging` cloned to `live`; commit tagged `vX.Y.Z` |

So yes: a merge to `main` deploys to staging automatically. It does **not**
touch production traffic — the revision is created behind a tag at 0% and the
release only moves when a human runs the promote.

### On-demand end-to-end smoke

The automatic `smoke-test-staging` job proves the app is up and the auth gate is
closed. It does not prove the app *answers*. `scripts/smoke.py` does, and runs
on demand against any deployed URL:

| Check | Cost | Proves |
|---|---|---|
| `/health` 200 + `version` = `VERSION` | free | liveness, correct build |
| `/manuals`, `/vehicles` with a token | free | auth gate, GCS and Qdrant data intact |
| `GET /manuals/{id}/pdf`: small streams bytes, large returns a signed URL | free | the viewer's large-PDF path and the `source_bytes` size gate |
| `POST /chat` "What is the spark plug gap?" → `0.030`, a page from the plug table | ~US$0.001 | graph, retrieval, OpenRouter, grounded citation |
| `POST /chat` "how do you change the impeller" | ~US$0.001 | quality regression: a second, multi-tool question must answer, cite a page, and not crash on memory |

Flash makes a full run cost well under US$0.01. `--skip-quality` runs only the
spark-plug call and roughly halves that. The script only calls read endpoints and
chat; it never deletes data. A `503` is retried once (Cloud Run restarted the
instance); a real out-of-memory fails both attempts and stays red.

The spark-plug table repeats on pages 31, 49, and 101 in the service manual, and
the model cites any of them from run to run. The check asserts the value `0.030`
and a page from that set, so a grounded answer always passes; a fabricated page
still fails. The viewer check needs a manual under 30 MiB to stream and one over
it to sign; if the deployment lists no `source_bytes`, it fails as stale.

Run it locally:

```bash
SMOKE_EMAIL=... SMOKE_PASSWORD=... make smoke
# other target / cheaper run / pro model:
SMOKE_EMAIL=... SMOKE_PASSWORD=... make smoke ARGS="--base-url https://... --skip-quality --model ~deepseek/deepseek-pro-latest"
```

Run it from GitHub: **Actions → E2E smoke (on demand) → Run workflow**. Inputs:
`base_url` (blank = the staging tag URL), `model`, `skip_quality`. The job signs
in as the smoke account, prints a `PASS`/`FAIL` line per check, uploads the log,
and fails the run on any failure.

Auth: the smoke account is `manualchat-smoke@example.com`, an email/password
Firebase user created by an admin (email self-signup stays disabled). Its email
is on `AUTH_ALLOWED_EMAILS` in `deploy.yml`; its password lives only as the
`SMOKE_PASSWORD` repo secret (`SMOKE_EMAIL` holds the address). The account has
no IAM role, so it can reach the app layer only. The script signs in with the
public Firebase web API key (`FIREBASE_WEB_API_KEY` repo variable, with the
in-code default) and never stores the token.

`AUTH_ALLOWED_EMAILS` also carries `manualchat-test@…`, the account the
signed-in browser tests use. Both are admin-created Firebase users with no IAM
role, so either can run this script; the `SMOKE_EMAIL` secret picks which one it
signs in as.

### Versions

`VERSION` at the repo root is the source of truth and is `MAJOR.MINOR.PATCH`
(starting at `0.1.0`). Three other files carry a copy because each build
context needs its own — `backend/pyproject.toml`, `backend/version.py` (the
image copies only `backend/`) and `frontend/package.json`. Never edit those by
hand:

```bash
python3 scripts/version.py              # print the current version
python3 scripts/version.py bump patch   # 0.1.0 -> 0.1.1
python3 scripts/version.py bump minor   # 0.1.1 -> 0.2.0
python3 scripts/version.py bump major   # 0.2.0 -> 1.0.0
```

`backend/tests/test_version.py` fails when the copies disagree, so CI catches a
partial bump on the PR. The version surfaces in two places: `GET /health`
returns `{"status": ..., "version": "0.1.0", ...}`, and the running build shows
`v0.1.0 · <short-sha>` under the top bar. The smoke test compares the served
version with `VERSION`, so staging cannot silently run a different build than
the one being promoted.

Producing a release tag is part of promotion, not of building: `vX.Y.Z` is
created on the promoted commit after production verification passes, so a
failed deploy never leaves a tag behind. Re-promoting the same version is a
no-op.

Versioning is repo-wide, not per-app, on purpose: one commit ships one image
and one export, and `deploy.yml` promotes the pair together. Independent
frontend and backend versions would imply they can ship separately, which this
pipeline does not do.

### Promote

Actions → **Deploy to GCP** → *Run workflow* → branch `main`, `target:
production`. Leave `revision` empty to promote whatever the `staging` tag
points at, or name a revision to promote an older one. The job prints the
previous revision in its summary as the rollback target.

### Roll back

Cloud Run keeps old revisions; they are never deleted, so rollback is a pointer
move and takes seconds.

```bash
gcloud run services update-traffic manualchat-api \
  --to-revisions=<previous-revision>=100 \
  --region us-east1 --project manualchat-516620
```

List candidates, newest last:

```bash
gcloud run revisions list --service manualchat-api \
  --region us-east1 --project manualchat-516620
```

Roll the frontend back the same way, by re-releasing an earlier version:

```bash
gcloud alpha firebase hosting releases list --site manualchat-516620
cd frontend
firebase hosting:rollback --project manualchat-516620   # or clone an older version to live
```

Releases are tagged `vX.Y.Z`, so the version a user reports maps to a commit:

```bash
git tag -l 'v*' --sort=-v:refname | head      # newest releases first
git show v0.1.0 --stat                        # what shipped in that release
git describe --tags --always                  # which release a commit is in
```

To roll back to a release that was promoted earlier, find its revision
(`git show v0.1.0` gives the commit; the revision name is on the image tag
`sha-<git-sha>`) and move traffic to it with the command above.

### One-time CI setup (already done)

No service-account JSON key exists anywhere. GitHub proves its identity with an
OIDC token (Workload Identity Federation), which is bound to this repository and
to `refs/heads/main`.

```bash
P=manualchat-516620
REGION=us-east1

gcloud iam service-accounts create gha-deploy --project $P \
  --display-name "GitHub Actions deploy"

gcloud iam workload-identity-pools create github-actions \
  --project $P --location global --display-name "GitHub Actions"
gcloud iam workload-identity-pools providers create-oidc github \
  --project $P --location global \
  --workload-identity-pool github-actions \
  --display-name "GitHub OIDC" \
  --issuer-uri https://token.actions.githubusercontent.com \
  --attribute-mapping "google.subject=assertion.sub,attribute.repository=assertion.repository,attribute.actor=assertion.actor,attribute.ref=assertion.ref,attribute.aud=assertion.aud" \
  --attribute-condition "assertion.repository=='samjackson41/manualchat' && assertion.ref=='refs/heads/main'"

POOL=$(gcloud iam workload-identity-pools describe github-actions \
  --project $P --location global --format 'value(name)')

gcloud iam service-accounts add-iam-policy-binding \
  gha-deploy@$P.iam.gserviceaccount.com --project $P \
  --role roles/iam.workloadIdentityUser \
  --member "principalSet://iam.googleapis.com/${POOL}/attribute.repository/samjackson41/manualchat"

for R in roles/run.developer roles/artifactregistry.writer \
         roles/secretmanager.secretAccessor roles/firebasehosting.admin \
         roles/serviceusage.serviceUsageConsumer; do
  gcloud projects add-iam-policy-binding $P --member \
    "serviceAccount:gha-deploy@$P.iam.gserviceaccount.com" --role $R --condition=None
done

# Deploying *as* the runtime SA requires acting as it.
gcloud iam service-accounts add-iam-policy-binding \
  manualchat-deploy@$P.iam.gserviceaccount.com --project $P \
  --role roles/iam.serviceAccountUser \
  --member "serviceAccount:gha-deploy@$P.iam.gserviceaccount.com"
```

The `attribute-condition` is the security boundary: without it any GitHub
repository could impersonate the CI account. It is checked at token exchange,
before any GCP API call. The workflow also gates the deploy jobs on
`github.ref == 'refs/heads/main'`, so a pull request from a fork can build but
cannot deploy.

`roles/run.developer` covers `services.update` (deploy) but not `setIamPolicy`,
which `--allow-unauthenticated` needs. Rather than grant project-wide
`roles/run.admin`, that one permission is bound to the service alone:

```bash
gcloud run services add-iam-policy-binding manualchat-api \
  --region us-east1 --project $P \
  --member "serviceAccount:gha-deploy@$P.iam.gserviceaccount.com" \
  --role roles/run.admin
```

Repository variables (Settings → Secrets and variables → Actions → Variables).
No secrets, because nothing here is sensitive:

| Variable | Value |
|---|---|
| `GCP_PROJECT_ID` | `manualchat-516620` |
| `GCP_REGION` | `us-east1` |
| `GCP_RUN_SERVICE` | `manualchat-api` |
| `GCP_ARTIFACT_REPO` | `us-east1-docker.pkg.dev/manualchat-516620/cloud-run-source-deploy` |
| `GCP_WIF_PROVIDER` | `projects/761625447878/locations/global/workloadIdentityPools/github-actions/providers/github` |
| `GCP_CI_SA` | `gha-deploy@manualchat-516620.iam.gserviceaccount.com` |
| `GCP_RUN_SA` | `manualchat-deploy@manualchat-516620.iam.gserviceaccount.com` |
| `FIREBASE_SITE` | `manualchat-516620` |

Backend secrets are never copied into GitHub. The deploy step passes
`--update-secrets`, so Cloud Run reads them from Secret Manager at deploy time
through the CI account's `secretmanager.secretAccessor`.

### Cost

About $0/month.

| Item | Cost |
|---|---|
| GitHub Actions on a public repo | free, unmetered |
| WIF and IAM | free |
| Cloud Run (`min-instances=0`) | free tier: 2M requests, 180k vCPU-s, 360k GiB-s per month |
| Firebase Hosting | free Spark plan: 10 GB storage, 360 MB/day transfer |
| Artifact Registry | ~$0–0.10/month for the images kept |
| Secret Manager | free tier covers 3 secrets and 10k access ops |


## Access control (Firebase Auth, R12 alternative)

The API is protected at the app layer by `backend/auth.py`, not by IAP. Enable
both Firebase Auth providers in the Firebase Console (Authentication → Sign-in
method → Google, and Email/Password) — these console steps cannot be automated
for a standalone project (the OAuth brand can't be created via the IAP API:
`Project must belong to an organization`).

The Cloud Run service runs `--allow-unauthenticated` (the runbook's deploy
command above already sets it), so `backend/auth.py` is the sole gate. Verified
2026-12-04 on the live revision:

| Caller | Token | `/models` |
|---|---|---|
| anonymous | — | 401 |
| browser | Firebase ID token, email not in allowlist | 401 `email is not allowed` |
| browser | Firebase ID token, allowlisted email | 200 |
| `gcloud` | identity token | 401 (the gate rejects a non-Firebase JWT) |

A CORS preflight from `https://manualchat-516620.web.app` returns 200 with the
matching `access-control-allow-origin`; any other origin is refused. `/health`
remains open.

### Staging origin

A Firebase preview channel gets a random suffix
(`https://manualchat-516620--staging-gtoeff13.web.app`), so the staging origin
cannot be hardcoded and stay correct. `deploy-staging` therefore deploys the
channel **first**, then reads its URL from the Hosting API, then creates the
Cloud Run revision with both origins:

```
CORS_ORIGINS=https://manualchat-516620.web.app,https://manualchat-516620--staging-gtoeff13.web.app
```

The order matters. A read-only lookup on a project that has no channel yet —
first deploy, or after the 30-day preview channel expires — returns `404`, so
`CORS_ORIGINS` would hold the live origin alone. Without that second origin the
staging page loads but every `/manuals`, `/models`, and `/vehicles` call fails
the preflight: the deploy looks fine, production works, and staging shows no
manuals. To make that unrepresentable, the job fails when the URL is still
missing after deploying the channel, rather than warning and continuing.

Production promotion is unaffected: it only moves traffic, and `live` is already
on the list.

### Sign-up is closed

The Firebase web API key is public by design: it ships in the bundle and in
`frontend/deploy.sh`, and it identifies the project rather than authorizing
anything. It is only meaningful if anonymous sign-up is off and the allowlist
holds. `disabledUserSignup` is `true` on the Identity Platform config, so a
stranger holding the key cannot create an account:

```
curl -X POST "https://identitytoolkit.googleapis.com/v1/accounts:signUp?key=<web-api-key>" \
  -d '{"email":"x@example.invalid","password":"abcde12345"}'
# -> ADMIN_ONLY_OPERATION
```

Keep it that way. Re-enabling email sign-up would let anyone mint a user; the
email allowlist still denies them the API, but the project pays the quota.

Two admin-created accounts do the automated sign-in, both with Firebase
email/password auth, never Google sign-in:

| Account | Used by |
|---|---|
| `manualchat-test@manualchat-516620.iam.gserviceaccount.com` | signed-in browser tests |
| `manualchat-smoke@example.com` | the on-demand e2e smoke test |

Each password belongs only in a secret store. Create or reset an account with
the Firebase Admin SDK, and include its email in `AUTH_ALLOWED_EMAILS` on
staging. Add it to production only when production UI testing is required.
Disable or delete an account when testing is finished. Neither account holds an
IAM role, so both reach the app layer only.

Do not add an HTTP referrer restriction to the key without also allowing
`manualchat-516620.firebaseapp.com` and the `<project>.web.app` /
`<project>--<channel>-<hash>.web.app` origins, or sign-in breaks.
