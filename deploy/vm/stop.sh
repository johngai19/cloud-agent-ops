#!/usr/bin/env bash
# 虚拟机形态停止：停容器，保留数据卷。彻底释放资源走 infra 的销毁流程。
set -euo pipefail
cd "$(dirname "$0")"
docker compose down
