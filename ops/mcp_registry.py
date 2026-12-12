"""MCP 服务器登记审计：逐项核对来源、版本锁定与工件摘要。

接入的每个 MCP 服务器都是一条供应链。登记表逐台记录名称、来源、
锁定版本与工件摘要，审计给出四类判定：名称重复、版本未锁定（空、
浮动标签或范围表达式）、摘要缺失或格式不合、来源协议不受控。本
脚本供发布前检查与定期复核调用，判定有命中即以非零码退出。

用法：python -m ops.mcp_registry --registry ops/mcp_servers.json
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path

_HEX64 = re.compile(r"^[0-9a-fA-F]{64}$")
_FLOATING = {"", "latest", "*", "main", "master", "head"}
_RANGE_CHARS = set("^~><=* ")
_SOURCE_PREFIXES = ("https://", "ssh://", "git@")


@dataclass(frozen=True)
class McpServerEntry:
    name: str
    source: str
    version: str
    sha256: str | None
    transport: str


@dataclass(frozen=True)
class Finding:
    server: str
    rule: str
    detail: str


def load_registry(path: str | Path) -> list[McpServerEntry]:
    """读取登记表。文件或条目形状不合时抛 ValueError，不做宽容解析。"""
    try:
        body = json.loads(Path(path).read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"registry is not valid JSON: {exc}") from exc
    servers = body.get("servers")
    if not isinstance(servers, list):
        # 登记表内容错误统一以 ValueError 报告，与 JSON 解析失败同一出口。
        raise ValueError("registry must contain a 'servers' list")  # noqa: TRY004
    entries: list[McpServerEntry] = []
    for raw in servers:
        if not isinstance(raw, dict) or not {"name", "source", "version", "transport"} <= set(raw):
            raise ValueError(f"registry entry missing required fields: {raw!r}")
        entries.append(
            McpServerEntry(
                name=str(raw["name"]),
                source=str(raw["source"]),
                version=str(raw["version"]),
                sha256=None if raw.get("sha256") is None else str(raw["sha256"]),
                transport=str(raw["transport"]),
            )
        )
    return entries


def _is_pinned(version: str) -> bool:
    text = version.strip()
    if text.lower() in _FLOATING:
        return False
    return not any(ch in _RANGE_CHARS for ch in text)


def audit(entries: list[McpServerEntry]) -> list[Finding]:
    findings: list[Finding] = []
    seen: set[str] = set()
    for entry in entries:
        if entry.name in seen:
            findings.append(Finding(entry.name, "duplicate-name", f"服务器名称重复登记：{entry.name}"))
        seen.add(entry.name)
        if not _is_pinned(entry.version):
            findings.append(
                Finding(entry.name, "unpinned-version", f"版本未锁定：{entry.version!r}，须登记确切版本或发布日期")
            )
        if not entry.sha256 or not _HEX64.match(entry.sha256):
            findings.append(Finding(entry.name, "missing-hash", "工件摘要缺失或不是 64 位十六进制 SHA-256"))
        if not entry.source.startswith(_SOURCE_PREFIXES):
            findings.append(
                Finding(entry.name, "insecure-source", f"来源协议不受控：{entry.source}，只接受 https、ssh 或 git@ 形式")
            )
    return findings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="MCP 服务器登记审计")
    parser.add_argument("--registry", required=True, help="登记表 JSON 路径")
    args = parser.parse_args(argv)
    entries = load_registry(args.registry)
    findings = audit(entries)
    for finding in findings:
        print(f"{finding.server}\t{finding.rule}\t{finding.detail}")
    print(f"checked {len(entries)} servers, {len(findings)} findings")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
