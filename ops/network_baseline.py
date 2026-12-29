"""网络与入口基线审计（第 5 章配套）。

审计对象是网络登记的字典形状，字段依据为第 5 章 5.1 节的子
网与次级网段口径、5.2 节的运维入口口径、5.3 节的静态地址与
DNS 登记口径、5.4 节的 TLS 版本下限与 5.5 节的出口两层控制
口径。本模块审计登记层，与 ops/network_policy.py 的分工不同，
network_policy 审计防火墙规则集本身的四项基线，本模块审计规
则背后的登记是否齐备与自洽。

审计内容为七类基线。子网主网段与全部次级网段两两不得重叠，
每个子网须齐备 pods 与 services 两个次级网段。静态地址每条
须处于已绑定状态并登记绑定对象，或登记释放处置。DNS 记录的
指向须落在已登记目标内，登记目标由静态地址与内部端点清单构
成。入口登记每条须含端口、对应服务与回收时间。工具白名单与
网络层出站目的地清单须为同一集合。TLS 版本下限不得低于
1.2。运维入口的来源网段只能是 IAP TCP 转发段。

汇总函数给出子网数、次级网段数、静态地址数、DNS 记录数、
入口登记数、白名单条数、出站目的地数、白名单与出站清单的
一致性与 TLS 版本下限。命令行入口读取一个网络登记 JSON，
输出审计结论、违规项与汇总计数，存在违规时退出码为 1。
"""
from __future__ import annotations

import ipaddress
import json
import sys

IAP_SSH_RANGE = "35.235.240.0/20"
REQUIRED_SECONDARY_NAMES = ("pods", "services")
MIN_TLS_VERSION = (1, 2)


def _is_positive_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _parse_network(cidr: object) -> ipaddress.IPv4Network | ipaddress.IPv6Network | None:
    if not isinstance(cidr, str) or not cidr:
        return None
    try:
        return ipaddress.ip_network(cidr)
    except ValueError:
        return None


def _parse_tls_version(value: object) -> tuple[int, ...] | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return tuple(int(part) for part in value.split("."))
    except ValueError:
        return None


