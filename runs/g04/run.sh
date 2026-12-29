#!/usr/bin/env bash
# G-04 Compute Engine e2-small 部署 Agent 与网关（累计 40 小时包络）
# 参数与 DRY_RUN 口径同 g03/run.sh。G-11、G-12 复用本实例。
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
  run gcloud compute addresses create cloud-ops-vm-ip --project "${PROJECT_ID}" --region "${REGION}"
  run gcloud compute instances create cloud-ops-agent-vm \
    --project "${PROJECT_ID}" --zone "${ZONE}" --machine-type e2-small \
    --image-family debian-13 --image-project debian-cloud \
    --boot-disk-size 20GB --boot-disk-type pd-balanced --tags cloud-ops-vm \
    --address cloud-ops-vm-ip \
    --labels book=cloud-agent-ops,workload=agent,team=platform,env=prod \
    --metadata enable-oslogin=TRUE
  note "把仓内 deploy/vm 与 gateway 同步到实例后，在实例上执行 deploy/vm/start.sh"
}
verify() {
  note "在实例上或经隧道对静态地址执行（地址从 output/ 或控制台回读）："
  run python3 -m ops.healthcheck --agent-url "http://VM_IP:8080" --gateway-url "http://VM_IP:4000"
  note "Agent 往返一次：POST /tasks 一条无敏感提示词，输出存 output/agent-roundtrip.txt"
  note "账单导出与任务账本就绪后回填第 15 章：python -m ops.task_cost（参数见 README）"
  (cd "${ROOT}" && true)
}
cleanup() {
  run gcloud compute instances delete cloud-ops-agent-vm --project "${PROJECT_ID}" --zone "${ZONE}" --quiet
  run gcloud compute addresses delete cloud-ops-vm-ip --project "${PROJECT_ID}" --region "${REGION}" --quiet
  note "G-11 快照与 G-12 演练须先于本清理完成；删后查 instances/disks/addresses 三表"
}
case "${MODE}" in
  setup) setup ;; verify) verify ;; cleanup) cleanup ;;
  all) setup; verify; note "cleanup 在全书第 1 波收尾、G-11/G-12 完成后单独执行" ;;
  *) echo "unknown mode: ${MODE}" >&2; exit 2 ;;
esac
