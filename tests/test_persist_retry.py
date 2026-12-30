"""R004 fix: mark_succeeded retry with backoff."""
from __future__ import annotations

import pytest

from agentguard import Guard
from agentguard.errors import AgentGuardError, StoreError, StorePersistError
from agentguard.stores.memory import MemoryStore


class _FlakyPersist:
    """Wraps MemoryStore; mark_succeeded fails the first N times."""
    def __init__(self, inner, fail_n: int):
        self.inner = inner
        self.remaining_failures = fail_n

    def try_claim(self, key, **kw): return self.inner.try_claim(key, **kw)
    def get(self, key):             return self.inner.get(key)
    def mark_failed(self, key, e):  self.inner.mark_failed(key, e)

    def mark_succeeded(self, key, result):
        if self.remaining_failures > 0:
            self.remaining_failures -= 1
            raise RuntimeError("store flap")
        self.inner.mark_succeeded(key, result)


def test_mark_succeeded_retries_and_recovers():
    store = _FlakyPersist(MemoryStore(), fail_n=3)
    guard = Guard(store=store, persist_retry_attempts=5, persist_retry_initial_delay=0.001)

    result = guard.run(
        action_type="book_flight", resource="x",
        business_params={"passenger": "Ada", "from": "LHR", "to": "JFK", "date": "2027-01-15"},
        fn=lambda: {"ok": True},
    )
    assert result == {"ok": True}
    assert store.remaining_failures == 0, "expected retries to consume all failures"


def test_mark_succeeded_raises_when_all_retries_exhausted():
    store = _FlakyPersist(MemoryStore(), fail_n=100)
    guard = Guard(store=store, persist_retry_attempts=3, persist_retry_initial_delay=0.001)

    with pytest.raises(StorePersistError, match="Manual reconciliation needed"):
        guard.run(
            action_type="book_flight", resource="x",
            business_params={"passenger": "Ada", "from": "LHR", "to": "JFK", "date": "2027-01-15"},
            fn=lambda: {"ok": True},
        )


def test_persist_failure_is_catchable_as_both_typed_and_runtime_error():
    """Old code catching RuntimeError keeps working after the error got a type."""
    params = {"passenger": "Ada", "from": "LHR", "to": "JFK", "date": "2027-01-15"}

    for expected in (StorePersistError, RuntimeError, StoreError, AgentGuardError):
        store = _FlakyPersist(MemoryStore(), fail_n=100)
        guard = Guard(store=store, persist_retry_attempts=2,
                      persist_retry_initial_delay=0.001)
        with pytest.raises(expected):
            guard.run(action_type="book_flight", resource="x",
                      business_params=params, fn=lambda: {"ok": 1})
