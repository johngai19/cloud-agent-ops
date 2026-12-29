#!/usr/bin/env bash
# 渲染原生清单：把占位 PROJECT_ID 换成实际项目 ID，输出多文档 YAML 到标准输出。
# 用法：PROJECT_ID=... ./render.sh | kubectl apply -f -
set -euo pipefail
PROJECT_ID="${PROJECT_ID:?set PROJECT_ID}"
cd "$(dirname "$0")/manifests"

for file in *.yaml; do
  echo "---"
  sed "s/PROJECT_ID/${PROJECT_ID}/g" "${file}"
done
