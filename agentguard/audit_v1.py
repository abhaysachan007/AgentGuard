"""Audit export v1 — versioned schema + hash-chained, tamper-evident trail.

Each entry carries prev_hash, so altering or deleting any line breaks the chain
from that point on. `verify_chain` reports the first broken index.

This is tamper-EVIDENT, not tamper-PROOF: whoever can rewrite the file can also
recompute the chain. Signing (v0.9) is what makes it tamper-resistant.
"""
from __future__ import annotations

import hashlib
import json
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1
GENESIS = "0" * 64

_REQUIRED = ("schema", "seq", "ts", "event", "action_type", "key", "prev_hash", "entry_hash")


@dataclass
class AuditEntry:
    seq: int
    ts: float
    event: str
    action_type: str
    key: str
    prev_hash: str
    schema: int = SCHEMA_VERSION
    resource: str = ""
    actor_id: str = ""
    trace_id: str = ""
    scope: str = ""
    result_digest: str = ""
    error: str = ""
    approval_state: str = ""
    approver: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)
    entry_hash: str = ""

    def payload_for_hash(self) -> str:
        d = asdict(self)
        d.pop("entry_hash", None)
        return json.dumps(d, sort_keys=True, separators=(",", ":"), default=str)

    def compute_hash(self) -> str:
        return hashlib.sha256(self.payload_for_hash().encode("utf-8")).hexdigest()

    def seal(self) -> AuditEntry:
        self.entry_hash = self.compute_hash()
        return self


def digest_result(result: Any) -> str:
    """Hash of the result, not the result — trails must not leak payloads."""
    try:
        blob = json.dumps(result, sort_keys=True, separators=(",", ":"), default=str)
    except (TypeError, ValueError):
        blob = repr(result)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


class HashChainSink:
    """Append-only JSONL sink with a hash chain. Thread-safe.

    Writes a sidecar anchor (`<path>.anchor`) holding the latest seq and hash.
    Without it, deleting entries off the END of the file leaves a shorter but
    internally consistent chain that still verifies — truncation would be
    invisible. The anchor is what makes `verify_chain` able to see it.
    """

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.anchor_path = self.path.with_suffix(self.path.suffix + ".anchor")
        self._lock = threading.Lock()
        self._seq, self._last_hash = self._resume()

    def _write_anchor(self) -> None:
        self.anchor_path.write_text(
            json.dumps({"schema": SCHEMA_VERSION, "count": self._seq,
                        "last_hash": self._last_hash}, sort_keys=True),
            encoding="utf-8",
        )

    def _resume(self) -> tuple[int, str]:
        if not self.path.exists():
            return 0, GENESIS
        last: dict[str, Any] | None = None
        with self.path.open("r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line:
                    last = json.loads(line)
        if last is None:
            return 0, GENESIS
        return int(last["seq"]) + 1, str(last["entry_hash"])

    def append(self, event: str, payload: Mapping[str, Any]) -> AuditEntry:
        with self._lock:
            entry = AuditEntry(
                seq=self._seq,
                ts=float(payload.get("ts", time.time())),
                event=event,
                action_type=str(payload.get("action_type", "")),
                key=str(payload.get("key", "")),
                prev_hash=self._last_hash,
                resource=str(payload.get("resource", "")),
                actor_id=str(payload.get("actor_id", "")),
                trace_id=str(payload.get("trace_id", "")),
                scope=str(payload.get("scope", "")),
                result_digest=str(payload.get("result_digest", "")),
                error=str(payload.get("error", "")),
                approval_state=str(payload.get("approval_state", "")),
                approver=str(payload.get("approver", "")),
                metadata={k: v for k, v in payload.items()
                          if k not in ("ts", "action_type", "key", "resource", "actor_id",
                                       "trace_id", "scope", "result_digest", "error",
                                       "approval_state", "approver")},
            ).seal()
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(asdict(entry), sort_keys=True,
                                     separators=(",", ":"), default=str) + "\n")
            self._seq += 1
            self._last_hash = entry.entry_hash
            self._write_anchor()
            return entry

    def as_audit_hook(self) -> Callable[[str, Mapping[str, Any]], None]:
        def _hook(event: str, payload: Mapping[str, Any]) -> None:
            self.append(event, payload)
        return _hook


def read_entries(path: str | Path) -> Iterator[dict[str, Any]]:
    with Path(path).open("r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                yield json.loads(line)


@dataclass(frozen=True)
class VerifyReport:
    ok: bool
    entries: int
    broken_at: int | None = None
    reason: str = ""

    def __str__(self) -> str:
        if self.ok:
            return f"OK — {self.entries} entries, chain intact"
        return f"BROKEN at seq {self.broken_at} ({self.entries} read): {self.reason}"


def verify_chain(path: str | Path) -> VerifyReport:
    prev = GENESIS
    count = 0
    for expected_seq, raw in enumerate(read_entries(path)):
        count += 1
        missing = [f for f in _REQUIRED if f not in raw]
        if missing:
            return VerifyReport(False, count, raw.get("seq", expected_seq),
                                 f"missing fields {missing}")
        if int(raw["schema"]) != SCHEMA_VERSION:
            return VerifyReport(False, count, int(raw["seq"]),
                                 f"schema {raw['schema']} != {SCHEMA_VERSION}")
        if int(raw["seq"]) != expected_seq:
            return VerifyReport(False, count, int(raw["seq"]),
                                 f"sequence gap: expected {expected_seq}")
        if raw["prev_hash"] != prev:
            return VerifyReport(False, count, int(raw["seq"]),
                                 "prev_hash does not match previous entry_hash")
        stated = raw["entry_hash"]
        body = {k: v for k, v in raw.items() if k != "entry_hash"}
        recomputed = hashlib.sha256(
            json.dumps(body, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
        ).hexdigest()
        if recomputed != stated:
            return VerifyReport(False, count, int(raw["seq"]),
                                 "entry_hash does not match contents (entry was edited)")
        prev = stated

    anchor = Path(path).with_suffix(Path(path).suffix + ".anchor")
    if anchor.exists():
        try:
            a = json.loads(anchor.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return VerifyReport(False, count, count, "anchor file is unreadable")
        if int(a.get("count", -1)) != count:
            return VerifyReport(
                False, count, count,
                f"anchor expects {a.get('count')} entries but found {count} "
                f"(entries removed from the end)",
            )
        if str(a.get("last_hash", "")) != prev:
            return VerifyReport(False, count, count,
                                 "anchor last_hash does not match the final entry")

    return VerifyReport(True, count)
