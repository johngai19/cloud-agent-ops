"""Agent Runtime 入口：把回合循环接进 Google ADK。

ADK 负责会话、运行托管与平台侧的轨迹上报；模型调用仍走本仓的
model_client，工具仍出自本仓的注册表。这样同一套业务逻辑在虚拟机、
Cloud Run 与 Agent Runtime 三种形态下行为一致，形态差异只剩部署与
运维面。部署动作见 deploy/agent-runtime/deploy.py。
"""

from __future__ import annotations

from google.adk.agents import LlmAgent
from google.adk.models.lite_llm import LiteLlm

from .config import Settings
from .service import SYSTEM_PROMPT
from .tools import build_default_registry


def build_adk_agent(settings: Settings | None = None) -> LlmAgent:
    """构建供 Agent Runtime 部署的 ADK Agent。

    模型名以 openai/ 前缀交给 ADK 的 LiteLlm 适配层，端点与密钥由环境
    变量给出，与 HTTP 入口共用同一组配置项。
    """
    settings = settings or Settings.from_env()
    registry = build_default_registry(settings.allowed_hosts)

    def utc_now() -> str:
        """返回当前协调世界时，ISO 8601 格式。"""
        return registry.call("utc_now", {})

    def fetch_text(url: str) -> str:
        """抓取白名单内主机的文本页面。url 为完整地址。"""
        return registry.call("fetch_text", {"url": url})

    model = LiteLlm(
        model=f"openai/{settings.model_name}",
        api_base=settings.model_base_url,
        api_key=settings.model_api_key,
    )
    return LlmAgent(
        name="cloud_ops_agent",
        model=model,
        instruction=SYSTEM_PROMPT,
        tools=[utc_now, fetch_text],
    )


root_agent = None  # 部署时由 deploy.py 调用 build_adk_agent 构建，避免导入期读环境。
