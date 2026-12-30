"""Retention and residency. A purge must be explicit, bounded, and logged."""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import pytest

from agentguard.audit_v1 import HashChainSink, verify_chain
from agentguard.enterprise.errors import DataResidencyError, RetentionError
from agentguard.enterprise.retention import (
    PURGE_EVENT,
    DictPurgeableStore,
    ResidencyIndex,
    ResidencyReader,
    RetentionPolicy,
    checkpoint_path,
    purge_audit,
    purge_dedup,
    verify_chain_with_purges,
)
from agentguard.store import Record, Status

DAY = 86400.0
NOW = 1_700_000_000.0


class _Recorder:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict[str, Any]]] = []

    def __call__(self, event: str, payload: Any) -> None:
        self.events.append((event, dict(payload)))


def rec(key: str, *, age_days: float, status: Status = Status.SUCCEEDED) -> Record:
    ts = NOW - age_days * DAY
    return Record(key=key, status=status, result={"ok": key}, created_at=ts, updated_at=ts)


# --- policy -------------------------------------------------------------------


@pytest.mark.parametrize("dedup,audit", [(0, 30), (30, 0), (-1, 30), (30, -1)])
def test_non_positive_windows_are_rejected(dedup: float, audit: float) -> None:
    with pytest.raises(RetentionError):
        RetentionPolicy(dedup_days=dedup, audit_days=audit)


# --- dedup purge ---------------------------------------------------------------


def test_purge_removes_only_records_past_the_window() -> None:
    store = DictPurgeableStore([
        rec("old-1", age_days=40),
        rec("old-2", age_days=31),
        rec("edge", age_days=29.9),
        rec("fresh", age_days=1),
    ])
    log = _Recorder()
    report = purge_dedup(store, RetentionPolicy(30, 30), log=log, now=lambda: NOW)
    assert report.purged == 2
    assert report.retained == 2
    assert store.get("old-1") is None
    assert store.get("old-2") is None
    assert store.get("edge") is not None
    assert store.get("fresh") is not None


def test_purge_never_touches_in_flight_records() -> None:
    store = DictPurgeableStore([
        rec("stuck", age_days=99, status=Status.IN_FLIGHT),
        rec("done", age_days=99),
    ])
    report = purge_dedup(store, RetentionPolicy(30, 30), log=_Recorder(), now=lambda: NOW)
    assert report.skipped_in_flight == 1
    assert report.purged == 1
    assert store.get("stuck") is not None


def test_purge_is_logged_with_its_counts() -> None:
    store = DictPurgeableStore([rec("old", age_days=90)])
    log = _Recorder()
    purge_dedup(store, RetentionPolicy(30, 30), log=log, now=lambda: NOW)
    assert len(log.events) == 1
    event, payload = log.events[0]
    assert event == PURGE_EVENT
    assert payload["scope"] == "dedup"
    assert payload["purged"] == 1
    assert payload["cutoff"] == NOW - 30 * DAY


def test_purge_with_nothing_to_remove_still_logs() -> None:
    store = DictPurgeableStore([rec("fresh", age_days=1)])
    log = _Recorder()
    report = purge_dedup(store, RetentionPolicy(30, 30), log=log, now=lambda: NOW)
    assert report.purged == 0
    assert len(log.events) == 1


def test_purge_drops_the_region_tag_with_the_record() -> None:
    store = DictPurgeableStore([rec("old", age_days=90)])
    index = ResidencyIndex({"old": "eu-west-1"})
    purge_dedup(store, RetentionPolicy(30, 30), log=_Recorder(), index=index, now=lambda: NOW)
    assert index.region_of("old") is None


# --- residency ------------------------------------------------------------------


def test_cross_region_read_is_refused() -> None:
    store = DictPurgeableStore([rec("k-eu", age_days=1)])
    index = ResidencyIndex({"k-eu": "eu-west-1"})
    reader = ResidencyReader(store, index, reader_region="us-east-1")
    with pytest.raises(DataResidencyError, match="eu-west-1"):
        reader.get("k-eu")


def test_same_region_read_succeeds() -> None:
    store = DictPurgeableStore([rec("k-eu", age_days=1)])
    index = ResidencyIndex({"k-eu": "eu-west-1"})
    reader = ResidencyReader(store, index, reader_region="eu-west-1")
    got = reader.get("k-eu")
    assert got is not None
    assert got.key == "k-eu"


def test_untagged_record_is_refused_to_every_reader() -> None:
    store = DictPurgeableStore([rec("k", age_days=1)])
    index = ResidencyIndex()
    for region in ("eu-west-1", "us-east-1", "ap-south-1"):
        with pytest.raises(DataResidencyError, match="no region tag"):
            ResidencyReader(store, index, reader_region=region).get("k")


def test_refusal_raises_rather_than_returning_none() -> None:
    """None from a store read means 'no record, go execute'. A refusal must not look like that."""
    store = DictPurgeableStore([rec("k", age_days=1)])
    reader = ResidencyReader(store, ResidencyIndex({"k": "eu"}), reader_region="us")
    with pytest.raises(DataResidencyError):
        reader.get("k")


