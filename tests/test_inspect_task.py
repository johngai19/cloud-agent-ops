"""Inspect AI 对照任务测试：从登记评估集取出带评分细则的用例。未安装 inspect_ai 时跳过。"""

import importlib.util
import sys
from pathlib import Path

import pytest

pytest.importorskip("inspect_ai")

REPO = Path(__file__).resolve().parent.parent


def load_module():
    spec = importlib.util.spec_from_file_location("agent_core_task", REPO / "evals" / "inspect" / "agent_core.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["agent_core_task"] = module
    spec.loader.exec_module(module)
    return module


def test_rubric_samples_cover_only_llm_rubric_cases():
    module = load_module()
    samples = module.load_rubric_samples("agent-core", "v1")
    ids = {s.id for s in samples}
    assert "core-003" in ids  # 带细则
    assert "core-001" not in ids  # 只有确定性断言
    assert all(s.metadata["dataset"] == "agent-core@v1" for s in samples)
    assert all(s.target for s in samples)
