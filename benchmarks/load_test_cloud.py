"""Concurrent load generator against a locally-started AgentGuard Cloud service.

Measures this machine only: a stdlib http.server over loopback with a SQLite
store. The numbers say nothing about a hosted deployment. Run:

    PYTHONPATH=. python benchmarks/load_test_cloud.py --agents 32 --actions 20
"""
from __future__ import annotations

import argparse
import statistics
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from agentguard.cloud.remote_store import RemoteStore
from agentguard.cloud.service import CloudService, make_server
from agentguard.errors import StoreError
from agentguard.guard import Guard

API_KEY = "load-test-key"


def _worker(
    base_url: str,
    keys: list[str],
    executions: list[str],
    latencies: list[float],
    errors: list[str],
    lock: threading.Lock,
) -> None:
    guard = Guard(store=RemoteStore(base_url, API_KEY), in_flight_wait_seconds=60.0)
    for key in keys:
        started = time.perf_counter()
        try:
            guard.run(
                action_type="charge_card",
                resource="stripe",
                # charge_card canonicalizes to recipient/amount/currency, so the
                # distinct action must vary one of those, not an ignored field.
                business_params={"recipient": key, "amount": 100, "currency": "USD"},
                fn=lambda key=key: _execute(key, executions, lock),
            )
        except (StoreError, RuntimeError, TimeoutError) as exc:
            with lock:
                errors.append(repr(exc))
        finally:
            with lock:
                latencies.append((time.perf_counter() - started) * 1000.0)


def _execute(key: str, executions: list[str], lock: threading.Lock) -> dict[str, str]:
    with lock:
        executions.append(key)
    return {"charge": key}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--agents", type=int, default=16, help="Concurrent agent threads.")
    parser.add_argument("--actions", type=int, default=25, help="Distinct actions per agent.")
    parser.add_argument(
        "--duplicates", type=int, default=3, help="Retries of each action across the fleet."
    )
    args = parser.parse_args()

    service = CloudService(rate_per_second=0.0)
    service.register_tenant("loadtest", API_KEY)
    httpd = make_server(service, port=0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base_url = f"http://127.0.0.1:{httpd.server_port}"

    distinct = [f"inv-{i}" for i in range(args.actions)]
    executions: list[str] = []
    latencies: list[float] = []
    errors: list[str] = []
    lock = threading.Lock()

    started = time.perf_counter()
    try:
        with ThreadPoolExecutor(max_workers=args.agents) as pool:
            futures = [
                pool.submit(_worker, base_url, distinct, executions, latencies, errors, lock)
                for _ in range(args.agents * args.duplicates)
            ]
            for future in futures:
                future.result()
    finally:
        httpd.shutdown()
    elapsed = time.perf_counter() - started

    requests = len(latencies)
    ordered = sorted(latencies)
    print("host            : loopback, stdlib http.server + SQLiteStore (this machine only)")
    print(f"agents          : {args.agents * args.duplicates} threads")
    print(f"guarded calls   : {requests} over {elapsed:.2f}s")
    print(f"throughput      : {requests / elapsed:.1f} guarded calls/s")
    if ordered:
        print(f"latency p50     : {statistics.median(ordered):.2f} ms")
        print(f"latency p95     : {ordered[int(len(ordered) * 0.95) - 1]:.2f} ms")
        print(f"latency max     : {ordered[-1]:.2f} ms")
    print(f"distinct actions: {len(distinct)}")
    print(f"executions      : {len(executions)} (unique {len(set(executions))})")
    print(f"errors          : {len(errors)}")
    for message in sorted(set(errors))[:5]:
        print(f"  - {message}")

    duplicates = len(executions) - len(set(executions))
    print(f"double-executed : {duplicates}")
    if duplicates or len(set(executions)) != len(distinct):
        raise SystemExit("FAIL: execute-once was violated under load")
    print("execute-once    : held")


if __name__ == "__main__":
    main()
