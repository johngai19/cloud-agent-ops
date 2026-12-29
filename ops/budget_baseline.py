"""预算与用量上限基线审计（第 4 章配套）。

审计对象是预算登记的字典形状，字段依据为第 4 章 4.1 节的预
算档位设计、4.2 节的配额与用量上限口径与 4.4 节的超额停工
流程。登记逐项记预算的名称、金额与币种、阈值规则、通知渠
道与 Pub/Sub 主题、配额的指标与区域与现值与告警阈值、三类
用量上限的目标与上限值。

审计内容为五类基线。实际支出阈值须齐备三档，按百分比升序
排列，动作依次为告警确认、构成复核与停工准备。预测支出阈
值须有一档达到 100%。通知渠道须同时包含邮件与 Pub/Sub，
Pub/Sub 主题名不得为空。配额登记不得为空，每条配额须有指
标、区域、正整数现值与 1 至 100 之间的告警阈值百分比。用
量上限须齐备 Cloud Run 最大实例数、GKE 节点池最大节点数与
任务步数上限三类，每项上限值须为正整数。

停工判定函数按第 4 章的港币口径执行。累计支出未达 150 港
币时继续运行，达到 150 港币时出人工报表，达到 400 港币时
全停并释放收费资源。汇总函数给出实际档位数、预测阈值在位
与否、配额条数、上限条数、缺失上限类别与通知渠道清单。

命令行入口读取一个预算登记 JSON，输出审计结论、违规项与
汇总计数，存在违规时退出码为 1。
"""
from __future__ import annotations

import json
import sys

# 停工口径与第 4 章 4.1、4.4 节一致，单位为港币。
REPORT_AT_HKD = 150
STOP_AT_HKD = 400
EXPECTED_TIER_ACTIONS = ("confirm", "review", "prepare_stop")
REQUIRED_LIMIT_KINDS = (
    "cloud_run_max_instances",
    "gke_node_pool_max_nodes",
    "task_max_steps",
)


def _is_positive_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def decide_shutdown(spent_hkd: float) -> str:
    """按 150 港币报表线与 400 港币停工线给出停工判定。"""
    if spent_hkd >= STOP_AT_HKD:
        return "stop"
    if spent_hkd >= REPORT_AT_HKD:
        return "report"
    return "continue"


def audit_budget_baseline(register: dict) -> dict:
    """对一个预算登记执行五类基线审计，返回结论与违规项。"""
    violations: list[str] = []
    warnings: list[str] = []

    budget = register.get("budget") or {}
    if not budget:
        violations.append("budget 为空，预算登记须逐项登记预算")
    if budget and not budget.get("name"):
        violations.append("budget 缺名称，预算登记须逐项登记预算名称")

    thresholds = budget.get("thresholds") or []
    actual = [t for t in thresholds if t.get("spend_basis") == "CURRENT_SPEND"]
    if len(actual) != 3:
        violations.append(
            f"budget 的实际支出阈值为 {len(actual)} 档，"
            "预算三档阈值须齐备三档"
        )
    percents = [t.get("percent") for t in actual]
    if all(
        isinstance(p, (int, float)) and not isinstance(p, bool) for p in percents
    ) and percents != sorted(percents):
        violations.append(
            "budget 的实际支出阈值未按百分比升序排列，"
            "三档阈值须按百分比升序登记"
        )
    for tier, expected_action in zip(
        sorted(actual, key=lambda t: t.get("percent") or 0), EXPECTED_TIER_ACTIONS
    ):
        if tier.get("action") != expected_action:
            violations.append(
                f"budget 中实际支出 {tier.get('percent')} 档的动作 "
                f"{tier.get('action') or '(未登记动作)'} 与档位对应动作 "
                f"{expected_action} 不符，阈值与动作对应关系须按档位登记"
            )

    forecast = [t for t in thresholds if t.get("spend_basis") == "FORECASTED_SPEND"]
    if not any(
        isinstance(t.get("percent"), (int, float))
        and not isinstance(t.get("percent"), bool)
        and t["percent"] >= 1.0
        for t in forecast
    ):
        violations.append(
            "budget 缺预测支出 100% 阈值，预测阈值须有一档达到 100%"
        )

    channels = budget.get("notification_channels") or []
    if "email" not in channels:
        violations.append(
            "budget 的通知渠道缺邮件，通知渠道须含邮件与 Pub/Sub"
        )
    if "pubsub" not in channels or not budget.get("pubsub_topic"):
        violations.append(
            "budget 的通知渠道缺 Pub/Sub 或主题名为空，"
            "通知渠道须含邮件与 Pub/Sub 且主题名不得为空"
        )

    quotas = register.get("quotas") or []
    if not quotas:
        violations.append("quotas 为空，配额登记须逐项登记配额")
    for quota in quotas:
        label = quota.get("metric") or "(未登记指标)"
        if not quota.get("region"):
            violations.append(
                f"quotas 中 {label} 缺区域，配额登记须逐项登记区域"
            )
        if not _is_positive_int(quota.get("current_value")):
            violations.append(
                f"quotas 中 {label} 的现值缺失或不是正整数，"
                "配额登记须逐项登记现值"
            )
        alert = quota.get("alert_percent")
        if (
            not isinstance(alert, (int, float))
            or isinstance(alert, bool)
            or not 1 <= alert <= 100
        ):
            violations.append(
                f"quotas 中 {label} 的告警阈值缺失或不在 1 至 100 之间，"
                "配额登记须逐项登记告警阈值"
            )

    limits = register.get("limits") or []
    kinds = {entry.get("kind") for entry in limits}
    for kind in REQUIRED_LIMIT_KINDS:
        if kind not in kinds:
            violations.append(
                f"limits 缺 {kind}，上限登记须齐备 Cloud Run 最大实例数、"
                "GKE 节点池最大节点数与任务步数上限三类"
            )
    for entry in limits:
        if not _is_positive_int(entry.get("value")):
            violations.append(
                f"limits 中 {entry.get('kind') or '(未登记类别)'} 的上限值"
                "缺失或不是正整数，上限登记须逐项登记正整数上限值"
            )

    return {"ok": not violations, "violations": violations, "warnings": warnings}


def summarize_budget_baseline(register: dict) -> dict:
    """汇总预算登记，给出计数与缺口清单。"""
    budget = register.get("budget") or {}
    thresholds = budget.get("thresholds") or []
    kinds = {entry.get("kind") for entry in register.get("limits") or []}
    return {
        "actual_tier_count": len(
            [t for t in thresholds if t.get("spend_basis") == "CURRENT_SPEND"]
        ),
        "forecast_threshold_present": any(
            t.get("spend_basis") == "FORECASTED_SPEND"
            and isinstance(t.get("percent"), (int, float))
            and t["percent"] >= 1.0
            for t in thresholds
        ),
        "quota_count": len(register.get("quotas") or []),
        "limit_count": len(register.get("limits") or []),
        "missing_limit_kinds": [
            kind for kind in REQUIRED_LIMIT_KINDS if kind not in kinds
        ],
        "notification_channels": list(budget.get("notification_channels") or []),
    }


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("用法: python -m ops.budget_baseline <register.json>", file=sys.stderr)
        return 2
    with open(argv[1], encoding="utf-8") as fh:
        register = json.load(fh)
    if isinstance(register, list):
        register = {"quotas": register}
    report = audit_budget_baseline(register)
    report["summary"] = summarize_budget_baseline(register)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
