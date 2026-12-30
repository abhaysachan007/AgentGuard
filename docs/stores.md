# Store backends

The dedup store holds one record per key and answers one question atomically:
*did anybody already claim this key?*

## The contract

Every backend implements the `Store` protocol:

```python title="agentguard/store.py"
class Store(Protocol):
    def try_claim(self, key: str, *, actor_id: str = "", trace_id: str = "",
                  ttl: float | None = None) -> Record | None: ...
    def mark_succeeded(self, key: str, result: Any) -> None: ...
    def mark_failed(self, key: str, error: str) -> None: ...
    def get(self, key: str) -> Record | None: ...
```

`try_claim` is the whole game. It must be a single atomic operation that either
inserts an `in_flight` record and returns `None` (you won; execute), or returns
the existing record (someone else won; replay or wait). Two processes racing on
one key must not both get `None`.

| Backend | Atomicity mechanism |
|---|---|
| `MemoryStore` | A process-wide lock |
| `SQLiteStore` | `INSERT` against a `PRIMARY KEY`, catching `IntegrityError` |
| `PostgresStore` | `INSERT ... ON CONFLICT (key) DO NOTHING RETURNING key` |
| `RedisStore` | `SET NX`, with `PX` carrying the TTL |
| `DynamoDBStore` | Conditional put |
| `D1Store` | `INSERT` against a primary key, over the Workers REST API |

## The record

```python
from agentguard import Record, Status

print([s.value for s in Status])
print(sorted(Record.__dataclass_fields__))
```

```text
['in_flight', 'succeeded', 'failed']
['actor_id', 'created_at', 'error', 'key', 'result', 'status', 'trace_id', 'ttl', 'updated_at']
```

`ttl` is an absolute Unix expiry time, not a duration. A record past its `ttl` is
deleted on the next `try_claim`, which is also what stops a crashed `in_flight`
row from blocking a key forever.

## Choosing one

### `SQLiteStore` — the default

```python
from agentguard import Guard, SQLiteStore

guard = Guard(store=SQLiteStore("agentguard.db"))
print(type(guard.store).__name__)
```

```text
SQLiteStore
```

Constructed with no argument, `SQLiteStore()` uses `":memory:"`. That is what a
bare `Guard()` gets, and it dedups nothing across a restart. Pass a file path for
anything that must survive a crash — which is one of the three failure modes
AgentGuard exists for.

`journal_mode=WAL` is set at connect time, and the connection is shared across
threads behind a lock, so one process with many worker threads is fine. Multiple
*processes* against one SQLite file on a network filesystem is not; use Postgres
there.

### `MemoryStore` — tests only

```python
from agentguard import Guard
from agentguard.stores import MemoryStore

guard = Guard(store=MemoryStore())
print(type(guard.store).__name__)
```

```text
MemoryStore
```

No persistence, no cross-process sharing. Use it in tests and for benchmarking
the engine's own overhead.

### `PostgresStore` — the durable default

```python title="requires agentguard[postgres]"
from agentguard import Guard
from agentguard.stores import PostgresStore

guard = Guard(store=PostgresStore("postgresql://localhost/agentguard"))
```

The table is created on first construction. A note from the README that is still
true: this backend opens a connection per call rather than using a pool, so it is
suited to moderate request rates. Measure it on your own network before putting
it on a hot path.

### `RedisStore` — latency-sensitive dedup

```python title="requires agentguard[redis]"
from agentguard import Guard
from agentguard.stores import RedisStore

guard = Guard(store=RedisStore("redis://localhost:6379/0",
                               key_prefix="agentguard:"))
```

Claims use `SET NX`. Remember that Redis is not durable by default; a dedup
record lost to an unflushed append-only file means the next retry re-executes.

### `DynamoDBStore` and `D1Store`

```python title="requires agentguard[dynamodb]"
from agentguard.stores import DynamoDBStore

store = DynamoDBStore("agentguard_dedup", region_name="eu-west-1",
                      ttl_attribute="ttl")
```

```python title="requires a Cloudflare API token"
from agentguard.stores import D1Store

store = D1Store(account_id="...", database_id="...", api_token="...")
```

Both are imported lazily from `agentguard.stores`, so a missing `boto3` does not
break `import agentguard.stores`.

## Measured overhead

From `benchmarks/results.json` on the author's development machine: 1000
guarded calls across 8 worker threads, each with a distinct `scope`, so every
call is a first write and none is a replay.

| Backend | Throughput | p50 | p99 | p99.9 |
|---|---|---|---|---|
| `MemoryStore` | 5892.5 req/s | 146.9 µs | 3514.7 µs | 11898.3 µs |
| `SQLiteStore(":memory:")` | 3736.5 req/s | 272.4 µs | 14534.6 µs | 20919.2 µs |
| `SQLiteStore` (disk) | 357.2 req/s | 20944.8 µs | 66724.0 µs | 120135.1 µs |

These are one machine's numbers under one concurrency level, not a
specification. Reproduce them on your own hardware:

```bash
python benchmarks/bench_throughput.py
python benchmarks/bench_latency.py
```

No Postgres, Redis, DynamoDB or D1 numbers are published, because they are
dominated by your network rather than by AgentGuard.

## Failure behaviour

### The store is unreachable

`Guard.run` raises and `fn()` never runs. There is no fail-open mode and adding
one is forbidden by `CONSTRAINTS.md`. The reasoning is simple: an action that
did not happen is a retry, an action that happened twice is a refund.

### The action succeeded but the store write failed

This is the dangerous window — the real side effect is done, but the record
saying so did not land. `Guard` retries `mark_succeeded` with exponential
backoff: `persist_retry_attempts` times (default 5), starting at
`persist_retry_initial_delay` seconds (default 0.05) and doubling to a 2-second
cap.

If every attempt fails, `Guard` emits a `persist_failed` audit event and raises,
rather than returning quietly. The message names the key, because that is what an
operator needs to reconcile by hand.

```python
from agentguard import Guard
from agentguard.stores import MemoryStore


class BrokenPersist(MemoryStore):
    def mark_succeeded(self, key, result):
        raise OSError("store flap")


events = []
guard = Guard(store=BrokenPersist(), persist_retry_attempts=2,
              persist_retry_initial_delay=0.001,
              audit_hook=lambda e, p: events.append(e))
charged = []
try:
    guard.run(action_type="charge_card", resource="stripe.charges.create",
              business_params={"recipient": "a", "amount": 1, "currency": "usd"},
              fn=lambda: charged.append("ch_1"))
except RuntimeError as exc:
    print("raised:", str(exc).startswith("Action executed but mark_succeeded failed"))
print("side effect happened:", charged)
print("audit events:", events)
```

```text
raised: True
side effect happened: ['ch_1']
audit events: ['persist_failed']
```

### The action failed

`mark_failed` deletes the record. Failures are never cached, so a retry after a
transient outage genuinely retries. Asking for "never retry after this error"
semantics would need an opt-in flag that does not exist today.

## Adding a backend

1. Implement the four protocol methods. `try_claim` must be atomic in the store
   itself, not in Python.
2. Keep the `Record` and `Status` shapes exactly as they are — every backend and
   every stored row depends on them.
3. Run the whole `tests/` suite against the new backend. That is the project's
   stated bar for a store, not a subset.
4. Do not add an ORM; raw SQL or the client's own primitives only.
