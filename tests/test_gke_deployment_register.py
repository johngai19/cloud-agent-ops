"""第 8 章集群部署登记层审计的单元测试。

登记形状与正文 8.7 节的登记 JSON 示例对应，审计对象为集群、节点池、
发布与同步的登记层，与 ops/gke_baseline.py 审计的集群配置分开。
"""
from __future__ import annotations

import json
import subprocess
import sys

import pytest

from ops.gke_deployment_register import (
    audit_gke_register,
    parse_gke_version,
    summarize_gke_register,
)

DIGEST_A = "sha256:" + "a" * 64
DIGEST_B = "sha256:" + "b" * 64
HEALTH = {"rollout_complete": True, "healthz_passed": True, "agent_roundtrip": True}


def valid_register() -> dict:
    return {
        "cluster": "cloud-ops-gke",
        "location": "asia-east2-a",
        "release_channel": "REGULAR",
        "control_plane_version": "1.36.2-gke.1000",
        "labels": {"team": "platform", "env": "prod", "workload": "agent", "book": "cloud-agent-ops"},
        "maintenance": {
            "start": "2026-12-15T18:00:00Z",
            "end": "2026-12-15T22:00:00Z",
            "recurrence": "FREQ=DAILY",
            "exclusions": [
                {"name": "year-end", "scope": "no_upgrades", "end": "2027-01-05T00:00:00Z", "reason": "业务冻结"}
            ],
        },
        "node_pools": [
            {
                "name": "default-pool",
                "machine_type": "e2-small",
                "node_version": "1.35.6-gke.2000",
                "min_nodes": 1,
                "max_nodes": 3,
            }
        ],
        "images": [
            {"digest": DIGEST_A, "commit": "abc1234", "retained": True},
            {"digest": DIGEST_B, "commit": "def5678", "retained": True},
        ],
        "releases": [
            {
                "revision": 1, "action": "apply", "deployed_at": "2026-12-15T03:00:00Z",
                "config_commit": "1111111", "image_digest": DIGEST_A, "health": dict(HEALTH),
            },
            {
                "revision": 2, "action": "update", "deployed_at": "2026-12-16T03:00:00Z",
                "config_commit": "2222222", "image_digest": DIGEST_B, "health": dict(HEALTH),
            },
        ],
        "sync": {"config_commit": "2222222", "status": "Synced", "drift_count": 0},
        "cleanups": [
            {"workload_deleted": True, "cluster_deleted": True, "nodes_cleared": True}
        ],
    }


def violations(reg: dict) -> list[str]:
    return audit_gke_register(reg)["violations"]


def assert_flagged(reg: dict, *words: str) -> None:
    report = audit_gke_register(reg)
    assert report["ok"] is False
    assert any(all(word in item for word in words) for item in report["violations"]), report["violations"]


def test_valid_register_passes():
    assert audit_gke_register(valid_register()) == {"ok": True, "violations": []}


def test_parse_version():
    assert parse_gke_version("1.37.3-gke.1094000") == (1, 37, 3, 1094000)
    assert parse_gke_version("1.37.3") is None
    assert parse_gke_version(None) is None


@pytest.mark.parametrize("field", ["cluster", "location", "release_channel"])
def test_cluster_identity_missing(field):
    reg = valid_register()
    del reg[field]
    assert_flagged(reg, field)


def test_missing_label():
    reg = valid_register()
    del reg["labels"]["book"]
    assert_flagged(reg, "labels", "book")


def test_control_plane_version_not_read_back():
    reg = valid_register()
    reg["control_plane_version"] = "REGULAR"
    assert_flagged(reg, "control_plane_version")


def test_node_pools_empty():
    reg = valid_register()
    reg["node_pools"] = []
    assert_flagged(reg, "node_pools")


def test_node_pool_field_missing():
    reg = valid_register()
    del reg["node_pools"][0]["machine_type"]
    assert_flagged(reg, "default-pool", "machine_type")


def test_node_pool_range_inverted():
    reg = valid_register()
    reg["node_pools"][0]["min_nodes"] = 5
    assert_flagged(reg, "default-pool", "min_nodes")


def test_node_newer_than_control_plane():
    reg = valid_register()
    reg["node_pools"][0]["node_version"] = "1.37.1-gke.1"
    assert_flagged(reg, "高于控制面")


def test_node_patch_newer_than_control_plane():
    reg = valid_register()
    reg["node_pools"][0]["node_version"] = "1.36.3-gke.1"
    assert_flagged(reg, "高于控制面")


def test_node_two_minors_behind_allowed():
    reg = valid_register()
    reg["node_pools"][0]["node_version"] = "1.34.9-gke.1"
    assert violations(reg) == []


def test_node_three_minors_behind_flagged():
    reg = valid_register()
    reg["control_plane_version"] = "1.37.1-gke.1"
    reg["node_pools"][0]["node_version"] = "1.34.9-gke.1"
    assert_flagged(reg, "落后控制面 3")


def test_maintenance_window_missing():
    reg = valid_register()
    del reg["maintenance"]
    assert_flagged(reg, "maintenance")


