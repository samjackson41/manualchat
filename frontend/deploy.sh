#!/usr/bin/env bash
# Build and deploy the ManualChat frontend to Firebase Hosting.
#
# Reproducible from a clean checkout. Requires:
#   - Node/npm (frontend deps installed)
#   - firebase-tools (npx firebase-tools)
#   - a service-account key with roles/firebase.admin, exported as
#     GOOGLE_APPLICATION_CREDENTIALS
#
# All NEXT_PUBLIC_* values are public-by-design (see lib/firebase.ts); no secret
# ever reaches the bundle. The backend URL is pinned here; it is the only knob
# that changes between environments.
#
# Usage:
#   ./deploy.sh [--channel live]
#   (default channel is "staging": https://manualchat-516620--staging.web.app)

set -euo pipefail

cd "$(dirname "$0")"

PROJECT_ID="manualchat-516620"
BACKEND_URL="${NEXT_PUBLIC_BACKEND_URL:-https://manualchat-api-jox7caakiq-ue.a.run.app}"

# Public-by-design Firebase web app config (see backend/auth.py: audience is the
# project id, access is enforced by Firebase Auth + the email allowlist).
export NEXT_PUBLIC_FIREBASE_API_KEY="AIzaSyAnVPTgNUTqWpZCr7zWHEtp3JIWoJ58O8Q"
export NEXT_PUBLIC_FIREBASE_AUTH_DOMAIN="manualchat-516620.firebaseapp.com"
export NEXT_PUBLIC_FIREBASE_PROJECT_ID="$PROJECT_ID"
export NEXT_PUBLIC_FIREBASE_APP_ID="1:761625447878:web:119f44cd67a73c65f6f6c7"
export NEXT_PUBLIC_BACKEND_URL="$BACKEND_URL"

CHANNEL="staging"
if [[ "${1:-}" == "--channel" ]]; then
  CHANNEL="${2:?missing channel name}"
fi

npm run build

if [[ "$CHANNEL" == "live" ]]; then
  # Publish to the default site's live URL (https://$PROJECT_ID.web.app).
  npx firebase-tools deploy --only "hosting:$PROJECT_ID" --project "$PROJECT_ID"
else
  # Preview channel: a temporary http://$PROJECT_ID--$CHANNEL-XXXX.web.app URL.
  npx firebase-tools hosting:channel:deploy "$CHANNEL" --project "$PROJECT_ID"
fi

echo "Deployed. Channel: $CHANNEL"
echo "Live URL:     https://$PROJECT_ID.web.app"
[[ "$CHANNEL" != "live" ]] && echo "Preview URL:  https://$PROJECT_ID--$CHANNEL*.web.app (see output above)"
