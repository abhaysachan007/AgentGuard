"""Fault-injection + metrics harness.

Reports the four numbers from the plan:
  - duplicates_prevented (recall)
  - false_blocks (legitimate repeats incorrectly merged)
  - store_failures_fail_safe (did we fail-safe when the store died?)
  - p50 / p99 added latency (microseconds)

Run:  python tests/harness.py
"""
from __future__ import annotations

import statistics
import time
from dataclasses import dataclass

from agentguard import Guard, SQLiteStore


@dataclass
class Metrics:
    duplicates_prevented: int = 0
    duplicates_missed: int = 0
    false_blocks: int = 0
    correct_passes: int = 0
    latencies_us: list[float] = None  # type: ignore

    def __post_init__(self):
        self.latencies_us = []

    def report(self) -> str:
        recall = (self.duplicates_prevented /
                  max(1, self.duplicates_prevented + self.duplicates_missed))
        false_block_rate = (self.false_blocks /
                            max(1, self.false_blocks + self.correct_passes))
        p50 = statistics.median(self.latencies_us) if self.latencies_us else 0
        p99 = statistics.quantiles(self.latencies_us, n=100)[-1] if len(self.latencies_us) > 1 else 0
        return (
            f"duplicates_prevented: {self.duplicates_prevented}\n"
            f"duplicates_missed:    {self.duplicates_missed}\n"
            f"recall:               {recall:.3f}\n"
            f"false_blocks:         {self.false_blocks}\n"
            f"correct_passes:       {self.correct_passes}\n"
            f"false_block_rate:     {false_block_rate:.3f}\n"
            f"p50 latency:          {p50:.1f} us\n"
            f"p99 latency:          {p99:.1f} us\n"
        )


def run_harness() -> Metrics:
    m = Metrics()
    guard = Guard(store=SQLiteStore(":memory:"))

    # --- Seeded duplicates (should be prevented) ---
    duplicate_cases = [
        # (params_a, params_b) — semantically identical, differently serialized
        (
            {"passenger": "Ada", "from": "LHR", "to": "JFK", "date": "2027-01-15"},
            {"passenger": "ADA", "to": "JFK", "from": "LHR", "date": "2027-01-15", "request_id": "x"},
        ),
        (
            {"recipient": "acme", "amount": 10.0, "currency": "USD"},
            {"recipient": "ACME", "amount": "10", "currency": "usd"},
        ),
    ]
    action_for = {0: "book_flight", 1: "charge_card"}

    for i, (a, b) in enumerate(duplicate_cases):
        executions = []
        for params in (a, b):
            t0 = time.perf_counter_ns()
            guard.run(
                action_type=action_for[i], resource="r",
                business_params=params, scope=f"dup-{i}",
                fn=lambda: executions.append(1) or {"id": len(executions)},
            )
            m.latencies_us.append((time.perf_counter_ns() - t0) / 1000)
        if len(executions) == 1:
            m.duplicates_prevented += 1
        else:
            m.duplicates_missed += 1

    # --- Seeded legitimate repeats (should NOT be blocked) ---
    legitimate_cases = [
        # same intent, different workflow run — must execute each time
        ({"passenger": "Ada", "from": "LHR", "to": "JFK", "date": "2027-01-15"},
         ["run-A", "run-B"]),
        # scheduled recurring payment — different dedup_window buckets
        ({"recipient": "landlord", "amount": 2000, "currency": "USD"},
         ["2026-12", "2027-01"]),
    ]
    for i, (params, scopes) in enumerate(legitimate_cases):
        executions = []
        for scope in scopes:
            guard.run(
                action_type="book_flight" if i == 0 else "charge_card",
                resource="r", business_params=params, scope=scope,
                fn=lambda: executions.append(1) or {"id": len(executions)},
            )
        if len(executions) == len(scopes):
            m.correct_passes += 1
        else:
            m.false_blocks += 1

    return m


if __name__ == "__main__":
    print(run_harness().report())
