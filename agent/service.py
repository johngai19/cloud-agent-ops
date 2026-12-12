"""回合循环：与框架无关的 Agent 核心。

一次任务是一串模型调用与工具调用。循环把每一步记入轨迹（事件种类、
工具名、用量），轨迹是故障定位与成本归因的共同输入。步数上限到达时
循环停止并在结果里标明原因，任务状态由调用方决定如何处置。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from .model_client import ModelClient, Usage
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
    stopped_reason: str = "completed"  # completed | max_steps


class AgentService:
    def __init__(self, model_client: ModelClient, registry: ToolRegistry, max_steps: int = 8) -> None:
        if max_steps < 1:
            raise ValueError("max_steps must be >= 1")
        self._model = model_client
        self._registry = registry
        self._max_steps = max_steps

    def run(self, prompt: str) -> RunOutcome:
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ]
        trace: list[TraceEvent] = []
        usage = Usage()
        steps = 0
        while steps < self._max_steps:
            result = self._model.complete(messages, tools=self._registry.schemas())
            steps += 1
            usage = usage + result.usage
            trace.append(
                TraceEvent(kind="model", detail=result.model, usage_total_tokens=result.usage.total_tokens)
            )
            if not result.tool_calls:
                trace.append(TraceEvent(kind="final", detail=""))
                return RunOutcome(answer=result.text, steps=steps, usage=usage, trace=trace)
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
                trace.append(TraceEvent(kind="tool", detail=call.name))
                messages.append({"role": "tool", "tool_call_id": call.id, "content": content})
        return RunOutcome(answer="", steps=steps, usage=usage, trace=trace, stopped_reason="max_steps")
