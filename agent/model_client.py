"""模型调用层：全书唯一的模型接入点。

接入形状固定为 OpenAI 兼容的 /chat/completions。端点、密钥、模型名由
ModelSettings 给出，分别指向自建 LiteLLM 网关、云厂商的兼容端点或本地
推理服务；调用方不感知供应商差异。用量随每次调用返回，供成本核算与
可观测模块按任务归因。
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import httpx

from .rate_limit import RetryPolicy, parse_retry_after


class ModelError(RuntimeError):
    """模型端点返回非 2xx 或响应不可解析时抛出。"""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


@dataclass(frozen=True)
class ModelSettings:
    base_url: str
    api_key: str
    model: str
    timeout_seconds: float = 120.0

    def __post_init__(self) -> None:
        if not self.base_url:
            raise ValueError("base_url must not be empty")
        if not self.model:
            raise ValueError("model must not be empty")


@dataclass(frozen=True)
class Usage:
    """一次或多次调用的 token 用量。

    cached_prompt_tokens 是 prompt_tokens 中命中提示缓存的部分，按缓存价
    计费；端点未返回该字段时为 0。缓存命中率与单任务成本都从这里取数。
    """

    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    cached_prompt_tokens: int = 0

    def __add__(self, other: Usage) -> Usage:
        return Usage(
            prompt_tokens=self.prompt_tokens + other.prompt_tokens,
            completion_tokens=self.completion_tokens + other.completion_tokens,
            total_tokens=self.total_tokens + other.total_tokens,
            cached_prompt_tokens=self.cached_prompt_tokens + other.cached_prompt_tokens,
        )


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class CompletionResult:
    text: str
    tool_calls: list[ToolCall]
    usage: Usage
    model: str
    finish_reason: str = "stop"


class ModelClient:
    """同步的 OpenAI 兼容补全客户端。"""

    def __init__(
        self,
        settings: ModelSettings,
        transport: httpx.BaseTransport | None = None,
        retry_policy: RetryPolicy | None = None,
        sleeper: Callable[[float], None] = time.sleep,
    ) -> None:
        self._settings = settings
        self._retry_policy = retry_policy
        self._sleeper = sleeper
        # trust_env=False：调用目标是内网网关或云厂商端点，直连，不继承
        # 运行环境里的代理变量，避免环境差异改变调用路径。
        self._client = httpx.Client(
            base_url=settings.base_url.rstrip("/"),
            timeout=settings.timeout_seconds,
            transport=transport,
            trust_env=False,
            headers={"Authorization": f"Bearer {settings.api_key}"},
        )

    def complete(
        self,
        messages: Sequence[Mapping[str, Any]],
        tools: Sequence[Mapping[str, Any]] | None = None,
        temperature: float | None = None,
    ) -> CompletionResult:
        payload: dict[str, Any] = {"model": self._settings.model, "messages": list(messages)}
        if tools:
            payload["tools"] = list(tools)
        if temperature is not None:
            payload["temperature"] = temperature
        attempt = 0
        while True:
            try:
                response = self._client.post("/chat/completions", json=payload)
            except httpx.HTTPError as exc:
                raise ModelError(f"model endpoint unreachable: {exc}") from exc
            if response.status_code == 200:
                return self._parse(response.json())
            policy = self._retry_policy
            if policy is None or not policy.is_retryable(response.status_code) or attempt >= policy.max_retries:
                raise ModelError(self._error_message(response), status_code=response.status_code)
            retry_after = parse_retry_after(response.headers.get("Retry-After"))
            self._sleeper(policy.delay_for(attempt, retry_after))
            attempt += 1

    @staticmethod
    def _error_message(response: httpx.Response) -> str:
        try:
            detail = response.json().get("error", {}).get("message", "")
        except ValueError:
            detail = response.text[:200]
        return f"model endpoint returned {response.status_code}: {detail}".strip()

    @staticmethod
    def _parse(body: Mapping[str, Any]) -> CompletionResult:
        choice = body["choices"][0]
        message = choice.get("message", {})
        tool_calls: list[ToolCall] = []
        for raw in message.get("tool_calls") or []:
            function = raw.get("function", {})
            arguments = function.get("arguments") or {}
            if isinstance(arguments, str):
                arguments = json.loads(arguments) if arguments else {}
            tool_calls.append(
                ToolCall(id=raw.get("id", ""), name=function.get("name", ""), arguments=arguments)
            )
        usage_body = body.get("usage") or {}
        # OpenAI 兼容形状把缓存命中数放在 prompt_tokens_details.cached_tokens；
        # LiteLLM 网关对各家供应商统一换算到这一字段。
        details = usage_body.get("prompt_tokens_details") or {}
        usage = Usage(
            prompt_tokens=int(usage_body.get("prompt_tokens", 0)),
            completion_tokens=int(usage_body.get("completion_tokens", 0)),
            total_tokens=int(usage_body.get("total_tokens", 0)),
            cached_prompt_tokens=int(details.get("cached_tokens") or 0),
        )
        return CompletionResult(
            text=message.get("content") or "",
            tool_calls=tool_calls,
            usage=usage,
            model=str(body.get("model", "")),
            finish_reason=str(choice.get("finish_reason", "stop")),
        )
