# AgentGuard

**Fingerprints intent, not JSON bytes.** One decorator turns 2 charges into 1 charge. Zero required deps.

```
Without AgentGuard: 2 bookings, $1000 charged
With AgentGuard:    1 booking,  $500 charged
```

**Idempotency SDK for AI agents.** Retries, crashes, and agent-to-agent handoffs never execute the same real-world action twice.

## The problem

AI agents sometimes do the same side-effecting action twice — book a flight, charge a card, send an email — when a request is retried after a dropped ack, a process crashes mid-execution, or one agent hands off to another. Byte-level request hashing fails because the agent regenerates slightly different JSON (reordered fields, reworded text) each time. Identical intent, different hashes.

## The fix

Fingerprint by **intent**, not bytes.

```python
from agentguard import Guard, SQLiteStore

guard = Guard(store=SQLiteStore("agentguard.db"))

result = guard.run(
    action_type="book_flight",
    resource="airline.book",
    business_params={"passenger": "Ada", "from": "LHR", "to": "JFK", "date": "2027-01-15"},
    fn=lambda: airline.book(...),
)
```

A retry — even with reordered JSON, a new request_id, and a reworded wrapper — returns the stored result instead of booking again.

## Install

```bash
pip install -e .
# or: uv add agentguard
```

## Run the demo

```bash
python examples/two_agents_one_booking.py
pytest tests/test_48h_demo.py -v
```

## How it works

1. **Intent fingerprinter** — per-action-type canonicalizer strips volatile noise (timestamps, request IDs, LLM phrasing); hashes only business fields.
2. **Dedup store** — SQLite for dev, Postgres/Redis for prod. First-writer-wins via atomic insert. Concurrent duplicates block on the in_flight row and replay.
3. **Record / replay** — on success, response is stored under the key; later calls return the cached result.
4. **Confirm-on-destructive hook** — for high-value actions, require an approval callback before first execution.
5. **Framework adapters** — LangChain, CrewAI, OpenAI tools, LlamaIndex (coming). Proxy mode as fallback.

## Roadmap

| Weeks | Deliverable |
|------|-------------|
| 1–2 | Engine + SQLite + 48h demo passing (**you are here**) |
| 3–4 | Record/replay w/ TTL, in_flight concurrency, Postgres backend |
| 5–6 | LangChain adapter + Python decorator + confirm-hook |
| 7–8 | Proxy mode (HTTP shim), CrewAI + OpenAI-tools adapters |
| 9–10 | Fault-injection harness + held-out metrics |
| 11–12 | Docs, demo recording, OSS launch |

## The hardest part — be honest

Not the plumbing. The **false-block rate**. The fingerprint must be loose enough to catch a reworded retry yet tight enough to let a genuine repeat purchase through, and that boundary is action-specific. The real product is the per-action-type canonicalization library plus the scope/dedup_window semantics that let users tune it.

## Store backends

```python
from agentguard.stores import MemoryStore, PostgresStore, RedisStore
guard = Guard(store=PostgresStore("postgresql://localhost/agentguard"))
```

## Adapters

```python
# LangChain
from agentguard.adapters.langchain import guarded_tool

# OpenAI tool-calling
from agentguard.adapters.openai_tools import guarded
```

Also: CrewAI, LlamaIndex, AutoGen, Semantic Kernel, Pydantic AI, Haystack,
LangGraph (node-level), and MCP. Runnable examples for each are in
`examples/gallery/`.

### MCP

The highest-leverage one — it covers every tool a server exposes:

```python
from agentguard.adapters.mcp import guard_mcp_server

guard_mcp_server(server, guard=Guard(), side_effecting={"charge_card", "send_email"})
```

Only the tools you list are deduped. Read-only tools pass through untouched —
deduping a second legitimate read would hand back stale data.

## TypeScript SDK

`packages/agentguard-js` produces **byte-identical keys** to the Python SDK, so
a Python→Node handoff of the same intent does not double-execute.

```ts
import { Guard, MemoryStore } from "agentguard";

const guard = new Guard({ store: new MemoryStore() });
await guard.run({
  actionType: "charge_card", resource: "stripe",
  businessParams: { recipient: "acme", amount: 10, currency: "USD" },
  fn: () => chargeCard(...),
});
```

Parity is enforced, not asserted: `scripts/gen_key_vectors.py` is the source of
truth, and 34 adversarial vectors (non-ASCII, CJK, emoji, half-cent amounts,
exponent floats, malformed amounts) are checked by both test suites. If either
canonicalizer drifts, one of them fails.

## Policy DSL

Declare dedup rules per action type instead of writing canonicalizers:

```yaml
actions:
  charge_card:
    key_fields: [recipient, amount, currency]
    normalize:
      recipient: lower_strip
      amount: minor_units    # "10.00", 10 and 10.0 all become 1000
      currency: upper_strip  # every key_field needs its own normalizer —
                             # an un-normalized one keeps "usd" and "USD" apart
    dedup_window: daily      # the same charge tomorrow is a NEW charge
    ttl_seconds: 86400
    destructive: true        # requires approval on first execution
```

```python
guard = Guard(policy=load_policy("policy.yaml"))
```

A malformed policy raises `PolicyError` at load time, never at run time — a
typo cannot silently widen a dedup window. YAML needs
`pip install 'agentguard[policy]'`; JSON policies need nothing.

## Human approvals

```python
from agentguard.approval import SlackApproval, confirm_hook

guard = Guard(
    confirm_hook=confirm_hook(SlackApproval(...), timeout_seconds=300),
    destructive_actions=["charge_card"],
)
```

