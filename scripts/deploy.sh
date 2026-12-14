#!/usr/bin/env bash
# One-command manual deploy to Google Cloud Run (builds remotely with Cloud Build;
# no local Docker needed). Requires: gcloud CLI, a GCP project with billing enabled.
#
#   PROJECT_ID=my-project REGION=us-central1 ./scripts/deploy.sh
#   MIN_INSTANCES=1 ...   # keep one instance warm (no cold starts) during a review window
set -euo pipefail

: "${PROJECT_ID:?set PROJECT_ID}"
REGION="${REGION:-us-central1}"
SERVICE="${SERVICE:-portfolio-optimizer}"
MIN_INSTANCES="${MIN_INSTANCES:-0}"

gcloud config set project "$PROJECT_ID"
gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com

gcloud run deploy "$SERVICE" \
  --source . \
  --region "$REGION" \
  --allow-unauthenticated \
  --cpu 1 --memory 1Gi \
  --concurrency 8 \
  --min-instances "$MIN_INSTANCES" --max-instances 3 \
  --timeout 30

URL=$(gcloud run services describe "$SERVICE" --region "$REGION" --format 'value(status.url)')
echo "Deployed: $URL"
curl -fsS "$URL/health" && echo
