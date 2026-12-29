"""第 7 章配套：Cloud Run 服务基线审计的单元测试。

审计对象是服务定义的字典形状（与 deploy/cloudrun/service.yaml 的字段对应），
检查扩缩上下限、并发与超时、资源限额、专用服务账号、密钥引用与标签六类基线；
延迟汇总函数供冷启动样本回填时计算分位数与冷启动占比。
"""
from ops.cloudrun_baseline import audit_service, summarize_latency


def base_service():
    return {
        "name": "cloud-ops-agent",
        "labels": {"team": "platform", "env": "prod", "workload": "agent"},
        "min_instances": 0,
        "max_instances": 10,
        "container_concurrency": 20,
        "timeout_seconds": 900,
        "cpu": "2",
        "memory": "1Gi",
        "container_port": 8080,
        "startup_probe_path": "/healthz",
        "service_account_email": "cloud-ops-agent@proj.iam.gserviceaccount.com",
        "env": [
            {"name": "MODEL_BASE_URL", "value": "https://gateway.example/v1"},
            {"name": "MODEL_API_KEY", "secret_ref": "litellm-master-key"},
        ],
    }


def test_compliant_service_passes():
    report = audit_service(base_service())
    assert report["ok"] is True
    assert report["violations"] == []


def test_min_instances_above_zero_flagged():
    svc = base_service()
    svc["min_instances"] = 1
    report = audit_service(svc)
    assert report["ok"] is False
    assert any("min_instances" in v for v in report["violations"])


def test_max_instances_out_of_range_flagged():
    svc = base_service()
    svc["max_instances"] = 100
    report = audit_service(svc)
    assert any("max_instances" in v for v in report["violations"])


def test_concurrency_out_of_range_flagged():
    svc = base_service()
    svc["container_concurrency"] = 0
    report = audit_service(svc)
    assert any("container_concurrency" in v for v in report["violations"])


def test_timeout_above_limit_flagged():
    svc = base_service()
    svc["timeout_seconds"] = 7200
    report = audit_service(svc)
    assert any("timeout_seconds" in v for v in report["violations"])


def test_plaintext_api_key_flagged():
    svc = base_service()
    svc["env"] = [{"name": "MODEL_API_KEY", "value": "sk-plaintext"}]
    report = audit_service(svc)
    assert any("MODEL_API_KEY" in v for v in report["violations"])


def test_default_service_account_flagged():
    svc = base_service()
    svc["service_account_email"] = ""
    report = audit_service(svc)
    assert any("service_account" in v for v in report["violations"])


def test_missing_label_flagged():
    svc = base_service()
    del svc["labels"]["workload"]
    report = audit_service(svc)
    assert any("workload" in v for v in report["violations"])


def test_missing_startup_probe_flagged():
    svc = base_service()
    svc["startup_probe_path"] = ""
    report = audit_service(svc)
    assert any("startup_probe" in v for v in report["violations"])


def test_summarize_latency_percentiles_and_cold_share():
    samples = [
        {"latency_ms": 100.0, "cold_start": False},
        {"latency_ms": 200.0, "cold_start": False},
        {"latency_ms": 300.0, "cold_start": False},
        {"latency_ms": 900.0, "cold_start": True},
    ]
    summary = summarize_latency(samples)
    assert summary["count"] == 4
    assert summary["cold_count"] == 1
    assert summary["cold_share"] == 0.25
    assert summary["p50_ms"] == 200.0
    assert summary["p95_ms"] == 900.0
    assert summarize_latency([])["count"] == 0
