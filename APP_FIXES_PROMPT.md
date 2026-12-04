# Task: fix the app defects found during the GCP deployment

You are working in `/home/sam/dev/manualchat-workspace/manualchat`. The backend is
deployed to Cloud Run (`manualchat-api`, `us-east1`) and verified working from the
command line. The **browser app does not work against it**, and several routes are
broken in the cloud environment while passing locally. Fix the app.

This is a code task, not a docs task. A separate prompt covers doc reconciliation;
do not rewrite the docs beyond the minimum needed for anything you change.

## Verified defects

Each was confirmed by reading the code and querying the live service. Repair the
cause, not the symptom.

### P0 — the browser cannot talk to the deployed API at all

1. **`CORS_ORIGINS` is not set on the deployed revision.** `backend/config.py:101`
   defaults it to localhost only, and `backend/api/main.py:45` passes that list to
   `CORSMiddleware`. The live revision's env is exactly: `STORAGE_BACKEND`,
   `GCS_BUCKET`, `GOOGLE_CLOUD_PROJECT`, `QDRANT_URL`, plus the two secret refs. So
   every browser call is blocked at preflight. Note the localhost default is correct
   for dev — do not change the default; fix the deployment and make the failure loud.

2. **The frontend sends no credentials and the API requires them.** Every call in
   `frontend/lib/api.ts` is a bare `fetch` with no `Authorization` header, no
   `credentials: "include"` (grep confirms: the only headers set are
   `Content-Type`). The service is `--no-allow-unauthenticated`, so it returns 403 to
   anything without a Google identity token. `frontend/lib/pdf-cache.ts` compounds
   this: it calls `fetch(manualPagesUrl(...))` and `fetch(manualPdfUrl(...))` with no
   headers either, so page images and the PDF fail the same way. Any fix must cover
   the asset loads, not just the JSON calls.

3. **There is no auth layer in the app at all.** No sign-in, no token storage, no
   request interceptor, no 401/403 handling in the UI. R12 requires IAP plus an email
   allowlist on both the API and the frontend origin, with no shared API key in the
   bundle.

   **This conflicts with the current architecture, and you must surface it rather
   than silently pick.** IAP is a feature of GCP external HTTPS load balancers. It
   cannot protect Firebase Hosting, which is what `frontend/firebase.json` targets.
   So "IAP on the frontend origin" is not achievable as configured. The coherent
   design is one external HTTPS load balancer with two backends: a serverless NEG to
   Cloud Run for the API, and a backend bucket for the static export, then IAP with
   one OAuth brand and one allowlist on both. That also removes the CORS problem
   entirely if the API is mounted under a same-origin path such as `/api/*`, and it
   removes the need for the client to hold any token.

   Implement the path-based single-origin design **if** the user confirms they accept
   moving off Firebase Hosting. Until then, do the parts that are safe either way
   (see "Do first"). State the trade-off plainly in your report; do not present a
   half-auth design as R12 satisfied.

### P1 — correctness: failed imports leave corrupt state

4. **`POST /manuals/import` writes before it validates the vector upsert.**
   In `backend/api/main.py`, the order is: `storage.store_manual(...)` (writes
   `source.pdf` and `manual.json`), `storage.update_manual(...)`, write the extra
   files, write `chunks.json`, write `vectors.npz`, then
   `retrieval.upsert_vectors(...)` last. Any failure after the first write leaves a
   manual record with no Qdrant points — a record that lists in the UI and returns
   zero search results forever. This actually happened twice during deployment and had
   to be cleaned up by hand (two orphans with 0 points). Make the import atomic: on
   any failure, delete the manual and its prefix, then re-raise. Same for a staged
   object: today `delete_staged` runs only on success, so a failed import leaks the
   zip in the bucket.

5. **`POST /manuals/import` has no duplicate check, but `POST /manuals` does.**
   `create_manual` calls `storage.find_duplicate(vehicle_id, content_hash)` and
   returns 409. The import path computes no content hash from the zip and never
   checks, so importing the same zip twice silently creates two manuals with
   duplicate vectors. Reuse the same rule and the same 409 message shape.

