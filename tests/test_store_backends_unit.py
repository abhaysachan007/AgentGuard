"""Unit tests for D1 and Redis claim logic using fakes (no live servers)."""
from __future__ import annotations

from agentguard.store import Status
from agentguard.stores.d1 import D1Store
from agentguard.stores.redis_store import RedisStore


def test_d1_claim_uses_insert_changes_not_wallclock():
    # Two retries within 1s both looked "just inserted" under the old wall-clock
    # heuristic and both executed. meta.changes tells us who actually inserted.
    store = D1Store.__new__(D1Store)
    state = {"changes": 1, "rows": []}
    store._exec = lambda sql, params=None: state["rows"]
    store._exec_meta = lambda sql, params=None: (state["rows"], state["changes"])

    assert store.try_claim("k") is None  # changes==1 -> we won

    state["changes"] = 0  # a racing caller already holds the claim
    state["rows"] = [{
        "key": "k", "status": Status.IN_FLIGHT.value, "result": None, "error": None,
        "created_at": 1.0, "updated_at": 1.0, "ttl": None, "actor_id": "", "trace_id": "",
    }]
    rec = store.try_claim("k")
    assert rec is not None and rec.status == Status.IN_FLIGHT


def test_redis_mark_succeeded_preserves_ttl():
    class _FakeRedis:
        def __init__(self):
            self.data: dict = {}
            self.set_calls: list = []
        def set(self, k, v, nx=False, px=None, keepttl=False):
            self.set_calls.append({"nx": nx, "px": px, "keepttl": keepttl})
            self.data[k] = v
            return True
        def get(self, k):
            return self.data.get(k)
        def delete(self, k):
            self.data.pop(k, None)

    store = RedisStore.__new__(RedisStore)
    store._r = _FakeRedis()
    store._prefix = "t:"
    store.try_claim("k", ttl=None)
    store.mark_succeeded("k", {"ok": 1})
    assert store._r.set_calls[-1]["keepttl"] is True
