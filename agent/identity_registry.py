"""Agent 身份登记与工具作用域凭据（第 3 章 3.5–3.7 的配套实现）。

治理口径在本模块里落成可执行的约束，而不是文档约定：

- 每个 Agent 一个独立身份。同一身份被第二个 Agent 登记时直接拒绝，
  两个 Agent 共用一个身份在登记环节就无法成立。
- 凭据作用域按工具授予。作用域以（工具，模式）为单位登记，模式只有
  read 与 write 两档；只读工具的凭据不能执行写操作，未登记的工具
  一律拒绝。
- Agent 使用的令牌一律短时。有效期上限为一小时，超过上限的签发请求
  直接拒绝；身份被撤销后，其名下全部令牌与工具作用域同时失效。
- 撤销时效可核查。撤销动作记录时间，revocation_within_sla 按第 3 章
  的达标线核对：任一凭据泄露后一小时内完成吊销。
- 身份按周期评审。登记时记录负责人、创建时间与评审周期，
  review_due 列出到期未评审的身份，供评审流程逐项过。
"""

from __future__ import annotations

import datetime as _dt
from dataclasses import dataclass, field

MAX_AGENT_TOKEN_TTL_SECONDS = 3600
REVOCATION_SLA = _dt.timedelta(hours=1)
DEFAULT_REVIEW_CYCLE_DAYS = 90
_VALID_MODES = frozenset({"read", "write"})


class CredentialError(RuntimeError):
    """身份登记冲突、作用域非法或令牌签发越界时抛出。"""


@dataclass
class AgentIdentity:
    """一个 Agent 的身份登记项。身份与任务实例分离：同一 Agent 的并发

    任务共用这一个身份，轨迹以任务 ID 区分，不为每个任务另建身份。
    """

    agent_id: str
    identity: str
    owner: str
    created_at: _dt.datetime
    review_cycle_days: int = DEFAULT_REVIEW_CYCLE_DAYS
    tool_scopes: dict[str, set[str]] = field(default_factory=dict)
    revoked_at: _dt.datetime | None = None

    @property
    def active(self) -> bool:
        return self.revoked_at is None


@dataclass(frozen=True)
class ShortLivedToken:
    """一次模拟签发的短时令牌登记。只登记签发事实，不保存令牌值本身。"""

    agent_id: str
    issued_at: _dt.datetime
    expires_at: _dt.datetime


class IdentityRegistry:
    """身份登记表。随 infra 模块一并管理与评审，登记内容即审计依据。"""

    def __init__(self) -> None:
        self._agents: dict[str, AgentIdentity] = {}
        self._identity_owner: dict[str, str] = {}
        self._tokens: list[ShortLivedToken] = []

    def register_agent(
        self,
        *,
        agent_id: str,
        identity: str,
        owner: str,
        created_at: _dt.datetime,
        review_cycle_days: int = DEFAULT_REVIEW_CYCLE_DAYS,
    ) -> AgentIdentity:
        if agent_id in self._agents:
            raise CredentialError(f"duplicate agent: {agent_id}")
        if identity in self._identity_owner:
            raise CredentialError(
                f"identity already bound to agent: {self._identity_owner[identity]}"
            )
        item = AgentIdentity(
            agent_id=agent_id,
            identity=identity,
            owner=owner,
            created_at=created_at,
            review_cycle_days=review_cycle_days,
        )
        self._agents[agent_id] = item
        self._identity_owner[identity] = agent_id
        return item

    def grant_tool_scope(self, agent_id: str, tool: str, mode: str) -> None:
        if mode not in _VALID_MODES:
            raise CredentialError(f"invalid scope mode: {mode}")
        item = self._require_active(agent_id)
        item.tool_scopes.setdefault(tool, set()).add(mode)

    def check_access(self, agent_id: str, tool: str, mode: str) -> bool:
        item = self._agents.get(agent_id)
        if item is None or not item.active:
            return False
        return mode in item.tool_scopes.get(tool, set())

    def issue_token(
        self, agent_id: str, *, ttl_seconds: int, now: _dt.datetime
    ) -> ShortLivedToken:
        if ttl_seconds <= 0:
            raise CredentialError("ttl must be positive")
        if ttl_seconds > MAX_AGENT_TOKEN_TTL_SECONDS:
            raise CredentialError(
                f"agent token ttl exceeds cap: {ttl_seconds} > {MAX_AGENT_TOKEN_TTL_SECONDS}"
            )
        self._require_active(agent_id)
        token = ShortLivedToken(
            agent_id=agent_id,
            issued_at=now,
            expires_at=now + _dt.timedelta(seconds=ttl_seconds),
        )
        self._tokens.append(token)
        return token

    def token_valid(self, token: ShortLivedToken, *, now: _dt.datetime) -> bool:
        item = self._agents.get(token.agent_id)
        if item is None or not item.active:
            return False
        return token.issued_at <= now < token.expires_at

    def revoke_agent(self, agent_id: str, *, now: _dt.datetime) -> None:
        item = self._agents.get(agent_id)
        if item is None:
            raise CredentialError(f"unknown agent: {agent_id}")
        item.revoked_at = now

    def revocation_within_sla(self, agent_id: str, *, compromised_at: _dt.datetime) -> bool:
        item = self._agents.get(agent_id)
        if item is None or item.revoked_at is None:
            return False
        return item.revoked_at - compromised_at <= REVOCATION_SLA

    def review_due(self, *, now: _dt.datetime) -> list[AgentIdentity]:
        due = []
        for item in self._agents.values():
            deadline = item.created_at + _dt.timedelta(days=item.review_cycle_days)
            if item.active and now >= deadline:
                due.append(item)
        return due

    def _require_active(self, agent_id: str) -> AgentIdentity:
        item = self._agents.get(agent_id)
        if item is None:
            raise CredentialError(f"unknown agent: {agent_id}")
        if not item.active:
            raise CredentialError(f"agent revoked: {agent_id}")
        return item
