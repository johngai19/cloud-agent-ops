"""第 2 章配套模块 ops/account_baseline 的测试。"""
from ops.account_baseline import audit_account_baseline, summarize_account_baseline


def valid_register():
    return {
        "projects": [
            {
                "project_id": "platform-agent-prod",
                "billable": True,
                "billing_account": "billing-001",
                "billing_admins": ["billing-lead"],
                "project_admins": ["ops-lead"],
                "labels": {
                    "team": "platform",
                    "env": "prod",
                    "workload": "agent",
                    "book": "cloud-agent-ops",
                },
            }
        ],
        "org_bindings": [
            {"member": "lead", "role": "organization_admin", "scope": "organization"},
            {"member": "auditor", "role": "audit_viewer", "scope": "organization"},
        ],
    }


def test_valid_register_passes():
    report = audit_account_baseline(valid_register())
    assert report["ok"] is True
    assert report["violations"] == []
    assert report["warnings"] == []


def test_empty_projects_is_violation():
    report = audit_account_baseline({"projects": [], "org_bindings": []})
    assert report["ok"] is False
    assert any("projects" in v for v in report["violations"])


def test_project_id_two_segments_is_violation():
    reg = valid_register()
    reg["projects"][0]["project_id"] = "agent-prod"
    report = audit_account_baseline(reg)
    assert any("三段" in v for v in report["violations"])


def test_project_id_uppercase_is_violation():
    reg = valid_register()
    reg["projects"][0]["project_id"] = "Platform-Agent-Prod"
    report = audit_account_baseline(reg)
    assert any("小写" in v for v in report["violations"])


def test_project_id_env_segment_not_in_set_is_violation():
    reg = valid_register()
    reg["projects"][0]["project_id"] = "platform-agent-live"
    report = audit_account_baseline(reg)
    assert any("环境段" in v for v in report["violations"])


def test_duplicate_project_id_is_violation():
    reg = valid_register()
    reg["projects"].append(dict(reg["projects"][0]))
    report = audit_account_baseline(reg)
    assert any("重复" in v for v in report["violations"])


def test_missing_label_key_is_violation():
    reg = valid_register()
    del reg["projects"][0]["labels"]["book"]
    report = audit_account_baseline(reg)
    assert any("book" in v for v in report["violations"])


def test_label_value_outside_closed_set_is_violation():
    reg = valid_register()
    reg["projects"][0]["labels"]["workload"] = "unknown-thing"
    report = audit_account_baseline(reg)
    assert any("workload" in v for v in report["violations"])


def test_label_value_not_lowercase_hyphen_is_violation():
    reg = valid_register()
    reg["projects"][0]["labels"]["team"] = "Platform_Team"
    report = audit_account_baseline(reg)
    assert any("team" in v for v in report["violations"])


def test_billable_project_without_billing_account_is_violation():
    reg = valid_register()
    reg["projects"][0]["billing_account"] = ""
    report = audit_account_baseline(reg)
    assert any("计费账号" in v for v in report["violations"])


def test_non_billable_project_may_omit_billing_account():
    reg = valid_register()
    reg["projects"][0]["billable"] = False
    reg["projects"][0]["billing_account"] = ""
    report = audit_account_baseline(reg)
    assert report["ok"] is True


def test_same_person_billing_and_project_admin_is_violation():
    reg = valid_register()
    reg["projects"][0]["project_admins"] = ["billing-lead"]
    report = audit_account_baseline(reg)
    assert any("分离" in v for v in report["violations"])


def test_org_binding_beyond_whitelist_warns():
    reg = valid_register()
    reg["org_bindings"].append(
        {"member": "dev", "role": "project_owner", "scope": "organization"}
    )
    report = audit_account_baseline(reg)
    assert any("project_owner" in w for w in report["warnings"])


def test_summarize_counts_and_gaps():
    reg = valid_register()
    reg["projects"][0]["billing_account"] = ""
    summary = summarize_account_baseline(reg)
    assert summary["project_count"] == 1
    assert summary["projects_without_billing"] == ["platform-agent-prod"]
    assert summary["org_binding_count"] == 2
    assert summary["org_bindings_beyond_whitelist"] == []
