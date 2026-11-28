#!/usr/bin/env bash
# Deploys the app to Google Cloud Run. Safe to run again (also how you deploy an update).
#
#   deploy/deploy_cloud_run.sh PROJECT_ID GOOGLE_ACCOUNT
#
# Both are required on purpose, so nothing lands in whatever project or account gcloud happens to use.
# The first run stops and asks you to create the two secrets; run it again after that.
set -euo pipefail

PROJECT="${1:?usage: deploy_cloud_run.sh PROJECT_ID GOOGLE_ACCOUNT}"
ACCOUNT="${2:?usage: deploy_cloud_run.sh PROJECT_ID GOOGLE_ACCOUNT}"
export SERVICE=airport-agent
REGION=us-central1
cd "$(dirname "$0")/.."

g() { gcloud "$@" --project="$PROJECT" --account="$ACCOUNT"; }

NUMBER="$(g projects describe "$PROJECT" --format='value(projectNumber)')"
URL="https://$SERVICE-$NUMBER.$REGION.run.app"
export IMAGES="$REGION-docker.pkg.dev/$PROJECT/$SERVICE"
export BUCKET="$PROJECT-$SERVICE-data"
export SERVICE_ACCOUNT="$SERVICE@$PROJECT.iam.gserviceaccount.com"

g services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com \
  secretmanager.googleapis.com storage.googleapis.com iam.googleapis.com

# New projects: the account Cloud Build runs as may not read the uploaded source or push images until given this role
g projects add-iam-policy-binding "$PROJECT" --member="serviceAccount:$NUMBER-compute@developer.gserviceaccount.com" \
  --role=roles/cloudbuild.builds.builder --condition=None >/dev/null

g artifacts repositories describe "$SERVICE" --location="$REGION" >/dev/null 2>&1 ||
  g artifacts repositories create "$SERVICE" --location="$REGION" --repository-format=docker
g iam service-accounts describe "$SERVICE_ACCOUNT" >/dev/null 2>&1 ||
  g iam service-accounts create "$SERVICE"
g storage buckets describe "gs://$BUCKET" >/dev/null 2>&1 ||
  g storage buckets create "gs://$BUCKET" --location="$REGION" --uniform-bucket-level-access --public-access-prevention

missing=0
for secret in anthropic-api-key streamlit-secrets; do
  g secrets describe "$secret" >/dev/null 2>&1 || { echo "Missing secret: $secret"; missing=1; }
done
if [ "$missing" = 1 ]; then
  echo
  echo "Create the secrets (see docs/DEPLOYMENT.md, 'Cloud Run'), then run this again."
  echo "Your app address will be: $URL"
  echo "Redirect URI for Google sign-in: $URL/oauth2callback"
  exit 1
fi

for secret in anthropic-api-key streamlit-secrets; do
  g secrets add-iam-policy-binding "$secret" --member="serviceAccount:$SERVICE_ACCOUNT" \
    --role=roles/secretmanager.secretAccessor >/dev/null
done
g storage buckets add-iam-policy-binding "gs://$BUCKET" --member="serviceAccount:$SERVICE_ACCOUNT" \
  --role=roles/storage.objectUser >/dev/null

# Start with the public data already on this computer, so the first visit does not wait for downloads
if [ -f backend/snapshot/metadata.json ] && ! g storage ls "gs://$BUCKET/snapshot/metadata.json" >/dev/null 2>&1; then
  g storage cp backend/snapshot/*.csv backend/snapshot/metadata.json "gs://$BUCKET/snapshot/"
fi

g builds submit backend --tag "$IMAGES/backend"
g builds submit frontend --tag "$IMAGES/frontend"

rendered="$(mktemp)"
python3 -c 'import os, string, sys; print(string.Template(sys.stdin.read()).substitute(os.environ))' \
  < deploy/cloud-run.yaml > "$rendered"
g run services replace "$rendered" --region="$REGION"
rm "$rendered"

# Anyone can reach the page; the app itself lets in only the addresses in allowed_emails
g run services add-iam-policy-binding "$SERVICE" --region="$REGION" --member=allUsers --role=roles/run.invoker >/dev/null

echo "Deployed: $URL"
