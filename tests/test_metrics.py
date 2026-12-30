"""Prometheus metrics + structured log hooks."""
from __future__ import annotations

import io
import json

from agentguard import Guard
from agentguard.metrics import Metrics, metrics_audit_hook, structured_log_hook
from agentguard.stores.memory import MemoryStore


def test_metrics_counters_rise():
    m = Metrics()
    guard = Guard(store=MemoryStore(), audit_hook=metrics_audit_hook(m))
    params = {"passenger": "Ada", "from": "LHR", "to": "JFK", "date": "2027-01-15"}

    guard.run(action_type="book_flight", resource="x", business_params=params,
              fn=lambda: {"id": 1})
    guard.run(action_type="book_flight", resource="x", business_params=params,
              fn=lambda: {"id": 2})

    assert m.executed["book_flight"] == 1
    assert m.replayed["book_flight"] == 1


def test_prometheus_render_contains_expected_lines():
    m = Metrics()
    m.inc_executed("book_flight")
    m.inc_replayed("book_flight")
    m.record_latency_us(42.0)

    rendered = m.render()
    assert "agentguard_executed_total" in rendered
    assert 'agentguard_executed_total{action_type="book_flight"} 1' in rendered
    assert "agentguard_latency_microseconds_bucket" in rendered
    assert "agentguard_latency_microseconds_count 1" in rendered


def test_structured_log_emits_json_line():
    buf = io.StringIO()
    hook = structured_log_hook(stream=buf)
    guard = Guard(store=MemoryStore(), audit_hook=hook)

    guard.run(action_type="charge_card", resource="stripe",
              business_params={"recipient": "acme", "amount": 10, "currency": "USD"},
              actor_id="a", fn=lambda: {"id": "ch_1"})

    lines = [l for l in buf.getvalue().strip().splitlines() if l]
    assert len(lines) == 1
    row = json.loads(lines[0])
    assert row["event"] == "executed"
    assert row["action_type"] == "charge_card"
    assert row["level"] == "info"


def test_prometheus_render_escapes_hostile_action_type():
    # action_type is tool/LLM-derived and /metrics is public; an unescaped
    # value forges extra series and breaks the scraper's parse.
    m = Metrics()
    m.inc_executed('x"} 999\nagentguard_executed_total{action_type="forged')
    out = m.render()
    assert "forged" in out
    lines = [ln for ln in out.splitlines()
             if ln.startswith("agentguard_executed_total{")]
    assert len(lines) == 1, f"label injection produced extra series: {lines}"
    assert "\\n" in lines[0] and '\\"' in lines[0]
