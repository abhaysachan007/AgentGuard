# Audit trail

`Guard` emits one event per decision to an optional `audit_hook`:

```python title="signature"
audit_hook: Callable[[str, Mapping[str, Any]], None]
```

| Event | When |
|---|---|
| `executed` | The guard won the claim and `fn()` returned |
| `replay` | A stored `succeeded` record was returned instead of executing |
| `failed` | `fn()` raised; the record was deleted |
| `persist_failed` | `mark_succeeded` exhausted its retries after a real execution |

A hook that raises is swallowed. A broken audit sink must never fail the action
it is recording.

## Simple sinks

`MemorySink` collects events in a list for tests. `JSONLSink` appends one JSON
object per line to a file. Both are callables, so they can be passed directly as
`audit_hook`.

```python
from agentguard import Guard, MemorySink
from agentguard.stores import MemoryStore

sink = MemorySink()
guard = Guard(store=MemoryStore(), audit_hook=sink)
guard.run(action_type="charge_card", resource="stripe.charges.create",
          business_params={"recipient": "acct_1", "amount": 42, "currency": "usd"},
          fn=lambda: {"id": "ch_1"}, actor_id="agent-a", trace_id="t-1")
guard.run(action_type="charge_card", resource="stripe.charges.create",
          business_params={"recipient": "ACCT_1", "amount": 42.0,
                           "currency": "USD", "request_id": "r2"},
          fn=lambda: {"id": "ch_2"}, actor_id="agent-b")

for event, payload in sink.events:
    print(event, sorted(payload))
```

```text
executed ['action_type', 'actor_id', 'key', 'persist_attempts', 'trace_id', 'ts']
replay ['action_type', 'actor_id', 'key', 'ts']
```

That is the whole payload. `Guard` passes `key`, `action_type`, `actor_id`,
`trace_id` and `ts`, plus `persist_attempts` on `executed` and `error` on
`failed` and `persist_failed`. It does **not** pass `resource`, `scope`, the
result, or anything about approvals.

## The hash-chained trail

`HashChainSink` writes a versioned, tamper-evident trail. Every entry carries
the previous entry's hash, so editing or deleting any line breaks the chain from
that point on.

```python
from agentguard import Guard, HashChainSink, verify_chain
from agentguard.stores import MemoryStore

sink = HashChainSink("trail.jsonl")
guard = Guard(store=MemoryStore(), audit_hook=sink.as_audit_hook())
guard.run(action_type="charge_card", resource="stripe.charges.create",
          business_params={"recipient": "acct_1", "amount": 42, "currency": "usd"},
          fn=lambda: {"id": "ch_1"}, actor_id="agent-a", trace_id="t-1")
guard.run(action_type="charge_card", resource="stripe.charges.create",
          business_params={"recipient": "ACCT_1", "amount": 42.0,
                           "currency": "USD", "request_id": "r2"},
          fn=lambda: {"id": "ch_2"}, actor_id="agent-b")

report = verify_chain("trail.jsonl")
print(report.ok, report.entries, report.broken_at)
print(report)
```

```text
True 2 None
OK — 2 entries, chain intact
```

!!! note "`HashChainSink` is not itself callable"
    Unlike `JSONLSink` and `MemorySink`, it exposes `.append(event, payload)` and
    `.as_audit_hook()`. Pass `sink.as_audit_hook()` to `Guard`, not `sink`.

### The entry schema

```python
from agentguard.audit_v1 import SCHEMA_VERSION, AuditEntry

print("schema version:", SCHEMA_VERSION)
print(sorted(AuditEntry.__dataclass_fields__))
```

```text
schema version: 1
['action_type', 'actor_id', 'approval_state', 'approver', 'entry_hash', 'error', 'event', 'key', 'metadata', 'prev_hash', 'resource', 'result_digest', 'schema', 'scope', 'seq', 'trace_id', 'ts']
```

| Field | Meaning |
|---|---|
| `schema` | Schema version; `verify_chain` rejects anything other than `1` |
| `seq` | Zero-based sequence number; a gap is a verification failure |
| `ts` | The `ts` from the payload, or the append time |
| `event`, `action_type`, `key` | Copied from the payload |
| `prev_hash` | The previous entry's `entry_hash`; 64 zeros for the first |
| `entry_hash` | SHA-256 of the entry's canonical JSON with `entry_hash` removed |
| `resource`, `scope`, `actor_id`, `trace_id` | Copied from the payload if present |
| `result_digest` | Hash of the result, never the result |
| `error`, `approval_state`, `approver` | Copied from the payload if present |
| `metadata` | Every other payload key, verbatim |

Because `Guard` does not emit `resource`, `scope`, `result_digest`,
`approval_state` or `approver`, those arrive empty unless you wrap the hook and
add them. `persist_attempts` lands in `metadata`.

Results are digested, not stored. `digest_result` hashes the canonical JSON of
the result so a trail cannot leak payloads:

```python
from agentguard.audit_v1 import digest_result

print(digest_result({"booking_id": "BK-0001", "status": "confirmed"}))
print(digest_result({"status": "confirmed", "booking_id": "BK-0001"}))
```

```text
465c77a806d10dc2ea6ec406d2e440220bd3c14839720565eac0001195ce82ea
465c77a806d10dc2ea6ec406d2e440220bd3c14839720565eac0001195ce82ea
```

### Enriching the payload

`Guard`'s payload is deliberately small. To record the resource and a result
digest, wrap the hook:

