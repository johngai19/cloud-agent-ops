"""模型调用层测试：统一接入形状、用量回执、错误映射。"""

import httpx
import pytest

from agent.model_client import ModelClient, ModelError, ModelSettings


def make_client(handler, **overrides):
    settings = ModelSettings(
        base_url="http://gateway.internal:4000/v1",
        api_key="test-key",
        model="gemini-3.5-flash",
        timeout_seconds=5.0,
        **overrides,
    )
    transport = httpx.MockTransport(handler)
    return ModelClient(settings, transport=transport)


def ok_handler(payload):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=payload)

    return handler


def test_complete_returns_text_and_usage():
    payload = {
        "choices": [{"message": {"role": "assistant", "content": "你好"}}],
        "usage": {"prompt_tokens": 12, "completion_tokens": 3, "total_tokens": 15},
        "model": "gemini-3.5-flash",
    }
    client = make_client(ok_handler(payload))
    result = client.complete([{"role": "user", "content": "hi"}])
    assert result.text == "你好"
    assert result.usage.total_tokens == 15
    assert result.model == "gemini-3.5-flash"


def test_complete_sends_openai_shape_and_auth_header():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("Authorization")
        import json

        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": "ok"}}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
            },
        )

    client = make_client(handler)
    client.complete([{"role": "user", "content": "hi"}], temperature=0.2)
    assert seen["url"].endswith("/chat/completions")
    assert seen["auth"] == "Bearer test-key"
    assert seen["body"]["model"] == "gemini-3.5-flash"
    assert seen["body"]["temperature"] == 0.2


def test_tool_calls_are_parsed():
    payload = {
        "choices": [
            {
                "message": {
                    "content": None,
                    "tool_calls": [
                        {
                            "id": "call_1",
                            "type": "function",
                            "function": {"name": "utc_now", "arguments": "{}"},
                        }
                    ],
                },
                "finish_reason": "tool_calls",
            }
        ],
        "usage": {"prompt_tokens": 5, "completion_tokens": 5, "total_tokens": 10},
    }
    client = make_client(ok_handler(payload))
    result = client.complete([{"role": "user", "content": "now?"}])
    assert result.text == ""
    assert len(result.tool_calls) == 1
    assert result.tool_calls[0].name == "utc_now"
    assert result.finish_reason == "tool_calls"


def test_http_error_maps_to_model_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"error": {"message": "rate limited"}})

    client = make_client(handler)
    with pytest.raises(ModelError) as excinfo:
        client.complete([{"role": "user", "content": "hi"}])
    assert excinfo.value.status_code == 429
    assert "rate limited" in str(excinfo.value)


def test_settings_require_base_url_and_model():
    with pytest.raises(ValueError):
        ModelSettings(base_url="", api_key="k", model="m")
    with pytest.raises(ValueError):
        ModelSettings(base_url="http://x", api_key="k", model="")


def test_cached_prompt_tokens_are_read_from_usage_details():
    payload = {
        "choices": [{"message": {"role": "assistant", "content": "好"}}],
        "usage": {
            "prompt_tokens": 1200,
            "completion_tokens": 30,
            "total_tokens": 1230,
            "prompt_tokens_details": {"cached_tokens": 1024},
        },
        "model": "gemini-3.5-flash",
    }
    result = make_client(ok_handler(payload)).complete([{"role": "user", "content": "hi"}])
    assert result.usage.cached_prompt_tokens == 1024
    assert result.usage.prompt_tokens == 1200


def test_missing_usage_details_means_zero_cached_tokens():
    payload = {
        "choices": [{"message": {"role": "assistant", "content": "好"}}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 1, "total_tokens": 11},
        "model": "m",
    }
    result = make_client(ok_handler(payload)).complete([{"role": "user", "content": "hi"}])
    assert result.usage.cached_prompt_tokens == 0
