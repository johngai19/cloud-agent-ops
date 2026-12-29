"""第 8 章配套：GKE 集群基线审计的单元测试。

审计对象是集群配置的字典形状（与 infra/cluster 模块及 deploy/gke 清单的
字段对应），检查版本通道、默认节点池移除与工作负载身份、节点池自动扩缩
与自动修复升级、机型与启动盘、工作负载的滚动更新策略、副本与自动扩缩
范围、密钥引用与标签八类基线；滚动记录汇总函数供更新与回滚回填时使用。
"""
from ops.gke_baseline import audit_cluster, summarize_rollout


def base_cluster():
    return {
        "name": "cloud-ops-gke",
        "location": "asia-east2-a",
        "release_channel": "REGULAR",
        "remove_default_node_pool": True,
        "workload_identity_enabled": True,
        "labels": {"team": "platform", "env": "prod", "workload": "agent", "book": "cloud-agent-ops"},
        "node_pool": {
            "name": "default-pool",
            "machine_type": "e2-small",
            "disk_size_gb": 30,
            "disk_type": "pd-balanced",
            "min_nodes": 1,
            "max_nodes": 3,
            "auto_repair": True,
            "auto_upgrade": True,
        },
        "deployment": {
            "replicas": 2,
            "strategy": "RollingUpdate",
            "max_unavailable": 0,
            "max_surge": 1,
            "service_account_name": "cloud-ops-agent",
            "env": [
                {"name": "MODEL_BASE_URL", "value": "http://cloud-ops-gateway:4000/v1"},
                {"name": "MODEL_API_KEY", "secret_ref": "litellm-master-key"},
            ],
        },
        "hpa": {"min_replicas": 2, "max_replicas": 10, "target_cpu_percent": 70},
    }


def test_compliant_cluster_passes():
    report = audit_cluster(base_cluster())
    assert report["ok"] is True
    assert report["violations"] == []


def test_unpinned_release_channel_flagged():
    cfg = base_cluster()
    cfg["release_channel"] = "NONE"
    report = audit_cluster(cfg)
    assert report["ok"] is False
    assert any("release_channel" in v for v in report["violations"])


def test_default_node_pool_kept_flagged():
    cfg = base_cluster()
    cfg["remove_default_node_pool"] = False
    report = audit_cluster(cfg)
    assert any("remove_default_node_pool" in v for v in report["violations"])


def test_workload_identity_disabled_flagged():
    cfg = base_cluster()
    cfg["workload_identity_enabled"] = False
    report = audit_cluster(cfg)
    assert any("workload_identity" in v for v in report["violations"])


def test_node_pool_autoscaling_out_of_range_flagged():
    cfg = base_cluster()
    cfg["node_pool"]["max_nodes"] = 20
    report = audit_cluster(cfg)
    assert any("max_nodes" in v for v in report["violations"])


def test_auto_repair_or_upgrade_disabled_flagged():
    cfg = base_cluster()
    cfg["node_pool"]["auto_upgrade"] = False
    report = audit_cluster(cfg)
    assert any("auto_upgrade" in v for v in report["violations"])


def test_unregistered_machine_type_flagged():
    cfg = base_cluster()
    cfg["node_pool"]["machine_type"] = "n1-standard-1"
    report = audit_cluster(cfg)
    assert any("machine_type" in v for v in report["violations"])


def test_max_unavailable_above_zero_flagged():
    cfg = base_cluster()
    cfg["deployment"]["max_unavailable"] = 1
    report = audit_cluster(cfg)
    assert any("max_unavailable" in v for v in report["violations"])


def test_plaintext_api_key_and_missing_label_flagged():
    cfg = base_cluster()
    cfg["deployment"]["env"] = [{"name": "MODEL_API_KEY", "value": "sk-plaintext"}]
    del cfg["labels"]["book"]
    report = audit_cluster(cfg)
    assert any("MODEL_API_KEY" in v for v in report["violations"])
    assert any("book" in v for v in report["violations"])


def test_summarize_rollout_counts_revisions():
    events = [
        {"revision": 1, "action": "apply", "ready": True},
        {"revision": 2, "action": "update", "ready": True},
        {"revision": 1, "action": "undo", "ready": True},
    ]
    summary = summarize_rollout(events)
    assert summary["count"] == 3
    assert summary["updates"] == 1
    assert summary["rollbacks"] == 1
    assert summary["all_ready"] is True
    assert summarize_rollout([])["count"] == 0
