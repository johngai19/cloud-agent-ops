"""价目表：把用量换算成金额的唯一出处。

模型按每百万 token 计价，输入分未命中缓存与命中缓存两档，输出单列；
工具按每次调用计价，未登记的工具视为无直接费用（其运行时开销计入运行
时部分）。价目表是配置，随供应商调价更新，更新时登记生效日期；未登记
的模型一律报错，不按零价放行，否则新接入的模型会在成本报表里隐身。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from .model_client import Usage

_PER_MTOK = 1_000_000


class PricingError(ValueError):
    """价目缺失或价目数值不合理时抛出。"""


@dataclass(frozen=True)
class ModelPrice:
    """单个模型的单价，单位为价目表币种每百万 token。"""

    input_per_mtok: float
    cached_input_per_mtok: float
    output_per_mtok: float

    def __post_init__(self) -> None:
        if min(self.input_per_mtok, self.cached_input_per_mtok, self.output_per_mtok) < 0:
            raise PricingError("prices must be non-negative")
        if self.cached_input_per_mtok > self.input_per_mtok:
            raise PricingError("cached input price must not exceed input price")


@dataclass(frozen=True)
class PriceTable:
    models: Mapping[str, ModelPrice]
    tools: Mapping[str, float] = field(default_factory=dict)
    currency: str = "USD"
    effective_date: str = ""

    def _price(self, model: str) -> ModelPrice:
        price = self.models.get(model)
        if price is None:
            raise PricingError(f"model not in price table: {model}")
        return price

    def model_cost_from_counts(self, model: str, prompt: int, cached: int, completion: int) -> float:
        """按 token 计数估算模型费用；cached 是 prompt 中命中缓存的部分。"""
        price = self._price(model)
        cached = min(max(cached, 0), max(prompt, 0))
        uncached = max(prompt, 0) - cached
        return (
            uncached * price.input_per_mtok
            + cached * price.cached_input_per_mtok
            + max(completion, 0) * price.output_per_mtok
        ) / _PER_MTOK

    def model_cost(self, model: str, usage: Usage) -> float:
        return self.model_cost_from_counts(
            model, usage.prompt_tokens, usage.cached_prompt_tokens, usage.completion_tokens
        )

    def tool_cost(self, tool: str, calls: int) -> float:
        return self.tools.get(tool, 0.0) * max(calls, 0)


def load_price_table(path: str | Path) -> PriceTable:
    """从 YAML 价目文件加载。文件结构见 ops/prices.example.yaml。"""
    import yaml

    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    models = {
        name: ModelPrice(
            input_per_mtok=float(spec["input_per_mtok"]),
            cached_input_per_mtok=float(spec.get("cached_input_per_mtok", spec["input_per_mtok"])),
            output_per_mtok=float(spec["output_per_mtok"]),
        )
        for name, spec in (data.get("models") or {}).items()
    }
    tools = {name: float(price) for name, price in (data.get("tools") or {}).items()}
    return PriceTable(
        models=models,
        tools=tools,
        currency=str(data.get("currency", "USD")),
        effective_date=str(data.get("effective_date", "")),
    )
