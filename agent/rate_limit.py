"""限流重试策略：模型端点返回 429 或 5xx 时的有界重试。

云端模型 API 以配额计量，突发流量与长上下文任务会撞到每分钟请求数与
token 数的上限，端点以 429 回应并可能给出 Retry-After。重试必须有界：
次数、总等待与单次等待都封顶，退避服从端点给出的 Retry-After。非限流
类错误（参数错误、鉴权失败）重试无益，立即抛出，处置归调用方。
"""

from __future__ import annotations

import email.utils
import time
from dataclasses import dataclass


def parse_retry_after(value: str | None, now: float | None = None) -> float | None:
    """解析 Retry-After 头：秒数形式直接返回，HTTP 日期形式换算为剩余秒数。

    无法解析时返回 None，调用方回落到本地退避。已过期的日期按 0 处理。
    """
    if value is None:
        return None
    text = value.strip()
    if not text:
        return None
    try:
        return max(0.0, float(text))
    except ValueError:
        pass
    try:
        moment = email.utils.parsedate_to_datetime(text)
    except (TypeError, ValueError):
        return None
    if moment is None:
        return None
    current = time.time() if now is None else now
    return max(0.0, moment.timestamp() - current)


@dataclass(frozen=True)
class RetryPolicy:
    """有界重试策略。attempt 从 0 计，delay_for 给出第 attempt 次失败后的等待。"""

    max_retries: int = 2
    base_delay_seconds: float = 1.0
    max_delay_seconds: float = 30.0

    def __post_init__(self) -> None:
        if self.max_retries < 0:
            raise ValueError("max_retries must be >= 0")
        if self.base_delay_seconds < 0 or self.max_delay_seconds < 0:
            raise ValueError("delays must be >= 0")

    def is_retryable(self, status_code: int) -> bool:
        return status_code == 429 or 500 <= status_code < 600

    def delay_for(self, attempt: int, retry_after: float | None = None) -> float:
        if retry_after is not None:
            return min(retry_after, self.max_delay_seconds)
        return min(self.base_delay_seconds * (2**attempt), self.max_delay_seconds)
