"""运行配置：全部来自环境变量，默认值只适用于本地开发。

生产部署时 MODEL_BASE_URL 指向 LiteLLM 网关，MODEL_API_KEY 由密钥管理
注入，MODEL_NAME 是网关里登记的模型名。切换模型供应商时只改这三项，
代码不按供应商分叉。
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field


def _hosts_from_env(raw: str) -> frozenset[str]:
    return frozenset(h.strip() for h in raw.split(",") if h.strip())


@dataclass(frozen=True)
class Settings:
    """Agent 服务的运行配置。"""

    model_base_url: str = "http://localhost:4000/v1"
    model_api_key: str = "local-dev-key"
    model_name: str = "gemini-3.5-flash"
    request_timeout_seconds: float = 120.0
    max_steps: int = 8
    allowed_hosts: frozenset[str] = field(default_factory=frozenset)
    host: str = "0.0.0.0"
    port: int = 8080
    # 成本护栏（第 15 章）：价目文件为空时不启用预算与熔断。
    price_table_path: str = ""
    task_max_cost: float = 0.0
    tenant_spend_window_seconds: float = 600.0
    tenant_max_window_spend: float = 0.0
    tenant_breaker_cooldown_seconds: float = 300.0
    task_ledger_path: str = ""

    @classmethod
    def from_env(cls) -> Settings:
        return cls(
            model_base_url=os.environ.get("MODEL_BASE_URL", cls.model_base_url),
            model_api_key=os.environ.get("MODEL_API_KEY", cls.model_api_key),
            model_name=os.environ.get("MODEL_NAME", cls.model_name),
            request_timeout_seconds=float(
                os.environ.get("REQUEST_TIMEOUT_SECONDS", cls.request_timeout_seconds)
            ),
            max_steps=int(os.environ.get("AGENT_MAX_STEPS", cls.max_steps)),
            allowed_hosts=_hosts_from_env(os.environ.get("TOOL_ALLOWED_HOSTS", "")),
            host=os.environ.get("HOST", cls.host),
            port=int(os.environ.get("PORT", cls.port)),
            price_table_path=os.environ.get("PRICE_TABLE_PATH", cls.price_table_path),
            task_max_cost=float(os.environ.get("TASK_MAX_COST", cls.task_max_cost)),
            tenant_spend_window_seconds=float(
                os.environ.get("TENANT_SPEND_WINDOW_SECONDS", cls.tenant_spend_window_seconds)
            ),
            tenant_max_window_spend=float(os.environ.get("TENANT_MAX_WINDOW_SPEND", cls.tenant_max_window_spend)),
            tenant_breaker_cooldown_seconds=float(
                os.environ.get("TENANT_BREAKER_COOLDOWN_SECONDS", cls.tenant_breaker_cooldown_seconds)
            ),
            task_ledger_path=os.environ.get("TASK_LEDGER_PATH", cls.task_ledger_path),
        )
