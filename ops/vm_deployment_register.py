"""虚拟机部署登记审计（第 6 章配套）。

审计对象是虚拟机部署登记的字典形状，字段依据为第 6 章 6.2 节
的快照登记三项、6.4 节的启停包络、6.5 节的部署四步与 6.7 节的
登记总装口径。本模块审计部署登记层，与 ops/vm_baseline.py 的
分工不同，vm_baseline 审计单个实例配置的机型、启动盘、OS
Login、调度与标签五类基线，本模块审计快照、部署、包络、静态
地址、重建与盘容量六类登记是否齐备与自洽。

审计内容为八类约定。快照登记每条须齐备源盘、创建时间与代码
提交号三项。快照的源盘须落在已登记的盘清单内。部署记录每条
须齐备部署时刻与代码提交号，健康检查三项结果须全部为真。启
停包络的累计时长不得超过登记上限，未登记上限时取默认 40 小
时。启停区间的结束时刻须晚于开始时刻。静态地址每条须登记绑
定对象，绑定对象须落在已登记的实例清单内。重建记录每条须含
验证实例并登记静态地址改绑。盘的实际容量须与登记分档容量一
致。

汇总函数给出快照数、部署记录数、包络已用时长、包络上限、包
络是否在限内、静态地址数、重建记录数与盘数。命令行入口读取
一个部署登记 JSON，输出审计结论、违规项与汇总计数，存在违
规时退出码为 1。
"""
from __future__ import annotations

import json
import sys
from datetime import UTC, datetime

DEFAULT_ENVELOPE_LIMIT_HOURS = 40.0
HEALTH_ITEMS = ("gateway_reachable", "agent_roundtrip", "trace_persisted")


def _parse_time(value: object) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    except ValueError:
        return None


def _envelope_used_hours(envelope: dict) -> float:
    total = 0.0
    for session in envelope.get("sessions") or []:
        start = _parse_time(session.get("start"))
        end = _parse_time(session.get("end"))
        if start is not None and end is not None and end > start:
            total += (end - start).total_seconds() / 3600.0
    return total


def _envelope_limit_hours(envelope: dict) -> float:
    limit = envelope.get("limit_hours")
    if isinstance(limit, (int, float)) and not isinstance(limit, bool) and limit > 0:
        return float(limit)
    return DEFAULT_ENVELOPE_LIMIT_HOURS


def audit_deployment_register(register: dict) -> dict:
    """对一个部署登记执行八类约定审计，返回结论与违规项。"""
    violations: list[str] = []

    instances = set(register.get("instances") or [])
    disks = register.get("disks") or []
    disk_names = {entry.get("name") for entry in disks}

    for entry in disks:
        label = entry.get("name") or "(未登记盘名)"
        if entry.get("size_gb") != entry.get("registered_size_gb"):
            violations.append(
                f"盘 {label} 的容量 {entry.get('size_gb')} GB 与登记分档 "
                f"{entry.get('registered_size_gb')} GB 不一致，盘容量须与登记分档一致"
            )

    snapshots = register.get("snapshots") or []
    if not snapshots:
        violations.append("snapshots 为空，快照须逐项登记")
    for entry in snapshots:
        label = entry.get("name") or "(未登记快照名)"
        if not entry.get("source_disk"):
            violations.append(
                f"快照 {label} 缺源盘，快照登记须齐备源盘、创建时间与代码提交号三项"
            )
        elif entry["source_disk"] not in disk_names:
            violations.append(
                f"快照 {label} 的源盘 {entry['source_disk']} 未登记，"
                "快照源盘须落在已登记的盘清单内"
            )
        if not entry.get("created_at"):
            violations.append(
                f"快照 {label} 缺创建时间，快照登记须齐备源盘、创建时间与代码提交号三项"
            )
        if not entry.get("commit"):
            violations.append(
                f"快照 {label} 缺代码提交号，快照登记须齐备源盘、创建时间与代码提交号三项"
            )

    deployments = register.get("deployments") or []
    if not deployments:
        violations.append("deployments 为空，部署记录须逐项登记")
    for entry in deployments:
        label = entry.get("deployed_at") or "(未登记部署时刻)"
        if not entry.get("deployed_at"):
            violations.append("部署记录有一条缺部署时刻，部署记录须齐备部署时刻与代码提交号")
        if not entry.get("commit"):
            violations.append(
                f"部署记录 {label} 缺代码提交号，部署记录须齐备部署时刻与代码提交号"
            )
        health = entry.get("health") or {}
        for item in HEALTH_ITEMS:
            if health.get(item) is not True:
                violations.append(
                    f"部署记录 {label} 的健康检查项 {item} 未通过，"
                    "健康检查三项结果须全部为真"
                )

    envelope = register.get("envelope") or {}
    for session in envelope.get("sessions") or []:
        start = _parse_time(session.get("start"))
        end = _parse_time(session.get("end"))
        if start is None or end is None or end <= start:
            violations.append(
                "启停区间有一条起止时刻缺失或结束不晚于开始，"
                "启停区间须逐项登记合法的起止时刻"
            )
    used = _envelope_used_hours(envelope)
    limit = _envelope_limit_hours(envelope)
    if used > limit:
        violations.append(
            f"启停包络累计 {used} 小时超过登记上限 {limit} 小时，"
            "包络累计时长不得超过登记上限"
        )

    static_addresses = register.get("static_addresses") or []
    if not static_addresses:
        violations.append("static_addresses 为空，静态地址须逐项登记")
    for entry in static_addresses:
        label = entry.get("name") or "(未登记地址名)"
        attached = entry.get("attached_to")
        if not attached:
            violations.append(
                f"静态地址 {label} 未登记绑定对象，静态地址每条须登记绑定对象"
            )
        elif attached not in instances:
            violations.append(
                f"静态地址 {label} 的绑定对象 {attached} 不在已登记实例内，"
                "静态地址绑定须与实例对应"
            )

    for entry in register.get("rebuilds") or []:
        label = entry.get("instance") or "(未登记实例)"
        if not entry.get("verification_instance"):
            violations.append(
                f"重建记录 {label} 缺验证实例，重建记录须含验证实例与改绑登记"
            )
        if entry.get("rebind_registered") is not True:
            violations.append(
                f"重建记录 {label} 未登记改绑，重建记录须含验证实例与改绑登记"
            )

    return {"ok": not violations, "violations": violations}


def summarize_deployment_register(register: dict) -> dict:
    """汇总部署登记，给出计数与包络结论。"""
    envelope = register.get("envelope") or {}
    used = _envelope_used_hours(envelope)
    limit = _envelope_limit_hours(envelope)
    return {
        "snapshot_count": len(register.get("snapshots") or []),
        "deployment_count": len(register.get("deployments") or []),
        "envelope_used_hours": used,
        "envelope_limit_hours": limit,
        "envelope_within_limit": used <= limit,
        "static_address_count": len(register.get("static_addresses") or []),
        "rebuild_count": len(register.get("rebuilds") or []),
        "disk_count": len(register.get("disks") or []),
    }


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("用法: python -m ops.vm_deployment_register <register.json>", file=sys.stderr)
        return 2
    with open(argv[1], encoding="utf-8") as fh:
        register = json.load(fh)
    report = audit_deployment_register(register)
    report["summary"] = summarize_deployment_register(register)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
