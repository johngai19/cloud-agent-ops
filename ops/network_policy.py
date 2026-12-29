"""网络基线审计：核对防火墙规则集与端口扫描结果是否符合第 5 章的基线。

基线四条，与 infra/network 模块的定义一致：

1. 入站有一条覆盖全部协议、来源为任意地址的拒绝规则，优先级排在
   全部放行规则之后，任何未被显式放行的入站流量最终被拒绝。
2. 来源为任意地址的放行规则只能开放登记过的公网入口端口；入口端口
   在部署时登记，新增公网端口先登记再建规则。
3. SSH 端口 22 只允许 IAP TCP 转发段作为来源，运维入口不直接暴露
   在公网地址上。
4. 入站放行规则不使用「全部协议」；协议与端口逐项写明，审计时可以
   逐条核对放行面。

出口侧提供与 agent/tools.py 相同的白名单判定：协议只允许 http 与
https，主机必须在注册时给出的白名单内。网络层的出口规则管地址与
端口，应用层的白名单管主机名，两层口径在本模块里共用一份登记。

用法：
    python -m ops.network_policy rules.json --public-ports 4000
输入为规则对象的 JSON 数组，字段与 FirewallRule 对应。退出码 0 表示
无违规，1 表示有违规，违规逐行打印。
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from urllib.parse import urlparse

IAP_SSH_RANGE = "35.235.240.0/20"
ANYWHERE = "0.0.0.0/0"
SSH_PORT = 22


class NetworkPolicyError(ValueError):
    """出口目标被白名单拒绝时抛出。"""


@dataclass(frozen=True)
class FirewallRule:
    """一条防火墙规则的审计视图，只保留基线核对需要的字段。"""

    name: str
    direction: str  # INGRESS 或 EGRESS
    priority: int
    action: str  # ALLOW 或 DENY
    source_ranges: tuple[str, ...] = ()
    destination_ranges: tuple[str, ...] = ()
    protocols: tuple[tuple[str, tuple[int, ...]], ...] = field(default_factory=tuple)
    target_tags: tuple[str, ...] = ()

    def allows_port(self, port: int) -> bool:
        return any(ports and port in ports for _proto, ports in self.protocols)

    def allows_all_protocols(self) -> bool:
        return any(proto == "all" for proto, _ports in self.protocols)


class NetworkPolicy:
    """按登记的公网入口端口审计规则集与扫描结果。"""

    def __init__(self, public_ports: set[int] | frozenset[int]) -> None:
        self._public_ports = frozenset(public_ports)

    def audit(self, rules: list[FirewallRule]) -> list[str]:
        violations: list[str] = []
        ingress = [r for r in rules if r.direction == "INGRESS"]
        if not any(
            r.action == "DENY" and r.allows_all_protocols() and ANYWHERE in r.source_ranges for r in ingress
        ):
            violations.append("missing catch-all deny ingress rule covering all protocols from any source")
        for rule in ingress:
            if rule.action != "ALLOW":
                continue
            if rule.allows_all_protocols():
                violations.append(f"{rule.name}: ingress allow rule uses protocol 'all'")
                continue
            if rule.allows_port(SSH_PORT) and tuple(rule.source_ranges) != (IAP_SSH_RANGE,):
                violations.append(
                    f"{rule.name}: port 22 must be reachable only from the IAP range {IAP_SSH_RANGE}"
                )
            if ANYWHERE in rule.source_ranges:
                for _proto, ports in rule.protocols:
                    for port in ports:
                        if port not in self._public_ports and port != SSH_PORT:
                            violations.append(
                                f"{rule.name}: port {port} is open to {ANYWHERE} but not registered as a public port"
                            )
        return violations

    def check_egress(self, url: str, allowed_hosts: set[str] | frozenset[str]) -> bool:
        parsed = urlparse(url)
        if parsed.scheme not in {"http", "https"}:
            raise NetworkPolicyError(f"scheme not permitted: {parsed.scheme or '(empty)'}")
        host = parsed.hostname or ""
        if host not in allowed_hosts:
            raise NetworkPolicyError(f"host not in allowlist: {host}")
        return True

    def verify_portscan(self, text: str, expected_open: set[int] | frozenset[int]) -> list[str]:
        open_ports: set[int] = set()
        for line in text.splitlines():
            parts = line.strip().split()
            if len(parts) >= 2 and parts[1] == "open" and "/" in parts[0]:
                try:
                    open_ports.add(int(parts[0].split("/", 1)[0]))
                except ValueError:
                    continue
        violations = [
            f"portscan: port {port} is open but not in the expected set" for port in sorted(open_ports - set(expected_open))
        ]
        violations += [
            f"portscan: expected port {port} is not open" for port in sorted(set(expected_open) - open_ports)
        ]
        return violations


def _load_rules(path: str) -> list[FirewallRule]:
    with open(path, encoding="utf-8") as fh:
        raw = json.load(fh)
    rules: list[FirewallRule] = []
    for item in raw:
        protocols = tuple((str(proto), tuple(int(p) for p in ports)) for proto, ports in item.get("protocols", []))
        rules.append(
            FirewallRule(
                name=str(item["name"]),
                direction=str(item["direction"]),
                priority=int(item["priority"]),
                action=str(item["action"]),
                source_ranges=tuple(item.get("source_ranges", [])),
                destination_ranges=tuple(item.get("destination_ranges", [])),
                protocols=protocols,
                target_tags=tuple(item.get("target_tags", [])),
            )
        )
    return rules


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="按第 5 章基线审计防火墙规则 JSON")
    parser.add_argument("rules_json")
    parser.add_argument("--public-ports", default="", help="逗号分隔的公网入口端口，如 4000,443")
    args = parser.parse_args(argv)
    public_ports = {int(p) for p in args.public_ports.split(",") if p.strip()}
    violations = NetworkPolicy(public_ports).audit(_load_rules(args.rules_json))
    for violation in violations:
        print(violation)
    return 1 if violations else 0


if __name__ == "__main__":
    sys.exit(main())
