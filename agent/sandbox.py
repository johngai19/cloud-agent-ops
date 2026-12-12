"""代码执行的沙箱运行器：以策略限定一次执行的资源与出网面。

代码解释器一类工具让 Agent 生成并执行任意代码，执行环境必须与宿主
隔离。本运行器是单机形态的最小实现：独立进程组、墙钟与 CPU 时间
上限、地址空间上限、最小环境变量集、输出截断。它解决的是误操作与
失控循环的止损，隔离强度不及 microVM 与 gVisor；生产部署按第 12 章
的口径换用平台沙箱服务或 microVM 运行时，策略字段与结果口径不变。
"""

from __future__ import annotations

import os
import resource
import signal
import subprocess
import sys
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field


@dataclass(frozen=True)
class SandboxPolicy:
    timeout_seconds: float = 30.0
    cpu_seconds: int | None = None  # None 表示与 timeout_seconds 取整一致
    memory_mb: int = 512
    max_output_bytes: int = 65536
    env: Mapping[str, str] = field(default_factory=dict)  # 显式给出的变量，除此之外不透传父环境

    def __post_init__(self) -> None:
        if self.timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be > 0")
        if self.memory_mb <= 0:
            raise ValueError("memory_mb must be > 0")
        if self.max_output_bytes <= 0:
            raise ValueError("max_output_bytes must be > 0")


@dataclass
class SandboxResult:
    exit_code: int | None  # 超时被终止时为 None
    stdout: str
    stderr: str
    timed_out: bool
    truncated: bool
    duration_seconds: float


def _limit_setter(policy: SandboxPolicy):
    cpu = policy.cpu_seconds if policy.cpu_seconds is not None else max(1, int(policy.timeout_seconds))
    memory_bytes = policy.memory_mb * 1024 * 1024

    def apply() -> None:
        resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu + 1))
        resource.setrlimit(resource.RLIMIT_AS, (memory_bytes, memory_bytes))

    return apply


def run_sandboxed(
    argv: Sequence[str],
    policy: SandboxPolicy,
    input_text: str | None = None,
) -> SandboxResult:
    """在策略约束下执行一条命令，返回结构化结果；超时与限额不抛异常。"""
    if not argv:
        raise ValueError("argv must not be empty")
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), **dict(policy.env)}
    preexec = _limit_setter(policy) if sys.platform != "win32" else None
    started = time.monotonic()
    process = subprocess.Popen(
        list(argv),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
        start_new_session=True,
        # preexec_fn 只在本运行器的同步调用路径里使用，调用方为单线程的
        # 工具执行上下文；多线程宿主应改走平台沙箱服务（见模块说明）。
        preexec_fn=preexec,  # noqa: PLW1509
    )
    timed_out = False
    try:
        stdout, stderr = process.communicate(input=input_text, timeout=policy.timeout_seconds)
        exit_code: int | None = process.returncode
    except subprocess.TimeoutExpired:
        timed_out = True
        exit_code = None
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        stdout, stderr = process.communicate()
    duration = time.monotonic() - started
    truncated = False
    stdout, cut = _truncate(stdout, policy.max_output_bytes)
    truncated = truncated or cut
    stderr, cut = _truncate(stderr, policy.max_output_bytes)
    truncated = truncated or cut
    return SandboxResult(
        exit_code=exit_code,
        stdout=stdout,
        stderr=stderr,
        timed_out=timed_out,
        truncated=truncated,
        duration_seconds=duration,
    )


def _truncate(text: str, limit: int) -> tuple[str, bool]:
    raw = text.encode("utf-8", errors="replace")
    if len(raw) <= limit:
        return text, False
    return raw[:limit].decode("utf-8", errors="replace"), True
