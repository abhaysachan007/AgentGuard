"""Retention windows and data residency. Purges are explicit, logged, and never implicit.

`Store` has no enumerate/delete and `Record` has no region field, and neither may
change (`CONSTRAINTS.md`). So a purge needs a backend that also satisfies
`PurgeableStore`, and regions live in a sidecar `ResidencyIndex` keyed by the
same dedup key.
"""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
import time
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from agentguard.audit_v1 import GENESIS, SCHEMA_VERSION, read_entries
from agentguard.enterprise.errors import DataResidencyError, RetentionError
from agentguard.store import Record, Status

PURGE_EVENT = "retention_purge"

PurgeLog = Callable[[str, Mapping[str, Any]], None]


@dataclass(frozen=True)
class RetentionPolicy:
    """How long each class of data may live. Zero or negative days is rejected, not 'forever'."""

    dedup_days: float
    audit_days: float

    def __post_init__(self) -> None:
        if self.dedup_days <= 0 or self.audit_days <= 0:
            raise RetentionError("retention windows must be positive numbers of days")

    def dedup_cutoff(self, now: float) -> float:
        return now - self.dedup_days * 86400.0

    def audit_cutoff(self, now: float) -> float:
        return now - self.audit_days * 86400.0


@dataclass(frozen=True)
class PurgeReport:
    scope: str
    cutoff: float
    purged: int = 0
    retained: int = 0
    skipped_in_flight: int = 0
    first_retained_seq: int | None = None

    def __str__(self) -> str:
        return (
            f"{self.scope}: purged {self.purged}, retained {self.retained}, "
            f"skipped {self.skipped_in_flight} in-flight (cutoff {self.cutoff})"
        )


class PurgeableStore(Protocol):
    """What a backend must add beyond `Store` before retention can touch it."""

    def iter_records(self) -> Iterable[Record]: ...
    def delete(self, key: str) -> None: ...


class ResidencyIndex:
    """Region tag per dedup key. An untagged key is refused to every reader, not to none."""

    def __init__(self, tags: Mapping[str, str] | None = None) -> None:
        self._tags: dict[str, str] = {k: v for k, v in (tags or {}).items()}

    def tag(self, key: str, region: str) -> None:
        if not region:
            raise DataResidencyError(f"refusing to tag {key!r} with an empty region")
        self._tags[key] = region

    def region_of(self, key: str) -> str | None:
        return self._tags.get(key)

    def forget(self, key: str) -> None:
        self._tags.pop(key, None)

    def keys_outside(self, region: str) -> frozenset[str]:
        return frozenset(k for k, v in self._tags.items() if v != region)

    def __len__(self) -> int:
        return len(self._tags)


class ResidencyReader:
    """Reads a store through a region check. A wrong-region read raises; it never returns None.

    `Store.try_claim` returns None to mean "you won, go execute", so returning
    None for a refused region would read as permission to execute — fail-open by
    the back door. Every refusal here raises.
    """

    def __init__(self, store: Any, index: ResidencyIndex, *, reader_region: str) -> None:
        if not reader_region:
            raise DataResidencyError("reader_region must be set; '' matches nothing")
        self._store = store
        self._index = index
        self._region = reader_region

    def get(self, key: str) -> Record | None:
        self.check(key)
        record: Record | None = self._store.get(key)
        return record

    def check(self, key: str) -> None:
        region = self._index.region_of(key)
        if region is None:
            raise DataResidencyError(
                f"record {key!r} carries no region tag; refusing a residency-blind read"
            )
        if region != self._region:
            raise DataResidencyError(
                f"record {key!r} is resident in {region!r}; reader is in {self._region!r}"
            )


