#!/usr/bin/env bash
# Cloud Run 形态部署：构建镜像、推送、部署两个服务并输出修订号。
# 用法：PROJECT_ID=... REGION=asia-east2 ./deploy.sh
set -euo pipefail
PROJECT_ID="${PROJECT_ID:?set PROJECT_ID}"
REGION="${REGION:-asia-east2}"
REPO="${REGION}-docker.pkg.dev/${PROJECT_ID}/cloud-ops"
cd "$(dirname "$0")/../.."

gcloud builds submit --tag "${REPO}/agent:latest" --project "${PROJECT_ID}" .
gcloud run services replace deploy/cloudrun/service.yaml \
  --region "${REGION}" --project "${PROJECT_ID}"
gcloud run services describe cloud-ops-agent \
  --region "${REGION}" --project "${PROJECT_ID}" \
  --format 'value(status.latestReadyRevisionName)'
