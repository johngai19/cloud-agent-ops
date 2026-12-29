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


def test_tenant_header_and_breaker_open_returns_429():
    from agent.cost_guard import SpendRateBreaker
    from agent.pricing import ModelPrice, PriceTable

    prices = PriceTable(models={"test-model": ModelPrice(1.0, 0.25, 4.0)})
    breaker = SpendRateBreaker(window_seconds=600, max_spend=0.5, cooldown_seconds=120)
    breaker.record("tenant-z", 1.0)
    app = create_app(
        settings=Settings(allowed_hosts=frozenset()),
        model_client=FixedClient(),
        registry=build_default_registry(set()),
        prices=prices,
        breaker=breaker,
    )
    client = TestClient(app)
    blocked = client.post("/tasks", json={"prompt": "你好"}, headers={"X-Tenant-Id": "tenant-z"})
    assert blocked.status_code == 429
    assert int(blocked.headers["Retry-After"]) > 0
    ok = client.post("/tasks", json={"prompt": "你好"}, headers={"X-Tenant-Id": "tenant-other"})
    assert ok.status_code == 200
    assert ok.json()["task_id"]
    assert ok.json()["cost_estimate"] > 0


def test_settings_read_cost_guard_variables(monkeypatch):
    monkeypatch.setenv("TASK_MAX_COST", "0.05")
    monkeypatch.setenv("TENANT_SPEND_WINDOW_SECONDS", "900")
    monkeypatch.setenv("TENANT_MAX_WINDOW_SPEND", "2.5")
    monkeypatch.setenv("TASK_LEDGER_PATH", "/tmp/ledger.jsonl")
    settings = Settings.from_env()
    assert settings.task_max_cost == 0.05
    assert settings.tenant_spend_window_seconds == 900
    assert settings.tenant_max_window_spend == 2.5
    assert settings.task_ledger_path == "/tmp/ledger.jsonl"


def test_healthz_answers_while_tasks_occupy_worker_threads():
    """长任务占满工作线程时探针仍须应答，否则存活探针会误杀在途任务。"""
    import asyncio
    import threading

    import httpx

    release = threading.Event()

    class BlockingClient:
        def complete(self, messages, tools=None, temperature=None):
            release.wait(timeout=10)
            raise RuntimeError("released")

    app = create_app(settings=Settings(), model_client=BlockingClient())

    async def scenario() -> int:
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url="http://agent") as client:
            # 同步处理函数的线程池默认 40 个线程，60 条任务足以占满。
            tasks = [asyncio.create_task(client.post("/tasks", json={"prompt": "x"})) for _ in range(60)]
            await asyncio.sleep(0.5)
            try:
                response = await asyncio.wait_for(client.get("/healthz"), timeout=2)
                return response.status_code
            finally:
                release.set()
                await asyncio.gather(*tasks, return_exceptions=True)

    assert asyncio.run(scenario()) == 200
