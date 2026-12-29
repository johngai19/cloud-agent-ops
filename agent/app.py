"""框架中立的 HTTP 入口。

同一服务以这一入口部署到虚拟机与 Cloud Run，以 adk_agent 的入口部署到
Agent Runtime；两种入口共用 service 的回合循环与 model_client 的调用层。
"""

from __future__ import annotations

from dataclasses import asdict

from fastapi import FastAPI, Header
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from .config import Settings
from .cost_guard import BreakerOpen, SpendRateBreaker, TaskBudget
from .model_client import ModelClient, ModelSettings
from .pricing import PriceTable, load_price_table
from .service import AgentService
from .task_ledger import JsonlLedger, Ledger, StdoutLedger
from .tools import ToolRegistry, build_default_registry


class TaskRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=8000)


class TaskResponse(BaseModel):
    answer: str
    steps: int
    stopped_reason: str
    usage: dict
    trace: list[dict]
    task_id: str = ""
    cost_estimate: float = 0.0


def _cost_guards(
    settings: Settings,
    prices: PriceTable | None,
    breaker: SpendRateBreaker | None,
    ledger: Ledger | None,
) -> tuple[PriceTable | None, TaskBudget | None, SpendRateBreaker | None, Ledger | None]:
    """按配置组装成本护栏；显式传入的组件优先（测试与嵌入使用）。"""
    if prices is None and settings.price_table_path:
        prices = load_price_table(settings.price_table_path)
    budget = TaskBudget(settings.task_max_cost) if prices is not None and settings.task_max_cost > 0 else None
    if breaker is None and prices is not None and settings.tenant_max_window_spend > 0:
        breaker = SpendRateBreaker(
            window_seconds=settings.tenant_spend_window_seconds,
            max_spend=settings.tenant_max_window_spend,
            cooldown_seconds=settings.tenant_breaker_cooldown_seconds,
        )
    if ledger is None and settings.task_ledger_path:
        # "-" 表示写标准输出，由 Cloud Run 与 GKE 的日志系统收集
        ledger = StdoutLedger() if settings.task_ledger_path == "-" else JsonlLedger(settings.task_ledger_path)
    return prices, budget, breaker, ledger


def create_app(
    settings: Settings | None = None,
    model_client: ModelClient | None = None,
    registry: ToolRegistry | None = None,
    prices: PriceTable | None = None,
    breaker: SpendRateBreaker | None = None,
    ledger: Ledger | None = None,
) -> FastAPI:
    settings = settings or Settings.from_env()
    if model_client is None:
        model_client = ModelClient(
            ModelSettings(
                base_url=settings.model_base_url,
                api_key=settings.model_api_key,
                model=settings.model_name,
                timeout_seconds=settings.request_timeout_seconds,
            )
        )
    registry = registry or build_default_registry(settings.allowed_hosts)
    prices, budget, breaker, ledger = _cost_guards(settings, prices, breaker, ledger)
    service = AgentService(
        model_client,
        registry,
        max_steps=settings.max_steps,
        prices=prices,
        budget=budget,
        breaker=breaker,
        ledger=ledger,
    )

    app = FastAPI(title="cloud-agent-ops agent service", version="0.1.0")

    # 协程写法让探针在事件循环里直接应答，不占用执行任务的线程池。写成同步
    # 函数时，长任务占满线程池后探针超时，集群会把在途任务连同副本一起重启。
    @app.get("/healthz")
    async def healthz() -> dict:
        return {"status": "ok"}

    @app.post("/tasks", response_model=TaskResponse)
    def run_task(
        request: TaskRequest,
        x_tenant_id: str = Header(default="default", max_length=64),
    ):
        try:
            outcome = service.run(request.prompt, tenant=x_tenant_id)
        except BreakerOpen as exc:
            # 熔断打开：拒绝新任务，按冷却剩余时间给出 Retry-After。
            return JSONResponse(
                status_code=429,
                content={"error": "tenant spend breaker open", "tenant": exc.tenant},
                headers={"Retry-After": str(max(1, int(exc.retry_after)))},
            )
        return TaskResponse(
            answer=outcome.answer,
            steps=outcome.steps,
            stopped_reason=outcome.stopped_reason,
            usage=asdict(outcome.usage),
            trace=[asdict(event) for event in outcome.trace],
            task_id=outcome.task_id,
            cost_estimate=round(outcome.cost_estimate, 8),
        )

    return app


app = create_app()

if __name__ == "__main__":
    import uvicorn

    env = Settings.from_env()
    uvicorn.run(app, host=env.host, port=env.port)
