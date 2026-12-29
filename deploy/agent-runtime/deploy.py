"""Agent Runtime 部署（第 9 章）。

把 agent/adk_agent.py 构建的 ADK Agent 部署到 Gemini Enterprise Agent
Platform 的 Agent Runtime。部署前须完成第 3 波的模型在役复核；本脚本
只负责提交部署与回读资源名，计费口径见书中第 9 章与实测清单 G-13。

用法：
  GOOGLE_CLOUD_PROJECT=... GOOGLE_CLOUD_LOCATION=asia-east2 \
  STAGING_BUCKET=gs://... python deploy/agent-runtime/deploy.py
"""

from __future__ import annotations

import os
import sys

import vertexai
from vertexai import agent_engines
from vertexai.agent_engines import AdkApp

from agent.adk_agent import build_adk_agent
from agent.config import Settings


def main() -> int:
    project = os.environ["GOOGLE_CLOUD_PROJECT"]
    location = os.environ.get("GOOGLE_CLOUD_LOCATION", "asia-east2")
    staging_bucket = os.environ["STAGING_BUCKET"]
    settings = Settings.from_env()

    vertexai.init(project=project, location=location, staging_bucket=staging_bucket)
    app = AdkApp(agent=build_adk_agent(settings), enable_tracing=True)
    remote = agent_engines.create(
        agent_engine=app,
        requirements=[
            "google-adk>=2,<3",
            "litellm>=1.114.2",
            "fastapi",
            "httpx",
            "pydantic>=2",
        ],
        display_name="cloud-ops-agent",
        description="《云平台/AI Agent 运维》贯穿实例，Agent Runtime 形态。",
        env_vars={
            "MODEL_BASE_URL": settings.model_base_url,
            "MODEL_NAME": settings.model_name,
            "TOOL_ALLOWED_HOSTS": ",".join(sorted(settings.allowed_hosts)),
        },
    )
    print(remote.resource_name)
    return 0


if __name__ == "__main__":
    sys.exit(main())
