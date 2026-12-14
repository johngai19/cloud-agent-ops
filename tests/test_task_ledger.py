"""任务账本测试：回合循环按任务记录四部分计量的原始量，并在预算与熔断处停止。"""

import json

import pytest

from agent.cost_guard import BreakerOpen, SpendRateBreaker, TaskBudget
from agent.model_client import CompletionResult, ToolCall, Usage
from agent.pricing import ModelPrice, PriceTable
from agent.service import AgentService
from agent.task_ledger import JsonlLedger, TaskRecord, read_ledger
from agent.tools import build_default_registry


class ScriptedClient:
    def __init__(self, results):
        self._results = list(results)

    def complete(self, messages, tools=None, temperature=None):
        return self._results.pop(0)


def tool_step(name="utc_now"):
    return CompletionResult(
        text="",
        tool_calls=[ToolCall(id="c1", name=name, arguments={})],
        usage=Usage(prompt_tokens=1000, completion_tokens=100, total_tokens=1100, cached_prompt_tokens=600),
        model="gemini-3.5-flash",
        finish_reason="tool_calls",
    )


def final_step(text="完成"):
    return CompletionResult(
        text=text,
        tool_calls=[],
        usage=Usage(prompt_tokens=1200, completion_tokens=200, total_tokens=1400, cached_prompt_tokens=1000),
        model="gemini-3.5-flash",
        finish_reason="stop",
    )


PRICES = PriceTable(
    models={"gemini-3.5-flash": ModelPrice(input_per_mtok=1.0, cached_input_per_mtok=0.25, output_per_mtok=4.0)},
    tools={},
    currency="USD",
)


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        self.now += 0.5
        return self.now


def test_run_writes_one_ledger_record_per_task(tmp_path):
    ledger = JsonlLedger(tmp_path / "ledger.jsonl")
    service = AgentService(
        ScriptedClient([tool_step(), final_step()]),
        build_default_registry(set()),
        prices=PRICES,
        ledger=ledger,
        clock=Clock(),
    )
    outcome = service.run("几点", task_id="task-1", tenant="tenant-a")
    assert outcome.stopped_reason == "completed"
    records = read_ledger(tmp_path / "ledger.jsonl")
    assert len(records) == 1
    rec = records[0]
    assert rec.task_id == "task-1"
    assert rec.tenant == "tenant-a"
    assert rec.status == "completed"
    assert rec.prompt_tokens == 2200
    assert rec.cached_prompt_tokens == 1600
    assert rec.completion_tokens == 300
    assert rec.tool_calls == {"utc_now": 1}
    assert rec.model == "gemini-3.5-flash"
    assert rec.runtime_seconds > 0
    # 未命中 600×1.0 + 命中 1600×0.25 + 输出 300×4.0，单位百万 token
    assert rec.model_cost_estimate == pytest.approx((600 * 1.0 + 1600 * 0.25 + 300 * 4.0) / 1_000_000)


def test_task_budget_stops_loop_and_marks_reason(tmp_path):
    ledger = JsonlLedger(tmp_path / "ledger.jsonl")
    service = AgentService(
        ScriptedClient([tool_step()] * 10),
        build_default_registry(set()),
        max_steps=10,
        prices=PRICES,
        budget=TaskBudget(max_cost=0.002),
        ledger=ledger,
    )
    outcome = service.run("循环", task_id="task-2", tenant="t")
    assert outcome.stopped_reason == "budget"
    # 每步约 0.00095 美元：第 3 步后累计超过 0.002，循环停止
    assert outcome.steps == 3
    assert read_ledger(tmp_path / "ledger.jsonl")[0].status == "budget"


def test_open_breaker_rejects_task_before_any_model_call(tmp_path):
    breaker = SpendRateBreaker(window_seconds=600, max_spend=0.001, cooldown_seconds=300)
    breaker.record("tenant-x", 0.01)
    client = ScriptedClient([final_step()])
    service = AgentService(client, build_default_registry(set()), prices=PRICES, breaker=breaker)
    with pytest.raises(BreakerOpen):
        service.run("问题", task_id="task-3", tenant="tenant-x")
    assert len(client._results) == 1


def test_completed_task_spend_is_recorded_into_breaker():
    breaker = SpendRateBreaker(window_seconds=600, max_spend=10.0, cooldown_seconds=300)
    service = AgentService(ScriptedClient([final_step()]), build_default_registry(set()), prices=PRICES,
                           breaker=breaker)
    service.run("问题", task_id="task-4", tenant="tenant-y")
    assert breaker.window_spend("tenant-y") > 0


def test_ledger_record_round_trip(tmp_path):
    rec = TaskRecord(
        task_id="a", tenant="t", status="completed", model="m", steps=1, prompt_tokens=1,
        cached_prompt_tokens=0, completion_tokens=1, tool_calls={"fetch_text": 2},
        runtime_seconds=1.5, storage_bytes=128, model_cost_estimate=0.0, started_at="2026-12-14T00:00:00Z",
    )
    path = tmp_path / "l.jsonl"
    JsonlLedger(path).append(rec)
    line = path.read_text(encoding="utf-8").strip()
    assert json.loads(line)["tool_calls"] == {"fetch_text": 2}
    assert read_ledger(path) == [rec]


def test_stdout_ledger_writes_structured_log_line(capsys):
    from agent.task_ledger import StdoutLedger

    rec = TaskRecord(
        task_id="s1", tenant="t", status="completed", model="m", steps=1, prompt_tokens=1,
        cached_prompt_tokens=0, completion_tokens=1,
    )
    StdoutLedger().append(rec)
    line = capsys.readouterr().out.strip()
    data = json.loads(line)
    assert data["logName_suffix"] == "task-ledger"
    assert data["record"]["task_id"] == "s1"


def test_read_ledger_accepts_structured_log_lines(tmp_path):
    from agent.task_ledger import StdoutLedger  # noqa: F401  形状与 StdoutLedger 输出一致

    rec = {"task_id": "s2", "tenant": "t", "status": "failed", "model": "m", "steps": 0, "prompt_tokens": 0,
           "cached_prompt_tokens": 0, "completion_tokens": 0, "tool_calls": {}, "runtime_seconds": 0.1,
           "storage_bytes": 0, "model_cost_estimate": 0.0, "started_at": ""}
    path = tmp_path / "export.jsonl"
    path.write_text(json.dumps({"logName_suffix": "task-ledger", "record": rec}) + "\n", encoding="utf-8")
    assert read_ledger(path)[0].task_id == "s2"