def test_reader_without_a_region_is_rejected_at_construction() -> None:
    with pytest.raises(DataResidencyError):
        ResidencyReader(DictPurgeableStore(), ResidencyIndex(), reader_region="")


def test_tagging_with_an_empty_region_is_rejected() -> None:
    with pytest.raises(DataResidencyError):
        ResidencyIndex().tag("k", "")


def test_keys_outside_a_region_are_listed() -> None:
    index = ResidencyIndex({"a": "eu", "b": "us", "c": "eu"})
    assert index.keys_outside("eu") == frozenset({"b"})
    assert len(index) == 3


# --- audit purge ------------------------------------------------------------------


def _trail(tmp_path: Path, ages_days: list[float]) -> tuple[Path, HashChainSink]:
    path = tmp_path / "audit.jsonl"
    sink = HashChainSink(path)
    for i, age in enumerate(ages_days):
        sink.append("executed", {"ts": NOW - age * DAY, "action_type": "charge_card",
                                 "key": f"k{i}"})
    return path, sink


def test_audit_purge_removes_only_entries_past_the_window(tmp_path: Path) -> None:
    path, sink = _trail(tmp_path, [400, 200, 10, 1])
    report = purge_audit(path, RetentionPolicy(30, 90), log=sink.as_audit_hook(),
                         now=lambda: NOW)
    assert report.purged == 2
    kept = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert [e["key"] for e in kept if e["event"] == "executed"] == ["k2", "k3"]


def test_audit_purge_writes_a_checkpoint_over_the_gap(tmp_path: Path) -> None:
    path, sink = _trail(tmp_path, [400, 200, 1])
    purge_audit(path, RetentionPolicy(30, 90), log=sink.as_audit_hook(), now=lambda: NOW)
    cp = json.loads(checkpoint_path(path).read_text(encoding="utf-8"))
    assert cp["purged_through_seq"] == 1
    assert cp["first_retained_seq"] == 2
    assert len(cp["first_retained_prev_hash"]) == 64


def test_audit_purge_is_logged_into_the_trail_it_shortens(tmp_path: Path) -> None:
    path, sink = _trail(tmp_path, [400, 1])
    purge_audit(path, RetentionPolicy(30, 90), log=sink.as_audit_hook(), now=lambda: NOW)
    events = [json.loads(line)["event"] for line in path.read_text(encoding="utf-8").splitlines()]
    assert PURGE_EVENT in events


def test_chain_verifies_from_the_checkpoint_after_a_purge(tmp_path: Path) -> None:
    path, sink = _trail(tmp_path, [400, 200, 10, 1])
    purge_audit(path, RetentionPolicy(30, 90), log=sink.as_audit_hook(), now=lambda: NOW)
    report = verify_chain_with_purges(path)
    assert report.ok, str(report)
    assert report.purged_through_seq == 1


def test_stock_verifier_reports_a_purged_trail_as_broken(tmp_path: Path) -> None:
    """A purge is visible to the stock verifier by design; deletion is never silent."""
    path, sink = _trail(tmp_path, [400, 1])
    purge_audit(path, RetentionPolicy(30, 90), log=sink.as_audit_hook(), now=lambda: NOW)
    assert verify_chain(path).ok is False


def test_retention_verifier_catches_an_edit_after_a_purge(tmp_path: Path) -> None:
    path, sink = _trail(tmp_path, [400, 10, 1])
    purge_audit(path, RetentionPolicy(30, 90), log=sink.as_audit_hook(), now=lambda: NOW)
    lines = path.read_text(encoding="utf-8").splitlines()
    tampered = json.loads(lines[0])
    tampered["action_type"] = "refund"
    lines[0] = json.dumps(tampered, sort_keys=True, separators=(",", ":"))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    report = verify_chain_with_purges(path)
    assert report.ok is False
    assert "entry_hash" in report.reason


def test_retention_verifier_catches_removal_after_the_checkpoint(tmp_path: Path) -> None:
    path, sink = _trail(tmp_path, [400, 10, 5, 1])
    purge_audit(path, RetentionPolicy(30, 90), log=sink.as_audit_hook(), now=lambda: NOW)
    lines = path.read_text(encoding="utf-8").splitlines()
    path.write_text("\n".join(lines[1:]) + "\n", encoding="utf-8")
    assert verify_chain_with_purges(path).ok is False


def test_unpurged_trail_verifies_under_both_verifiers(tmp_path: Path) -> None:
    path, _ = _trail(tmp_path, [10, 5, 1])
    assert verify_chain(path).ok is True
    assert verify_chain_with_purges(path).ok is True


def test_purge_of_a_trail_with_nothing_old_changes_nothing(tmp_path: Path) -> None:
    path, sink = _trail(tmp_path, [10, 1])
    before = path.read_text(encoding="utf-8")
    report = purge_audit(path, RetentionPolicy(30, 90), log=sink.as_audit_hook(),
                         now=lambda: NOW)
    assert report.purged == 0
    assert path.read_text(encoding="utf-8").startswith(before)
    assert not checkpoint_path(path).exists()


