"""Fault injection: crash mid-execution, dropped acks, failed calls."""
from __future__ import annotations

import pytest

from agentguard import Guard, SQLiteStore
from agentguard.stores.memory import MemoryStore


def test_crash_mid_execution_allows_retry():
    """If the function raises, the record is cleared so a retry can execute."""
    store = MemoryStore()
    guard = Guard(store=store)
    params = {"passenger": "Ada", "from": "LHR", "to": "JFK", "date": "2027-01-15"}

    attempts = {"n": 0}

    def flaky():
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise RuntimeError("network down")
        return {"booking_id": "BK-0001"}

    with pytest.raises(RuntimeError):
        guard.run(action_type="book_flight", resource="x",
                  business_params=params, fn=flaky)

    # After failure, the dedup record should be gone so retry can proceed.
    result = guard.run(action_type="book_flight", resource="x",
                       business_params=params, fn=flaky)
    assert result == {"booking_id": "BK-0001"}
    assert attempts["n"] == 2


def test_dropped_ack_simulation_one_execution():
    """Simulate: real action committed, response never reached caller, caller retries."""
    store = SQLiteStore(":memory:")
    guard = Guard(store=store)
    params = {"passenger": "Ada", "from": "LHR", "to": "JFK", "date": "2027-01-15"}
    execs = {"n": 0}

    def real_action():
        execs["n"] += 1
        return {"booking_id": f"BK-{execs['n']:04d}"}

    r1 = guard.run(action_type="book_flight", resource="x",
                   business_params=params, fn=real_action)
    # Caller "retries" because it never saw r1.
    r2 = guard.run(action_type="book_flight", resource="x",
                   business_params=params, fn=real_action)

    assert execs["n"] == 1
    assert r1 == r2


def test_confirm_hook_blocks_destructive_first_time():
    """Confirm hook returning False should prevent first execution."""
    from agentguard import DuplicateBlocked
    store = MemoryStore()
    guard = Guard(
        store=store,
        destructive_actions=("charge_card",),
        confirm_hook=lambda action, params: False,
    )
    with pytest.raises(DuplicateBlocked):
        guard.run(
            action_type="charge_card", resource="stripe",
            business_params={"recipient": "acme", "amount": 1000, "currency": "USD"},
            fn=lambda: {"ok": True},
        )
