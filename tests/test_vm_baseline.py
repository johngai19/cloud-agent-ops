"""第 6 章配套：虚拟机基线审计的单元测试。

审计对象是实例配置的字典形状（与 infra/vm 模块的资源字段对应），
检查机型档位、启动盘、OS Login、调度与标签五类基线。
"""
from ops.vm_baseline import (
    REGISTERED_MACHINE_TYPES,
    audit_instance,
    parse_snapshot_age_hours,
)


def base_instance():
    return {
        "name": "cloud-ops-agent-vm",
        "machine_type": "e2-small",
        "boot_disk": {"image": "debian-cloud/debian-13", "size_gb": 30, "type": "pd-balanced"},
        "metadata": {"enable-oslogin": "TRUE"},
        "scheduling": {"automatic_restart": True, "on_host_maintenance": "MIGRATE"},
        "labels": {"team": "platform", "env": "prod", "workload": "agent", "book": "cloud-agent-ops"},
        "service_account_email": "agent-vm@proj.iam.gserviceaccount.com",
    }


def test_registered_machine_types_cover_three_tiers():
    assert "e2-micro" in REGISTERED_MACHINE_TYPES
    assert "e2-small" in REGISTERED_MACHINE_TYPES
    assert "e2-medium" in REGISTERED_MACHINE_TYPES
    assert "n4-standard-2" in REGISTERED_MACHINE_TYPES
    assert "c4-standard-2" in REGISTERED_MACHINE_TYPES
    assert "n2-standard-2" not in REGISTERED_MACHINE_TYPES


def test_compliant_instance_passes():
    report = audit_instance(base_instance())
    assert report["ok"] is True
    assert report["violations"] == []


def test_unregistered_machine_type_flagged():
    inst = base_instance()
    inst["machine_type"] = "n2-standard-2"
    report = audit_instance(inst)
    assert report["ok"] is False
    assert any("machine_type" in v for v in report["violations"])


def test_oslogin_disabled_flagged():
    inst = base_instance()
    inst["metadata"] = {}
    report = audit_instance(inst)
    assert any("oslogin" in v for v in report["violations"])


def test_automatic_restart_off_flagged():
    inst = base_instance()
    inst["scheduling"]["automatic_restart"] = False
    report = audit_instance(inst)
    assert any("automatic_restart" in v for v in report["violations"])


def test_host_maintenance_not_migrate_flagged():
    inst = base_instance()
    inst["scheduling"]["on_host_maintenance"] = "TERMINATE"
    report = audit_instance(inst)
    assert any("on_host_maintenance" in v for v in report["violations"])


def test_missing_label_flagged():
    inst = base_instance()
    del inst["labels"]["workload"]
    report = audit_instance(inst)
    assert any("workload" in v for v in report["violations"])


def test_undersized_boot_disk_flagged():
    inst = base_instance()
    inst["boot_disk"]["size_gb"] = 5
    report = audit_instance(inst)
    assert any("boot_disk" in v for v in report["violations"])


def test_default_service_account_flagged():
    inst = base_instance()
    inst["service_account_email"] = ""
    report = audit_instance(inst)
    assert any("service_account" in v for v in report["violations"])


def test_snapshot_age_hours():
    assert parse_snapshot_age_hours("2026-12-16T00:00:00Z", "2026-12-16T06:30:00Z") == 6.5
    assert parse_snapshot_age_hours("2026-12-16T06:00:00Z", "2026-12-16T00:00:00Z") == -6.0
