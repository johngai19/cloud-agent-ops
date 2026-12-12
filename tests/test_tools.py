"""工具注册表测试：模式导出、出口白名单、未知工具与参数错误。"""

import pytest

from agent.tools import ToolError, ToolRegistry, build_default_registry


def test_registry_exports_openai_tool_schemas():
    registry = build_default_registry(allowed_hosts=set())
    schemas = registry.schemas()
    names = {s["function"]["name"] for s in schemas}
    assert names == {"utc_now", "fetch_text"}
    for schema in schemas:
        assert schema["type"] == "function"
        assert "parameters" in schema["function"]


def test_utc_now_returns_iso_string():
    registry = build_default_registry(allowed_hosts=set())
    result = registry.call("utc_now", {})
    assert result.endswith("Z") or "+00:00" in result


def test_unknown_tool_raises():
    registry = build_default_registry(allowed_hosts=set())
    with pytest.raises(ToolError):
        registry.call("no_such_tool", {})


def test_fetch_text_rejects_host_outside_allowlist():
    registry = build_default_registry(allowed_hosts={"example.com"})
    with pytest.raises(ToolError) as excinfo:
        registry.call("fetch_text", {"url": "https://evil.example.net/x"})
    assert "allowlist" in str(excinfo.value)


def test_fetch_text_rejects_non_http_scheme():
    registry = build_default_registry(allowed_hosts={"example.com"})
    with pytest.raises(ToolError):
        registry.call("fetch_text", {"url": "file:///etc/passwd"})


def test_fetch_text_uses_injected_fetcher():
    def fake_fetcher(url: str) -> str:
        return f"content of {url}"

    registry = ToolRegistry()
    from agent.tools import FetchTextTool

    registry.register(FetchTextTool(allowed_hosts={"example.com"}, fetcher=fake_fetcher))
    out = registry.call("fetch_text", {"url": "https://example.com/a"})
    assert out == "content of https://example.com/a"
