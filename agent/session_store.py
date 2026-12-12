"""会话与记忆的外置存储。

Agent 的一次任务跨多轮模型调用，会话状态与记忆条目存放在进程之外，
进程重启、迁移与扩缩才不使任务作废。本模块给出存储的统一接口与两种
实现：内存实现供单机与测试使用，JSON 文件实现供单机部署使用；云上
部署时以同一接口换接托管会话服务或数据库，调用方代码不变。

保留与删除是接口的一部分：会话创建时可带存活时长，到期由
purge_expired 清理；删除请求经 delete_session 一次删尽会话状态与全部
记忆条目；export_session 给出单个会话的完整导出，供数据导出请求使用。
"""

from __future__ import annotations

import json
import os
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol


@dataclass
class SessionRecord:
    session_id: str
    tenant_id: str
    state: dict[str, Any] = field(default_factory=dict)
    created_at: float = 0.0
    updated_at: float = 0.0
    expires_at: float | None = None


@dataclass(frozen=True)
class MemoryEntry:
    session_id: str
    key: str
    value: Any
    created_at: float


class SessionStore(Protocol):
    def create_session(
        self, session_id: str, tenant_id: str, state: dict[str, Any] | None = None, ttl_seconds: float | None = None
    ) -> SessionRecord: ...

    def get_session(self, session_id: str) -> SessionRecord | None: ...

    def save_session(self, session_id: str, state: dict[str, Any]) -> None: ...

    def delete_session(self, session_id: str) -> bool: ...

    def list_sessions(self, tenant_id: str | None = None) -> list[SessionRecord]: ...

    def put_memory(self, session_id: str, key: str, value: Any) -> MemoryEntry: ...

    def list_memory(self, session_id: str) -> list[MemoryEntry]: ...

    def export_session(self, session_id: str) -> dict[str, Any]: ...

    def purge_expired(self) -> int: ...


class InMemorySessionStore:
    """进程内实现。状态随进程消失，只用于单机短任务与测试。"""

    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        self._clock = clock
        self._sessions: dict[str, SessionRecord] = {}
        self._memory: dict[str, list[MemoryEntry]] = {}

    def create_session(
        self, session_id: str, tenant_id: str, state: dict[str, Any] | None = None, ttl_seconds: float | None = None
    ) -> SessionRecord:
        if session_id in self._sessions:
            raise ValueError(f"session already exists: {session_id}")
        now = self._clock()
        record = SessionRecord(
            session_id=session_id,
            tenant_id=tenant_id,
            state=dict(state or {}),
            created_at=now,
            updated_at=now,
            expires_at=None if ttl_seconds is None else now + ttl_seconds,
        )
        self._sessions[session_id] = record
        self._memory.setdefault(session_id, [])
        self._persist()
        return record

    def get_session(self, session_id: str) -> SessionRecord | None:
        return self._sessions.get(session_id)

    def save_session(self, session_id: str, state: dict[str, Any]) -> None:
        record = self._sessions.get(session_id)
        if record is None:
            raise KeyError(f"unknown session: {session_id}")
        record.state = dict(state)
        record.updated_at = self._clock()
        self._persist()

    def delete_session(self, session_id: str) -> bool:
        existed = self._sessions.pop(session_id, None) is not None
        self._memory.pop(session_id, None)
        if existed:
            self._persist()
        return existed

    def list_sessions(self, tenant_id: str | None = None) -> list[SessionRecord]:
        records = list(self._sessions.values())
        if tenant_id is not None:
            records = [r for r in records if r.tenant_id == tenant_id]
        return records

    def put_memory(self, session_id: str, key: str, value: Any) -> MemoryEntry:
        if session_id not in self._sessions:
            raise KeyError(f"unknown session: {session_id}")
        entry = MemoryEntry(session_id=session_id, key=key, value=value, created_at=self._clock())
        self._memory.setdefault(session_id, []).append(entry)
        self._persist()
        return entry

    def list_memory(self, session_id: str) -> list[MemoryEntry]:
        return list(self._memory.get(session_id, []))

    def export_session(self, session_id: str) -> dict[str, Any]:
        record = self._sessions.get(session_id)
        if record is None:
            raise KeyError(f"unknown session: {session_id}")
        return {
            "session": {
                "session_id": record.session_id,
                "tenant_id": record.tenant_id,
                "state": record.state,
                "created_at": record.created_at,
                "updated_at": record.updated_at,
                "expires_at": record.expires_at,
            },
            "memory": [
                {"key": e.key, "value": e.value, "created_at": e.created_at} for e in self.list_memory(session_id)
            ],
        }

    def purge_expired(self) -> int:
        now = self._clock()
        expired = [
            sid
            for sid, record in self._sessions.items()
            if record.expires_at is not None and record.expires_at <= now
        ]
        for sid in expired:
            self.delete_session(sid)
        return len(expired)

    def _persist(self) -> None:
        """内存实现无持久化动作，文件实现覆盖此方法。"""


class JsonFileSessionStore(InMemorySessionStore):
    """单文件 JSON 实现：每次变更后整文件原子写回，供单机部署使用。"""

    def __init__(self, path: str | Path, clock: Callable[[], float] = time.time) -> None:
        super().__init__(clock=clock)
        self._path = Path(path)
        if self._path.exists():
            self._load()

    def _load(self) -> None:
        body = json.loads(self._path.read_text(encoding="utf-8"))
        for raw in body.get("sessions", []):
            record = SessionRecord(**raw)
            self._sessions[record.session_id] = record
        for raw in body.get("memory", []):
            entry = MemoryEntry(**raw)
            self._memory.setdefault(entry.session_id, []).append(entry)

    def _persist(self) -> None:
        body = {
            "sessions": [
                {
                    "session_id": r.session_id,
                    "tenant_id": r.tenant_id,
                    "state": r.state,
                    "created_at": r.created_at,
                    "updated_at": r.updated_at,
                    "expires_at": r.expires_at,
                }
                for r in self._sessions.values()
            ],
            "memory": [
                {"session_id": e.session_id, "key": e.key, "value": e.value, "created_at": e.created_at}
                for entries in self._memory.values()
                for e in entries
            ],
        }
        tmp = self._path.with_suffix(self._path.suffix + ".tmp")
        tmp.write_text(json.dumps(body, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self._path)
