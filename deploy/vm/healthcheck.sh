#!/usr/bin/env bash
# 与 ops/healthcheck.py 等价的 shell 版，供没有 Python 环境的跳板机使用。
set -u
fail=0
curl -fsS localhost:8080/healthz >/dev/null || fail=1
curl -fsS localhost:4000/health/liveliness >/dev/null || fail=1
exit $fail
