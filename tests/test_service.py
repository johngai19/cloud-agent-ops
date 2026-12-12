"""Agent 回合循环测试：直答、工具往返、步数上限与轨迹记录。"""

from agent.model_client import CompletionResult, ToolCall, Usage
from agent.service import AgentService
from agent.tools import build_default_registry


class ScriptedClient:
    """按脚本依次返回预设结果的模型调用层替身。"""

    def __init__(self, results):
        self._results = list(results)
        self.requests = []

    def complete(self, messages, tools=None, temperature=None):
        self.requests.append(list(messages))
        return self._results.pop(0)


def usage():
    return Usage(prompt_tokens=10, completion_tokens=5, total_tokens=15)


def test_direct_answer_without_tools():
    client = ScriptedClient(
        [CompletionResult(text="直接回答", tool_calls=[], usage=usage(), model="m", finish_reason="stop")]
    )
    service = AgentService(client, build_default_registry(set()))
    outcome = service.run("问题")
    assert outcome.answer == "直接回答"
    assert outcome.steps == 1
    assert outcome.usage.total_tokens == 15
    assert [e.kind for e in outcome.trace] == ["model", "final"]


def test_tool_round_trip():
    tool_result = CompletionResult(
        text="",
        tool_calls=[ToolCall(id="c1", name="utc_now", arguments={})],
        usage=usage(),
        model="m",
        finish_reason="tool_calls",
    )
    final = CompletionResult(text="现在是协调世界时。", tool_calls=[], usage=usage(), model="m", finish_reason="stop")
    client = ScriptedClient([tool_result, final])
    service = AgentService(client, build_default_registry(set()))
    outcome = service.run("现在几点")
    assert outcome.answer == "现在是协调世界时。"
    assert outcome.steps == 2
    assert outcome.usage.total_tokens == 30
    kinds = [e.kind for e in outcome.trace]
    assert kinds == ["model", "tool", "model", "final"]
    second_request = client.requests[1]
    assert any(m.get("role") == "tool" and m.get("tool_call_id") == "c1" for m in second_request)


def test_step_limit_stops_loop():
    looping = CompletionResult(
        text="",
        tool_calls=[ToolCall(id="c1", name="utc_now", arguments={})],
        usage=usage(),
        model="m",
        finish_reason="tool_calls",
    )
    client = ScriptedClient([looping] * 10)
    service = AgentService(client, build_default_registry(set()), max_steps=3)
    outcome = service.run("循环")
    assert outcome.steps == 3
    assert outcome.stopped_reason == "max_steps"
    assert outcome.answer == ""


def test_unknown_tool_error_is_fed_back_to_model():
    bad_call = CompletionResult(
        text="",
        tool_calls=[ToolCall(id="c9", name="missing_tool", arguments={})],
        usage=usage(),
        model="m",
        finish_reason="tool_calls",
    )
    final = CompletionResult(text="工具不可用。", tool_calls=[], usage=usage(), model="m", finish_reason="stop")
    client = ScriptedClient([bad_call, final])
    service = AgentService(client, build_default_registry(set()))
    outcome = service.run("试一下")
    assert outcome.answer == "工具不可用。"
    tool_messages = [m for m in client.requests[1] if m.get("role") == "tool"]
    assert "error" in tool_messages[0]["content"]
