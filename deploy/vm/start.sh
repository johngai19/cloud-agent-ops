#!/usr/bin/env bash
# 虚拟机形态启动：拉起 Agent 与网关，等待健康检查通过。
set -euo pipefail
cd "$(dirname "$0")"
docker compose up -d --build
for i in $(seq 1 30); do
  if curl -fsS localhost:8080/healthz >/dev/null && curl -fsS localhost:4000/health/liveliness >/dev/null; then
    echo "agent and gateway are healthy"
    exit 0
  fi
  sleep 2
done
echo "health check timed out" >&2
exit 1
