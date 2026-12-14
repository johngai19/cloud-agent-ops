"""价目模板与分类规则的仓内一致性：模板未填写时加载失败，规则文件可加载。"""

from pathlib import Path

import pytest

from agent.pricing import load_price_table
from ops.task_cost import load_category_rules

REPO = Path(__file__).resolve().parent.parent


def test_unfilled_price_template_refuses_to_load():
    with pytest.raises((TypeError, ValueError)):
        load_price_table(REPO / "ops" / "prices.example.yaml")


def test_repository_category_rules_load_and_cover_four_parts():
    rules = load_category_rules(REPO / "ops" / "cost_categories.yaml")
    assert {r.category for r in rules} == {"model", "runtime", "tool", "storage"}
