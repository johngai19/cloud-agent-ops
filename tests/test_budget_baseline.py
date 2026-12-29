"""第 4 章配套模块 ops/budget_baseline 的测试。"""
from ops.budget_baseline import (
    audit_budget_baseline,
    decide_shutdown,
    summarize_budget_baseline,
)


def valid_register():
    return {
        "budget": {
            "name": "cloud-agent-ops-book-budget",
            "amount": 60,
            "currency": "USD",
            "thresholds": [
                {"percent": 0.22, "spend_basis": "CURRENT_SPEND", "action": "confirm"},
                {"percent": 0.53, "spend_basis": "CURRENT_SPEND", "action": "review"},
                {"percent": 0.85, "spend_basis": "CURRENT_SPEND", "action": "prepare_stop"},
                {"percent": 1.0, "spend_basis": "FORECASTED_SPEND", "action": "prepare_stop"},
            ],
            "notification_channels": ["email", "pubsub"],
            "pubsub_topic": "cloud-ops-budget-alerts",
        },
        "quotas": [
            {
                "metric": "CPUS",
                "region": "asia-east2",
                "current_value": 100,
                "alert_percent": 80,
            },
            {
                "metric": "MODEL_REQUESTS_PER_MINUTE",
                "region": "asia-east2",
                "current_value": 60,
                "alert_percent": 80,
            },
        ],
        "limits": [
            {"kind": "cloud_run_max_instances", "target": "agent-service", "value": 10},
            {"kind": "gke_node_pool_max_nodes", "target": "agent-pool", "value": 6},
            {"kind": "task_max_steps", "target": "agent-service", "value": 8},
        ],
    }


def test_valid_register_passes():
    report = audit_budget_baseline(valid_register())
    assert report["ok"] is True
    assert report["violations"] == []
    assert report["warnings"] == []


def test_empty_register_is_violation():
    report = audit_budget_baseline({})
    assert report["ok"] is False
    assert any("budget" in v for v in report["violations"])


def test_missing_actual_tier_is_violation():
    reg = valid_register()
    reg["budget"]["thresholds"] = [
        t for t in reg["budget"]["thresholds"] if t["percent"] != 0.53
    ]
    report = audit_budget_baseline(reg)
    assert any("三档" in v for v in report["violations"])


def test_tier_action_mismatch_is_violation():
    reg = valid_register()
    reg["budget"]["thresholds"][0]["action"] = "prepare_stop"
    report = audit_budget_baseline(reg)
    assert any("动作" in v for v in report["violations"])


def test_tiers_not_ascending_is_violation():
    reg = valid_register()
    tiers = reg["budget"]["thresholds"]
    tiers[0], tiers[1] = tiers[1], tiers[0]
    report = audit_budget_baseline(reg)
    assert any("升序" in v for v in report["violations"])


def test_missing_forecast_threshold_is_violation():
    reg = valid_register()
    reg["budget"]["thresholds"] = [
        t for t in reg["budget"]["thresholds"] if t["spend_basis"] != "FORECASTED_SPEND"
    ]
    report = audit_budget_baseline(reg)
    assert any("预测" in v for v in report["violations"])


def test_forecast_threshold_below_full_is_violation():
    reg = valid_register()
    for t in reg["budget"]["thresholds"]:
        if t["spend_basis"] == "FORECASTED_SPEND":
            t["percent"] = 0.9
    report = audit_budget_baseline(reg)
    assert any("预测" in v for v in report["violations"])


def test_missing_email_channel_is_violation():
    reg = valid_register()
    reg["budget"]["notification_channels"] = ["pubsub"]
    report = audit_budget_baseline(reg)
    assert any("邮件" in v for v in report["violations"])


def test_missing_pubsub_channel_is_violation():
    reg = valid_register()
    reg["budget"]["notification_channels"] = ["email"]
    reg["budget"]["pubsub_topic"] = ""
    report = audit_budget_baseline(reg)
    assert any("Pub/Sub" in v for v in report["violations"])


def test_empty_quotas_is_violation():
    reg = valid_register()
    reg["quotas"] = []
    report = audit_budget_baseline(reg)
    assert any("quotas" in v for v in report["violations"])


def test_quota_missing_alert_percent_is_violation():
    reg = valid_register()
    reg["quotas"][0]["alert_percent"] = None
    report = audit_budget_baseline(reg)
    assert any("告警阈值" in v for v in report["violations"])


def test_quota_value_not_positive_int_is_violation():
    reg = valid_register()
    reg["quotas"][0]["current_value"] = 0
    report = audit_budget_baseline(reg)
    assert any("现值" in v for v in report["violations"])


def test_missing_limit_kind_is_violation():
    reg = valid_register()
    reg["limits"] = [x for x in reg["limits"] if x["kind"] != "task_max_steps"]
    report = audit_budget_baseline(reg)
    assert any("task_max_steps" in v for v in report["violations"])


def test_limit_value_not_positive_int_is_violation():
    reg = valid_register()
    reg["limits"][0]["value"] = -1
    report = audit_budget_baseline(reg)
    assert any("上限值" in v for v in report["violations"])


def test_decide_shutdown_bands():
    assert decide_shutdown(0) == "continue"
    assert decide_shutdown(149.99) == "continue"
    assert decide_shutdown(150) == "report"
    assert decide_shutdown(399.99) == "report"
    assert decide_shutdown(400) == "stop"
    assert decide_shutdown(1000) == "stop"


def test_summarize_counts_and_gaps():
    reg = valid_register()
    reg["limits"] = [x for x in reg["limits"] if x["kind"] != "gke_node_pool_max_nodes"]
    summary = summarize_budget_baseline(reg)
    assert summary["actual_tier_count"] == 3
    assert summary["forecast_threshold_present"] is True
    assert summary["quota_count"] == 2
    assert summary["limit_count"] == 2
    assert summary["missing_limit_kinds"] == ["gke_node_pool_max_nodes"]
    assert summary["notification_channels"] == ["email", "pubsub"]
