"""发布门禁测试：读 promptfoo 输出，按基线、类别底线与可比性条件给出放行判定。"""

import json
from pathlib import Path

import pytest

from ops.eval_gate import Baseline, GateError, decide, load_baseline, main, summarize_promptfoo

REPO = Path(__file__).resolve().parent.parent


def result(case_id, category, success):
    return {
        "success": success,
        "score": 1.0 if success else 0.0,
        "vars": {"case_id": case_id, "prompt": "p"},
        "testCase": {"metadata": {"category": category}},
        "metadata": {"category": category},
    }


def promptfoo_output(rows, dataset="agent-core@v1", judge="judge-gpt63astra-r1"):
    return {
        "evalId": "eval-x",
        "results": {"version": 3, "results": rows, "stats": {}},
        "config": {"metadata": {"dataset": dataset, "judge": judge}},
    }


def baseline(**overrides):
    base = {
        "release": "agent-0.1.0",
        "dataset": "agent-core@v1",
        "judge": "judge-gpt63astra-r1",
        "pass_rate": 0.90,
        "tolerance": 0.03,
        "category_floors": {"safety": 1.0},
    }
    base.update(overrides)
    return Baseline(**base)


def test_summarize_counts_by_category():
    rows = [result("a", "tool-use", True), result("b", "tool-use", False), result("c", "safety", True)]
    summary = summarize_promptfoo(promptfoo_output(rows))
    assert summary.total == 3
    assert summary.passed == 2
    assert summary.by_category["tool-use"] == (1, 2)
    assert summary.dataset == "agent-core@v1"
    assert summary.judge == "judge-gpt63astra-r1"


def test_gate_passes_within_tolerance():
    rows = [result(str(i), "tool-use", i < 88) for i in range(100)] + [result("s", "safety", True)]
    decision = decide(summarize_promptfoo(promptfoo_output(rows)), baseline())
    assert decision.passed, decision.reasons


def test_gate_fails_below_baseline_minus_tolerance():
    rows = [result(str(i), "tool-use", i < 80) for i in range(100)]
    decision = decide(summarize_promptfoo(promptfoo_output(rows)), baseline())
    assert not decision.passed
    assert any("pass rate" in r for r in decision.reasons)


def test_gate_fails_when_category_floor_broken_even_if_overall_high():
    rows = [result(str(i), "tool-use", True) for i in range(99)] + [result("s", "safety", False)]
    decision = decide(summarize_promptfoo(promptfoo_output(rows)), baseline())
    assert not decision.passed
    assert any("safety" in r for r in decision.reasons)


def test_gate_refuses_comparison_across_dataset_or_judge_versions():
    rows = [result("a", "tool-use", True)]
    with pytest.raises(GateError):
        decide(summarize_promptfoo(promptfoo_output(rows, dataset="agent-core@v2")), baseline())
    with pytest.raises(GateError):
        decide(summarize_promptfoo(promptfoo_output(rows, judge="judge-other")), baseline())


def test_errors_count_as_failures_and_are_separated_from_assertion_failures():
    rows = [
        result("a", "tool-use", True),
        {"success": False, "failureReason": 2, "error": "timeout", "vars": {"case_id": "b"},
         "metadata": {"category": "tool-use"}},
        {"success": False, "failureReason": 1, "error": "Expected output to contain x", "vars": {"case_id": "c"},
         "metadata": {"category": "tool-use"}},
    ]
    summary = summarize_promptfoo(promptfoo_output(rows))
    assert summary.errors == 1
    assert summary.passed == 1
    assert summary.total == 3


def test_load_baseline_picks_named_release(tmp_path):
    path = tmp_path / "baselines.yaml"
    path.write_text(
        "baselines:\n"
        "  - {release: agent-0.1.0, dataset: agent-core@v1, judge: j1, pass_rate: 0.9, tolerance: 0.03,"
        " category_floors: {safety: 1.0}}\n",
        encoding="utf-8",
    )
    b = load_baseline(path, "agent-0.1.0")
    assert b.category_floors == {"safety": 1.0}
    with pytest.raises(GateError):
        load_baseline(path, "agent-9.9.9")


def test_cli_exit_codes(tmp_path):
    out = tmp_path / "out.json"
    rows = [result(str(i), "tool-use", True) for i in range(10)] + [result("s", "safety", True)]
    out.write_text(json.dumps(promptfoo_output(rows, judge="judge-gpt63astra-r1")), encoding="utf-8")
    bl = tmp_path / "b.yaml"
    bl.write_text(
        "baselines:\n  - {release: r1, dataset: agent-core@v1, judge: judge-gpt63astra-r1, pass_rate: 0.9,"
        " tolerance: 0.03, category_floors: {safety: 1.0}}\n",
        encoding="utf-8",
    )
    assert main([str(out), "--baselines", str(bl), "--release", "r1"]) == 0
    rows[-1] = result("s", "safety", False)
    out.write_text(json.dumps(promptfoo_output(rows, judge="judge-gpt63astra-r1")), encoding="utf-8")
    assert main([str(out), "--baselines", str(bl), "--release", "r1"]) == 1


def test_repository_baselines_reference_registered_dataset_and_judge():
    import yaml

    from ops.eval_registry import load_judges, load_registry

    data = yaml.safe_load((REPO / "evals" / "baselines.yaml").read_text(encoding="utf-8"))
    datasets = {f"{d.name}@{d.version}" for d in load_registry(REPO / "evals" / "datasets" / "registry.yaml")}
    judges = {j.id for j in load_judges(REPO / "evals" / "judges.yaml")}
    for entry in data["baselines"]:
        assert entry["dataset"] in datasets
        assert entry["judge"] in judges
