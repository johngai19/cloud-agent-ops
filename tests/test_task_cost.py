"""单任务成本报表测试：四部分计量、按任务与租户归因、单成功任务成本与缓存命中率。

账单数据使用 tests/fixtures/constructed/ 下的构造数据，形状仿 BigQuery
账单导出，数值为构造值，与任何真实账单无关。
"""

import json
from pathlib import Path

import pytest

from agent.pricing import ModelPrice, PriceTable
from agent.task_ledger import TaskRecord
from ops.task_cost import (
    CategoryRule,
    build_report,
    classify_billing_rows,
    load_billing_csv,
    load_category_rules,
    main,
)

FIXTURES = Path(__file__).parent / "fixtures" / "constructed"

PRICES = PriceTable(
    models={"gemini-3.5-flash": ModelPrice(input_per_mtok=1.0, cached_input_per_mtok=0.25, output_per_mtok=4.0)},
    tools={"fetch_text": 0.001},
    currency="USD",
)

RULES = [
    CategoryRule(category="model", service="Vertex AI"),
    CategoryRule(category="runtime", service="Cloud Run"),
    CategoryRule(category="runtime", service="Compute Engine", sku="Core"),
    CategoryRule(category="runtime", service="Compute Engine", sku="Ram"),
    CategoryRule(category="storage", service="Cloud Storage"),
    CategoryRule(category="storage", service="Compute Engine", sku="PD"),
    CategoryRule(category="tool", service="Places API"),
]


def rec(task_id, tenant, status, prompt, cached, completion, runtime, tools=None, storage=0):
    return TaskRecord(
        task_id=task_id, tenant=tenant, status=status, model="gemini-3.5-flash", steps=2,
        prompt_tokens=prompt, cached_prompt_tokens=cached, completion_tokens=completion,
        tool_calls=tools or {}, runtime_seconds=runtime, storage_bytes=storage,
        model_cost_estimate=PRICES.model_cost_from_counts("gemini-3.5-flash", prompt, cached, completion),
        started_at="2026-12-14T00:00:00Z",
    )


def billing_rows():
    return [
        {"service": "Vertex AI", "sku": "Gemini 3.5 Flash input", "cost": 0.0060, "workload": "agent"},
        {"service": "Cloud Run", "sku": "CPU Allocation Time", "cost": 0.30, "workload": "agent"},
        {"service": "Cloud Storage", "sku": "Standard Storage", "cost": 0.10, "workload": "agent"},
        {"service": "Places API", "sku": "Text Search", "cost": 0.02, "workload": "agent"},
        {"service": "Networking", "sku": "Egress", "cost": 0.05, "workload": "agent"},
    ]


def test_classify_billing_rows_by_service_and_sku():
    classified = classify_billing_rows(billing_rows(), RULES)
    assert classified.totals["model"] == pytest.approx(0.006)
    assert classified.totals["runtime"] == pytest.approx(0.30)
    assert classified.totals["storage"] == pytest.approx(0.10)
    assert classified.totals["tool"] == pytest.approx(0.02)
    assert classified.unclassified == pytest.approx(0.05)


def test_report_allocates_four_parts_and_reconciles_model_cost():
    tasks = [
        rec("t1", "a", "completed", 2000, 1000, 500, runtime=30, tools={"fetch_text": 2}, storage=1000),
        rec("t2", "a", "failed", 1000, 0, 250, runtime=10, storage=0),
        rec("t3", "b", "completed", 1000, 500, 250, runtime=20, tools={"fetch_text": 1}, storage=3000),
    ]
    report = build_report(tasks, classify_billing_rows(billing_rows(), RULES), PRICES)
    by_id = {t["task_id"]: t for t in report["tasks"]}
    # 运行时按运行秒数分摊：0.30 × 30/60
    assert by_id["t1"]["runtime"] == pytest.approx(0.15)
    # 存储按存储字节分摊：0.10 × 3000/4000
    assert by_id["t3"]["storage"] == pytest.approx(0.075)
    # 工具：价目表单价 + 账单工具费按调用次数分摊
    assert by_id["t1"]["tool"] == pytest.approx(2 * 0.001 + 0.02 * 2 / 3)
    # 模型：账单模型费按各任务的 token 估算占比分摊，合计等于账单
    assert sum(t["model"] for t in report["tasks"]) == pytest.approx(0.006)
    assert report["reconciliation"]["model_estimate"] == pytest.approx(
        sum(t.model_cost_estimate for t in tasks)
    )
    assert report["totals"]["allocated"] == pytest.approx(0.006 + 0.30 + 0.10 + 0.02 + 0.003)
    assert report["totals"]["unclassified"] == pytest.approx(0.05)