def audit_network_baseline(register: dict) -> dict:
    """对一个网络登记执行七类基线审计，返回结论与违规项。"""
    violations: list[str] = []
    warnings: list[str] = []

    network = register.get("network") or {}
    subnets = network.get("subnets") or []
    if not network.get("name"):
        violations.append("network 缺名称，网络登记须逐项登记 VPC 名称")
    if not subnets:
        violations.append("network 的子网为空，网络登记须逐项登记子网")

    seen: list[tuple[str, ipaddress.IPv4Network | ipaddress.IPv6Network]] = []
    for subnet in subnets:
        label = subnet.get("name") or "(未登记子网名)"
        primary = _parse_network(subnet.get("cidr"))
        if primary is None:
            violations.append(
                f"subnets 中 {label} 的主网段缺失或格式无效，"
                "子网登记须逐项登记合法网段"
            )
        else:
            seen.append((f"{label} 主网段", primary))
        secondary = subnet.get("secondary_ranges") or []
        names = {entry.get("name") for entry in secondary}
        for required in REQUIRED_SECONDARY_NAMES:
            if required not in names:
                violations.append(
                    f"subnets 中 {label} 缺 {required} 次级网段，"
                    "次级网段须齐备 pods 与 services 两段"
                )
        for entry in secondary:
            entry_label = f"{label} 次级网段 {entry.get('name') or '(未登记名)'}"
            parsed = _parse_network(entry.get("cidr"))
            if parsed is None:
                violations.append(
                    f"subnets 中 {entry_label} 的网段缺失或格式无效，"
                    "次级网段登记须逐项登记合法网段"
                )
            else:
                seen.append((entry_label, parsed))
    for index, (label_a, net_a) in enumerate(seen):
        for label_b, net_b in seen[index + 1:]:
            if net_a.version == net_b.version and net_a.overlaps(net_b):
                violations.append(
                    f"网段重叠，{label_a} {net_a} 与 {label_b} {net_b} 重叠，"
                    "全部主网段与次级网段两两不得重叠"
                )

    static_addresses = register.get("static_addresses") or []
    if not static_addresses:
        violations.append("static_addresses 为空，静态地址须逐项登记")
    known_targets = set(register.get("internal_endpoints") or [])
    for entry in static_addresses:
        label = entry.get("name") or "(未登记地址名)"
        if entry.get("address"):
            known_targets.add(entry["address"])
        bound = entry.get("status") == "IN_USE" and bool(entry.get("attached_to"))
        if not bound and not entry.get("release_registered"):
            violations.append(
                f"静态地址 {label} 未绑定且未登记释放处置，"
                "静态地址每条须有绑定对象或释放登记"
            )

    dns_records = register.get("dns_records") or []
    if not dns_records:
        violations.append("dns_records 为空，DNS 记录须逐项登记")
    for record in dns_records:
        label = record.get("name") or "(未登记记录名)"
        if record.get("target") not in known_targets:
            violations.append(
                f"DNS 记录 {label} 的指向 {record.get('target') or '(未登记指向)'} "
                "不在已登记目标内，DNS 记录指向均须有登记"
            )

    ingress = register.get("ingress_register") or []
    if not ingress:
        violations.append("ingress_register 为空，入口须逐项登记")
    for entry in ingress:
        label = entry.get("service") or "(未登记服务)"
        if not _is_positive_int(entry.get("port")):
            violations.append(
                f"入口登记中 {label} 的端口缺失或不是正整数，"
                "入口登记每条须含端口"
            )
        if not entry.get("service"):
            violations.append(
                "入口登记有一条缺对应服务，入口登记每条须含对应服务"
            )
        if not entry.get("recycle_at"):
            violations.append(
                f"入口登记中 {label} 缺回收时间，"
                "入口登记每条须含回收时间"
            )

    allowlist = set(register.get("tool_allowlist") or [])
    egress = set(register.get("egress_destinations") or [])
    for host in sorted(allowlist - egress):
        violations.append(
            f"工具白名单中的 {host} 不在网络层出站目的地清单内，"
            "白名单与出站目的地清单须一致"
        )
    for host in sorted(egress - allowlist):
        violations.append(
            f"网络层出站目的地 {host} 不在工具白名单内，"
            "出站目的地清单与白名单须一致"
        )

    tls = register.get("tls") or {}
    tls_version = _parse_tls_version(tls.get("min_version"))
    if tls_version is None or tls_version < MIN_TLS_VERSION:
        violations.append(
            "TLS 版本下限缺失或低于 1.2，TLS 版本下限不得低于 1.2"
        )

    ops_ingress = register.get("ops_ingress") or {}
    ranges = ops_ingress.get("source_ranges") or []
    if ranges != [IAP_SSH_RANGE]:
        violations.append(
            f"运维入口来源网段为 {ranges or '(未登记)'}，"
            f"运维入口仅允许 IAP 段 {IAP_SSH_RANGE}"
        )

    return {"ok": not violations, "violations": violations, "warnings": warnings}


def summarize_network_baseline(register: dict) -> dict:
    """汇总网络登记，给出计数与一致性结论。"""
    network = register.get("network") or {}
    subnets = network.get("subnets") or []
    allowlist = set(register.get("tool_allowlist") or [])
    egress = set(register.get("egress_destinations") or [])
    tls = register.get("tls") or {}
    return {
        "subnet_count": len(subnets),
        "secondary_range_count": sum(
            len(subnet.get("secondary_ranges") or []) for subnet in subnets
        ),
        "static_address_count": len(register.get("static_addresses") or []),
        "dns_record_count": len(register.get("dns_records") or []),
        "ingress_count": len(register.get("ingress_register") or []),
        "allowlist_count": len(allowlist),
        "egress_destination_count": len(egress),
        "allowlist_egress_consistent": allowlist == egress,
        "tls_min_version": tls.get("min_version"),
    }


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("用法: python -m ops.network_baseline <register.json>", file=sys.stderr)
        return 2
    with open(argv[1], encoding="utf-8") as fh:
        register = json.load(fh)
    if isinstance(register, list):
        register = {"network": {"subnets": register}}
    report = audit_network_baseline(register)
    report["summary"] = summarize_network_baseline(register)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
