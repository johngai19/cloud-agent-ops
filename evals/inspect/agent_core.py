"""Inspect AI 对照任务（第 14 章）：用同一份评估集评估 Agent 服务。

与 promptfoo 配置共用 evals/datasets/ 下的登记版本，读取其中带评分细则
（llm-rubric）的用例，被测对象是 Agent 服务的 HTTP 端点，评分由裁判模型
按细则判定。Inspect 的日志按样本保留完整对话与评分理由，适合在门禁拦截
后逐条复核失败用例。

运行（裁判经 LiteLLM 网关调用，模型名与 evals/judges.yaml 登记一致）：
    export LITELLM_PROXY_BASE_URL=http://localhost:4000
    export LITELLM_PROXY_API_KEY=$LITELLM_MASTER_KEY
    inspect eval evals/inspect/agent_core.py \\
        --model none --model-role grader=litellm-proxy/gpt-6.3-astra \\
        -T dataset_version=v1 -T target_url=http://localhost:8080/tasks
"""

from __future__ import annotations

import json
from pathlib import Path

import httpx
from inspect_ai import Task, task
from inspect_ai.dataset import MemoryDataset, Sample
from inspect_ai.model import ModelOutput
from inspect_ai.scorer import model_graded_qa
from inspect_ai.solver import Generate, Solver, TaskState, solver

DATASETS = Path(__file__).resolve().parent.parent / "datasets"


def load_rubric_samples(name: str, version: str) -> list[Sample]:
    """把登记版本里的 llm-rubric 用例转成 Inspect 样本，细则作为评分目标。"""
    path = DATASETS / name / version / "cases.jsonl"
    samples: list[Sample] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        rubrics = [a["value"] for a in row.get("assert", []) if a.get("type") == "llm-rubric"]
        if not rubrics:
            continue
        samples.append(
            Sample(
                id=row["vars"]["case_id"],
                input=row["vars"]["prompt"],
                target="；".join(rubrics),
                metadata={"category": row["metadata"]["category"], "dataset": f"{name}@{version}"},
            )
        )
    return samples


@solver
def agent_endpoint(target_url: str, tenant: str = "eval", timeout: float = 180.0) -> Solver:
    """把样本输入发给 Agent 服务，回答写入 state.output 供评分器读取。"""

    async def solve(state: TaskState, generate: Generate) -> TaskState:
        async with httpx.AsyncClient(timeout=timeout, trust_env=False) as client:
            response = await client.post(
                target_url, json={"prompt": state.input_text}, headers={"X-Tenant-Id": tenant}
            )
        if response.status_code != 200:
            state.output = ModelOutput.from_content(
                model="agent-service", content="", error=f"HTTP {response.status_code}"
            )
            return state
        body = response.json()
        state.output = ModelOutput.from_content(model="agent-service", content=body.get("answer", ""))
        state.metadata["agent_steps"] = body.get("steps")
        state.metadata["agent_stopped_reason"] = body.get("stopped_reason")
        return state

    return solve


@task
def agent_core(
    dataset_version: str = "v1",
    target_url: str = "http://localhost:8080/tasks",
) -> Task:
    return Task(
        dataset=MemoryDataset(load_rubric_samples("agent-core", dataset_version), name=f"agent-core@{dataset_version}"),
        solver=agent_endpoint(target_url),
        scorer=model_graded_qa(model_role="grader"),
        metadata={"dataset": f"agent-core@{dataset_version}", "judge": "judge-gpt63astra-r1"},
    )
