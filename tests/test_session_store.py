"""会话与记忆存储测试：外置存储、保留期清理、导出与删除请求处理。"""

import pytest

from agent.session_store import InMemorySessionStore, JsonFileSessionStore


class Clock:
    def __init__(self, now=1000.0):
        self.now = now

    def __call__(self):
        return self.now


def test_create_and_resume_session():
    store = InMemorySessionStore(clock=Clock())
    record = store.create_session("s1", tenant_id="t1", state={"step": 1})
    assert record.session_id == "s1"
    assert record.created_at == 1000.0
    loaded = store.get_session("s1")
    assert loaded is not None
    assert loaded.state == {"step": 1}
    store.save_session("s1", {"step": 2})
    assert store.get_session("s1").state == {"step": 2}


def test_missing_session_returns_none_and_save_rejects():
    store = InMemorySessionStore(clock=Clock())
    assert store.get_session("nope") is None
    with pytest.raises(KeyError):
        store.save_session("nope", {})


def test_memory_entries_kept_per_session_in_order():
    store = InMemorySessionStore(clock=Clock())
    store.create_session("s1", tenant_id="t1")
    store.create_session("s2", tenant_id="t1")
    store.put_memory("s1", "preference", "简体中文")
    store.put_memory("s1", "summary", "已完成部署")
    store.put_memory("s2", "preference", "英文")
    entries = store.list_memory("s1")
    assert [(e.key, e.value) for e in entries] == [("preference", "简体中文"), ("summary", "已完成部署")]
    assert [e.key for e in store.list_memory("s2")] == ["preference"]


def test_export_session_returns_state_and_memory():
    store = InMemorySessionStore(clock=Clock())
    store.create_session("s1", tenant_id="t1", state={"step": 3})
    store.put_memory("s1", "k", "v")
    exported = store.export_session("s1")
    assert exported["session"]["tenant_id"] == "t1"
    assert exported["session"]["state"] == {"step": 3}
    assert exported["memory"] == [{"key": "k", "value": "v", "created_at": 1000.0}]


def test_delete_session_removes_state_and_memory():
    store = InMemorySessionStore(clock=Clock())
    store.create_session("s1", tenant_id="t1")
    store.put_memory("s1", "k", "v")
    assert store.delete_session("s1") is True
    assert store.get_session("s1") is None
    assert store.list_memory("s1") == []
    assert store.delete_session("s1") is False


def test_purge_expired_respects_ttl_and_keeps_live_sessions():
    clock = Clock()
    store = InMemorySessionStore(clock=clock)
    store.create_session("short", tenant_id="t1", ttl_seconds=60)
    store.create_session("long", tenant_id="t1", ttl_seconds=3600)
    store.create_session("forever", tenant_id="t1")
    store.put_memory("short", "k", "v")
    clock.now = 2000.0
    purged = store.purge_expired()
    assert purged == 1
    assert store.get_session("short") is None
    assert store.list_memory("short") == []
    assert store.get_session("long") is not None
    assert store.get_session("forever") is not None


def test_list_sessions_filters_by_tenant():
    store = InMemorySessionStore(clock=Clock())
    store.create_session("a", tenant_id="t1")
    store.create_session("b", tenant_id="t2")
    store.create_session("c", tenant_id="t1")
    assert [r.session_id for r in store.list_sessions("t1")] == ["a", "c"]
    assert [r.session_id for r in store.list_sessions()] == ["a", "b", "c"]


def test_json_file_store_round_trip(tmp_path):
    path = tmp_path / "sessions.json"
    clock = Clock()
    store = JsonFileSessionStore(path, clock=clock)
    store.create_session("s1", tenant_id="t1", state={"step": 1}, ttl_seconds=120)
    store.put_memory("s1", "k", "v")
    reopened = JsonFileSessionStore(path, clock=clock)
    record = reopened.get_session("s1")
    assert record is not None
    assert record.state == {"step": 1}
    assert record.expires_at == 1120.0
    assert [e.value for e in reopened.list_memory("s1")] == ["v"]
    reopened.delete_session("s1")
    assert JsonFileSessionStore(path, clock=clock).get_session("s1") is None
