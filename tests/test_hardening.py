"""Adversarial hardening: clock skew, store failures, stale in_flight records."""
from __future__ import annotations

import time

import pytest

from agentguard import Guard, SQLiteStore
from agentguard.store import Record, Status
from agentguard.stores.memory import MemoryStore


class _FlakyStore:
    """Wraps MemoryStore but raises on call #N for a chosen method."""
    def __init__(self, inner, fail_on: str, fail_after: int = 1):
        self.inner = inner
        self.fail_on = fail_on
        self.fail_after = fail_after
        self.calls: dict[str, int] = {}

    def _maybe_fail(self, method):
        self.calls[method] = self.calls.get(method, 0) + 1
        if method == self.fail_on and self.calls[method] > self.fail_after:
            raise RuntimeError(f"store {method} is down")

    def try_claim(self, key, **kw):
        self._maybe_fail("try_claim")
        return self.inner.try_claim(key, **kw)

    def mark_succeeded(self, key, result):
        self._maybe_fail("mark_succeeded")
        self.inner.mark_succeeded(key, result)

    def mark_failed(self, key, error):
        self.inner.mark_failed(key, error)

    def get(self, key):
        return self.inner.get(key)


def test_store_claim_failure_fails_safe():
    """If the store can't claim, we must NOT execute the real action (fail-safe)."""
    inner = MemoryStore()
    store = _FlakyStore(inner, fail_on="try_claim", fail_after=0)
    guard = Guard(store=store)
    executed = []

    with pytest.raises(RuntimeError, match="store try_claim is down"):
        guard.run(
            action_type="charge_card", resource="stripe",
            business_params={"recipient": "acme", "amount": 1000, "currency": "USD"},
            fn=lambda: executed.append(1),
        )
    assert executed == [], "fail-safe violated: real action executed despite store failure"


def test_stale_in_flight_record_expires():
    """A crashed worker left an IN_FLIGHT record with a past TTL → next caller may claim."""
    store = SQLiteStore(":memory:")
    guard = Guard(store=store)
    params = {"passenger": "Ada", "from": "LHR", "to": "JFK", "date": "2027-01-15"}

    # Simulate a crashed worker by inserting an IN_FLIGHT record with ttl in the past.
    from agentguard.fingerprint import fingerprint
    key = fingerprint(action_type="book_flight", resource="x",
                       business_params=params, scope="")
    past = time.time() - 10
    with store._lock:  # type: ignore[attr-defined]
        store._conn.execute(  # type: ignore[attr-defined]
            "INSERT INTO dedup (key, status, created_at, updated_at, ttl) VALUES (?, ?, ?, ?, ?)",
            (key, Status.IN_FLIGHT.value, past - 100, past - 100, past),
        )

    executed = []
    guard.run(action_type="book_flight", resource="x",
              business_params=params, fn=lambda: executed.append(1) or {"ok": True})
    assert executed == [1], "stale IN_FLIGHT record did not expire"


def test_dedup_window_time_bucket():
    """Same recurring payment in different months must NOT merge."""
    store = SQLiteStore(":memory:")
    guard = Guard(store=store)
    params = {"recipient": "landlord", "amount": 2000, "currency": "USD"}
    executed = []

    for window in ("2026-12", "2027-01", "2027-02"):
        guard.run(
            action_type="charge_card", resource="bank.transfer",
            business_params=params, dedup_window=window,
            fn=lambda window=window: executed.append(window) or {"id": len(executed)},
        )
    assert len(executed) == 3, "dedup_window buckets failed to isolate recurring payments"


def test_different_actors_same_intent_still_dedup():
    """Different actor_id with same fingerprint must dedup (one logical action)."""
    store = SQLiteStore(":memory:")
    guard = Guard(store=store)
    params = {"passenger": "Ada", "from": "LHR", "to": "JFK", "date": "2027-01-15"}
    executed = []

    guard.run(action_type="book_flight", resource="x",
              business_params=params, actor_id="agent-a",
              fn=lambda: executed.append("a") or {"id": 1})
    guard.run(action_type="book_flight", resource="x",
              business_params=params, actor_id="agent-b",
              fn=lambda: executed.append("b") or {"id": 2})

    assert executed == ["a"], f"Agent-B shouldn't re-execute; got {executed}"


def test_in_flight_timeout_raises():
    """If an in_flight record never resolves, waiter should time out — not hang forever."""
    store = MemoryStore()
    # pre-seed with IN_FLIGHT that never resolves
    from agentguard.fingerprint import fingerprint
    key = fingerprint(action_type="book_flight", resource="x",
                       business_params={"p": "x"})
    store._data[key] = Record(key=key, status=Status.IN_FLIGHT,
                               created_at=time.time(), updated_at=time.time())

    guard = Guard(store=store, in_flight_wait_seconds=0.1)
    with pytest.raises(TimeoutError):
        guard.run(action_type="book_flight", resource="x",
                  business_params={"p": "x"}, fn=lambda: {"ok": True})