def purge_dedup(
    store: PurgeableStore,
    policy: RetentionPolicy,
    *,
    log: PurgeLog,
    index: ResidencyIndex | None = None,
    now: Callable[[], float] = time.time,
) -> PurgeReport:
    """Delete settled dedup records past the window. In-flight records are never purged.

    Purging an IN_FLIGHT record un-dedups an action that may still be running,
    so a retry would execute it a second time. Those are skipped and counted.
    """
    at = now()
    cutoff = policy.dedup_cutoff(at)
    purged = retained = skipped = 0
    doomed: list[str] = []
    for record in store.iter_records():
        if record.updated_at >= cutoff:
            retained += 1
            continue
        if record.status is Status.IN_FLIGHT:
            skipped += 1
            continue
        doomed.append(record.key)
    # Logged before the first delete: a crash mid-purge must leave a record that
    # a purge was attempted, not a silently shortened store.
    log(PURGE_EVENT, {
        "ts": at, "action_type": PURGE_EVENT, "key": "", "scope": "dedup",
        "cutoff": cutoff, "purged": len(doomed), "retained": retained,
        "skipped_in_flight": skipped,
    })
    for key in doomed:
        store.delete(key)
        if index is not None:
            index.forget(key)
        purged += 1
    return PurgeReport(
        scope="dedup", cutoff=cutoff, purged=purged, retained=retained, skipped_in_flight=skipped
    )


@dataclass(frozen=True)
class PurgeCheckpoint:
    """What a retention-aware verifier needs to accept a truncated head."""

    purged_through_seq: int
    first_retained_seq: int
    first_retained_prev_hash: str
    cutoff: float
    purged: int
    schema: int = SCHEMA_VERSION

    def to_json(self) -> str:
        return json.dumps(
            {
                "schema": self.schema,
                "purged_through_seq": self.purged_through_seq,
                "first_retained_seq": self.first_retained_seq,
                "first_retained_prev_hash": self.first_retained_prev_hash,
                "cutoff": self.cutoff,
                "purged": self.purged,
            },
            sort_keys=True,
        )


def checkpoint_path(path: str | Path) -> Path:
    p = Path(path)
    return p.with_suffix(p.suffix + ".purge")


def purge_audit(
    path: str | Path,
    policy: RetentionPolicy,
    *,
    log: PurgeLog,
    now: Callable[[], float] = time.time,
) -> PurgeReport:
    """Drop audit entries older than the window, leaving a checkpoint over the gap.

    The purge event is appended to the trail BEFORE anything is removed, so the
    record of the deletion is itself inside the chain it shortens. The stock
    `agentguard.audit_v1.verify_chain` will report the result as broken — seq no
    longer starts at 0 and the head's prev_hash is no longer GENESIS. Use
    `verify_chain_with_purges` instead; that is the deliberate trade for being
    able to delete, and it means a purge is never invisible.
    """
    trail = Path(path)
    if not trail.exists():
        raise RetentionError(f"audit trail {trail} does not exist")
    at = now()
    cutoff = policy.audit_cutoff(at)
    purged = _cut_index(list(read_entries(trail)), cutoff)
    # Logged before the trail is shortened, so the record of the deletion lands
    # inside the chain it shortens.
    log(PURGE_EVENT, {
        "ts": at, "action_type": PURGE_EVENT, "key": "", "scope": "audit",
        "cutoff": cutoff, "purged": purged,
    })
    if purged == 0:
        return PurgeReport(scope="audit", cutoff=cutoff, purged=0,
                           retained=len(list(read_entries(trail))))

    # Re-read: the log hook above may have appended to this same file.
    entries = list(read_entries(trail))
    cut = _cut_index(entries, cutoff)
    keep = entries[cut:]
    if not keep:
        raise RetentionError("refusing to empty the audit trail; widen the window")
    first = keep[0]
    checkpoint = PurgeCheckpoint(
        purged_through_seq=int(first["seq"]) - 1,
        first_retained_seq=int(first["seq"]),
        first_retained_prev_hash=str(first["prev_hash"]),
        cutoff=cutoff,
        purged=cut,
    )
    _atomic_write(
        trail,
        "".join(
            json.dumps(e, sort_keys=True, separators=(",", ":"), default=str) + "\n" for e in keep
        ),
    )
    _atomic_write(checkpoint_path(trail), checkpoint.to_json())
    return PurgeReport(
        scope="audit", cutoff=cutoff, purged=cut, retained=len(keep),
        first_retained_seq=checkpoint.first_retained_seq,
    )


def _cut_index(entries: list[dict[str, Any]], cutoff: float) -> int:
    """Index of the first entry to KEEP: a contiguous prefix is removed, never a filter.

    Filtering by `ts` would punch holes in the middle of the chain — `ts` is
    caller-supplied and need not be monotonic — and every hole is an unexplainable
    sequence gap. Cutting at the first entry inside the window keeps the remainder
    contiguous, at the cost of retaining an out-of-order old entry that sits after it.
    """
    for i, entry in enumerate(entries):
        if float(entry.get("ts", 0.0)) >= cutoff:
            return i
    return len(entries)


