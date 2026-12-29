"""Agent 身份登记与工具作用域凭据的单元测试（第 3 章 3.5–3.7）。"""

from __future__ import annotations

import datetime as _dt

import pytest

from agent.identity_registry import (
    MAX_AGENT_TOKEN_TTL_SECONDS,
    CredentialError,
    IdentityRegistry,
)

T0 = _dt.datetime(2026, 12, 16, 9, 0, tzinfo=_dt.UTC)


def _registry() -> IdentityRegistry:
    registry = IdentityRegistry()
    registry.register_agent(
        agent_id="taskboard-ops",
        identity="taskboard-ops@cloud-agent-ops.iam.gserviceaccount.com",
        owner="platform-team",
        created_at=T0,
    )
    return registry


def test_register_duplicate_agent_rejected() -> None:
    registry = _registry()
    with pytest.raises(CredentialError):
        registry.register_agent(
            agent_id="taskboard-ops",
            identity="other@cloud-agent-ops.iam.gserviceaccount.com",
            owner="platform-team",
            created_at=T0,
        )


def test_agents_do_not_share_identity() -> None:
    registry = _registry()
    with pytest.raises(CredentialError):
        registry.register_agent(
            agent_id="report-writer",
            identity="taskboard-ops@cloud-agent-ops.iam.gserviceaccount.com",
            owner="platform-team",
            created_at=T0,
        )


def test_tool_scope_is_per_tool_and_per_mode() -> None:
    registry = _registry()
    registry.grant_tool_scope("taskboard-ops", "fetch_text", "read")
    assert registry.check_access("taskboard-ops", "fetch_text", "read")
    assert not registry.check_access("taskboard-ops", "fetch_text", "write")
    assert not registry.check_access("taskboard-ops", "utc_now", "read")


def test_unknown_agent_access_denied() -> None:
    registry = _registry()
    assert not registry.check_access("missing-agent", "fetch_text", "read")


def test_invalid_scope_mode_rejected() -> None:
    registry = _registry()
    with pytest.raises(CredentialError):
        registry.grant_tool_scope("taskboard-ops", "fetch_text", "admin")


def test_token_ttl_capped_for_agents() -> None:
    registry = _registry()
    token = registry.issue_token("taskboard-ops", ttl_seconds=MAX_AGENT_TOKEN_TTL_SECONDS, now=T0)
    assert token.expires_at == T0 + _dt.timedelta(seconds=MAX_AGENT_TOKEN_TTL_SECONDS)
    with pytest.raises(CredentialError):
        registry.issue_token("taskboard-ops", ttl_seconds=MAX_AGENT_TOKEN_TTL_SECONDS + 1, now=T0)


def test_token_validity_window() -> None:
    registry = _registry()
    token = registry.issue_token("taskboard-ops", ttl_seconds=600, now=T0)
    assert registry.token_valid(token, now=T0 + _dt.timedelta(seconds=599))
    assert not registry.token_valid(token, now=T0 + _dt.timedelta(seconds=600))


def test_revocation_invalidates_tokens_and_access() -> None:
    registry = _registry()
    registry.grant_tool_scope("taskboard-ops", "fetch_text", "read")
    token = registry.issue_token("taskboard-ops", ttl_seconds=600, now=T0)
    registry.revoke_agent("taskboard-ops", now=T0 + _dt.timedelta(minutes=5))
    assert not registry.token_valid(token, now=T0 + _dt.timedelta(minutes=6))
    assert not registry.check_access("taskboard-ops", "fetch_text", "read")


def test_revocation_sla_one_hour() -> None:
    registry = _registry()
    registry.revoke_agent("taskboard-ops", now=T0 + _dt.timedelta(minutes=59))
    assert registry.revocation_within_sla("taskboard-ops", compromised_at=T0)
    registry2 = _registry()
    registry2.revoke_agent("taskboard-ops", now=T0 + _dt.timedelta(hours=1, seconds=1))
    assert not registry2.revocation_within_sla("taskboard-ops", compromised_at=T0)


def test_review_due_listing() -> None:
    registry = _registry()
    later = T0 + _dt.timedelta(days=91)
    due = registry.review_due(now=later)
    assert [item.agent_id for item in due] == ["taskboard-ops"]
    assert registry.review_due(now=T0 + _dt.timedelta(days=30)) == []
