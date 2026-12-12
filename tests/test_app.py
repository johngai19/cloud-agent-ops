"""HTTP 入口冒烟测试：健康检查与任务端点。"""

from fastapi.testclient import TestClient

from agent.app import create_app
from agent.config import Settings
from agent.model_client import CompletionResult, Usage
from agent.tools import build_default_registry


class FixedClient:
    def complete(self, messages, tools=None, temperature=None):
        return CompletionResult(
            text="固定回答",
            tool_calls=[],
            usage=Usage(prompt_tokens=3, completion_tokens=2, total_tokens=5),
            model="test-model",
            finish_reason="stop",
        )


def make_test_client():
    settings = Settings(allowed_hosts=frozenset())
    app = create_app(settings=settings, model_client=FixedClient(), registry=build_default_registry(set()))
    return TestClient(app)


def test_healthz():
    client = make_test_client()
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_run_task_returns_answer_and_usage():
    client = make_test_client()
    response = client.post("/tasks", json={"prompt": "你好"})
    assert response.status_code == 200
    body = response.json()
    assert body["answer"] == "固定回答"
    assert body["usage"]["total_tokens"] == 5
    assert body["trace"][-1]["kind"] == "final"


def test_run_task_validates_prompt():
    client = make_test_client()
    response = client.post("/tasks", json={"prompt": ""})
    assert response.status_code == 422
