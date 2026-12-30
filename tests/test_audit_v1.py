"""Audit v1: versioned schema + hash chain that detects any edit."""
from __future__ import annotations

import json

from agentguard import Guard
from agentguard.audit_v1 import (
    SCHEMA_VERSION,
    HashChainSink,
    digest_result,
    read_entries,
    verify_chain,
)
from agentguard.stores.memory import MemoryStore


def _sink(tmp_path):
    return HashChainSink(tmp_path / "trail.jsonl")


def test_chain_verifies_after_normal_writes(tmp_path):
    s = _sink(tmp_path)
    for i in range(5):
        s.append("executed", {"action_type": "charge_card", "key": f"k{i}"})
    r = verify_chain(s.path)
    assert r.ok and r.entries == 5


def test_edited_entry_breaks_the_chain(tmp_path):
    s = _sink(tmp_path)
    for i in range(4):
        s.append("executed", {"action_type": "charge_card", "key": f"k{i}"})

    lines = s.path.read_text(encoding="utf-8").strip().split("\n")
    tampered = json.loads(lines[2])
    tampered["action_type"] = "send_email"
    lines[2] = json.dumps(tampered, sort_keys=True, separators=(",", ":"))
    s.path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    r = verify_chain(s.path)
    assert not r.ok and r.broken_at == 2
    assert "edited" in r.reason


def test_deleted_entry_breaks_the_chain(tmp_path):
    s = _sink(tmp_path)
    for i in range(4):
        s.append("executed", {"action_type": "x", "key": f"k{i}"})
    lines = s.path.read_text(encoding="utf-8").strip().split("\n")
    del lines[1]
    s.path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    r = verify_chain(s.path)
    assert not r.ok and r.broken_at == 2


def test_sink_resumes_chain_across_restart(tmp_path):
    p = tmp_path / "trail.jsonl"
    HashChainSink(p).append("executed", {"action_type": "a", "key": "k0"})
    HashChainSink(p).append("executed", {"action_type": "a", "key": "k1"})
    r = verify_chain(p)
    assert r.ok and r.entries == 2


def test_every_entry_carries_schema_version(tmp_path):
    s = _sink(tmp_path)
    s.append("executed", {"action_type": "a", "key": "k"})
    for e in read_entries(s.path):
        assert e["schema"] == SCHEMA_VERSION


def test_result_is_digested_not_stored(tmp_path):
    s = _sink(tmp_path)
    s.append("executed", {"action_type": "charge_card", "key": "k",
                           "result_digest": digest_result({"card": "4242424242424242"})})
    blob = s.path.read_text(encoding="utf-8")
    assert "4242424242424242" not in blob, "trails must not leak payloads"


def test_wires_into_guard_as_audit_hook(tmp_path):
    s = _sink(tmp_path)
    guard = Guard(store=MemoryStore(), audit_hook=s.as_audit_hook())
    p = {"passenger": "Ada", "from": "LHR", "to": "JFK", "date": "2027-01-15"}
    guard.run(action_type="book_flight", resource="x", business_params=p, fn=lambda: {"id": 1})
    guard.run(action_type="book_flight", resource="x", business_params=p, fn=lambda: {"id": 2})
    events = [e["event"] for e in read_entries(s.path)]
    assert events == ["executed", "replay"]
    assert verify_chain(s.path).ok


def test_tail_truncation_is_detected(tmp_path):
    """Removing entries from the END leaves a valid prefix — the anchor catches it."""
    s = _sink(tmp_path)
    for i in range(5):
        s.append("executed", {"action_type": "x", "key": f"k{i}"})
    assert verify_chain(s.path).ok

    lines = s.path.read_text(encoding="utf-8").strip().split("\n")
    s.path.write_text("\n".join(lines[:3]) + "\n", encoding="utf-8")

    r = verify_chain(s.path)
    assert not r.ok
    assert "removed from the end" in r.reason


def test_anchor_tracks_appends_across_restart(tmp_path):
    p = tmp_path / "trail.jsonl"
    HashChainSink(p).append("executed", {"action_type": "a", "key": "k0"})
    HashChainSink(p).append("executed", {"action_type": "a", "key": "k1"})
    r = verify_chain(p)
    assert r.ok and r.entries == 2
