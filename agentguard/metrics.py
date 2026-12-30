"""Prometheus-style metrics + structured logging.

Zero deps. Exposes a text/plain Prometheus-compatible page via `render()`,
and a structured-log hook that emits one JSON line per event.

Wire up:
    from agentguard.metrics import Metrics, metrics_audit_hook
    m = Metrics()
    guard = Guard(audit_hook=metrics_audit_hook(m))
    # ... later, expose m.render() on a /metrics HTTP endpoint
"""
from __future__ import annotations

import json
import sys
import threading
import time
from collections import defaultdict
from collections.abc import Callable, Mapping
from typing import Any, TextIO


class Metrics:
    """Counters + histogram (fixed buckets, in microseconds)."""

    _LATENCY_BUCKETS_US = (10, 50, 100, 250, 500, 1_000, 5_000, 25_000, 100_000, float("inf"))

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.executed: defaultdict[str, int] = defaultdict(int)
        self.replayed: defaultdict[str, int] = defaultdict(int)
        self.failed: defaultdict[str, int] = defaultdict(int)
        self.persist_failed: defaultdict[str, int] = defaultdict(int)
        self.false_blocks: int = 0
        self._latency_sum_us: float = 0.0
        self._latency_count: int = 0
        self._latency_bucket_counts: list[int] = [0] * len(self._LATENCY_BUCKETS_US)

    def record_latency_us(self, us: float) -> None:
        with self._lock:
            self._latency_sum_us += us
            self._latency_count += 1
            for i, b in enumerate(self._LATENCY_BUCKETS_US):
                if us <= b:
                    self._latency_bucket_counts[i] += 1
                    break

    def inc_executed(self, action_type: str) -> None:
        with self._lock: self.executed[action_type] += 1

    def inc_replayed(self, action_type: str) -> None:
        with self._lock: self.replayed[action_type] += 1

    def inc_failed(self, action_type: str) -> None:
        with self._lock: self.failed[action_type] += 1

    def inc_persist_failed(self, action_type: str) -> None:
        with self._lock: self.persist_failed[action_type] += 1

    @staticmethod
    def _esc(value: str) -> str:
        # action_type is tool/LLM-derived and this is served on a public /metrics
        # endpoint; unescaped it forges arbitrary series and breaks the scraper.
        return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")

    def render(self) -> str:
        """Text/plain Prometheus exposition format."""
        lines: list[str] = []
        with self._lock:
            lines.append("# HELP agentguard_executed_total Actions executed exactly once.")
            lines.append("# TYPE agentguard_executed_total counter")
            for a, n in self.executed.items():
                lines.append(f'agentguard_executed_total{{action_type="{self._esc(a)}"}} {n}')

            lines.append("# HELP agentguard_replayed_total Duplicate attempts returned from cache.")
            lines.append("# TYPE agentguard_replayed_total counter")
            for a, n in self.replayed.items():
                lines.append(f'agentguard_replayed_total{{action_type="{self._esc(a)}"}} {n}')

            lines.append("# HELP agentguard_failed_total fn() raised.")
            lines.append("# TYPE agentguard_failed_total counter")
            for a, n in self.failed.items():
                lines.append(f'agentguard_failed_total{{action_type="{self._esc(a)}"}} {n}')

            lines.append("# HELP agentguard_persist_failed_total mark_succeeded exhausted retries.")
            lines.append("# TYPE agentguard_persist_failed_total counter")
            for a, n in self.persist_failed.items():
                lines.append(f'agentguard_persist_failed_total{{action_type="{self._esc(a)}"}} {n}')

            lines.append("# HELP agentguard_latency_microseconds Guard.run added latency.")
            lines.append("# TYPE agentguard_latency_microseconds histogram")
            cum = 0
            for b, c in zip(self._LATENCY_BUCKETS_US, self._latency_bucket_counts):
                cum += c
                b_str = "+Inf" if b == float("inf") else str(b)
                lines.append(f'agentguard_latency_microseconds_bucket{{le="{b_str}"}} {cum}')
            lines.append(f"agentguard_latency_microseconds_sum {self._latency_sum_us}")
            lines.append(f"agentguard_latency_microseconds_count {self._latency_count}")
        return "\n".join(lines) + "\n"


def metrics_audit_hook(m: Metrics) -> Callable[[str, Mapping[str, Any]], None]:
    """Audit-hook adapter: route Guard events into a Metrics collector."""
    def _hook(event: str, payload: Mapping[str, Any]) -> None:
        action = str(payload.get("action_type", "unknown"))
        if event == "executed":       m.inc_executed(action)
        elif event == "replay":       m.inc_replayed(action)
        elif event == "failed":       m.inc_failed(action)
        elif event == "persist_failed": m.inc_persist_failed(action)
    return _hook


def structured_log_hook(
    stream: TextIO | None = None,
    level: str = "info",
) -> Callable[[str, Mapping[str, Any]], None]:
    """Audit-hook adapter: one JSON object per line, Grafana-Loki friendly."""
    out = stream if stream is not None else sys.stderr
    def _hook(event: str, payload: Mapping[str, Any]) -> None:
        line = json.dumps({
            "ts": payload.get("ts", time.time()),
            "level": level,
            "logger": "agentguard",
            "event": event,
            **{k: v for k, v in payload.items() if k != "ts"},
        }, default=str)
        print(line, file=out, flush=True)
    return _hook
