"""第 3 章配套模块 ops/iam_baseline 的测试。"""
from ops.iam_baseline import audit_iam_baseline, summarize_iam_baseline


def valid_register():
    return {
        "service_accounts": [
            {
                "account_id": "agent-svc",
                "owner": "agent-owner",
                "review_cycle_days": 90,
                "workload_identity_required": True,
            },
            {
                "account_id": "gateway-svc",
                "owner": "gateway-owner",
                "review_cycle_days": 90,
                "workload_identity_required": False,
            },
            {
                "account_id": "deploy-svc",
                "owner": "deploy-owner",
                "review_cycle_days": 90,
                "workload_identity_required": False,
            },
        ],
        "service_account_keys": [
            {"account_id": "gateway-svc", "key_id": "key-1", "age_days": 30},
        ],
        "project_bindings": [
            {"member": "agent-svc", "role": "run.invoker", "scope": "project"},
            {"member": "ops-group", "role": "logging.viewer", "scope": "project"},
        ],
        "agent_identities": [
            {
                "identity": "agent-main",
                "agent": "research-agent",
                "owner": "agent-owner",
                "review_cycle_days": 90,
            },
        ],
        "agent_tokens": [
            {"identity": "agent-main", "ttl_seconds": 3600},
        ],
        "tool_scopes": [
            {"identity": "agent-main", "tool": "fetch_text", "mode": "read"},
            {"identity": "agent-main", "tool": "model_call", "mode": "write"},
        ],
        "impersonation_grants": [
            {"principal": "deploy-pipeline", "target": "deploy-svc"},
        ],
        "impersonation_allowlist": [
            {"principal": "deploy-pipeline", "target": "deploy-svc"},
        ],
        "workload_identity_bindings": [
            {"workload": "agent-ksa", "service_account": "agent-svc"},
        ],
    }


def test_valid_register_passes():
    report = audit_iam_baseline(valid_register())
    assert report["ok"] is True
    assert report["violations"] == []
    assert report["warnings"] == []


def test_empty_register_is_violation():
    report = audit_iam_baseline({"service_accounts": [], "agent_identities": []})
    assert report["ok"] is False
    assert any("service_accounts" in v for v in report["violations"])


def test_key_age_over_limit_is_violation():
    reg = valid_register()
    reg["service_account_keys"][0]["age_days"] = 120
    report = audit_iam_baseline(reg)
    assert any("年龄" in v for v in report["violations"])


def test_too_many_keys_for_one_account_is_violation():
    reg = valid_register()
    reg["service_account_keys"] = [
        {"account_id": "gateway-svc", "key_id": "key-1", "age_days": 10},
        {"account_id": "gateway-svc", "key_id": "key-2", "age_days": 20},
        {"account_id": "gateway-svc", "key_id": "key-3", "age_days": 30},
    ]
    report = audit_iam_baseline(reg)
    assert any("数量" in v for v in report["violations"])


def test_basic_role_at_project_scope_is_violation():
    reg = valid_register()
    reg["project_bindings"].append(
        {"member": "ops-group", "role": "editor", "scope": "project"}
    )
    report = audit_iam_baseline(reg)
    assert any("基本角色" in v for v in report["violations"])


def test_basic_role_full_name_at_project_scope_is_violation():
    reg = valid_register()
    reg["project_bindings"].append(
        {"member": "ops-group", "role": "roles/owner", "scope": "project"}
    )
    report = audit_iam_baseline(reg)
    assert any("基本角色" in v for v in report["violations"])


def test_service_account_missing_owner_is_violation():
    reg = valid_register()
    reg["service_accounts"][0]["owner"] = ""
    report = audit_iam_baseline(reg)
    assert any("负责人" in v for v in report["violations"])


def test_service_account_missing_review_cycle_is_violation():
    reg = valid_register()
    del reg["service_accounts"][1]["review_cycle_days"]
    report = audit_iam_baseline(reg)
    assert any("评审周期" in v for v in report["violations"])


def test_identity_shared_by_two_agents_is_violation():
    reg = valid_register()
    reg["agent_identities"].append(
        {
            "identity": "agent-main",
            "agent": "second-agent",
            "owner": "agent-owner",
            "review_cycle_days": 90,
        }
    )
    report = audit_iam_baseline(reg)
    assert any("共用" in v for v in report["violations"])


def test_agent_identity_missing_owner_is_violation():
    reg = valid_register()
    reg["agent_identities"][0]["owner"] = ""
    report = audit_iam_baseline(reg)
    assert any("负责人" in v for v in report["violations"])


def test_agent_token_ttl_over_one_hour_is_violation():
    reg = valid_register()
    reg["agent_tokens"][0]["ttl_seconds"] = 7200
    report = audit_iam_baseline(reg)
    assert any("有效期" in v for v in report["violations"])


def test_tool_scope_invalid_mode_is_violation():
    reg = valid_register()
    reg["tool_scopes"][0]["mode"] = "admin"
    report = audit_iam_baseline(reg)
    assert any("模式" in v for v in report["violations"])


def test_tool_scope_missing_tool_is_violation():
    reg = valid_register()
    reg["tool_scopes"].append({"identity": "agent-main", "mode": "read"})
    report = audit_iam_baseline(reg)
    assert any("工具" in v for v in report["violations"])


def test_impersonation_grant_outside_allowlist_is_violation():
    reg = valid_register()
    reg["impersonation_grants"].append(
        {"principal": "temp-job", "target": "deploy-svc"}
    )
    report = audit_iam_baseline(reg)
    assert any("模拟" in v for v in report["violations"])


def test_workload_identity_binding_missing_is_violation():
    reg = valid_register()
    reg["workload_identity_bindings"] = []
    report = audit_iam_baseline(reg)
    assert any("工作负载身份绑定" in v for v in report["violations"])


def test_summarize_counts_and_gaps():
    reg = valid_register()
    reg["agent_tokens"][0]["ttl_seconds"] = 7200
    reg["project_bindings"].append(
        {"member": "ops-group", "role": "viewer", "scope": "project"}
    )
    summary = summarize_iam_baseline(reg)
    assert summary["service_account_count"] == 3
    assert summary["agent_identity_count"] == 1
    assert summary["key_count"] == 1
    assert summary["tokens_over_ttl"] == ["agent-main"]
    assert summary["basic_role_bindings"] == ["ops-group:viewer"]
    assert summary["impersonation_grants_not_allowlisted"] == []
