# TypeScript SDK

`packages/agentguard-js/` is a TypeScript implementation whose dedup keys are
byte-identical to the Python SDK's. That is the whole reason it exists: a
workflow where a Python agent hands off to a Node agent must not execute the
action twice.

It requires Node 20 or later and has no runtime dependencies.

!!! note "Not yet published"
    The package is not on npm. Build it from the checkout:
    `cd packages/agentguard-js && npm install && npm run build`.

## Usage

```ts
import { Guard, MemoryStore } from "agentguard";

const calls: string[] = [];
const guard = new Guard({ store: new MemoryStore() });

async function book(params: Record<string, unknown>) {
  return guard.run({
    actionType: "book_flight",
    resource: "airline.book",
    businessParams: params,
    fn: async () => {
      calls.push("booked");
      return { booking_id: "BK-0001" };
    },
  });
}

console.log(await book({ passenger: "Ada", from: "LHR", to: "JFK", date: "2027-01-15", request_id: "a" }));
console.log(await book({ date: "2027-01-15", to: "jfk", from: "lhr", passenger: "ADA", request_id: "b" }));
console.log("real calls:", calls.length);
```

`run` is `async` in every case, including a replay, because the `Store`
interface is promise-based.

## Key parity

The same intent produces the same digest in both SDKs.

```python title="Python"
from agentguard import fingerprint

print(fingerprint(action_type="book_flight", resource="airline.book",
                  business_params={"passenger": "Ada", "from": "LHR",
                                   "to": "JFK", "date": "2027-01-15"}))
```

```text
451dbe27a4e6cde52568b809594b380908b36bb779d4ea111325acbf85f48d9e
```

```ts title="TypeScript"
import { fingerprint } from "agentguard";

console.log(fingerprint({
  actionType: "book_flight",
  resource: "airline.book",
  businessParams: { passenger: "Ada", from: "LHR", to: "JFK", date: "2027-01-15" },
}));
// 451dbe27a4e6cde52568b809594b380908b36bb779d4ea111325acbf85f48d9e
```

### How parity is kept

`JSON.stringify` and `Math.round` do not match Python. The TypeScript
fingerprinter reimplements three things rather than borrowing the platform's:

| Python behaviour | Why `JSON.stringify` diverges |
|---|---|
| `ensure_ascii=True` | Python escapes every non-ASCII character as `\uXXXX`, including a surrogate pair for astral code points. `JSON.stringify` emits them raw. |
| `repr(float)` | Python's shortest-round-trip float repr differs from JavaScript's number formatting for values such as `10.125` and `1e16`. |
| Banker's rounding | Python's `round()` rounds half to even; `Math.round` rounds half up, so a half-cent amount lands on a different integer. |

These were not theoretical. `"José"`, `10.125`, `1e16` and `Number("")` each
produced a different key in the naive implementation, and they were found by
writing adversarial golden vectors rather than by reasoning about the spec.

### Enforcement

`scripts/gen_key_vectors.py` is the source of truth. It writes
`tests/fixtures/key_vectors.json` — 34 adversarial cases covering non-ASCII,
CJK, emoji, half-cent amounts, exponent floats, malformed amounts and empty
params, plus equivalence pairs that must collide.

Both suites assert against that one file:

```bash
PYTHONPATH=. python -m pytest tests/test_cross_language_keys.py -q
cd packages/agentguard-js && npm test
```

Either SDK drifting fails one of them. CI's `node` job runs both, so parity is enforced on every pull request. A change to `gen_key_vectors.py`'s output
is a change to every customer's keys — see
[the API freeze](api-freeze.md#a-changed-dedup-key-is-a-breaking-change).

## What the TypeScript SDK has

| Export | Notes |
|---|---|
| `Guard` | `run`, confirm hook, in-flight wait, persist retry, audit hook |
| `MemoryStore` | The only bundled store |
| `fingerprint`, `registerCanonicalizer` | All 13 Python canonicalizers ported |
| `StoreError`, `StorePersistError`, `DuplicateBlockedError`, `InFlightTimeoutError` | Thrown by `Guard` — unlike the Python SDK, these are actually raised |
| `guardedTool` (`agentguard/adapters/vercel-ai`) | Wraps a Vercel AI SDK tool's `execute` |
| `guardedLangchainTool` (`agentguard/adapters/langchain`) | Wraps a LangChain.js tool's `_call`/`call`/`invoke` |

`GuardOptions` mirrors the Python constructor in camelCase: `store`,
`confirmHook`, `destructiveActions`, `inFlightWaitSeconds`, `defaultTtlSeconds`,
`persistRetryAttempts`, `persistRetryInitialDelayMs`, `auditHook`.

Audit payload keys stay snake_case (`action_type`, `actor_id`, `trace_id`,
`persist_attempts`) so a trail written from either SDK has the same shape.

## What it does not have

- Any store but `MemoryStore`. There is no SQLite, Postgres, Redis, DynamoDB or
  D1 backend. For cross-language dedup you must implement the `Store` interface
  against the same database the Python side uses.
- The policy DSL, the approval backends, the hash-chained audit trail, the
  semantic matcher, the CLI, the metrics collector, the proxy.

In other words: the fingerprinter and the orchestrator are ported; the
surrounding product is not.

!!! warning "Sharing a store across languages needs a shared backend"
    Byte-identical keys only prevent a double execution if both SDKs look the
    keys up in the same place. Two `MemoryStore` instances in two processes share
    nothing. Writing the shared backend is on you until a durable TypeScript
    store ships.

## Versioning

Both SDKs are at `1.0.0`, released together so that the frozen key contract has
one version number on both sides. They may diverge after this: a fix that
touches only one runtime bumps only that package. What is guaranteed either way
is key compatibility — both SDKs assert against the same golden vectors in CI,
so a key change cannot land in one without failing the other.
