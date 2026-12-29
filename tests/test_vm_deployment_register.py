"""第 6 章虚拟机部署登记层审计的单元测试。

登记形状与正文 6.7 节的登记 JSON 示例对应，审计对象为部署登记层，
与 ops/vm_baseline.py 审计的实例配置本身分开。
"""
from __future__ import annotations

import copy
import json
import subprocess
import sys

from ops.vm_deployment_register import (
    audit_deployment_register,
    summarize_deployment_register,
)


def valid_register() -> dict:
    return {
        "instances": ["agent-vm-1"],
        "snapshots": [
            {
                "name": "snap-agent-vm-1-20261215",
                "source_disk": "agent-vm-1-boot",
                "created_at": "2026-12-15T02:00:00Z",
                "commit": "abc1234",
            }
        ],
        "deployments": [
            {
                "deployed_at": "2026-12-15T03:00:00Z",
                "commit": "abc1234",
                "health": {
                    "gateway_reachable": True,
                    "agent_roundtrip": True,
                    "trace_persisted": True,
                },
            }
        ],
        "envelope": {
            "limit_hours": 40,
            "sessions": [
                {"start": "2026-12-15T03:00:00Z", "end": "2026-12-15T07:00:00Z"},
                {"start": "2026-12-16T03:00:00Z", "end": "2026-12-16T05:30:00Z"},
            ],
        },
        "static_addresses": [
            {"name": "addr-agent-vm-1", "address": "203.0.113.10", "attached_to": "agent-vm-1"}
        ],
        "rebuilds": [
            {
                "instance": "agent-vm-1",
                "verification_instance": "agent-vm-verify-1",
                "rebind_registered": True,
            }
        ],
        "disks": [
            {"name": "agent-vm-1-boot", "size_gb": 20, "registered_size_gb": 20}
        ],
    }


def test_valid_register_passes():
    report = audit_deployment_register(valid_register())
    assert report["ok"] is True
    assert report["violations"] == []


def test_snapshot_missing_source_disk():
    reg = valid_register()
    del reg["snapshots"][0]["source_disk"]
    report = audit_deployment_register(reg)
    assert not report["ok"]
    assert any("源盘" in v for v in report["violations"])


def test_snapshot_missing_created_at():
    reg = valid_register()
    reg["snapshots"][0]["created_at"] = ""
    report = audit_deployment_register(reg)
    assert any("创建时间" in v for v in report["violations"])


def test_snapshot_missing_commit():
    reg = valid_register()
    del reg["snapshots"][0]["commit"]
    report = audit_deployment_register(reg)
    assert any("提交号" in v for v in report["violations"])


def test_snapshot_source_disk_not_registered():
    reg = valid_register()
    reg["snapshots"][0]["source_disk"] = "unknown-disk"
    report = audit_deployment_register(reg)
    assert any("未登记" in v for v in report["violations"])


def test_deployment_missing_deployed_at():
    reg = valid_register()
    del reg["deployments"][0]["deployed_at"]
    report = audit_deployment_register(reg)
    assert any("部署时刻" in v for v in report["violations"])


def test_deployment_missing_commit():
    reg = valid_register()
    reg["deployments"][0]["commit"] = ""
    report = audit_deployment_register(reg)
    assert any("提交号" in v for v in report["violations"])


def test_deployment_health_item_false():
    reg = valid_register()
    reg["deployments"][0]["health"]["agent_roundtrip"] = False
    report = audit_deployment_register(reg)
    assert any("健康检查" in v for v in report["violations"])


def test_deployment_health_missing():
    reg = valid_register()
    del reg["deployments"][0]["health"]
    report = audit_deployment_register(reg)
    assert any("健康检查" in v for v in report["violations"])


def test_envelope_over_limit():
    reg = valid_register()
    reg["envelope"]["sessions"] = [
        {"start": "2026-12-15T00:00:00Z", "end": "2026-12-16T17:00:00Z"}
    ]
    report = audit_deployment_register(reg)
    assert any("包络" in v for v in report["violations"])


def test_envelope_default_limit_applies():
    reg = valid_register()
    del reg["envelope"]["limit_hours"]
    reg["envelope"]["sessions"] = [
        {"start": "2026-12-15T00:00:00Z", "end": "2026-12-16T17:00:00Z"}
    ]
    report = audit_deployment_register(reg)
    assert any("包络" in v for v in report["violations"])


def test_envelope_session_end_before_start():
    reg = valid_register()
    reg["envelope"]["sessions"] = [
        {"start": "2026-12-15T07:00:00Z", "end": "2026-12-15T03:00:00Z"}
    ]
    report = audit_deployment_register(reg)
    assert any("启停" in v for v in report["violations"])


def test_static_address_attached_to_unknown_instance():
    reg = valid_register()
    reg["static_addresses"][0]["attached_to"] = "ghost-vm"
    report = audit_deployment_register(reg)
    assert any("静态地址" in v for v in report["violations"])


def test_static_address_unbound():
    reg = valid_register()
    reg["static_addresses"][0]["attached_to"] = ""
    report = audit_deployment_register(reg)
    assert any("静态地址" in v for v in report["violations"])


def test_rebuild_missing_verification_instance():
    reg = valid_register()
    del reg["rebuilds"][0]["verification_instance"]
    report = audit_deployment_register(reg)
    assert any("验证实例" in v for v in report["violations"])


def test_rebuild_rebind_not_registered():
    reg = valid_register()
    reg["rebuilds"][0]["rebind_registered"] = False
    report = audit_deployment_register(reg)
    assert any("改绑" in v for v in report["violations"])


def test_disk_size_mismatch_registered_tier():
    reg = valid_register()
    reg["disks"][0]["size_gb"] = 30
    report = audit_deployment_register(reg)
    assert any("分档" in v for v in report["violations"])


def test_summarize_counts():
    summary = summarize_deployment_register(valid_register())
    assert summary["snapshot_count"] == 1
    assert summary["deployment_count"] == 1
    assert summary["envelope_used_hours"] == 6.5
    assert summary["envelope_limit_hours"] == 40
    assert summary["envelope_within_limit"] is True
    assert summary["static_address_count"] == 1
    assert summary["rebuild_count"] == 1
    assert summary["disk_count"] == 1


def test_summarize_default_limit():
    reg = valid_register()
    del reg["envelope"]["limit_hours"]
    summary = summarize_deployment_register(reg)
    assert summary["envelope_limit_hours"] == 40


def test_cli_exit_codes(tmp_path):
    good = tmp_path / "good.json"
    good.write_text(json.dumps(valid_register()), encoding="utf-8")
    proc = subprocess.run(
        [sys.executable, "-m", "ops.vm_deployment_register", str(good)],
        capture_output=True, text=True, check=False,
    )
    assert proc.returncode == 0
    bad_reg = copy.deepcopy(valid_register())
    bad_reg["disks"][0]["size_gb"] = 99
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(bad_reg), encoding="utf-8")
    proc = subprocess.run(
        [sys.executable, "-m", "ops.vm_deployment_register", str(bad)],
        capture_output=True, text=True, check=False,
    )
    assert proc.returncode == 1
