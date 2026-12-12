"""成本报表测试：账单导出 CSV 的按标签汇总与停工线判定。"""

import csv
import io

from ops.cost_report import BudgetLine, evaluate_budget, summarize_billing_csv

HEADER = ["project", "sku", "cost", "currency", "labels.team", "labels.env", "labels.workload"]


def make_csv(rows):
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(HEADER)
    writer.writerows(rows)
    return buffer.getvalue()


def test_summarize_groups_by_workload_label():
    text = make_csv(
        [
            ["p1", "e2-small", "10.00", "HKD", "platform", "prod", "agent"],
            ["p1", "Cloud Run", "2.50", "HKD", "platform", "prod", "agent"],
            ["p1", "e2-micro", "1.00", "HKD", "platform", "prod", "gateway"],
        ]
    )
    summary = summarize_billing_csv(text)
    assert summary.total == 13.50
    assert summary.by_workload["agent"] == 12.50
    assert summary.by_workload["gateway"] == 1.00
    assert summary.by_sku["e2-small"] == 10.00


def test_summarize_skips_blank_cost_rows():
    text = make_csv(
        [
            ["p1", "e2-small", "", "HKD", "platform", "prod", "agent"],
            ["p1", "e2-small", "3.25", "HKD", "platform", "prod", "agent"],
        ]
    )
    summary = summarize_billing_csv(text)
    assert summary.total == 3.25


def test_evaluate_budget_thresholds():
    line = BudgetLine(total_budget=470.0, report_at=150.0, stop_at=400.0)
    assert evaluate_budget(120.0, line).action == "continue"
    assert evaluate_budget(150.0, line).action == "report"
    assert evaluate_budget(399.9, line).action == "report"
    assert evaluate_budget(400.0, line).action == "stop"


def test_evaluate_budget_rejects_inverted_thresholds():
    import pytest

    with pytest.raises(ValueError):
        BudgetLine(total_budget=100.0, report_at=150.0, stop_at=400.0)
