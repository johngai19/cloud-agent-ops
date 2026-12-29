#!/usr/bin/env bash
# G-07 GKE 单区 Standard 集群：e2-small x2 节点池（不开自动扩缩），滚动更新与回滚各一次，运行 8 小时
# 集群定义与 infra/cluster 对齐；工作负载用 deploy/gke 清单/Helm 图表。
set -euo pipefail
PROJECT_ID="${PROJECT_ID:?set PROJECT_ID}"
REGION="${REGION:-asia-east2}"
ZONE="${ZONE:-${REGION}-a}"
DRY_RUN="${DRY_RUN:-1}"
MODE="${1:-all}"
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
OUT_DIR="$(cd "$(dirname "$0")" && pwd)/output"
mkdir -p "${OUT_DIR}"
run() { echo "+ $*"; if [ "${DRY_RUN}" = "0" ]; then "$@"; fi; }
note() { echo "# $*"; }

setup() {
  run gcloud container clusters create cloud-ops-gke --project "${PROJECT_ID}" \
    --zone "${ZONE}" --machine-type e2-small --num-nodes 2 \
    --release-channel regular --workload-pool "${PROJECT_ID}.svc.id.goog" \
    --labels book=cloud-agent-ops,workload=agent,team=platform,env=prod
  run gcloud container clusters get-credentials cloud-ops-gke --project "${PROJECT_ID}" --zone "${ZONE}"
  run kubectl apply -f "${ROOT}/deploy/gke/manifests/"
  run kubectl rollout status deployment/cloud-ops-agent
}
verify() {
  note "滚动更新：改镜像标签后 apply，记录 rollout history；随后 rollout undo 回滚，各存一份输出"
  run kubectl rollout history deployment/cloud-ops-agent
  run kubectl rollout undo deployment/cloud-ops-agent
  run kubectl rollout status deployment/cloud-ops-agent
  run kubectl get nodes -o wide
}
cleanup() {
  run kubectl delete -f "${ROOT}/deploy/gke/manifests/"
  run gcloud container clusters delete cloud-ops-gke --project "${PROJECT_ID}" --zone "${ZONE}" --quiet
  note "删集群后查 container clusters list 与 compute instances list，确认无残留节点池/节点实例"
}
case "${MODE}" in
  setup) setup ;; verify) verify ;; cleanup) cleanup ;;
  all) setup; verify; note "集群满 8 小时后执行 cleanup；管理费预期由每账号每月 74.40 美元免费额度抵扣" ;;
  *) echo "unknown mode: ${MODE}" >&2; exit 2 ;;
esac
