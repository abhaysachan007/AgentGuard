"""Audit-export hook: Valiron can ingest the JSONL stream."""
from __future__ import annotations

import json
from pathlib import Path

from agentguard import Guard, JSONLSink, MemorySink
from agentguard.stores.memory import MemoryStore


def test_memory_sink_captures_execute_and_replay():
    sink = MemorySink()
    guard = Guard(store=MemoryStore(), audit_hook=sink)
    params = {"passenger": "Ada", "from": "LHR", "to": "JFK", "date": "2027-01-15"}

    guard.run(action_type="book_flight", resource="x", business_params=params,
              actor_id="agent-a", fn=lambda: {"id": 1})
    guard.run(action_type="book_flight", resource="x", business_params=params,
              actor_id="agent-b", fn=lambda: {"id": 2})

    events = [e for e, _ in sink.events]
    assert events == ["executed", "replay"], f"unexpected audit stream: {events}"


def test_jsonl_sink_writes_valid_lines(tmp_path: Path):
    log_path = tmp_path / "audit.jsonl"
    sink = JSONLSink(log_path)
    guard = Guard(store=MemoryStore(), audit_hook=sink)

    guard.run(action_type="charge_card", resource="stripe",
              business_params={"recipient": "acme", "amount": 10, "currency": "USD"},
              actor_id="a", fn=lambda: {"id": "ch_1"})

    lines = log_path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1
    row = json.loads(lines[0])
    assert row["event"] == "executed"
    assert row["action_type"] == "charge_card"
    assert row["actor_id"] == "a"
    assert "ts" in row


def test_audit_hook_failures_do_not_break_main_path():
    def broken_hook(event, payload):
        raise RuntimeError("downstream pipeline down")

    guard = Guard(store=MemoryStore(), audit_hook=broken_hook)
    # Must not raise despite broken audit hook.
    r = guard.run(action_type="book_flight", resource="x",
                  business_params={"passenger": "Ada", "from": "LHR", "to": "JFK", "date": "2027-01-15"},
                  fn=lambda: {"ok": True})
    assert r == {"ok": True}