def _atomic_write(path: Path, text: str) -> None:
    """Rewrite via a temp file and os.replace; a half-written trail verifies as broken."""
    handle, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=path.name, suffix=".tmp")
    tmp = Path(tmp_name)
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


@dataclass(frozen=True)
class RetentionVerifyReport:
    ok: bool
    entries: int
    purged_through_seq: int | None = None
    broken_at: int | None = None
    reason: str = ""

    def __str__(self) -> str:
        if self.ok:
            return f"OK — {self.entries} entries intact after seq {self.purged_through_seq}"
        return f"BROKEN at seq {self.broken_at}: {self.reason}"


def verify_chain_with_purges(path: str | Path) -> RetentionVerifyReport:
    """Verify a trail whose head was purged: the chain must be intact from the checkpoint on.

    This proves nothing about the entries that were purged. Retention and
    tamper-evidence trade against each other and there is no way around it:
    once a line is gone, its hash cannot be recomputed.
    """
    trail = Path(path)
    cp_file = checkpoint_path(trail)
    expected_start = 0
    prev = GENESIS
    purged_through: int | None = None
    if cp_file.exists():
        try:
            cp = json.loads(cp_file.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            return RetentionVerifyReport(False, 0, None, None, f"checkpoint unreadable: {exc}")
        expected_start = int(cp["first_retained_seq"])
        prev = str(cp["first_retained_prev_hash"])
        purged_through = int(cp["purged_through_seq"])

    count = 0
    for raw in _entries_with_hashes(trail):
        seq, prev_hash, entry_hash, recomputed = raw
        count += 1
        if seq != expected_start:
            return RetentionVerifyReport(
                False, count, purged_through, seq, f"sequence gap: expected {expected_start}"
            )
        if prev_hash != prev:
            return RetentionVerifyReport(
                False, count, purged_through, seq, "prev_hash does not match previous entry_hash"
            )
        if recomputed != entry_hash:
            return RetentionVerifyReport(
                False, count, purged_through, seq, "entry_hash does not match contents"
            )
        prev = entry_hash
        expected_start += 1

    # Without the anchor, deleting lines off the END leaves a shorter but
    # internally consistent chain that still verifies — truncation would be
    # invisible, exactly as audit_v1.HashChainSink documents.
    anchor = trail.with_suffix(trail.suffix + ".anchor")
    if anchor.exists():
        try:
            a = json.loads(anchor.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            return RetentionVerifyReport(False, count, purged_through, expected_start,
                                         f"anchor unreadable: {exc}")
        stated = int(a.get("count", -1))
        if stated != expected_start:
            return RetentionVerifyReport(
                False, count, purged_through, expected_start,
                f"anchor expects {stated} entries written but the trail ends at seq "
                f"{expected_start - 1} (entries removed from the end)",
            )
        if str(a.get("last_hash", "")) != prev:
            return RetentionVerifyReport(False, count, purged_through, expected_start,
                                         "anchor last_hash does not match the final entry")
    return RetentionVerifyReport(True, count, purged_through)


def _entries_with_hashes(path: Path) -> Iterator[tuple[int, str, str, str]]:
    for raw in read_entries(path):
        body = {k: v for k, v in raw.items() if k != "entry_hash"}
        recomputed = hashlib.sha256(
            json.dumps(body, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
        ).hexdigest()
        yield int(raw["seq"]), str(raw["prev_hash"]), str(raw["entry_hash"]), recomputed


class DictPurgeableStore:
    """Reference `PurgeableStore` over an in-memory dict, for tests and small deploys."""

    def __init__(self, records: Iterable[Record] = ()) -> None:
        self._records: dict[str, Record] = {r.key: r for r in records}

    def put(self, record: Record) -> None:
        self._records[record.key] = record

    def get(self, key: str) -> Record | None:
        return self._records.get(key)

    def iter_records(self) -> Iterable[Record]:
        return list(self._records.values())

    def delete(self, key: str) -> None:
        self._records.pop(key, None)

    def __len__(self) -> int:
        return len(self._records)
