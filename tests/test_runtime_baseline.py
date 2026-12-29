"""第 9 章配套：托管 Agent 运行时部署基线审计的单元测试。

审计对象是部署配置的字典形状（与 deploy/agent-runtime/deploy.py 及
实测清单 G-13 的字段对应），检查区域、追踪开启、依赖版本范围与
禁用版本、环境变量白名单与明文密钥、暂存桶形状、会话清理登记、
模型在役复核登记与标签八类基线；对照汇总函数处理自建与托管两
形态的延迟与费用行，供 G-13 对照读数回填时使用。
"""
from ops.runtime_baseline import audit_runtime, summarize_compare


def base_deployment():
    return {
        "display_name": "cloud-ops-agent",
        "location": "asia-east2",
        "tracing_enabled": True,
        "staging_bucket": "gs://cloud-agent-ops-staging",
        "requirements": ["google-adk>=2,<3", "litellm>=1.114.2", "fastapi", "httpx", "pydantic>=2"],
        "env_vars": {
            "MODEL_BASE_URL": "https://gateway.example.invalid/v1",
            "MODEL_NAME": "flash-tier-model",
            "TOOL_ALLOWED_HOSTS": "api.example.invalid",
        },
        "session_cleanup": {"registered": True, "only_completed": True, "before_cutoff_required": True},
        "model_review": {"checked": True, "model_id": "flash-tier-model", "retired_ids_absent": True},
        "labels": {"team": "platform", "env": "prod", "workload": "agent", "book": "cloud-agent-ops"},
    }


def test_compliant_deployment_passes():
    report = audit_runtime(base_deployment())
    assert report["ok"] is True
    assert report["violations"] == []


def test_wrong_location_flagged():
    cfg = base_deployment()
    cfg["location"] = "us-central1"
    report = audit_runtime(cfg)
    assert report["ok"] is False
    assert any("location" in v for v in report["violations"])


def test_tracing_disabled_flagged():
    cfg = base_deployment()
    cfg["tracing_enabled"] = False
    report = audit_runtime(cfg)
    assert any("tracing" in v for v in report["violations"])


def test_banned_litellm_version_flagged():
    cfg = base_deployment()
    cfg["requirements"] = ["google-adk>=2,<3", "litellm==1.82.7"]
    report = audit_runtime(cfg)
    assert any("litellm" in v for v in report["violations"])


def test_unpinned_adk_requirement_flagged():
    cfg = base_deployment()
    cfg["requirements"] = ["google-adk", "litellm>=1.114.2"]
    report = audit_runtime(cfg)
    assert any("google-adk" in v for v in report["violations"])


def test_plaintext_api_key_env_flagged():
    cfg = base_deployment()
    cfg["env_vars"]["MODEL_API_KEY"] = "sk-plaintext"
    report = audit_runtime(cfg)
    assert any("MODEL_API_KEY" in v for v in report["violations"])


def test_missing_allowed_hosts_flagged():
    cfg = base_deployment()
    del cfg["env_vars"]["TOOL_ALLOWED_HOSTS"]
    report = audit_runtime(cfg)
    assert any("TOOL_ALLOWED_HOSTS" in v for v in report["violations"])


def test_staging_bucket_shape_flagged():
    cfg = base_deployment()
    cfg["staging_bucket"] = "cloud-agent-ops-staging"
    report = audit_runtime(cfg)
    assert any("staging_bucket" in v for v in report["violations"])


def test_session_cleanup_not_registered_flagged():
    cfg = base_deployment()
    cfg["session_cleanup"]["only_completed"] = False
    report = audit_runtime(cfg)
    assert any("session_cleanup" in v for v in report["violations"])


def test_model_review_missing_and_label_missing_flagged():
    cfg = base_deployment()
    cfg["model_review"]["retired_ids_absent"] = False
    del cfg["labels"]["book"]
    report = audit_runtime(cfg)
    assert any("model_review" in v for v in report["violations"])
    assert any("book" in v for v in report["violations"])


def test_summarize_compare_groups_forms():
    rows = [
        {"form": "self-hosted", "latency_ms": 100, "cost_hkd": 0.4},
        {"form": "self-hosted", "latency_ms": 300, "cost_hkd": 0.6},
        {"form": "managed", "latency_ms": 200, "cost_hkd": 1.0},
    ]
    summary = summarize_compare(rows)
    assert summary["count"] == 3
    assert summary["forms"]["self-hosted"]["count"] == 2
    assert summary["forms"]["self-hosted"]["mean_latency_ms"] == 200.0
    assert summary["forms"]["managed"]["total_cost_hkd"] == 1.0
    assert summarize_compare([])["count"] == 0
