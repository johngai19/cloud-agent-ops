"""自建推理端点冒烟检查：引擎升级与模型切换后的在位验证。

检查两项：端点的模型列表里有目标模型；以目标模型发一次最小补全，
响应含文本且用量字段完整。两项都过才判端点可用。引擎版本升级、
模型文件更换与配置变更后各跑一次，结果记入变更记录。

用法：
  INFERENCE_API_KEY=... python deploy/inference/smoke_check.py \
      --base-url http://localhost:8000/v1 --model <模型 ID>
"""

from __future__ import annotations

import argparse
import os
import sys
from dataclasses import dataclass, field

import httpx


@dataclass
class Check:
    name: str
    ok: bool
    detail: str = ""


@dataclass
class CheckReport:
    checks: list[Check] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return bool(self.checks) and all(check.ok for check in self.checks)


def check_endpoint(
    base_url: str,
    model: str,
    api_key: str = "",
    transport: httpx.BaseTransport | None = None,
    timeout_seconds: float = 30.0,
) -> CheckReport:
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    report = CheckReport()
    with httpx.Client(
        base_url=base_url.rstrip("/"), timeout=timeout_seconds, transport=transport, trust_env=False, headers=headers
    ) as client:
        listed = _check_model_listed(client, model)
        report.checks.append(listed)
        if not listed.ok:
            report.checks.append(Check("completion", False, "模型未在位，跳过补全检查"))
            return report
        report.checks.append(_check_completion(client, model))
    return report


def _check_model_listed(client: httpx.Client, model: str) -> Check:
    try:
        response = client.get("/models")
    except httpx.HTTPError as exc:
        return Check("model-listed", False, f"模型列表请求失败：{exc}")
    if response.status_code != 200:
        return Check("model-listed", False, f"模型列表返回 HTTP {response.status_code}")
    ids = [item.get("id") for item in response.json().get("data", [])]
    if model not in ids:
        return Check("model-listed", False, f"目标模型 {model} 不在端点模型列表内：在位 {ids}")
    return Check("model-listed", True, f"在位模型 {ids}")


def _check_completion(client: httpx.Client, model: str) -> Check:
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": "回复一个字：好"}],
        "max_tokens": 8,
    }
    try:
        response = client.post("/chat/completions", json=payload)
    except httpx.HTTPError as exc:
        return Check("completion", False, f"补全请求失败：{exc}")
    if response.status_code != 200:
        return Check("completion", False, f"补全返回 HTTP {response.status_code}")
    body = response.json()
    choices = body.get("choices") or []
    usage = body.get("usage") or {}
    if not choices or not (choices[0].get("message") or {}).get("content"):
        return Check("completion", False, "补全响应无文本内容")
    if not usage.get("total_tokens"):
        return Check("completion", False, "补全响应缺用量字段，成本计量不可用")
    return Check("completion", True, f"用量 {usage}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="自建推理端点冒烟检查")
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--api-key", default=None, help="缺省读环境变量 INFERENCE_API_KEY")
    args = parser.parse_args(argv)
    key = args.api_key
    if key is None:
        key = os.environ.get("INFERENCE_API_KEY", "")
    report = check_endpoint(args.base_url, args.model, api_key=key)
    for check in report.checks:
        print(f"{'OK  ' if check.ok else 'FAIL'} {check.name}: {check.detail}")
    return 0 if report.ok else 1


if __name__ == "__main__":
    sys.exit(main())
