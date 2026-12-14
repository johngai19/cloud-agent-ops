"""价目表测试：模型 token 计价（含缓存命中折价）、工具单价与价目文件加载。"""

import pytest

from agent.model_client import Usage
from agent.pricing import ModelPrice, PriceTable, PricingError, load_price_table


def table():
    return PriceTable(
        models={
            "gemini-3.5-flash": ModelPrice(input_per_mtok=0.40, cached_input_per_mtok=0.10, output_per_mtok=1.60),
        },
        tools={"fetch_text": 0.0002},
        currency="USD",
    )


def test_model_cost_splits_cached_and_uncached_input():
    usage = Usage(prompt_tokens=1_000_000, completion_tokens=500_000, total_tokens=1_500_000,
                  cached_prompt_tokens=400_000)
    # 未命中 600k×0.40 + 命中 400k×0.10 + 输出 500k×1.60
    assert table().model_cost("gemini-3.5-flash", usage) == pytest.approx(0.24 + 0.04 + 0.80)


def test_unknown_model_raises_instead_of_pricing_zero():
    with pytest.raises(PricingError):
        table().model_cost("unregistered-model", Usage(prompt_tokens=10))


def test_tool_cost_uses_unit_price_and_defaults_to_zero_for_unpriced_tools():
    t = table()
    assert t.tool_cost("fetch_text", 5) == pytest.approx(0.001)
    assert t.tool_cost("utc_now", 3) == 0.0


def test_cached_price_above_input_price_is_rejected():
    with pytest.raises(PricingError):
        ModelPrice(input_per_mtok=0.1, cached_input_per_mtok=0.2, output_per_mtok=0.4)


def test_load_price_table_from_yaml(tmp_path):
    path = tmp_path / "prices.yaml"
    path.write_text(
        "currency: USD\n"
        "models:\n"
        "  m1: {input_per_mtok: 1.0, cached_input_per_mtok: 0.25, output_per_mtok: 4.0}\n"
        "tools:\n"
        "  fetch_text: 0.001\n",
        encoding="utf-8",
    )
    loaded = load_price_table(path)
    assert loaded.models["m1"].output_per_mtok == 4.0
    assert loaded.tools["fetch_text"] == 0.001
