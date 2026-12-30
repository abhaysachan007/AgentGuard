"""Throughput under concurrency per backend. Writes benchmarks/results.json."""
from __future__ import annotations

import json
import os
import statistics
import threading
import time
from pathlib import Path

from agentguard import Guard, SQLiteStore
from agentguard.stores.memory import MemoryStore


def _run_backend(label, make_store, n=1000, workers=8):
    store = make_store()
    guard = Guard(store=store)
    latencies = []
    lock = threading.Lock()
    base = {"passenger": "Ada", "from": "LHR", "to": "JFK", "date": "2027-01-15"}
    start = time.perf_counter()

    def worker(start_i, end_i):
        for i in range(start_i, end_i):
            t0 = time.perf_counter_ns()
            guard.run(action_type="book_flight", resource="x",
                      business_params=base, scope=f"run-{i}",
                      fn=lambda i=i: {"id": f"BK-{i}"})
            dt = (time.perf_counter_ns() - t0) / 1000
            with lock:
                latencies.append(dt)

    per = n // workers
    threads = [threading.Thread(target=worker, args=(i*per, (i+1)*per))
               for i in range(workers)]
    for t in threads: t.start()
    for t in threads: t.join()
    wall = time.perf_counter() - start

    latencies.sort()
    return {
        "backend": label,
        "n": n,
        "workers": workers,
        "wall_seconds": round(wall, 4),
        "throughput_rps": round(n / wall, 1),
        "p50_us": round(statistics.median(latencies), 1),
        "p99_us": round(latencies[int(0.99 * len(latencies))], 1),
        "p999_us": round(latencies[int(0.999 * len(latencies))], 1),
    }


def main():
    results = []
    results.append(_run_backend("MemoryStore", MemoryStore))
    results.append(_run_backend("SQLiteStore(:memory:)", lambda: SQLiteStore(":memory:")))
    disk = SQLiteStore("bench_throughput.db")
    results.append(_run_backend("SQLiteStore(disk)", lambda: disk))
    disk.close()
    try:
        os.remove("bench_throughput.db")
    except OSError:
        pass
    out = Path(__file__).parent / "results.json"
    out.write_text(json.dumps({"schema": 1, "results": results}, indent=2))
    print(out)
    for r in results:
        print(f"  {r['backend']:30s} rps={r['throughput_rps']:>8.1f}  p50={r['p50_us']:>6.1f}us  p99={r['p99_us']:>7.1f}us")


if __name__ == "__main__":
    main()
