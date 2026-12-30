"""Chaos: process-level races, store partitions, clock skew, concurrent workers.

Thread-level. Process-level is in tests/test_chaos_proc.py (skipped on Windows
when needed). CI adds Postgres/Redis containers via the chaos matrix.
"""
from __future__ import annotations

import threading
import time

import pytest

from agentguard import Guard, SQLiteStore


@pytest.mark.parametrize("worker_count", [2, 8, 32])
def test_many_workers_same_intent_one_execution(worker_count):
    store = SQLiteStore(":memory:")
    guard = Guard(store=store)
    params = {"passenger": "Ada", "from": "LHR", "to": "JFK", "date": "2027-01-15"}
    executed = []
    lock = threading.Lock()

    def real():
        time.sleep(0.02)
        with lock:
            executed.append(1)
        return {"id": f"BK-{len(executed):04d}"}

    results = []
    threads = [threading.Thread(target=lambda: results.append(
        guard.run(action_type="book_flight", resource="x",
                  business_params=params, fn=real)
    )) for _ in range(worker_count)]
    for t in threads: t.start()
    for t in threads: t.join()

    assert len(executed) == 1
    assert all(r == results[0] for r in results)


def test_partial_store_outage_before_claim_fails_safe():
    """Classic fail-safe: if the store raises, fn() must NOT run."""
    class _BrokenStore:
        def try_claim(self, *a, **kw): raise RuntimeError("store down")
        def get(self, k): return None
        def mark_succeeded(self, k, r): pass
        def mark_failed(self, k, e): pass

    guard = Guard(store=_BrokenStore())
    executed = []
    with pytest.raises(RuntimeError, match="store down"):
        guard.run(action_type="charge_card", resource="s",
                  business_params={"recipient": "x", "amount": 1, "currency": "USD"},
                  fn=lambda: executed.append(1))
    assert executed == []


def test_clock_skew_simulation_stale_record_still_expires():
    """Simulate a stale IN_FLIGHT from a worker with a skewed clock."""
    from agentguard.fingerprint import fingerprint
    from agentguard.store import Status

    store = SQLiteStore(":memory:")
    guard = Guard(store=store)
    params = {"passenger": "Ada", "from": "LHR", "to": "JFK", "date": "2027-01-15"}
    key = fingerprint(action_type="book_flight", resource="x", business_params=params)
    past = time.time() - 300
    with store._lock:
        store._conn.execute(
            "INSERT INTO dedup (key, status, created_at, updated_at, ttl) VALUES (?, ?, ?, ?, ?)",
            (key, Status.IN_FLIGHT.value, past, past, past + 1),
        )

    executed = []
    guard.run(action_type="book_flight", resource="x", business_params=params,
              fn=lambda: executed.append(1) or {"ok": True})
    assert executed == [1]
