"""Explicit stale in-flight recovery policy.

A worker crashes between try_claim and mark_succeeded. The row sits in
IN_FLIGHT. Policy:

1. If the row has a TTL and it has expired → next try_claim reclaims it.
2. If the row has no TTL → a later caller waits, then times out and raises.
3. The operator can set `default_ttl_seconds` on the Guard to make all
   claims auto-expire; that's the recommended production setting.
"""
from __future__ import annotations

import time

import pytest

from agentguard import Guard, SQLiteStore
from agentguard.fingerprint import fingerprint
from agentguard.store import Status
from agentguard.stores.memory import MemoryStore


def test_expired_in_flight_is_reclaimed():
    """A crashed worker left an IN_FLIGHT with past TTL → new caller executes."""
    store = SQLiteStore(":memory:")
    guard = Guard(store=store)
    params = {"passenger": "Ada", "from": "LHR", "to": "JFK", "date": "2027-01-15"}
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
    assert executed == [1]


def test_untimed_in_flight_blocks_then_times_out():
    """No TTL and no resolution → waiter raises TimeoutError, never silent-executes."""
    from agentguard.store import Record
    store = MemoryStore()
    key = fingerprint(action_type="book_flight", resource="x",
                       business_params={"p": "x"})
    store._data[key] = Record(key=key, status=Status.IN_FLIGHT,
                               created_at=time.time(), updated_at=time.time())

    guard = Guard(store=store, in_flight_wait_seconds=0.1)
    with pytest.raises(TimeoutError):
        guard.run(action_type="book_flight", resource="x",
                  business_params={"p": "x"}, fn=lambda: {"ok": True})


def test_default_ttl_auto_expires_claims_for_production():
    """Recommended prod setting: pass default_ttl_seconds so crashes self-heal."""
    store = SQLiteStore(":memory:")
    guard = Guard(store=store, default_ttl_seconds=0.05)
    params = {"passenger": "Ada", "from": "LHR", "to": "JFK", "date": "2027-01-15"}

    # First call claims and succeeds.
    guard.run(action_type="book_flight", resource="x",
              business_params=params, fn=lambda: {"id": "BK-1"})
    # Record exists with short TTL; wait past expiry.
    time.sleep(0.1)
    executed = []
    # New call after expiry re-executes because old record was purged.
    guard.run(action_type="book_flight", resource="x",
              business_params=params, fn=lambda: executed.append(1) or {"id": "BK-2"})
    assert executed == [1]
