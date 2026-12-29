"""第 5 章配套模块 ops/network_baseline 的测试。"""
import json

from ops.network_baseline import (
    audit_network_baseline,
    main,
    summarize_network_baseline,
)


def valid_register():
    return {
        "network": {
            "name": "cloud-ops-vpc",
            "subnets": [
                {
                    "name": "cloud-ops-asia-east2",
                    "region": "asia-east2",
                    "cidr": "10.10.0.0/24",
                    "secondary_ranges": [
                        {"name": "pods", "cidr": "10.11.0.0/16"},
                        {"name": "services", "cidr": "10.12.0.0/20"},
                    ],
                }
            ],
        },
        "static_addresses": [
            {
                "name": "cloud-ops-ingress",
                "address": "203.0.113.10",
                "status": "IN_USE",
                "attached_to": "proxy-instance",
                "release_registered": False,
            },
            {
                "name": "cloud-ops-retired",
                "address": "203.0.113.11",
                "status": "RESERVED",
                "attached_to": "",
                "release_registered": True,
            },
        ],
        "dns_records": [
            {"name": "api.example.com", "type": "A", "target": "203.0.113.10"},
            {"name": "agent.internal", "type": "A", "target": "10.10.0.5"},
        ],
        "internal_endpoints": ["10.10.0.5"],
        "ingress_register": [
            {
                "port": 443,
                "service": "reverse-proxy",
                "reason": "公网入口",
                "recycle_at": "长期保留，按季度复核",
            },
            {
                "port": 4000,
                "service": "gateway",
                "reason": "网关入口",
                "recycle_at": "2027-03-31",
            },
        ],
        "tool_allowlist": ["api.example.com", "docs.example.com"],
        "egress_destinations": ["docs.example.com", "api.example.com"],
        "tls": {"min_version": "1.2"},
        "ops_ingress": {"port": 22, "source_ranges": ["35.235.240.0/20"]},
    }


def test_valid_register_passes():
    report = audit_network_baseline(valid_register())
    assert report["ok"] is True
    assert report["violations"] == []
    assert report["warnings"] == []


def test_empty_register_is_violation():
    report = audit_network_baseline({})
    assert report["ok"] is False
    assert report["violations"]


def test_overlapping_primary_cidrs_is_violation():
    reg = valid_register()
    reg["network"]["subnets"].append(
        {
            "name": "cloud-ops-asia-east1",
            "region": "asia-east1",
            "cidr": "10.10.0.128/25",
            "secondary_ranges": [
                {"name": "pods", "cidr": "10.21.0.0/16"},
                {"name": "services", "cidr": "10.22.0.0/20"},
            ],
        }
    )
    report = audit_network_baseline(reg)
    assert any("重叠" in v for v in report["violations"])


def test_secondary_range_overlapping_primary_is_violation():
    reg = valid_register()
    reg["network"]["subnets"][0]["secondary_ranges"][0]["cidr"] = "10.10.0.0/25"
    report = audit_network_baseline(reg)
    assert any("重叠" in v for v in report["violations"])


def test_missing_secondary_ranges_is_violation():
    reg = valid_register()
    reg["network"]["subnets"][0]["secondary_ranges"] = [
        {"name": "pods", "cidr": "10.11.0.0/16"}
    ]
    report = audit_network_baseline(reg)
    assert any("次级网段" in v for v in report["violations"])


def test_invalid_cidr_is_violation():
    reg = valid_register()
    reg["network"]["subnets"][0]["cidr"] = "10.10.0.0/33"
    report = audit_network_baseline(reg)
    assert any("网段" in v for v in report["violations"])


def test_static_address_unbound_without_release_is_violation():
    reg = valid_register()
    reg["static_addresses"][1]["release_registered"] = False
    report = audit_network_baseline(reg)
    assert any("静态地址" in v for v in report["violations"])


def test_dns_record_unregistered_target_is_violation():
    reg = valid_register()
    reg["dns_records"][0]["target"] = "198.51.100.99"
    report = audit_network_baseline(reg)
    assert any("DNS" in v for v in report["violations"])


def test_ingress_missing_recycle_time_is_violation():
    reg = valid_register()
    reg["ingress_register"][0]["recycle_at"] = ""
    report = audit_network_baseline(reg)
    assert any("回收时间" in v for v in report["violations"])


def test_ingress_missing_service_is_violation():
    reg = valid_register()
    reg["ingress_register"][1]["service"] = ""
    report = audit_network_baseline(reg)
    assert any("服务" in v for v in report["violations"])


def test_ingress_port_not_positive_int_is_violation():
    reg = valid_register()
    reg["ingress_register"][0]["port"] = 0
    report = audit_network_baseline(reg)
    assert any("端口" in v for v in report["violations"])


def test_allowlist_extra_host_is_violation():
    reg = valid_register()
    reg["tool_allowlist"] = ["api.example.com", "docs.example.com", "extra.example.com"]
    report = audit_network_baseline(reg)
    assert any("白名单" in v for v in report["violations"])


def test_egress_extra_destination_is_violation():
    reg = valid_register()
    reg["egress_destinations"] = ["api.example.com"]
    report = audit_network_baseline(reg)
    assert any("出站目的地" in v for v in report["violations"])


def test_tls_below_1_2_is_violation():
    reg = valid_register()
    reg["tls"]["min_version"] = "1.1"
    report = audit_network_baseline(reg)
    assert any("TLS" in v for v in report["violations"])


def test_tls_1_3_passes():
    reg = valid_register()
    reg["tls"]["min_version"] = "1.3"
    report = audit_network_baseline(reg)
    assert report["ok"] is True


def test_ops_ingress_public_range_is_violation():
    reg = valid_register()
    reg["ops_ingress"]["source_ranges"] = ["0.0.0.0/0"]
    report = audit_network_baseline(reg)
    assert any("IAP" in v for v in report["violations"])


def test_ops_ingress_extra_range_is_violation():
    reg = valid_register()
    reg["ops_ingress"]["source_ranges"] = ["35.235.240.0/20", "10.0.0.0/8"]
    report = audit_network_baseline(reg)
    assert any("IAP" in v for v in report["violations"])


def test_summarize_counts():
    summary = summarize_network_baseline(valid_register())
    assert summary["subnet_count"] == 1
    assert summary["secondary_range_count"] == 2
    assert summary["static_address_count"] == 2
    assert summary["dns_record_count"] == 2
    assert summary["ingress_count"] == 2
    assert summary["allowlist_count"] == 2
    assert summary["egress_destination_count"] == 2
    assert summary["allowlist_egress_consistent"] is True
    assert summary["tls_min_version"] == "1.2"


def test_summarize_flags_inconsistent_lists():
    reg = valid_register()
    reg["egress_destinations"] = ["api.example.com"]
    summary = summarize_network_baseline(reg)
    assert summary["allowlist_egress_consistent"] is False


def test_cli_exit_codes(tmp_path):
    good = tmp_path / "register.json"
    good.write_text(json.dumps(valid_register()), encoding="utf-8")
    assert main(["prog", str(good)]) == 0
    bad = valid_register()
    bad["tls"]["min_version"] = "1.0"
    bad_path = tmp_path / "bad.json"
    bad_path.write_text(json.dumps(bad), encoding="utf-8")
    assert main(["prog", str(bad_path)]) == 1
    assert main(["prog"]) == 2
