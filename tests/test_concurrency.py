"""Concurrency: two threads, one must execute, the other must replay."""
from __future__ import annotations

import threading
import time

from agentguard import Guard, SQLiteStore


def test_concurrent_callers_one_execution():
    executions = []
    lock = threading.Lock()

    def slow_book():
        time.sleep(0.1)
        with lock:
            executions.append(1)
        return {"booking_id": f"BK-{len(executions):04d}"}

    guard = Guard(store=SQLiteStore(":memory:"))
    params = {"passenger": "Ada", "from": "LHR", "to": "JFK", "date": "2027-01-15"}
    results: list = []

    def _call():
        r = guard.run(
            action_type="book_flight", resource="airline.book",
            business_params=params, fn=slow_book,
        )
        results.append(r)

    threads = [threading.Thread(target=_call) for _ in range(5)]
    for t in threads: t.start()
    for t in threads: t.join()

    assert len(executions) == 1, f"Expected 1 real execution, got {len(executions)}"
    assert all(r == results[0] for r in results), "All callers must see the same result"
