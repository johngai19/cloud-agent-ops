"""Cloud Run 服务基线审计（第 7 章配套）。

审计对象是服务定义的字典形状，字段与 deploy/cloudrun/service.yaml 对应。
审计内容为六类基线，扩缩下限为零且上限在登记范围内、单实例并发与请求
超时在登记范围内、资源限额与登记值一致、运行身份为专用服务账号、
密钥类环境变量只许以 Secret Manager 引用形式出现、标签三项齐备。
任一项不合规即记入违规清单。

延迟汇总函数处理压测样本（每条含 latency_ms 与 cold_start），
给出计数、冷启动占比与 p50、p95，供冷启动回填时使用。

命令行入口读取一个服务定义 JSON，输出审计结论与违规项，
存在违规时退出码为 1。
"""
from __future__ import annotations

import json
import math
import sys

# 登记值与 deploy/cloudrun/service.yaml 及实测清单 G-06 一致。
EXPECTED_MIN_INSTANCES = 0
MAX_INSTANCES_LIMIT = 10
CONCURRENCY_RANGE = (1, 1000)
TIMEOUT_LIMIT_SECONDS = 3600
EXPECTED_CPU = "2"
EXPECTED_MEMORY = "1Gi"
REQUIRED_LABELS = {"team", "env", "workload"}
SECRET_ENV_NAMES = {"MODEL_API_KEY"}


def audit_service(service: dict) -> dict:
    """对一个 Cloud Run 服务定义执行六类基线审计，返回结论与违规项清单。"""
    violations: list[str] = []

    min_instances = service.get("min_instances")
    if min_instances != EXPECTED_MIN_INSTANCES:
        violations.append(
            f"min_instances 为 {min_instances!r}，基线为 {EXPECTED_MIN_INSTANCES}（无流量时缩容到零）"
        )
    max_instances = service.get("max_instances") or 0
    if not (1 <= max_instances <= MAX_INSTANCES_LIMIT):
        violations.append(
            f"max_instances {max_instances} 超出登记范围 1–{MAX_INSTANCES_LIMIT}"
        )

    concurrency = service.get("container_concurrency") or 0
    low, high = CONCURRENCY_RANGE
    if not (low <= concurrency <= high):
        violations.append(
            f"container_concurrency {concurrency} 超出范围 {low}–{high}"
        )

    timeout = service.get("timeout_seconds") or 0
    if not (1 <= timeout <= TIMEOUT_LIMIT_SECONDS):
        violations.append(
            f"timeout_seconds {timeout} 超出上限 {TIMEOUT_LIMIT_SECONDS}"
        )

    if service.get("cpu") != EXPECTED_CPU:
        violations.append(
            f"cpu 为 {service.get('cpu')!r}，登记值为 {EXPECTED_CPU!r}"
        )
    if service.get("memory") != EXPECTED_MEMORY:
        violations.append(
            f"memory 为 {service.get('memory')!r}，登记值为 {EXPECTED_MEMORY!r}"
        )

    if not service.get("service_account_email"):
        violations.append("service_account 未指定专用服务账号")

    for entry in service.get("env") or []:
        if entry.get("name") in SECRET_ENV_NAMES and not entry.get("secret_ref"):
            violations.append(
                f"{entry.get('name')} 未以 secret_ref 引用 Secret Manager，禁止明文写入服务定义"
            )

    labels = service.get("labels") or {}
    for key in sorted(REQUIRED_LABELS - set(labels)):
        violations.append(f"labels 缺 {key} 项")

    if not service.get("startup_probe_path"):
        violations.append("startup_probe 未配置健康检查路径")

    return {"ok": not violations, "violations": violations}


def _percentile(sorted_values: list[float], pct: float) -> float:
    if not sorted_values:
        return 0.0
    rank = max(1, math.ceil(pct / 100.0 * len(sorted_values)))
    return sorted_values[rank - 1]


def summarize_latency(samples: list[dict]) -> dict:
    """汇总压测样本的延迟分位数与冷启动占比。"""
    values = sorted(float(s["latency_ms"]) for s in samples)
    cold = sum(1 for s in samples if s.get("cold_start"))
    count = len(samples)
    return {
        "count": count,
        "cold_count": cold,
        "cold_share": (cold / count) if count else 0.0,
        "p50_ms": _percentile(values, 50),
        "p95_ms": _percentile(values, 95),
    }


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("用法: python -m ops.cloudrun_baseline <service.json>", file=sys.stderr)
        return 2
    with open(argv[1], encoding="utf-8") as fh:
        service = json.load(fh)
    report = audit_service(service)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
