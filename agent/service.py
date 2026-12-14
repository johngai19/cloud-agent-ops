"""回合循环：与框架无关的 Agent 核心。

一次任务是一串模型调用与工具调用。循环把每一步记入轨迹（事件种类、
工具名、用量），轨迹是故障定位与成本归因的共同输入。步数上限到达时
循环停止并在结果里标明原因，任务状态由调用方决定如何处置。

成本护栏是可选组件（第 15 章）：给出价目表与单任务预算时，每步之后按
累计用量估算费用，到达预算即停止，停止原因记为 budget；给出支出熔断器
时，任务入口先按租户检查熔断状态，任务结束后把估算费用记入熔断窗口；
给出账本时，每个任务结束写一条计量记录。三者都不给时行为与原先一致。
"""

from __future__ import annotations

import datetime as _dt
import json
import time
import uuid
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from .cost_guard import SpendRateBreaker, TaskBudget
from .model_client import ModelClient, ModelError, Usage
from .pricing import PriceTable
from .task_ledger import Ledger, TaskRecord
from .tools import ToolError, ToolRegistry

SYSTEM_PROMPT = (
    "你是一个运行在云平台上的任务执行助手。需要外部信息时调用工具，"
    "工具结果不可用时如实说明。回答使用简体中文，给出结论与依据。"
)


@dataclass(frozen=True)
class TraceEvent:
    kind: str  # model | tool | final
    detail: str = ""
    usage_total_tokens: int = 0


@dataclass
class RunOutcome:
    answer: str
    steps: int
    usage: Usage
    trace: list[TraceEvent] = field(default_factory=list)
    stopped_reason: str = "completed"  # completed | max_steps | budget
    task_id: str = ""
    cost_estimate: float = 0.0


class AgentService:
    def __init__(
        self,
        model_client: ModelClient,
        registry: ToolRegistry,
        max_steps: int = 8,
        prices: PriceTable | None = None,
        budget: TaskBudget | None = None,
        breaker: SpendRateBreaker | None = None,
        ledger: Ledger | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if max_steps < 1:
            raise ValueError("max_steps must be >= 1")
        if (budget is not None or breaker is not None) and prices is None:
            raise ValueError("budget and breaker need a price table to estimate spend")
        self._model = model_client
        self._registry = registry
        self._max_steps = max_steps
        self._prices = prices
        self._budget = budget
        self._breaker = breaker
        self._ledger = ledger
        self._clock = clock

    def _estimate(self, model: str, usage: Usage, tool_counts: Counter[str]) -> float:
        if self._prices is None or not model:
            return 0.0
        cost = self._prices.model_cost(model, usage)
        for name, calls in tool_counts.items():
            cost += self._prices.tool_cost(name, calls)
        return cost

    def run(self, prompt: str, task_id: str | None = None, tenant: str = "default") -> RunOutcome:
        task_id = task_id or uuid.uuid4().hex
        is_probe = False
        if self._breaker is not None:
            is_probe = self._breaker.check(tenant)  # 熔断打开时抛 BreakerOpen，任务不开始
        started_wall = _dt.datetime.now(_dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        started = self._clock()
        outcome: RunOutcome | None = None
        status = "failed"
        model_name = ""
        usage = Usage()
        tool_counts: Counter[str] = Counter()
        try:
            outcome, model_name = self._loop(prompt, task_id, tool_counts)
            usage = outcome.usage
            status = outcome.stopped_reason
            return outcome
        except ModelError:
            status = "failed"
            raise
        finally:
            cost = outcome.cost_estimate if outcome is not None else 0.0
            if self._breaker is not None:
                self._breaker.record(tenant, cost)
                if is_probe:
                    self._breaker.probe_finished(tenant)
            if self._ledger is not None:
                self._ledger.append(
                    TaskRecord(
                        task_id=task_id,
                        tenant=tenant,
                        status=status,
                        model=model_name,
                        steps=outcome.steps if outcome is not None else 0,
                        prompt_tokens=usage.prompt_tokens,
                        cached_prompt_tokens=usage.cached_prompt_tokens,
                        completion_tokens=usage.completion_tokens,
                        tool_calls=dict(tool_counts),
                        runtime_seconds=round(self._clock() - started, 3),
                        storage_bytes=len(prompt.encode("utf-8"))
                        + (len(outcome.answer.encode("utf-8")) if outcome is not None else 0),
                        model_cost_estimate=round(cost, 8),
                        started_at=started_wall,
                    )
                )

    def _loop(self, prompt: str, task_id: str, tool_counts: Counter[str]) -> tuple[RunOutcome, str]:
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ]
        trace: list[TraceEvent] = []
        usage = Usage()
        steps = 0
        model_name = ""
        while steps < self._max_steps:
            result = self._model.complete(messages, tools=self._registry.schemas())
            steps += 1
            usage = usage + result.usage
            model_name = result.model or model_name
            trace.append(
                TraceEvent(kind="model", detail=result.model, usage_total_tokens=result.usage.total_tokens)
            )
            if not result.tool_calls:
                trace.append(TraceEvent(kind="final", detail=""))
                cost = self._estimate(model_name, usage, tool_counts)
                return (
                    RunOutcome(answer=result.text, steps=steps, usage=usage, trace=trace, task_id=task_id,
                               cost_estimate=cost),
                    model_name,
                )
            messages.append(
                {
                    "role": "assistant",
                    "content": result.text or None,
                    "tool_calls": [
                        {
                            "id": call.id,
                            "type": "function",
                            "function": {
                                "name": call.name,
                                "arguments": json.dumps(call.arguments, ensure_ascii=False),
                            },
                        }
                        for call in result.tool_calls
                    ],
                }
            )
            for call in result.tool_calls:
                try:
                    content = self._registry.call(call.name, call.arguments)
                except ToolError as exc:
                    content = json.dumps({"error": str(exc)}, ensure_ascii=False)
                tool_counts[call.name] += 1
                trace.append(TraceEvent(kind="tool", detail=call.name))
                messages.append({"role": "tool", "tool_call_id": call.id, "content": content})
            cost = self._estimate(model_name, usage, tool_counts)
            if self._budget is not None and self._budget.exceeded(cost):
                trace.append(TraceEvent(kind="final", detail="budget"))
                return (
                    RunOutcome(answer="", steps=steps, usage=usage, trace=trace, stopped_reason="budget",
                               task_id=task_id, cost_estimate=cost),
                    model_name,
                )
        cost = self._estimate(model_name, usage, tool_counts)
        return (
            RunOutcome(answer="", steps=steps, usage=usage, trace=trace, stopped_reason="max_steps",
                       task_id=task_id, cost_estimate=cost),
            model_name,
        )