def test_maintenance_window_too_short():
    reg = valid_register()
    reg["maintenance"]["end"] = "2026-12-15T20:00:00Z"
    assert_flagged(reg, "窗口时长")


def test_exclusion_without_end():
    reg = valid_register()
    del reg["maintenance"]["exclusions"][0]["end"]
    assert_flagged(reg, "year-end", "end")


def test_exclusion_unknown_scope():
    reg = valid_register()
    reg["maintenance"]["exclusions"][0]["scope"] = "all"
    assert_flagged(reg, "year-end", "scope")


def test_images_empty():
    reg = valid_register()
    reg["images"] = []
    assert_flagged(reg, "images 为空")


def test_image_digest_bad_format():
    reg = valid_register()
    reg["images"][0]["digest"] = "latest"
    assert_flagged(reg, "sha256")


def test_image_missing_commit():
    reg = valid_register()
    del reg["images"][0]["commit"]
    assert_flagged(reg, "提交号")


def test_releases_empty():
    reg = valid_register()
    reg["releases"] = []
    assert_flagged(reg, "releases 为空")


@pytest.mark.parametrize("field", ["deployed_at", "config_commit", "image_digest"])
def test_release_field_missing(field):
    reg = valid_register()
    del reg["releases"][0][field]
    assert_flagged(reg, "发布 1", field)


def test_release_unknown_action():
    reg = valid_register()
    reg["releases"][1]["action"] = "edit"
    assert_flagged(reg, "发布 2", "action")


def test_release_digest_not_registered():
    reg = valid_register()
    reg["releases"][1]["image_digest"] = "sha256:" + "c" * 64
    assert_flagged(reg, "发布 2", "未登记")


def test_release_revision_not_increasing():
    reg = valid_register()
    reg["releases"][1]["revision"] = 1
    assert_flagged(reg, "递增")


def test_release_health_failed():
    reg = valid_register()
    reg["releases"][1]["health"]["agent_roundtrip"] = False
    assert_flagged(reg, "发布 2", "agent_roundtrip")


def rollback_register() -> dict:
    reg = valid_register()
    reg["releases"].append({
        "revision": 3, "action": "undo", "deployed_at": "2026-12-16T05:00:00Z",
        "config_commit": "3333333", "image_digest": DIGEST_A, "health": dict(HEALTH),
        "trigger": "error_rate",
    })
    reg["sync"]["config_commit"] = "3333333"
    return reg


def test_rollback_with_trigger_passes():
    assert violations(rollback_register()) == []


def test_failed_release_followed_by_rollback_passes():
    reg = rollback_register()
    reg["releases"][1]["health"]["healthz_passed"] = False
    assert violations(reg) == []


def test_rollback_without_trigger():
    reg = rollback_register()
    del reg["releases"][2]["trigger"]
    assert_flagged(reg, "发布 3", "trigger")


def test_current_image_not_retained():
    reg = valid_register()
    reg["images"][1]["retained"] = False
    assert_flagged(reg, "保留")


def test_previous_image_not_retained():
    reg = valid_register()
    reg["images"][0]["retained"] = False
    assert_flagged(reg, "保留")


def test_sync_missing():
    reg = valid_register()
    del reg["sync"]
    assert_flagged(reg, "sync")


def test_sync_behind_current_release():
    reg = valid_register()
    reg["sync"]["config_commit"] = "1111111"
    assert_flagged(reg, "sync", "2222222")


def test_sync_drift():
    reg = valid_register()
    reg["sync"].update(status="OutOfSync", drift_count=2)
    assert_flagged(reg, "sync", "差异")


@pytest.mark.parametrize("field", ["workload_deleted", "cluster_deleted", "nodes_cleared"])
def test_cleanup_incomplete(field):
    reg = valid_register()
    reg["cleanups"][0][field] = False
    assert_flagged(reg, "清理", field)


def test_summary():
    assert summarize_gke_register(rollback_register()) == {
        "node_pool_count": 1,
        "max_node_total": 3,
        "max_minor_skew": 1,
        "release_count": 3,
        "update_count": 1,
        "rollback_count": 1,
        "current_revision": 3,
        "current_digest": DIGEST_A,
        "in_sync": True,
        "cleanup_count": 1,
    }


def test_summary_of_empty_register():
    summary = summarize_gke_register({})
    assert summary["release_count"] == 0
    assert summary["current_revision"] is None
    assert summary["max_minor_skew"] is None
    assert summary["in_sync"] is False


def test_cli_exit_codes(tmp_path):
    def run(*args: str) -> int:
        return subprocess.run(
            [sys.executable, "-m", "ops.gke_deployment_register", *args],
            capture_output=True, text=True, check=False,
        ).returncode

    good = tmp_path / "good.json"
    good.write_text(json.dumps(valid_register()), encoding="utf-8")
    bad_register = valid_register()
    bad_register["releases"] = []
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(bad_register), encoding="utf-8")
    assert run(str(good)) == 0
    assert run(str(bad)) == 1
    assert run() == 2
