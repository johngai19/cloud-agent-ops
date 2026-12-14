"""任务账本：每个任务结束时写一条计量记录。

记录的是四部分成本的原始计量量，不是账单金额：模型部分记 token（含
缓存命中数）与按价目表的估算费用，运行时部分记任务的墙钟秒数，工具
部分记各工具的调用次数，存储部分记任务写入会话与产物的字节数。金额
在月末由 ops/task_cost.py 用账单数据分摊得出；账本保证每一笔账单费用
都能落到具体任务与租户上。

账本有两种写法。JsonlLedger 追加写入 JSON Lines 文件，适合单机与带
持久盘的部署。StdoutLedger 把记录作为一行 JSON 写到标准输出，Cloud Run
与 GKE 上的标准输出由 Cloud Logging 按结构化日志收集，记录落在
jsonPayload 下；用日志路由按 jsonPayload.logName_suffix="task-ledger"
过滤导出到 BigQuery，报表前把同一统计期的记录导出为 JSON Lines 即可由
read_ledger 读取。两种写法的记录字段相同。
"""

from __future__ import annotations

import json
import sys
import threading
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Protocol


@dataclass(frozen=True)
class TaskRecord:
    task_id: str
    tenant: str
    status: str  # completed | failed | max_steps | budget
    model: str
    steps: int
    prompt_tokens: int
    cached_prompt_tokens: int
    completion_tokens: int
    tool_calls: dict[str, int] = field(default_factory=dict)
    runtime_seconds: float = 0.0
    storage_bytes: int = 0
    model_cost_estimate: float = 0.0
    started_at: str = ""

    @property
    def succeeded(self) -> bool:
        return self.status == "completed"


class Ledger(Protocol):
    def append(self, record: TaskRecord) -> None: ...


class JsonlLedger:
    """追加写入的 JSON Lines 账本，进程内线程安全。"""

    def __init__(self, path: str | Path) -> None:
        self._path = Path(path)
        self._lock = threading.Lock()

    def append(self, record: TaskRecord) -> None:
        line = json.dumps(asdict(record), ensure_ascii=False, sort_keys=True)
        with self._lock, self._path.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")


class StdoutLedger:
    """把记录写成一行结构化日志，供云上日志系统收集。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()

    def append(self, record: TaskRecord) -> None:
        line = json.dumps(
            {"logName_suffix": "task-ledger", "record": asdict(record)}, ensure_ascii=False, sort_keys=True
        )
        with self._lock:
            sys.stdout.write(line + "\n")
            sys.stdout.flush()


def read_ledger(path: str | Path) -> list[TaskRecord]:
    """读取账本文件；同时接受 StdoutLedger 的结构化日志行（record 包在外层对象里）。"""
    records: list[TaskRecord] = []
    with Path(path).open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line or line.startswith("//"):
                continue
            data = json.loads(line)
            if "record" in data and "task_id" not in data:
                data = data["record"]
            data["tool_calls"] = {str(k): int(v) for k, v in (data.get("tool_calls") or {}).items()}
            records.append(TaskRecord(**data))
    return records
