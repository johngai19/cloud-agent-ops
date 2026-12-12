"""框架中立的 HTTP 入口。

同一服务以这一入口部署到虚拟机与 Cloud Run，以 adk_agent 的入口部署到
Agent Runtime；两种入口共用 service 的回合循环与 model_client 的调用层。
"""

from __future__ import annotations

from dataclasses import asdict

from fastapi import FastAPI
from pydantic import BaseModel, Field

from .config import Settings
from .model_client import ModelClient, ModelSettings
from .service import AgentService
from .tools import ToolRegistry, build_default_registry


class TaskRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=8000)


class TaskResponse(BaseModel):
    answer: str
    steps: int
    stopped_reason: str
    usage: dict
    trace: list[dict]


def create_app(
    settings: Settings | None = None,
    model_client: ModelClient | None = None,
    registry: ToolRegistry | None = None,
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
    service = AgentService(model_client, registry, max_steps=settings.max_steps)

    app = FastAPI(title="cloud-agent-ops agent service", version="0.1.0")

    @app.get("/healthz")
    def healthz() -> dict:
        return {"status": "ok"}

    @app.post("/tasks", response_model=TaskResponse)
    def run_task(request: TaskRequest) -> TaskResponse:
        outcome = service.run(request.prompt)
        return TaskResponse(
            answer=outcome.answer,
            steps=outcome.steps,
            stopped_reason=outcome.stopped_reason,
            usage=asdict(outcome.usage),
            trace=[asdict(event) for event in outcome.trace],
        )

    return app


app = create_app()

if __name__ == "__main__":
    import uvicorn

    env = Settings.from_env()
    uvicorn.run(app, host=env.host, port=env.port)
