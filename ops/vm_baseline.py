"""虚拟机基线审计（第 6 章配套）。

审计对象是实例配置的字典形状，字段与 infra/vm 模块的资源定义对应。
审计内容为五类基线，机型在登记档位内、启动盘类型与容量达标、
OS Login 启用、调度策略为自动重启加宿主机维护迁移、标签四项齐备
且服务账号为专用账号。任一项不合规即记入违规清单。

命令行入口读取一个实例配置 JSON，输出审计结论与违规项，
存在违规时退出码为 1。
"""
from __future__ import annotations

import json
import sys
from datetime import UTC, datetime

# 登记档位与实测清单 G-03/G-04/G-05 的机型组一致。
# n2 属上一代，不在登记内，只在正文演进交代处出现。
REGISTERED_MACHINE_TYPES = {
    "e2-micro",
    "e2-small",
    "e2-medium",
    "n4-standard-2",
    "c4-standard-2",
}

REQUIRED_LABELS = {"team", "env", "workload", "book"}

MIN_BOOT_DISK_GB = 10


def audit_instance(instance: dict) -> dict:
    """对一个实例配置执行五类基线审计，返回结论与违规项清单。"""
    violations: list[str] = []

    machine_type = instance.get("machine_type", "")
    if machine_type not in REGISTERED_MACHINE_TYPES:
        violations.append(
            f"machine_type {machine_type!r} 不在登记档位内"
        )

    boot_disk = instance.get("boot_disk") or {}
    if boot_disk.get("type") != "pd-balanced":
        violations.append(
            f"boot_disk 类型为 {boot_disk.get('type')!r}，基线为 pd-balanced"
        )
    size_gb = boot_disk.get("size_gb") or 0
    if size_gb < MIN_BOOT_DISK_GB:
        violations.append(
            f"boot_disk 容量 {size_gb} GB 低于下限 {MIN_BOOT_DISK_GB} GB"
        )

    metadata = instance.get("metadata") or {}
    if str(metadata.get("enable-oslogin", "")).upper() != "TRUE":
        violations.append("oslogin 未启用，metadata 缺 enable-oslogin=TRUE")

    scheduling = instance.get("scheduling") or {}
    if scheduling.get("automatic_restart") is not True:
        violations.append("automatic_restart 未开启")
    if scheduling.get("on_host_maintenance") != "MIGRATE":
        violations.append(
            f"on_host_maintenance 为 {scheduling.get('on_host_maintenance')!r}，基线为 MIGRATE"
        )

    labels = instance.get("labels") or {}
    for key in sorted(REQUIRED_LABELS - set(labels)):
        violations.append(f"labels 缺 {key} 项")

    if not instance.get("service_account_email"):
        violations.append("service_account 未指定专用服务账号")

    return {"ok": not violations, "violations": violations}


def parse_snapshot_age_hours(created_iso: str, now_iso: str) -> float:
    """计算快照自创建时刻到给定时刻的存续小时数，可为负值。"""
    fmt = "%Y-%m-%dT%H:%M:%SZ"
    created = datetime.strptime(created_iso, fmt).replace(tzinfo=UTC)
    now = datetime.strptime(now_iso, fmt).replace(tzinfo=UTC)
    return (now - created).total_seconds() / 3600.0


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("用法: python -m ops.vm_baseline <instance.json>", file=sys.stderr)
        return 2
    with open(argv[1], encoding="utf-8") as fh:
        instance = json.load(fh)
    report = audit_instance(instance)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
