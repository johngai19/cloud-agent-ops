"""第 7 章容器部署登记层审计的单元测试。

登记形状与正文 7.6 节的登记 JSON 示例对应，审计对象为容器部署
与修订的登记层，与 ops/cloudrun_baseline.py 审计的服务定义本身
分开。
"""
from __future__ import annotations

import copy
import json
import subprocess
import sys

from ops.cloudrun_deployment_register import (
    audit_cloudrun_register,
    summarize_cloudrun_register,
)

DIGEST_A = "sha256:" + "a" * 64
DIGEST_B = "sha256:" + "b" * 64


def valid_register() -> dict:
    return {
        "service": "cloud-ops-agent",
        "region": "asia-east2",
        "repository": "cloud-ops",
        "labels": {"team": "platform", "env": "prod", "workload": "agent"},
        "images": [
            {
                "name": "agent",
                "repository": "cloud-ops",
                "digest": DIGEST_A,
                "commit": "abc1234",
                "retained": True,
            },
            {
                "name": "agent",
                "repository": "cloud-ops",
                "digest": DIGEST_B,
                "commit": "def5678",
                "retained": True,
            },
        ],
        "revisions": [
            {
                "name": "cloud-ops-agent-00001",
                "deployed_at": "2026-12-15T03:00:00Z",
                "image_digest": DIGEST_A,
                "traffic_percent": 0,
                "health": {
                    "revision_ready": True,
                    "healthz_passed": True,
                    "agent_roundtrip": True,
                },
            },
            {
                "name": "cloud-ops-agent-00002",
                "deployed_at": "2026-12-16T03:00:00Z",
                "image_digest": DIGEST_B,
                "traffic_percent": 100,
                "health": {
                    "revision_ready": True,
                    "healthz_passed": True,
                    "agent_roundtrip": True,
                },
            },
        ],
        "cleanups": [
            {"service_deleted": True, "repository_deleted": True}
        ],
    }


def test_valid_register_passes():
    report = audit_cloudrun_register(valid_register())
    assert report["ok"] is True
    assert report["violations"] == []


def test_images_empty():
    reg = valid_register()
    reg["images"] = []
    report = audit_cloudrun_register(reg)
    assert not report["ok"]
    assert any("镜像" in v for v in report["violations"])


def test_image_missing_repository():
    reg = valid_register()
    del reg["images"][0]["repository"]
    report = audit_cloudrun_register(reg)
    assert any("仓库" in v for v in report["violations"])


def test_image_missing_digest():
    reg = valid_register()
    reg["images"][0]["digest"] = ""
    report = audit_cloudrun_register(reg)
    assert any("摘要" in v for v in report["violations"])


def test_image_missing_commit():
    reg = valid_register()
    del reg["images"][0]["commit"]
    report = audit_cloudrun_register(reg)
    assert any("提交号" in v for v in report["violations"])


def test_image_digest_bad_format():
    reg = valid_register()
    reg["images"][0]["digest"] = "latest"
    reg["revisions"][0]["image_digest"] = "latest"
    report = audit_cloudrun_register(reg)
    assert any("sha256" in v for v in report["violations"])


def test_image_repository_mismatch():
    reg = valid_register()
    reg["images"][0]["repository"] = "other-repo"
    report = audit_cloudrun_register(reg)
    assert any("仓库" in v for v in report["violations"])


def test_revision_missing_name():
    reg = valid_register()
    del reg["revisions"][0]["name"]
    report = audit_cloudrun_register(reg)
    assert any("修订号" in v for v in report["violations"])


def test_revision_missing_deployed_at():
    reg = valid_register()
    reg["revisions"][0]["deployed_at"] = ""
    report = audit_cloudrun_register(reg)
    assert any("部署时刻" in v for v in report["violations"])


def test_revision_missing_image_digest():
    reg = valid_register()
    del reg["revisions"][0]["image_digest"]
    report = audit_cloudrun_register(reg)
    assert any("镜像摘要" in v for v in report["violations"])


def test_revision_missing_traffic_percent():
    reg = valid_register()
    del reg["revisions"][0]["traffic_percent"]
    report = audit_cloudrun_register(reg)
    assert any("流量" in v for v in report["violations"])


def test_revision_digest_not_registered():
    reg = valid_register()
    reg["revisions"][0]["image_digest"] = "sha256:" + "c" * 64
    report = audit_cloudrun_register(reg)
    assert any("未登记" in v for v in report["violations"])


def test_traffic_total_not_100():
    reg = valid_register()
    reg["revisions"][1]["traffic_percent"] = 90
    report = audit_cloudrun_register(reg)
    assert any("合计" in v for v in report["violations"])


def test_revision_health_item_false():
    reg = valid_register()
    reg["revisions"][1]["health"]["healthz_passed"] = False
    report = audit_cloudrun_register(reg)
    assert any("健康检查" in v for v in report["violations"])


def test_revision_health_missing():
    reg = valid_register()
    del reg["revisions"][0]["health"]
    report = audit_cloudrun_register(reg)
    assert any("健康检查" in v for v in report["violations"])


def test_traffic_revision_image_not_retained():
    reg = valid_register()
    reg["images"][1]["retained"] = False
    report = audit_cloudrun_register(reg)
    assert any("保留" in v for v in report["violations"])


def test_zero_traffic_revision_image_may_be_unretained():
    reg = valid_register()
    reg["images"][0]["retained"] = False
    report = audit_cloudrun_register(reg)
    assert report["ok"] is True


def test_cleanup_incomplete():
    reg = valid_register()
    reg["cleanups"][0]["repository_deleted"] = False
    report = audit_cloudrun_register(reg)
    assert any("清理" in v for v in report["violations"])


def test_missing_label():
    reg = valid_register()
    del reg["labels"]["workload"]
    report = audit_cloudrun_register(reg)
    assert any("标签" in v for v in report["violations"])


def test_summarize_counts():
    summary = summarize_cloudrun_register(valid_register())
    assert summary["image_count"] == 2
    assert summary["revision_count"] == 2
    assert summary["traffic_total_percent"] == 100
    assert summary["traffic_balanced"] is True
    assert summary["retained_image_count"] == 2
    assert summary["cleanup_count"] == 1
    assert summary["current_revision"] == "cloud-ops-agent-00002"


def test_summarize_traffic_unbalanced():
    reg = valid_register()
    reg["revisions"][1]["traffic_percent"] = 80
    summary = summarize_cloudrun_register(reg)
    assert summary["traffic_total_percent"] == 80
    assert summary["traffic_balanced"] is False


def test_cli_exit_codes(tmp_path):
    good = tmp_path / "good.json"
    good.write_text(json.dumps(valid_register()), encoding="utf-8")
    proc = subprocess.run(
        [sys.executable, "-m", "ops.cloudrun_deployment_register", str(good)],
        capture_output=True, text=True, check=False,
    )
    assert proc.returncode == 0
    bad_reg = copy.deepcopy(valid_register())
    bad_reg["revisions"][1]["traffic_percent"] = 50
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(bad_reg), encoding="utf-8")
    proc = subprocess.run(
        [sys.executable, "-m", "ops.cloudrun_deployment_register", str(bad)],
        capture_output=True, text=True, check=False,
    )
    assert proc.returncode == 1
