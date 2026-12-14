"""单任务成本报表：把账单费用按任务账本分摊到任务与租户。

输入三件：
1. 任务账本（agent/task_ledger.py 写出的 JSON Lines），每个任务的四部分
   原始计量量：token（含缓存命中数）、运行秒数、工具调用次数、存储字节。
2. 账单导出（BigQuery 账单导出按列展开的 CSV），按 workload 标签过滤到
   贯穿实例的 Agent 服务。
3. 价目表（agent/pricing.py 的 YAML 形式）与账单分类规则。

分摊口径：
- 模型：账单里的模型费用按各任务 token 估算费用的占比分摊，分摊合计等于
  账单；账单无模型费用行（例如模型经第三方供应商直连计费）时，直接用
  token 估算费用。估算与账单之比写入对账段，偏离过大说明价目表过期或
  有调用绕过了账本。
- 运行时：按任务运行秒数占比分摊。
- 工具：价目表里有单价的工具按次计费；账单里的工具类费用（外部 API）按
  调用次数占比分摊。
- 存储：按任务写入字节占比分摊。
分摊权重全为零而费用不为零时按任务数平均分摊。未命中任何分类规则的
账单行计入 unclassified，单列在报表里，不并入单任务成本，由第 4 章的
账单核对流程追到来源。

用法：
    python -m ops.task_cost --ledger ledger.jsonl --billing export.csv \\
        --prices prices.yaml --rules ops/cost_categories.yaml --workload agent
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from agent.pricing import PriceTable, PricingError, load_price_table
from agent.task_ledger import TaskRecord, read_ledger

PARTS = ("model", "runtime", "tool", "storage")


@dataclass(frozen=True)
class CategoryRule:
    """账单行分类规则：服务名全等，SKU 描述包含给定子串（为空则不限）。"""

    category: str
    service: str
    sku: str = ""

    def __post_init__(self) -> None:
        if self.category not in PARTS:
            raise ValueError(f"unknown category {self.category}; expected one of {PARTS}")

    def matches(self, row: dict) -> bool:
        if row.get("service", "") != self.service:
            return False
        return not self.sku or self.sku.lower() in str(row.get("sku", "")).lower()


@dataclass
class ClassifiedBilling:
    totals: dict[str, float] = field(default_factory=lambda: {p: 0.0 for p in PARTS})
    unclassified: float = 0.0
    note: str = ""


def classify_billing_rows(rows: Iterable[dict], rules: Sequence[CategoryRule], note: str = "") -> ClassifiedBilling:
    """按规则顺序归类，第一条命中的规则生效。"""
    result = ClassifiedBilling(note=note)
    for row in rows:
        amount = float(row["cost"])
        for rule in rules:
            if rule.matches(row):
                result.totals[rule.category] += amount
                break
        else:
            result.unclassified += amount
    return result


def load_billing_csv(path: str | Path, workload: str | None = None) -> list[dict]:
    """读账单导出 CSV。以 # 开头的行是注释，首条注释作为数据说明保留。

    列名接受两种写法：点号形式（service.description、sku.description、
    labels.workload）与 ops/sql/billing_for_task_cost.sql 查询输出的下划线
    形式（service_description、sku_description、labels_workload）。
    """
    rows, _ = _read_billing(path, workload)
    return rows


def _column(raw: dict, dotted: str) -> str:
    value = raw.get(dotted)
    if value is None:
        value = raw.get(dotted.replace(".", "_"))
    return (value or "").strip()


def _read_billing(path: str | Path, workload: str | None) -> tuple[list[dict], str]:
    note = ""
    lines: list[str] = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if line.startswith("#"):
            note = note or line.lstrip("# ").strip()
            continue
        lines.append(line)
    rows: list[dict] = []
    for raw in csv.DictReader(lines):
        cost = (raw.get("cost") or "").strip()
        if not cost:
            continue
        row = {
            "service": _column(raw, "service.description"),
            "sku": _column(raw, "sku.description"),
            "cost": float(cost),
            "workload": _column(raw, "labels.workload"),
            "currency": _column(raw, "currency"),
        }
        if workload is None or row["workload"] == workload:
            rows.append(row)
    return rows, note


def load_category_rules(path: str | Path) -> list[CategoryRule]:
    import yaml

    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    return [
        CategoryRule(category=r["category"], service=r["service"], sku=str(r.get("sku", "") or ""))
        for r in data.get("rules", [])
    ]


def _shares(weights: Sequence[float]) -> list[float]:
    total = sum(weights)
    if not weights:
        return []
    if total <= 0:
        return [1.0 / len(weights)] * len(weights)
    return [w / total for w in weights]


def _safe_div(a: float, b: float) -> float | None:
    return a / b if b else None


def build_report(tasks: Sequence[TaskRecord], billing: ClassifiedBilling, prices: PriceTable) -> dict:
    """生成报表字典：逐任务四部分、租户汇总、单位成本、缓存命中与对账。"""
    estimates = [prices.model_cost_from_counts(t.model, t.prompt_tokens, t.cached_prompt_tokens,
                                               t.completion_tokens) if t.model else 0.0 for t in tasks]
    billed_model = billing.totals["model"]
    model_alloc = (
        [billed_model * s for s in _shares(estimates)] if billed_model > 0 else list(estimates)
    )
    runtime_alloc = [billing.totals["runtime"] * s for s in _shares([t.runtime_seconds for t in tasks])]
    storage_alloc = [billing.totals["storage"] * s for s in _shares([float(t.storage_bytes) for t in tasks])]
    call_counts = [float(sum(t.tool_calls.values())) for t in tasks]
    tool_billed = [billing.totals["tool"] * s for s in _shares(call_counts)]
    tool_priced = [sum(prices.tool_cost(name, n) for name, n in t.tool_calls.items()) for t in tasks]

    rows: list[dict] = []
    tenants: dict[str, dict] = defaultdict(
        lambda: {**{p: 0.0 for p in PARTS}, "total": 0.0, "tasks": 0, "successful_tasks": 0,
                 "prompt_tokens": 0, "cached_prompt_tokens": 0}
    )
    for i, t in enumerate(tasks):
        parts = {
            "model": model_alloc[i],
            "runtime": runtime_alloc[i],
            "tool": tool_billed[i] + tool_priced[i],
            "storage": storage_alloc[i],
        }
        total = sum(parts.values())
        rows.append({"task_id": t.task_id, "tenant": t.tenant, "status": t.status, **parts, "total": total})
        agg = tenants[t.tenant]
        for p in PARTS:
            agg[p] += parts[p]
        agg["total"] += total
        agg["tasks"] += 1
        agg["successful_tasks"] += int(t.succeeded)
        agg["prompt_tokens"] += t.prompt_tokens
        agg["cached_prompt_tokens"] += t.cached_prompt_tokens

    for agg in tenants.values():
        agg["cost_per_successful_task"] = _safe_div(agg["total"], agg["successful_tasks"])
        agg["cache_hit_rate"] = _safe_div(agg["cached_prompt_tokens"], agg["prompt_tokens"]) or 0.0

    parts_total = {p: sum(r[p] for r in rows) for p in PARTS}
    allocated = sum(parts_total.values())
    successes = sum(1 for t in tasks if t.succeeded)
    prompt_tokens = sum(t.prompt_tokens for t in tasks)
    cached_tokens = sum(t.cached_prompt_tokens for t in tasks)
    billed_total = sum(billing.totals.values())
    return {
        "currency": prices.currency,
        "data_note": billing.note,
        "tasks": rows,
        "tenants": dict(tenants),
        "parts": parts_total,
        "totals": {
            "allocated": allocated,
            "billed_classified": billed_total,
            "unclassified": billing.unclassified,
            "unallocated": billed_total if not tasks else 0.0,
        },
        "unit": {
            "tasks": len(tasks),
            "successful_tasks": successes,
            "success_rate": _safe_div(successes, len(tasks)),
            "cost_per_task": _safe_div(allocated, len(tasks)),
            "cost_per_successful_task": _safe_div(allocated, successes),
        },
        "cache": {
            "prompt_tokens": prompt_tokens,
            "cached_prompt_tokens": cached_tokens,
            "hit_rate": _safe_div(cached_tokens, prompt_tokens) or 0.0,
        },
        "reconciliation": {
            "model_estimate": sum(estimates),
            "model_billed": billed_model,
            "billed_to_estimate_ratio": _safe_div(billed_model, sum(estimates)),
        },
    }


def _rounded(obj):
    if isinstance(obj, float):
        return round(obj, 6)
    if isinstance(obj, dict):
        return {k: _rounded(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_rounded(v) for v in obj]
    return obj


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="单任务成本报表：账单按任务账本分摊")
    parser.add_argument("--ledger", required=True, help="任务账本 JSON Lines")
    parser.add_argument("--billing", required=True, help="账单导出 CSV")
    parser.add_argument("--prices", required=True, help="价目表 YAML")
    parser.add_argument("--rules", required=True, help="账单分类规则 YAML")
    parser.add_argument("--workload", default="agent", help="按 labels.workload 过滤账单行")
    args = parser.parse_args(argv)

    try:
        prices = load_price_table(args.prices)
        tasks = read_ledger(args.ledger)
        rows, note = _read_billing(args.billing, args.workload)
        billing = classify_billing_rows(rows, load_category_rules(args.rules), note=note)
        report = build_report(tasks, billing, prices)
    except (OSError, ValueError, KeyError, PricingError) as exc:
        print(f"task_cost: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(_rounded(report), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