```python
from agentguard import Guard, HashChainSink, verify_chain
from agentguard.audit_v1 import read_entries
from agentguard.stores import MemoryStore

sink = HashChainSink("enriched.jsonl")


def hook(event, payload):
    sink.append(event, {**payload, "resource": "stripe.charges.create",
                        "scope": "tenant-7"})


guard = Guard(store=MemoryStore(), audit_hook=hook)
guard.run(action_type="charge_card", resource="stripe.charges.create",
          business_params={"recipient": "acct_1", "amount": 42, "currency": "usd"},
          fn=lambda: {"id": "ch_1"}, scope="tenant-7")

entry = next(read_entries("enriched.jsonl"))
print(entry["resource"], entry["scope"])
print(verify_chain("enriched.jsonl").ok)
```

```text
stripe.charges.create tenant-7
True
```

### The anchor file

`HashChainSink` writes a sidecar next to the trail — `trail.jsonl.anchor` —
holding the schema version, the entry count and the latest hash.

A hash chain catches edits and deletions in the middle of a file. It does not
catch deletions from the *end*: a truncated chain is shorter but still
internally consistent, so it verifies. The anchor is what makes truncation
visible. `verify_chain` compares against it whenever the file is present.

```python
from agentguard import HashChainSink, verify_chain

sink = HashChainSink("truncate.jsonl")
for i in range(4):
    sink.append("executed", {"action_type": "charge_card", "key": f"k{i}"})

lines = open("truncate.jsonl", encoding="utf-8").read().splitlines()
open("truncate.jsonl", "w", encoding="utf-8").write("\n".join(lines[:2]) + "\n")

print(verify_chain("truncate.jsonl"))
```

```text
BROKEN at seq 2 (2 read): anchor expects 4 entries but found 2 (entries removed from the end)
```

This is tamper-**evident**, not tamper-proof. Whoever can rewrite the trail can
also rewrite the anchor and recompute the chain. Signing the trail is what would
change that, and AgentGuard does not sign it today. Put the trail somewhere only
the writer can append to — append-only object storage, a log shipper, a separate
account — if the threat model includes the host being compromised.

### Resuming

Constructing a `HashChainSink` over an existing trail reads the last line and
continues from `seq + 1` with that entry's hash. Two sinks writing to one path
from different processes will both think they own the next sequence number, and
the chain will break. One writer per trail.

## `agentguard verify`

The CLI is installed as the `agentguard` entry point, and is also reachable as
`python -m agentguard.cli`.

```bash
agentguard verify trail.jsonl
agentguard verify trail.jsonl --json
agentguard show trail.jsonl
agentguard show trail.jsonl --action-type charge_card
```

Exit codes for `verify`:

| Code | Meaning |
|---|---|
| `0` | The chain is intact |
| `1` | The chain is broken; the reason names the first bad sequence number |
| `2` | No such trail |

```text
$ agentguard verify trail.jsonl
OK — 2 entries, chain intact
$ echo $?
0
```

```text
$ agentguard verify tampered.jsonl --json
{
  "ok": false,
  "entries": 1,
  "broken_at": 0,
  "reason": "entry_hash does not match contents (entry was edited)"
}
$ echo $?
1
```

```text
$ agentguard show trail.jsonl
     0  executed       charge_card            d6797d938bad4ce1  996ea2e71a08
     1  replay         charge_card            d6797d938bad4ce1  c03355fe6305
```

`show` prints the sequence number, the event, the action type, the first 16
characters of the dedup key and the first 12 of the entry hash.

Wire `agentguard verify` into whatever checks your trail on a schedule. A
non-zero exit is the signal.

### What verification checks

In order, per entry: every required field is present; `schema` equals 1; `seq`
matches its position; `prev_hash` matches the previous `entry_hash`; and the
recomputed hash matches the stated one. Then, if the anchor exists: the entry
count matches and the final hash matches.

`VerifyReport` carries `ok`, `entries`, `broken_at` and `reason`, and its `str`
is the one-line summary the CLI prints.

!!! note "`python -m agentguard` is not the CLI"
    `python -m agentguard` runs the demo — the two-bookings-to-one comparison. The
    CLI is `agentguard`, or `python -m agentguard.cli`.

## Metrics and tracing

Two more hooks hang off the same event stream.

```python
from agentguard import Guard
from agentguard.metrics import Metrics, metrics_audit_hook
from agentguard.stores import MemoryStore

m = Metrics()
guard = Guard(store=MemoryStore(), audit_hook=metrics_audit_hook(m))
guard.run(action_type="charge_card", resource="stripe.charges.create",
          business_params={"recipient": "acct_1", "amount": 42, "currency": "usd"},
          fn=lambda: {"id": "ch_1"})
guard.run(action_type="charge_card", resource="stripe.charges.create",
          business_params={"recipient": "acct_1", "amount": 42, "currency": "usd"},
          fn=lambda: {"id": "ch_2"})
print(dict(m.executed), dict(m.replayed))
print("agentguard_executed_total" in m.render())
```

```text
{'charge_card': 1} {'charge_card': 1}
True
```

`Metrics.render()` returns a Prometheus `text/plain` page; serve it from your own
`/metrics` endpoint. `agentguard.otel.otel_audit_hook()` emits one span per
event and is a no-op without `agentguard[otel]` installed.

Neither `agentguard.metrics` nor `agentguard.otel` is re-exported from the top
level, so neither is covered by the [v1.0 API freeze](api-freeze.md). Import
them from their modules and expect them to move.
