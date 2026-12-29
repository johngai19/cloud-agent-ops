"""线上抽样评估测试：确定性抽样、分窗通过率与漂移超限的处置判定。"""

import pytest

from ops.online_eval import (
    DriftPolicy,
    GradedSample,
    Sampler,
    evaluate_drift,
    window_stats,
)


def test_sampler_is_deterministic_and_close_to_rate():
    sampler = Sampler(rate=0.05, salt="2026-12")
    picks = [sampler.should_sample(f"task-{i}") for i in range(20000)]
    assert picks == [sampler.should_sample(f"task-{i}") for i in range(20000)]
    assert 0.04 < sum(picks) / len(picks) < 0.06


def test_sampler_always_includes_forced_categories():
    sampler = Sampler(rate=0.0, salt="s", always=frozenset({"escalated"}))
    assert sampler.should_sample("t1", tags={"escalated"})
    assert not sampler.should_sample("t1")


def test_sampler_rate_bounds():
    with pytest.raises(ValueError):
        Sampler(rate=1.5, salt="s")


def g(window, passed, judge="judge-gpt63astra-r1", release="agent-0.1.0"):
    return GradedSample(task_id=f"{window}-{passed}", window=window, passed=passed, judge=judge, release=release)


def samples(window, n, n_pass, **kw):
    return [g(window, i < n_pass, **kw) for i in range(n)]


POLICY = DriftPolicy(baseline_pass_rate=0.90, review_drop=0.05, rollback_drop=0.10,
                     min_samples=50, consecutive_windows=2)


def test_window_stats_groups_by_window_and_judge():
    stats = window_stats(samples("d1", 100, 90) + samples("d2", 100, 80))
    assert [s.window for s in stats] == ["d1", "d2"]
    assert stats[1].pass_rate == pytest.approx(0.80)


def test_no_action_within_tolerance():
    decision = evaluate_drift(samples("d1", 100, 88) + samples("d2", 100, 87), POLICY)
    assert decision.action == "none"


def test_single_bad_window_triggers_review_not_rollback():
    decision = evaluate_drift(samples("d1", 100, 90) + samples("d2", 100, 78), POLICY)
    assert decision.action == "review"


def test_consecutive_windows_beyond_rollback_drop_trigger_rollback():
    decision = evaluate_drift(samples("d1", 100, 78) + samples("d2", 100, 76), POLICY)
    assert decision.action == "rollback"
    assert decision.release == "agent-0.1.0"


def test_small_windows_are_insufficient_not_drift():
    decision = evaluate_drift(samples("d1", 20, 10) + samples("d2", 20, 10), POLICY)
    assert decision.action == "insufficient"


def test_judge_change_inside_series_blocks_decision():
    series = samples("d1", 100, 78, judge="judge-a") + samples("d2", 100, 76, judge="judge-b")
    decision = evaluate_drift(series, POLICY)
    assert decision.action == "judge_changed"


def test_policy_validation():
    with pytest.raises(ValueError):
        DriftPolicy(baseline_pass_rate=0.9, review_drop=0.1, rollback_drop=0.05, min_samples=10,
                    consecutive_windows=1)


def test_cli_reads_jsonl_and_maps_actions_to_exit_codes(tmp_path, capsys):
    import json

    from ops.online_eval import main

    path = tmp_path / "graded.jsonl"
    rows = [{"task_id": f"{w}-{i}", "window": w, "passed": i < n, "judge": "j", "release": "r1"}
            for w, n in (("d1", 78), ("d2", 76)) for i in range(100)]
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    args = [str(path), "--baseline-pass-rate", "0.9", "--review-drop", "0.05", "--rollback-drop", "0.10",
            "--min-samples", "50", "--consecutive-windows", "2"]
    assert main(args) == 3
    assert "rollback" in capsys.readouterr().out
    rows = [{"task_id": f"d1-{i}", "window": "d1", "passed": i < 89, "judge": "j", "release": "r1"} for i in range(100)]
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    assert main(args) == 0
