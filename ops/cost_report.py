"""成本报表：读账单导出 CSV，按标签汇总并判定预算处置档位。

账单导出的口径见第 4 章：成本按项目、SKU 与标签三个维度核对。标签在
建项目时统一约定（team、env、workload），报表按 workload 汇总到贯穿
实例的各个组件。预算处置分三档：未达汇报点继续，达汇报点出报表，
达停工线停止并释放资源。
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field


@dataclass(frozen=True)
class BudgetLine:
    total_budget: float
    report_at: float
    stop_at: float

    def __post_init__(self) -> None:
        if not (0 < self.report_at <= self.stop_at <= self.total_budget):
            raise ValueError("thresholds must satisfy 0 < report_at <= stop_at <= total_budget")


@dataclass(frozen=True)
class BudgetDecision:
    action: str  # continue | report | stop
    spent: float


def evaluate_budget(spent: float, line: BudgetLine) -> BudgetDecision:
    if spent >= line.stop_at:
        return BudgetDecision(action="stop", spent=spent)
    if spent >= line.report_at:
        return BudgetDecision(action="report", spent=spent)
    return BudgetDecision(action="continue", spent=spent)


@dataclass
class BillingSummary:
    total: float = 0.0
    by_workload: dict[str, float] = field(default_factory=dict)
    by_sku: dict[str, float] = field(default_factory=dict)
    by_env: dict[str, float] = field(default_factory=dict)


def _add(bucket: dict[str, float], key: str, amount: float) -> None:
    bucket[key] = round(bucket.get(key, 0.0) + amount, 2)


def summarize_billing_csv(text: str) -> BillingSummary:
    summary = BillingSummary()
    reader = csv.DictReader(io.StringIO(text))
    for row in reader:
        raw_cost = (row.get("cost") or "").strip()
        if not raw_cost:
            continue
        amount = float(raw_cost)
        summary.total = round(summary.total + amount, 2)
        _add(summary.by_workload, (row.get("labels.workload") or "(none)").strip(), amount)
        _add(summary.by_sku, (row.get("sku") or "(none)").strip(), amount)
        _add(summary.by_env, (row.get("labels.env") or "(none)").strip(), amount)
    return summary


def main(argv: list[str] | None = None) -> int:
    import argparse
    import json

    parser = argparse.ArgumentParser(description="账单导出汇总与预算档位判定")
    parser.add_argument("csv_file", help="BigQuery 账单导出的 CSV 文件")
    parser.add_argument("--total-budget", type=float, default=470.0)
    parser.add_argument("--report-at", type=float, default=150.0)
    parser.add_argument("--stop-at", type=float, default=400.0)
    args = parser.parse_args(argv)

    with open(args.csv_file, encoding="utf-8") as handle:
        summary = summarize_billing_csv(handle.read())
    line = BudgetLine(total_budget=args.total_budget, report_at=args.report_at, stop_at=args.stop_at)
    decision = evaluate_budget(summary.total, line)
    print(
        json.dumps(
            {
                "total": summary.total,
                "by_workload": summary.by_workload,
                "by_sku": summary.by_sku,
                "by_env": summary.by_env,
                "budget_action": decision.action,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0 if decision.action != "stop" else 2


if __name__ == "__main__":
    raise SystemExit(main())
