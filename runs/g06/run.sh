#!/usr/bin/env bash
# G-06 Cloud Run 部署 Agent 服务端点并压测 1,000 次请求
# 部署走仓内 deploy/cloudrun/deploy.sh；本脚本补仓库创建、压测与清理。
set -euo pipefail
PROJECT_ID="${PROJECT_ID:?set PROJECT_ID}"
REGION="${REGION:-asia-east2}"
DRY_RUN="${DRY_RUN:-1}"
MODE="${1:-all}"
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
OUT_DIR="$(cd "$(dirname "$0")" && pwd)/output"
mkdir -p "${OUT_DIR}"
run() { echo "+ $*"; if [ "${DRY_RUN}" = "0" ]; then "$@"; fi; }
note() { echo "# $*"; }

setup() {
  run gcloud artifacts repositories create cloud-ops --project "${PROJECT_ID}" \
    --repository-format docker --location "${REGION}" --description "cloud-agent-ops images"
  note "部署：PROJECT_ID=${PROJECT_ID} REGION=${REGION} bash ${ROOT}/deploy/cloudrun/deploy.sh（输出修订号存 output/revision.txt）"
  if [ "${DRY_RUN}" = "0" ]; then
    (cd "${ROOT}" && PROJECT_ID="${PROJECT_ID}" REGION="${REGION}" bash deploy/cloudrun/deploy.sh) | tee "${OUT_DIR}/revision.txt"
  fi
}
verify() {
  note "取服务 URL 后压测 1,000 次健康/任务请求，记录延迟分布存 output/latency.csv（工具：hey 或自写脚本，执行时定版并记版本）"
  run gcloud run services describe cloud-ops-agent --project "${PROJECT_ID}" --region "${REGION}" --format "value(status.url,status.latestReadyRevisionName)"
  note "压测后截费用页存 output/（预期落在每月免费额度内）"
}
cleanup() {
  run gcloud run services delete cloud-ops-agent --project "${PROJECT_ID}" --region "${REGION}" --quiet
  run gcloud artifacts repositories delete cloud-ops --project "${PROJECT_ID}" --location "${REGION}" --quiet
  note "删服务与镜像仓库；删后 run services list 与 artifacts repositories list 核对为空"
}
case "${MODE}" in
  setup) setup ;; verify) verify ;; cleanup) cleanup ;;
  all) setup; verify; note "cleanup 在第 2 波释放核对时执行" ;;
  *) echo "unknown mode: ${MODE}" >&2; exit 2 ;;
esac
