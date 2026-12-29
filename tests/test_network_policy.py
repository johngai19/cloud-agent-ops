"""网络基线审计的单元测试（第 5 章 5.1、5.2、5.5）。

基线口径与 infra/network 模块一致：自定义 VPC、入站默认全拒绝、
SSH 只经 IAP 段、公网只开放登记过的入口端口、工具出口按主机白名单。
"""

from __future__ import annotations

import pytest

from ops.network_policy import (
    IAP_SSH_RANGE,
    FirewallRule,
    NetworkPolicy,
    NetworkPolicyError,
)


def _rule(**kwargs: object) -> FirewallRule:
    base: dict[str, object] = {
        "name": "rule",
        "direction": "INGRESS",
        "priority": 1000,
        "action": "ALLOW",
        "source_ranges": ("10.10.0.0/24",),
        "protocols": (("tcp", (443,)),),
    }
    base.update(kwargs)
    return FirewallRule(**base)  # type: ignore[arg-type]


def _baseline_rules() -> list[FirewallRule]:
    return [
        _rule(
            name="cloud-ops-deny-all-ingress",
            priority=65534,
            action="DENY",
            source_ranges=("0.0.0.0/0",),
            protocols=(("all", ()),),
        ),
        _rule(
            name="cloud-ops-allow-iap-ssh",
            priority=1000,
            source_ranges=(IAP_SSH_RANGE,),
            protocols=(("tcp", (22,)),),
        ),
        _rule(
            name="cloud-ops-allow-gateway",
            priority=900,
            source_ranges=("0.0.0.0/0",),
            protocols=(("tcp", (4000,)),),
        ),
    ]


def _policy() -> NetworkPolicy:
    return NetworkPolicy(public_ports={4000})


def test_baseline_rules_pass_audit() -> None:
    assert _policy().audit(_baseline_rules()) == []


def test_missing_catch_all_deny_is_violation() -> None:
    rules = [r for r in _baseline_rules() if r.action != "DENY"]
    violations = _policy().audit(rules)
    assert any("deny" in v for v in violations)


def test_public_source_on_unregistered_port_is_violation() -> None:
    rules = _baseline_rules() + [
        _rule(name="open-debug", priority=800, source_ranges=("0.0.0.0/0",), protocols=(("tcp", (8080,)),))
    ]
    violations = _policy().audit(rules)
    assert any("8080" in v for v in violations)


def test_ssh_from_public_source_is_violation() -> None:
    rules = _baseline_rules() + [
        _rule(name="open-ssh", priority=800, source_ranges=("0.0.0.0/0",), protocols=(("tcp", (22,)),))
    ]
    violations = _policy().audit(rules)
    assert any("22" in v for v in violations)


def test_allow_all_protocols_ingress_is_violation() -> None:
    rules = _baseline_rules() + [
        _rule(name="allow-all", priority=800, protocols=(("all", ()),))
    ]
    violations = _policy().audit(rules)
    assert any("all" in v for v in violations)


def test_egress_allowlist_accepts_registered_host() -> None:
    policy = _policy()
    assert policy.check_egress("https://example.com/page", {"example.com"}) is True


def test_egress_rejects_unregistered_host() -> None:
    policy = _policy()
    with pytest.raises(NetworkPolicyError):
        policy.check_egress("https://evil.example.net/page", {"example.com"})


def test_egress_rejects_non_http_scheme() -> None:
    policy = _policy()
    with pytest.raises(NetworkPolicyError):
        policy.check_egress("ftp://example.com/file", {"example.com"})


def test_portscan_matches_expected_open_ports() -> None:
    text = "4000/tcp open http\n22/tcp filtered ssh\n8080/tcp closed http-proxy\n"
    assert _policy().verify_portscan(text, expected_open={4000}) == []


def test_portscan_flags_unexpected_open_port() -> None:
    text = "4000/tcp open http\n8080/tcp open http-proxy\n"
    violations = _policy().verify_portscan(text, expected_open={4000})
    assert any("8080" in v for v in violations)
