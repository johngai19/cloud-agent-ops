"""MCP 服务器登记审计测试：版本锁定、摘要登记与来源协议逐项判定。"""

import json

import pytest

from ops.mcp_registry import McpServerEntry, audit, load_registry

GOOD_HASH = "a" * 64


def entry(**overrides):
    base = {
        "name": "maps",
        "source": "https://mcp.example.com/maps",
        "version": "2026-07-28",
        "sha256": GOOD_HASH,
        "transport": "streamable-http",
    }
    base.update(overrides)
    return McpServerEntry(**base)


def rules(findings):
    return {f.rule for f in findings}


def test_clean_entry_has_no_findings():
    assert audit([entry()]) == []


def test_unpinned_versions_are_flagged():
    for version in ("", "latest", "*", "^1.2.0", "~1.2", ">=1.0", "main"):
        findings = audit([entry(version=version)])
        assert "unpinned-version" in rules(findings), version


def test_missing_or_malformed_hash_is_flagged():
    assert "missing-hash" in rules(audit([entry(sha256=None)]))
    assert "missing-hash" in rules(audit([entry(sha256="")]))
    assert "missing-hash" in rules(audit([entry(sha256="abc123")]))


def test_insecure_source_is_flagged():
    assert "insecure-source" in rules(audit([entry(source="http://mcp.example.com/maps")]))
    assert "insecure-source" in rules(audit([entry(source="ftp://example.com/x")]))
    # 受控的两种来源形式不触发
    assert audit([entry(source="ssh://git@example.com/mcp.git")]) == []
    assert audit([entry(source="git@example.com:team/mcp.git")]) == []


def test_duplicate_names_are_flagged():
    findings = audit([entry(), entry()])
    assert "duplicate-name" in rules(findings)


def test_findings_carry_server_name_and_detail():
    findings = audit([entry(name="docs", version="latest")])
    assert findings[0].server == "docs"
    assert findings[0].detail


def test_load_registry_round_trip(tmp_path):
    path = tmp_path / "registry.json"
    path.write_text(
        json.dumps(
            {
                "servers": [
                    {
                        "name": "maps",
                        "source": "https://mcp.example.com/maps",
                        "version": "1.4.2",
                        "sha256": GOOD_HASH,
                        "transport": "streamable-http",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    entries = load_registry(path)
    assert len(entries) == 1
    assert entries[0].name == "maps"
    assert entries[0].version == "1.4.2"


def test_load_registry_rejects_malformed_files(tmp_path):
    path = tmp_path / "bad.json"
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(ValueError):
        load_registry(path)
    path.write_text(json.dumps({"servers": [{"name": "x"}]}), encoding="utf-8")
    with pytest.raises(ValueError):
        load_registry(path)
