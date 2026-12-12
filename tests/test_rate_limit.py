"""限流重试策略测试：429 与 5xx 的有界重试、Retry-After 解析与退避上限。"""

import httpx

from agent.model_client import ModelClient, ModelError, ModelSettings
from agent.rate_limit import RetryPolicy, parse_retry_after

OK_BODY = {
    "choices": [{"message": {"content": "完成"}, "finish_reason": "stop"}],
    "usage": {"prompt_tokens": 3, "completion_tokens": 2, "total_tokens": 5},
    "model": "m",
}


def make_client(responses, policy=None):
    queue = list(responses)
    delays = []

    def handler(request):
        return queue.pop(0)

    client = ModelClient(
        ModelSettings(base_url="http://gateway.test/v1", api_key="k", model="m"),
        transport=httpx.MockTransport(handler),
        retry_policy=policy,
        sleeper=delays.append,
    )
    return client, delays


def test_retry_after_seconds_and_http_date():
    assert parse_retry_after("5", now=1000.0) == 5.0
    assert parse_retry_after("0", now=1000.0) == 0.0
    assert parse_retry_after(None, now=1000.0) is None
    assert parse_retry_after("not-a-date", now=1000.0) is None
    # HTTP 日期形式：now 为 2030-01-01T00:00:00Z，日期在其后 30 秒
    assert parse_retry_after("Tue, 01 Jan 2030 00:00:30 GMT", now=1893456000.0) == 30.0
    # 已过期的日期按 0 处理，不返回负数
    assert parse_retry_after("Mon, 31 Dec 2029 23:59:00 GMT", now=1893456000.0) == 0.0


def test_policy_retryable_classification():
    policy = RetryPolicy()
    assert policy.is_retryable(429)
    assert policy.is_retryable(500)
    assert policy.is_retryable(503)
    assert not policy.is_retryable(400)
    assert not policy.is_retryable(401)
    assert not policy.is_retryable(404)


def test_429_then_success_retries_once():
    client, delays = make_client(
        [httpx.Response(429, json={"error": {"message": "slow down"}}), httpx.Response(200, json=OK_BODY)],
        policy=RetryPolicy(max_retries=2, base_delay_seconds=1.0),
    )
    result = client.complete([{"role": "user", "content": "hi"}])
    assert result.text == "完成"
    assert delays == [1.0]


def test_retry_after_header_overrides_backoff():
    client, delays = make_client(
        [
            httpx.Response(429, headers={"Retry-After": "7"}, json={"error": {"message": "quota"}}),
            httpx.Response(200, json=OK_BODY),
        ],
        policy=RetryPolicy(max_retries=2, base_delay_seconds=1.0),
    )
    result = client.complete([{"role": "user", "content": "hi"}])
    assert result.text == "完成"
    assert delays == [7.0]


def test_backoff_grows_and_caps_at_max_delay():
    client, delays = make_client(
        [httpx.Response(500, json={}), httpx.Response(500, json={}), httpx.Response(200, json=OK_BODY)],
        policy=RetryPolicy(max_retries=3, base_delay_seconds=10.0, max_delay_seconds=15.0),
    )
    result = client.complete([{"role": "user", "content": "hi"}])
    assert result.text == "完成"
    assert delays == [10.0, 15.0]


def test_exhausted_retries_raise_with_last_status():
    client, delays = make_client(
        [httpx.Response(503, json={"error": {"message": "down"}})] * 3,
        policy=RetryPolicy(max_retries=2, base_delay_seconds=0.5),
    )
    try:
        client.complete([{"role": "user", "content": "hi"}])
    except ModelError as exc:
        assert exc.status_code == 503
    else:
        raise AssertionError("expected ModelError")
    assert delays == [0.5, 1.0]


def test_non_retryable_status_raises_without_retry():
    client, delays = make_client(
        [httpx.Response(400, json={"error": {"message": "bad request"}})],
        policy=RetryPolicy(max_retries=3),
    )
    try:
        client.complete([{"role": "user", "content": "hi"}])
    except ModelError as exc:
        assert exc.status_code == 400
    else:
        raise AssertionError("expected ModelError")
    assert delays == []


def test_no_policy_keeps_single_attempt_behavior():
    client, delays = make_client([httpx.Response(429, json={"error": {"message": "quota"}})])
    try:
        client.complete([{"role": "user", "content": "hi"}])
    except ModelError as exc:
        assert exc.status_code == 429
    else:
        raise AssertionError("expected ModelError")
    assert delays == []
