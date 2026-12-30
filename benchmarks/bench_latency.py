"""Latency benchmarks. Prints p50/p99 added latency for each backend."""
from __future__ import annotations

import os
import statistics
import time

from agentguard import Guard, SQLiteStore
from agentguard.stores.memory import MemoryStore


def _bench(store, label: str, n: int = 1000) -> None:
    guard = Guard(store=store)
    latencies = []
    base_params = {"passenger": "Ada", "from": "LHR", "to": "JFK", "date": "2027-01-15"}
    for i in range(n):
        params = {**base_params, "scope": f"run-{i}"}
        t0 = time.perf_counter_ns()
        guard.run(
            action_type="book_flight", resource="airline",
            business_params=params, scope=f"run-{i}",
            fn=lambda: {"id": f"BK-{i}"},
        )
        latencies.append((time.perf_counter_ns() - t0) / 1000)

    p50 = statistics.median(latencies)
    p99 = statistics.quantiles(latencies, n=100)[-1]
    p999 = sorted(latencies)[int(0.999 * n)]
    print(f"{label:16s}  p50={p50:7.1f}us  p99={p99:7.1f}us  p99.9={p999:7.1f}us  (n={n})")


if __name__ == "__main__":
    print("AgentGuard added-latency benchmark (first-write, no duplicate hits)")
    print()
    _bench(MemoryStore(), "MemoryStore")
    _bench(SQLiteStore(":memory:"), "SQLiteStore(:memory:)")
    disk_store = SQLiteStore("bench.db")
    _bench(disk_store, "SQLiteStore(disk)")
    disk_store.close()
    os.remove("bench.db")