6. **`POST /manuals` cannot work in the deployed image.** The serving image runs
   `uv sync --frozen --no-dev --no-group ingest` (`backend/Dockerfile:22`), so Docling
   is absent. `backend/api/main.py:114` still exposes the route, and its background
   task reaches Docling through `backend/ingest.py`, so an upload there ends in
   `status="error"` with an ImportError in the logs. The route must refuse cleanly when
   the pipeline is unavailable — detect the missing ingest dependencies at startup and
   return a clear 501 or 503 explaining that this deployment serves pre-processed
   manuals only, instead of accepting the upload and marking it failed.

### P2 — the import capability is not reachable from the product

7. **No client for the deployed import path.** `frontend/components/manual-upload.tsx`
   accepts `application/pdf` only (`accept="application/pdf"`). There is no zip
   import in the UI, no caller for `POST /manuals/import`, and no caller for
   `POST /manuals/import/staged-url`. So the one ingest route that works in the cloud
   is unreachable except by curl. Add a zip import flow, including the staged upload
   for large files: request a staged URL, PUT the bytes to it, then import by
   `gcs_path`. Report upload progress — a 67 MB PUT with no progress is unusable.

8. **Hardening on the two new endpoints.** `POST /manuals/import/staged-url` hands out
   a write-capable upload URL to any authenticated caller, with no size cap and no
   expiry. `POST /manuals/import` then decompresses an attacker-supplied zip into a 1
   GiB container. Add a declared size limit, an expiry on the session, and a bound on
   decompressed size and member count before extracting.

## Do first (safe regardless of the architecture decision)

These need no confirmation and should land first:

- Wire `Authorization` (or same-origin via the proxy) through **one** place in
  `frontend/lib/api.ts`, and make `frontend/lib/pdf-cache.ts` use it too, instead of
  adding headers ad hoc at each call site. A shared `authFetch` or an injectable
  fetch keeps the pdf cache honest.
- Add explicit, tested 401/403 handling so an unauthenticated browser gets a clear
  "sign in again" path rather than a silent empty UI.
- Make a CORS misconfiguration fail loudly at startup rather than silently blocking
  every browser call: if the process looks like a deployment and `CORS_ORIGINS` is
  unset or still localhost, log a prominent warning.
- Fix P1 items 4, 5, 6 — they are independent of auth.
- Write the tests for all of the above (see below).

## Tests

Follow the existing style in `backend/tests/` (`TestClient`, real code paths, no
mocks except where a boundary genuinely cannot be reached).

Required:
- import failure after `store_manual` leaves **no** manual record and no objects
  under that manual's prefix;
- a failed staged import deletes the staged object;
- duplicate zip import returns 409;
- `POST /manuals` returns the new unavailable-pipeline status when Docling is absent,
  and does not create a record;
- staged-url is refused when over the size limit;
- existing 139 tests still pass, and the import round-trip and rejection tests must
  not regress.

For the frontend, test what is testable without a browser: that every exported client
function routes through the shared authorized fetch, and that `pdf-cache` does too.
If the repo has no frontend test runner, say so and report what you added instead.

## Constraints

- Do not weaken access control to make the browser work. No API key in the bundle, no
  `--allow-unauthenticated`, no `allow_origins=["*"]` — R12 is explicit about this and
  a wildcard on a private API is exactly the bug to avoid.
- Do not commit, push, or deploy. Produce the code and the tests; leave deployment to
  a reviewed step.
- Verify each claim against the code before acting on it. If something in this brief
  is wrong, fix the brief and say so.
- Keep the existing house style: short functions, comment only non-obvious invariants
  (for example why the import must delete its prefix on failure).

## Report back

Give: a table of `defect → root cause → fix → test that covers it`; the architecture
decision you are blocked on and the exact question you need answered; anything you
changed that this brief did not ask for; and confirmation of the test run. State
clearly which defects are fixed and which remain open.