def test_purge_refuses_a_missing_trail(tmp_path: Path) -> None:
    with pytest.raises(RetentionError, match="does not exist"):
        purge_audit(tmp_path / "nope.jsonl", RetentionPolicy(30, 90), log=_Recorder())


def test_purge_refuses_to_empty_the_trail(tmp_path: Path) -> None:
    path = tmp_path / "audit.jsonl"
    sink = HashChainSink(path)
    sink.append("executed", {"ts": NOW - 400 * DAY, "action_type": "charge_card", "key": "k"})
    with pytest.raises(RetentionError, match="refusing to empty"):
        purge_audit(path, RetentionPolicy(30, 90), log=_Recorder(), now=lambda: NOW)


def test_real_clock_default_does_not_blow_up(tmp_path: Path) -> None:
    path = tmp_path / "audit.jsonl"
    sink = HashChainSink(path)
    sink.append("executed", {"ts": time.time(), "action_type": "charge_card", "key": "k"})
    report = purge_audit(path, RetentionPolicy(30, 90), log=sink.as_audit_hook())
    assert report.purged == 0


def test_out_of_order_timestamps_do_not_punch_a_hole(tmp_path: Path) -> None:
    """A filter would delete entry 2 and leave a gap; a prefix cut keeps the chain whole."""
    path, sink = _trail(tmp_path, [400, 1, 200, 1])
    report = purge_audit(path, RetentionPolicy(30, 90), log=sink.as_audit_hook(),
                         now=lambda: NOW)
    assert report.purged == 1
    verified = verify_chain_with_purges(path)
    assert verified.ok, str(verified)
    seqs = [json.loads(line)["seq"] for line in path.read_text(encoding="utf-8").splitlines()]
    assert seqs == list(range(seqs[0], seqs[0] + len(seqs)))


def test_purge_append_purge_leaves_a_verifiable_chain(tmp_path: Path) -> None:
    path, sink = _trail(tmp_path, [400, 300, 10])
    purge_audit(path, RetentionPolicy(30, 90), log=sink.as_audit_hook(), now=lambda: NOW)
    assert verify_chain_with_purges(path).ok
    sink.append("executed", {"ts": NOW, "action_type": "charge_card", "key": "later"})
    purge_audit(path, RetentionPolicy(30, 90), log=sink.as_audit_hook(), now=lambda: NOW)
    verified = verify_chain_with_purges(path)
    assert verified.ok, str(verified)


def test_second_purge_with_nothing_old_removes_nothing(tmp_path: Path) -> None:
    path, sink = _trail(tmp_path, [400, 10])
    purge_audit(path, RetentionPolicy(30, 90), log=sink.as_audit_hook(), now=lambda: NOW)
    again = purge_audit(path, RetentionPolicy(30, 90), log=sink.as_audit_hook(),
                        now=lambda: NOW)
    assert again.purged == 0
    assert verify_chain_with_purges(path).ok


def test_end_truncation_is_caught_via_the_anchor(tmp_path: Path) -> None:
    """Dropping the last line leaves a self-consistent chain; only the anchor sees it."""
    path, _ = _trail(tmp_path, [10, 5, 1])
    assert verify_chain_with_purges(path).ok
    lines = path.read_text(encoding="utf-8").splitlines()
    path.write_text("\n".join(lines[:-1]) + "\n", encoding="utf-8")
    report = verify_chain_with_purges(path)
    assert report.ok is False
    assert "removed from the end" in report.reason


def test_end_truncation_after_a_purge_is_also_caught(tmp_path: Path) -> None:
    path, sink = _trail(tmp_path, [400, 10, 5, 1])
    purge_audit(path, RetentionPolicy(30, 90), log=sink.as_audit_hook(), now=lambda: NOW)
    assert verify_chain_with_purges(path).ok
    lines = path.read_text(encoding="utf-8").splitlines()
    path.write_text("\n".join(lines[:-1]) + "\n", encoding="utf-8")
    assert verify_chain_with_purges(path).ok is False


def test_unreadable_anchor_is_reported_not_ignored(tmp_path: Path) -> None:
    path, _ = _trail(tmp_path, [1])
    path.with_suffix(path.suffix + ".anchor").write_text("{not json", encoding="utf-8")
    report = verify_chain_with_purges(path)
    assert report.ok is False
    assert "anchor" in report.reason


def test_dedup_purge_logs_before_it_deletes(tmp_path: Path) -> None:
    """A log sink that raises must leave the store untouched."""
    store = DictPurgeableStore([rec("old", age_days=90)])

    def exploding(event: str, payload: Any) -> None:
        raise RuntimeError("log sink is down")

    with pytest.raises(RuntimeError):
        purge_dedup(store, RetentionPolicy(30, 30), log=exploding, now=lambda: NOW)
    assert store.get("old") is not None
