"""推理端点冒烟检查测试：模型在位与最小补全两项判定。"""

import httpx

from deploy.inference.smoke_check import check_endpoint

COMPLETION = {
    "choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}],
    "usage": {"prompt_tokens": 4, "completion_tokens": 1, "total_tokens": 5},
    "model": "served-model",
}


def make_transport(models, completion=None, completion_status=200):
    def handler(request):
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": m} for m in models]})
        if request.url.path.endswith("/chat/completions"):
            return httpx.Response(completion_status, json=completion or {})
        return httpx.Response(404, json={})

    return httpx.MockTransport(handler)


def test_healthy_endpoint_passes_both_checks():
    report = check_endpoint(
        "http://infer.test/v1",
        "served-model",
        transport=make_transport(["served-model"], COMPLETION),
    )
    assert report.ok is True
    assert [c.name for c in report.checks] == ["model-listed", "completion"]
    assert all(c.ok for c in report.checks)


def test_missing_model_fails_first_check_and_skips_completion():
    report = check_endpoint(
        "http://infer.test/v1",
        "expected-model",
        transport=make_transport(["other-model"], COMPLETION),
    )
    assert report.ok is False
    assert report.checks[0].ok is False
    assert "expected-model" in report.checks[0].detail
    assert report.checks[1].ok is False


def test_completion_http_error_fails_second_check():
    report = check_endpoint(
        "http://infer.test/v1",
        "served-model",
        transport=make_transport(["served-model"], completion_status=500),
    )
    assert report.ok is False
    assert report.checks[0].ok is True
    assert report.checks[1].ok is False
    assert "500" in report.checks[1].detail


def test_completion_without_usage_fails_second_check():
    broken = {"choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}], "model": "served-model"}
    report = check_endpoint(
        "http://infer.test/v1",
        "served-model",
        transport=make_transport(["served-model"], broken),
    )
    assert report.ok is False
    assert report.checks[1].ok is False
