"""Agent Runtime 会话清理：删除指定时间点之前结束的会话。

会话与记忆按量计费（Agent Compute 与 Agent Memory），实测收尾与日常
巡检都要执行清理。本脚本只删状态为已结束且早于 --before 的会话，
进行中的会话不在范围内。

用法：
  GOOGLE_CLOUD_PROJECT=... python deploy/agent-runtime/cleanup_sessions.py \
      --resource-name projects/.../reasoningEngines/... --before 2026-12-01T00:00:00Z
"""

from __future__ import annotations

import argparse
import sys

import vertexai
from vertexai import agent_engines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="清理 Agent Runtime 已结束会话")
    parser.add_argument("--resource-name", required=True)
    parser.add_argument("--before", required=True, help="ISO 8601 时间点，删除该点之前结束的会话")
    parser.add_argument("--project", default=None)
    parser.add_argument("--location", default="asia-east2")
    args = parser.parse_args(argv)

    vertexai.init(project=args.project, location=args.location)
    engine = agent_engines.get(args.resource_name)
    deleted = 0
    for session in engine.list_sessions():
        end_time = getattr(session, "end_time", None)
        state = str(getattr(session, "state", ""))
        if end_time is not None and state.endswith("COMPLETED") and str(end_time) < args.before:
            engine.delete_session(session_id=session.id)
            deleted += 1
    print(f"deleted {deleted} sessions")
    return 0


if __name__ == "__main__":
    sys.exit(main())
