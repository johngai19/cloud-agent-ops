"""托管 Agent 运行时部署基线审计（第 9 章配套）。

审计对象是部署配置的字典形状，字段与 deploy/agent-runtime/deploy.py
及实测清单 G-13 对应。审计内容为八类基线，区域固定为 asia-east2、
平台追踪开启、依赖版本在登记范围内且避开禁用版本、环境变量只含
登记三项且不带明文密钥、暂存桶为 gs:// 形状、会话清理已登记且
只删已结束会话、模型在役复核已登记且退役型号不在部署内、资源
标签四项齐备。任一项不合规即记入违规清单。

对照汇总函数处理 G-13 的对照行（每条含 form、latency_ms 与
cost_hkd），按形态给出计数、平均延迟与费用合计，供托管与自建
两形态的对照读数回填时使用。

命令行入口读取一个部署配置 JSON，输出审计结论与违规项，
存在违规时退出码为 1。
"""
from __future__ import annotations

import json
import sys

# 登记值与 deploy/agent-runtime/deploy.py、版本台账及实测清单 G-13 一致。
EXPECTED_LOCATION = "asia-east2"
EXPECTED_DISPLAY_NAME = "cloud-ops-agent"
ALLOWED_ENV_VARS = {"MODEL_BASE_URL", "MODEL_NAME", "TOOL_ALLOWED_HOSTS"}
REQUIRED_ENV_VARS = {"MODEL_BASE_URL", "MODEL_NAME", "TOOL_ALLOWED_HOSTS"}
BANNED_LITELLM_VERSIONS = {"1.82.7", "1.82.8", "1.107.0"}
REQUIRED_LABELS = {"team", "env", "workload", "book"}


def _requirement_version(requirements: list, name: str) -> str | None:
    for req in requirements or []:
        if isinstance(req, str) and req.startswith(name):
            return req[len(name):].strip()
    return None


def audit_runtime(deployment: dict) -> dict:
    """对一个托管运行时部署配置执行八类基线审计，返回结论与违规项清单。"""
    violations: list[str] = []

    if deployment.get("display_name") != EXPECTED_DISPLAY_NAME:
        violations.append(
            f"display_name 为 {deployment.get('display_name')!r}，基线为 {EXPECTED_DISPLAY_NAME}"
        )
    if deployment.get("location") != EXPECTED_LOCATION:
        violations.append(
            f"location 为 {deployment.get('location')!r}，基线为 {EXPECTED_LOCATION}"
        )
    if deployment.get("tracing_enabled") is not True:
        violations.append("tracing 未开启，托管部署须启用平台追踪供第 13 章轨迹核对")

    requirements = deployment.get("requirements") or []
    adk_spec = _requirement_version(requirements, "google-adk")
    if adk_spec is None or ">=2" not in adk_spec or "<3" not in adk_spec:
        violations.append(
            f"google-adk 版本范围为 {adk_spec!r}，基线为 >=2,<3（版本台账登记的 ADK 2.x 线）"
        )
    litellm_spec = _requirement_version(requirements, "litellm")
    if litellm_spec is None:
        violations.append("litellm 未在 requirements 中登记")
    else:
        for banned in sorted(BANNED_LITELLM_VERSIONS):
            if banned in litellm_spec:
                violations.append(f"litellm 版本 {banned} 在版本台账的禁用清单内，禁止部署")
        if litellm_spec.startswith("==") and not any(b in litellm_spec for b in BANNED_LITELLM_VERSIONS):
            violations.append(
                f"litellm 锁定为 {litellm_spec!r}，基线为 >=1.114.2 的范围写法并避开禁用版本"
            )
        elif ">=" not in litellm_spec:
            violations.append(f"litellm 版本范围为 {litellm_spec!r}，基线为 >=1.114.2 起的范围写法")

    env_vars = deployment.get("env_vars") or {}
    for key in sorted(set(env_vars) - ALLOWED_ENV_VARS):
        violations.append(
            f"env_vars 含未登记项 {key}，托管部署的环境变量只许登记三项且不带明文密钥"
        )
    for key in sorted(REQUIRED_ENV_VARS - set(env_vars)):
        violations.append(f"env_vars 缺 {key} 项，模型端点、模型名与工具出口白名单须齐备")

    bucket = deployment.get("staging_bucket") or ""
    if not (isinstance(bucket, str) and bucket.startswith("gs://") and len(bucket) > 5):
        violations.append(f"staging_bucket 为 {bucket!r}，基线为 gs:// 前缀的暂存桶地址")

    cleanup = deployment.get("session_cleanup") or {}
    if cleanup.get("registered") is not True:
        violations.append("session_cleanup 未登记，会话清理须纳入巡检（deploy/agent-runtime/cleanup_sessions.py）")
    if cleanup.get("only_completed") is not True:
        violations.append("session_cleanup only_completed 未启用，清理只许删除已结束会话")
    if cleanup.get("before_cutoff_required") is not True:
        violations.append("session_cleanup before_cutoff_required 未启用，清理须带时间点界限")

    review = deployment.get("model_review") or {}
    if review.get("checked") is not True:
        violations.append("model_review 未登记，部署前须以厂商模型列表复核模型在役状态")
    if review.get("retired_ids_absent") is not True:
        violations.append("model_review retired_ids_absent 未确认，已退役型号不得进入部署")

    labels = deployment.get("labels") or {}
    for key in sorted(REQUIRED_LABELS - set(labels)):
        violations.append(f"labels 缺 {key} 项")

    return {"ok": not violations, "violations": violations}


def summarize_compare(rows: list[dict]) -> dict:
    """按部署形态汇总对照行的计数、平均延迟与费用合计。"""
    forms: dict[str, dict] = {}
    for row in rows:
        bucket = forms.setdefault(row.get("form"), {"count": 0, "latency_total": 0.0, "total_cost_hkd": 0.0})
        bucket["count"] += 1
        bucket["latency_total"] += float(row.get("latency_ms") or 0)
        bucket["total_cost_hkd"] += float(row.get("cost_hkd") or 0)
    for bucket in forms.values():
        count = bucket.pop("count")
        total = bucket.pop("latency_total")
        bucket["count"] = count
        bucket["mean_latency_ms"] = total / count if count else 0.0
        bucket["total_cost_hkd"] = round(bucket["total_cost_hkd"], 4)
    return {"count": len(rows), "forms": forms}


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("用法: python -m ops.runtime_baseline <deployment.json>", file=sys.stderr)
        return 2
    with open(argv[1], encoding="utf-8") as fh:
        deployment = json.load(fh)
    report = audit_runtime(deployment)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