Asked **once**, on first execution. A retry replays the stored result and never
re-prompts a human. Timeouts and delivery failures fail closed — the action does
not run.

## Audit trail

```python
from agentguard.audit_v1 import HashChainSink

guard = Guard(audit_hook=HashChainSink("trail.jsonl").as_audit_hook())
```

```bash
agentguard verify trail.jsonl   # exit 1 if the chain is broken
```

Each entry carries the previous entry's hash, so editing, deleting or
truncating the trail is detectable. Results are stored as a digest, never
as the payload. This is tamper-**evident**, not tamper-proof: whoever can
rewrite the trail can recompute the chain. Signing is the v0.9 answer.

## Shared store over HTTP (provisional)

When several machines must dedup against one store, run the service and point
`RemoteStore` at it. Both are stdlib-only — no extra to install.

```bash
python -m agentguard.cloud.service --port 8900 --db agentguard.db --tenant acme:acme-key
```

```python
from agentguard import Guard
from agentguard.cloud.remote_store import RemoteStore

guard = Guard(store=RemoteStore(base_url="http://127.0.0.1:8900", api_key="acme-key"))
```

Each tenant's records are namespaced by the authenticated tenant, keys are
stored only as SHA-256 hashes, and a 401 never echoes the presented key.
`RemoteStore` raises `StoreError` on anything it cannot confirm — an
unreachable service blocks execution rather than allowing a double charge.

**Provisional:** the Python API and the HTTP wire format may change in a minor
release. See D021. It has not been run against Kubernetes or a hosted
database — the deploy files in `deploy/` and `charts/` are written but
unverified.

## SSO, RBAC and retention (provisional)

`agentguard.enterprise` carries an OIDC verifier, a role model and a retention
sweeper. The default signature verifier is stdlib-only; `cryptography` is
optional behind the `crypto` extra.

```python
from agentguard.enterprise.sso import OIDCVerifier

verifier = OIDCVerifier(
    issuer="https://idp.example.com",
    audience="agentguard",
    jwks_url="https://idp.example.com/.well-known/jwks.json",
)
identity = verifier.verify(id_token)  # raises on anything it cannot verify
```

It rejects `alg: none` (in any casing, and even if a caller explicitly allows
it), algorithm confusion, unknown and missing `kid`, wrong issuer or audience,
expired and not-yet-valid tokens, and short moduli. A failed JWKS fetch is
never cached and never bypassed.

**Provisional,** and never tested against a real identity provider. The
signature arithmetic is verified against an independently written signer;
the end-to-end IdP flow is not.

## Proxy mode

```bash
python -m agentguard.proxy --target https://api.stripe.com --port 8787
```

Then point your SDK at `http://127.0.0.1:8787` — any upstream honoring the
`Idempotency-Key` header is covered without code changes.

## Fault-injection harness

```bash
python tests/harness.py
```

Reports `duplicates_prevented`, `false_blocks`, and p50/p99 latency.
**A PR that worsens the false-block rate fails CI.**

## Benchmarks (honest)

Added latency per Guard.run call, n=1000, first-write (no cache hit),
single-threaded:

| Backend | p50 | p99 | p99.9 |
|---|---|---|---|
| MemoryStore | 29 μs | 88 μs | 270 μs |
| SQLiteStore (`:memory:`) | 42 μs | 68 μs | 8.2 ms |
| SQLiteStore (disk) | 833 μs | 1.8 ms | 4.4 ms |
| PostgresStore | *measure on your network* | | |
| RedisStore | *measure on your network* | | |

Under 8 concurrent workers, n=1000 — generated by
`python benchmarks/bench_throughput.py`, which writes `benchmarks/results.json`:

<!-- BENCH:BEGIN -->
| Backend | throughput | p50 | p99 | p99.9 |
|---|---|---|---|---|
| MemoryStore | 5892.5 rps | 146.9 μs | 3514.7 μs | 11898.3 μs |
| SQLiteStore(:memory:) | 3736.5 rps | 272.4 μs | 14534.6 μs | 20919.2 μs |
| SQLiteStore(disk) | 357.2 rps | 20944.8 μs | 66724.0 μs | 120135.1 μs |
<!-- BENCH:END -->

Numbers above are from one Windows 11 laptop, not a server. Contention costs
far more than the fingerprint does: the hash itself is microseconds, the store
round-trip is everything. Run both scripts on your own box before planning
capacity.

## Known limitations

v0.1 ships with known gaps. Early adopters should know about them.

- **R004 — `mark_succeeded` is not retried on store flap.** If the real action
  succeeds but the store write to persist the result fails (Postgres
  restart, Redis blip between the `fn()` return and the `mark_succeeded`
  call), the next retry re-executes. A retry-with-backoff lands in v0.2.
  Workaround: use `SQLiteStore` for workloads where that's unacceptable —
  local disk doesn't flap.
- **PostgresStore opens a connection per call.** No pooling yet. Fine for
  moderate QPS; use Redis or Memory for hot paths. Pooling in v0.2.
- **No async LangChain cookbook yet.** `AsyncGuard` exists; the LangChain
  async wrapper is sync-only in v0.1.
- **No TS/Node SDK.** Python only until Node issues show up.
- **No hosted dedup store.** Self-host SQLite / Postgres / Redis.

Fully tracked in [`BUGS.md`](BUGS.md) and [`ROADMAP.md`](ROADMAP.md).

## License

Apache-2.0
