"""工具注册表。

每个工具声明自己的 JSON Schema 并实现 run。fetch_text 是贯穿实例里唯一
触达外部网络的工具，目标主机必须在部署时给出的白名单内，协议只允许
http 与 https；白名单在注册时固定，运行时不可放宽。
"""

from __future__ import annotations

import datetime as _dt
from collections.abc import Callable, Mapping
from typing import Any, ClassVar
from urllib.parse import urlparse

import httpx


class ToolError(RuntimeError):
    """工具不存在、参数不合规或目标被策略拒绝时抛出。"""


class Tool:
    name: ClassVar[str] = ""
    description: ClassVar[str] = ""
    parameters: ClassVar[Mapping[str, Any]] = {}

    def schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": dict(self.parameters),
            },
        }

    def run(self, arguments: Mapping[str, Any]) -> str:
        raise NotImplementedError


class UtcNowTool(Tool):
    name: ClassVar[str] = "utc_now"
    description: ClassVar[str] = "返回当前协调世界时，ISO 8601 格式。"
    parameters: ClassVar[Mapping[str, Any]] = {"type": "object", "properties": {}, "additionalProperties": False}

    def run(self, arguments: Mapping[str, Any]) -> str:
        return _dt.datetime.now(_dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _default_fetcher(url: str) -> str:
    with httpx.Client(timeout=15.0, follow_redirects=True) as client:
        response = client.get(url)
        response.raise_for_status()
        return response.text[:8000]


class FetchTextTool(Tool):
    name: ClassVar[str] = "fetch_text"
    description: ClassVar[str] = "抓取白名单内主机的文本页面，返回正文前 8000 个字符。"
    parameters: ClassVar[Mapping[str, Any]] = {
        "type": "object",
        "properties": {"url": {"type": "string", "description": "要抓取的页面地址"}},
        "required": ["url"],
        "additionalProperties": False,
    }

    def __init__(
        self,
        allowed_hosts: set[str] | frozenset[str],
        fetcher: Callable[[str], str] | None = None,
    ) -> None:
        self._allowed_hosts = frozenset(allowed_hosts)
        self._fetcher = fetcher or _default_fetcher

    def run(self, arguments: Mapping[str, Any]) -> str:
        url = str(arguments.get("url", ""))
        parsed = urlparse(url)
        if parsed.scheme not in {"http", "https"}:
            raise ToolError(f"scheme not permitted: {parsed.scheme or '(empty)'}")
        host = parsed.hostname or ""
        if host not in self._allowed_hosts:
            raise ToolError(f"host not in allowlist: {host}")
        return self._fetcher(url)


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool) -> None:
        if tool.name in self._tools:
            raise ToolError(f"duplicate tool: {tool.name}")
        self._tools[tool.name] = tool

    def schemas(self) -> list[dict[str, Any]]:
        return [tool.schema() for tool in self._tools.values()]

    def call(self, name: str, arguments: Mapping[str, Any]) -> str:
        tool = self._tools.get(name)
        if tool is None:
            raise ToolError(f"unknown tool: {name}")
        return tool.run(arguments)


def build_default_registry(allowed_hosts: set[str] | frozenset[str]) -> ToolRegistry:
    registry = ToolRegistry()
    registry.register(UtcNowTool())
    registry.register(FetchTextTool(allowed_hosts))
    return registry