def test_cost_per_successful_task_includes_failed_task_cost():
    tasks = [
        rec("t1", "a", "completed", 1000, 0, 100, runtime=10),
        rec("t2", "a", "failed", 1000, 0, 100, runtime=10),
    ]
    rows = [{"service": "Cloud Run", "sku": "CPU", "cost": 1.0, "workload": "agent"}]
    report = build_report(tasks, classify_billing_rows(rows, RULES), PRICES)
    # 账单无模型费用行时，模型部分取 token 估算费用
    total = 1.0 + sum(t.model_cost_estimate for t in tasks)
    assert report["unit"]["cost_per_task"] == pytest.approx(total / 2)
    # 失败任务的成本由成功任务承担
    assert report["unit"]["cost_per_successful_task"] == pytest.approx(total)
    assert report["unit"]["success_rate"] == pytest.approx(0.5)


def test_tenant_rollup_and_cache_hit_rate():
    tasks = [
        rec("t1", "a", "completed", 2000, 1500, 100, runtime=10),
        rec("t2", "b", "completed", 2000, 0, 100, runtime=10),
    ]
    report = build_report(tasks, classify_billing_rows([], RULES), PRICES)
    tenants = report["tenants"]
    assert tenants["a"]["cache_hit_rate"] == pytest.approx(0.75)
    assert tenants["b"]["cache_hit_rate"] == 0.0
    assert report["cache"]["hit_rate"] == pytest.approx(1500 / 4000)
    # 无账单模型费时以 token 估算计入模型部分
    assert tenants["a"]["model"] == pytest.approx(PRICES.model_cost_from_counts("gemini-3.5-flash", 2000, 1500, 100))


def test_no_tasks_yields_empty_unit_costs():
    report = build_report([], classify_billing_rows(billing_rows(), RULES), PRICES)
    assert report["unit"]["cost_per_task"] is None
    assert report["unit"]["cost_per_successful_task"] is None


def test_constructed_fixture_end_to_end(capsys):
    code = main(
        [
            "--ledger", str(FIXTURES / "task_ledger.jsonl"),
            "--billing", str(FIXTURES / "billing_export.csv"),
            "--prices", str(FIXTURES / "prices.yaml"),
            "--rules", str(FIXTURES / "category_rules.yaml"),
            "--workload", "agent",
        ]
    )
    assert code == 0
    report = json.loads(capsys.readouterr().out)
    assert report["data_note"].startswith("constructed")
    assert set(report["parts"]) == {"model", "runtime", "tool", "storage"}
    assert report["unit"]["tasks"] == 6
    assert report["unit"]["successful_tasks"] == 4
    assert set(report["tenants"]) == {"tenant-a", "tenant-b"}
    parts_sum = sum(report["parts"].values())
    assert parts_sum == pytest.approx(report["totals"]["allocated"], abs=1e-6)


def test_load_billing_csv_filters_workload_label():
    rows = load_billing_csv(FIXTURES / "billing_export.csv", workload="agent")
    assert rows
    assert all(r["workload"] == "agent" for r in rows)


def test_load_category_rules():
    rules = load_category_rules(FIXTURES / "category_rules.yaml")
    assert any(r.category == "model" for r in rules)


def test_load_billing_csv_accepts_underscore_columns_from_sql_export(tmp_path):
    path = tmp_path / "export.csv"
    path.write_text(
        "service_description,sku_description,cost,currency,labels_workload\n"
        "Cloud Run,CPU Allocation Time,0.5,USD,agent\n"
        "Cloud Run,CPU Allocation Time,0.7,USD,gateway\n",
        encoding="utf-8",
    )
    rows = load_billing_csv(path, workload="agent")
    assert rows == [
        {"service": "Cloud Run", "sku": "CPU Allocation Time", "cost": 0.5, "workload": "agent", "currency": "USD"}
    ]
