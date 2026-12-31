<div align="center">

# AgentGuard

### Your agent retried. It should not charge the card twice.

**Idempotency for AI agents — fingerprints _intent_, not JSON bytes.**
Retries, crashes and agent-to-agent handoffs never execute the same real-world action twice.

[![CI](https://github.com/abhaysachan007/AgentGuard/actions/workflows/ci.yml/badge.svg)](https://github.com/abhaysachan007/AgentGuard/actions/workflows/ci.yml)
[![Python](https://img.shields.io/badge/python-3.10%20%7C%203.11%20%7C%203.12-blue)](https://github.com/abhaysachan007/AgentGuard)
[![License](https://img.shields.io/badge/license-Apache--2.0-green)](LICENSE)
[![Dependencies](https://img.shields.io/badge/required%20deps-0-brightgreen)](pyproject.toml)
[![Tests](https://img.shields.io/badge/tests-387%20passing-brightgreen)](tests/)
[![mypy](https://img.shields.io/badge/mypy-strict-blue)](mypy.ini)
[![Ruff](https://img.shields.io/badge/lint-ruff-261230)](pyproject.toml)
[![Recall](https://img.shields.io/badge/recall-1.000-brightgreen)](tests/harness.py)
[![False blocks](https://img.shields.io/badge/false--block%20rate-0.000-brightgreen)](tests/harness.py)

[Quickstart](#quickstart) · [How it works](#how-it-works) · [Adapters](#framework-adapters) · [Stores](#store-backends) · [Policy DSL](#policy-dsl) · [Docs](docs/) · [A-to-Z reference](AGENTGUARD-A-to-Z.md)

</div>

---

```
  Without AgentGuard          With AgentGuard
  ──────────────────          ───────────────
  2 bookings                  1 booking
  $1000 charged               $500 charged
```

## The problem

An AI agent sometimes performs the same side-effecting action twice — books the flight, charges the card, sends the email. It happens when:

- a request is **retried after a dropped acknowledgement**,
- a process **crashes mid-execution** and resumes,
- **agent A hands off to agent B** and both act.

The obvious fix — hash the request, dedup on the hash — fails. An LLM regenerates its tool call slightly differently every time: fields reordered, prose reworded, a fresh `request_id`, a new timestamp. **Identical intent, different bytes, different hash.** The duplicate sails straight through.

## The fix

Canonicalize the *business* fields per action type, then hash only those.

```python
from agentguard import Guard, SQLiteStore

guard = Guard(store=SQLiteStore("agentguard.db"))

result = guard.run(
    action_type="book_flight",
    resource="airline.book",
    business_params={"passenger": "Ada", "from": "LHR", "to": "JFK", "date": "2027-01-15"},
    fn=lambda: airline.book(passenger="Ada", origin="LHR", destination="JFK", date="2027-01-15"),
)
```

These two calls produce the **same key** — the second returns the stored result and books nothing:

```python
{"passenger": "Ada", "from": "LHR", "to": "JFK", "date": "2027-01-15", "request_id": "req_a"}
{"passenger": "ADA", "to": "JFK", "from": "LHR", "date": "2027-01-15", "request_id": "req_b"}
#            ^^^ case              ^^^ reordered                      ^^^ volatile, stripped
```

---

## Quickstart

```bash
pip install agentguard        # zero required dependencies
python -m agentguard          # 20-second demo: 2 charges -> 1 charge
```

<details>
<summary><b>Not on PyPI yet? Install from source</b></summary>

```bash
git clone https://github.com/abhaysachan007/AgentGuard.git
cd AgentGuard
pip install -e .
python -m agentguard
```

</details>

Protect an existing function with a decorator — `extract_params` tells it which arguments carry the intent:

```python
from agentguard import idempotent

@idempotent(
    action_type="charge_card",
    resource="stripe.charges.create",
    extract_params=lambda recipient, amount, currency: {
        "recipient": recipient, "amount": amount, "currency": currency,
    },
)
def charge(recipient: str, amount: float, currency: str):
    return stripe.Charge.create(amount=int(amount * 100), currency=currency)
```

---

## How it works

```mermaid
flowchart TD
    A[Agent calls a tool] --> B[Adapter extracts business params]
    B --> C[Canonicalizer strips volatile noise]
    C --> D[SHA-256 fingerprint]
    D --> E{store.try_claim key}
    E -->|Won the race| F[Execute fn]
    F --> G[mark_succeeded + store result]
    G --> H[Return result]
    E -->|Lost · SUCCEEDED| I[Return stored result · replay]
    E -->|Lost · IN_FLIGHT| J[Poll until done or timeout]
    F -->|fn raised| K[mark_failed · delete record]
    K --> L[Re-raise · failures are never cached]
```

The retry scenario it exists for:

```mermaid
sequenceDiagram
    participant A as Agent
    participant G as AgentGuard
    participant S as Store
    participant API as Airline API

    A->>G: book_flight(Ada, LHR to JFK)
    G->>S: try_claim(key) 
    S-->>G: won
    G->>API: book()
    API-->>G: BK-0001 ($500)
    G->>S: mark_succeeded(BK-0001)
    G--xA: ack dropped in transit
    Note over A: no ack — agent retries
    A->>G: book_flight(ADA, reordered JSON, new request_id)
    G->>S: try_claim(same key)
    S-->>G: lost · SUCCEEDED
    G-->>A: BK-0001 (replay, $0 charged)
    Note over API: never called a second time
```

### The idempotency key

```
key = SHA-256( action_type, resource, canonical(business_params), scope, dedup_window )
```

| Field | Purpose |
|---|---|
| `action_type` | What kind of action — selects the canonicalizer |
| `resource` | Which endpoint or tool (`stripe.charges.create`) |
| `business_params` | The real parameters, after volatile noise is stripped |
| `scope` | Tenant or workflow-run id — isolates **legitimate** repeats across runs |
| `dedup_window` | Optional coarse bucket (`"2026-12-07"`, `daily`) for time-bounded dedup |

---

## Why this is safe to put in front of money

| Guarantee | How |
|---|---|
| **Exactly-once execution** | Atomic first-writer-wins `try_claim` — the claim, not a prior read, is the authority to execute |
| **Never fails open** | Any store error blocks execution rather than risking a double charge |
| **Failures are never cached** | `mark_failed` deletes the record, so a genuine retry can run |
| **No silent widening** | A malformed policy raises at *load* time; dedup windows and scopes never merge silently |
| **No byte-hash fallback** | If canonicalization cannot produce a key, it raises — it never guesses |
| **Deterministic keys** | Non-JSON params raise `CanonicalizerError` instead of being coerced into a wrong key |
| **Tamper-evident audit** | SHA-256 hash chain + sidecar anchor; results digested, never stored |
| **No LLM in the hot path** | The engine never calls a model. The fingerprint is pure, deterministic and offline |

### The two numbers that matter

| Metric | Meaning | Current |
|---|---|---|
| **Recall** | Of true duplicates, how many were caught | **1.000** |
| **False-block rate** | Of genuinely distinct actions, how many were wrongly blocked | **0.000** |

A false block is the loud failure: it silently drops a real action the user wanted. Both are **enforced CI gates** — a PR that worsens either one fails.

```bash
python tests/harness.py
```

---

## Store backends

Six backends, one `Store` protocol. Each must make `try_claim` atomic.

| Backend | Atomicity | Install | Best for |
|---|---|---|---|
| `MemoryStore` | in-process lock | built in | tests, single process |
| `SQLiteStore` | `INSERT OR IGNORE` | built in | dev, single machine, local disk never flaps |
| `PostgresStore` | `ON CONFLICT DO NOTHING RETURNING`, pooled | `agentguard[postgres]` | production default |
| `RedisStore` | `SET NX` | `agentguard[redis]` | hot paths, low latency |
| `DynamoDBStore` | `attribute_not_exists(pk)` | `agentguard[dynamodb]` | serverless AWS |
| `D1Store` | `INSERT OR IGNORE` + `meta.changes` | `agentguard[d1]` (stdlib) | Cloudflare Workers |

```python
from agentguard.stores import PostgresStore
guard = Guard(store=PostgresStore("postgresql://localhost/agentguard"))
```

Writing your own takes four methods: `try_claim`, `mark_succeeded`, `mark_failed`, `get`. Every new backend must pass the **full** test suite — see [`ARCHITECTURE.md`](ARCHITECTURE.md).

---

## Framework adapters

Eleven adapters, all built on a shared generic tool-wrapper. Runnable examples for every one live in [`examples/gallery/`](examples/gallery/).

| Framework | Import |
|---|---|
| LangChain | `agentguard.adapters.langchain` |
| LangGraph (node-level) | `agentguard.adapters.langgraph` |
| CrewAI | `agentguard.adapters.crewai` |
| AutoGen | `agentguard.adapters.autogen` |
| OpenAI tool-calling | `agentguard.adapters.openai_tools` |
| LlamaIndex | `agentguard.adapters.llama_index` |
| Haystack | `agentguard.adapters.haystack` |
| Pydantic AI | `agentguard.adapters.pydantic_ai` |
| Semantic Kernel | `agentguard.adapters.semantic_kernel` |
| MCP (server + client) | `agentguard.adapters.mcp` |
| Anything else | `agentguard.adapters.generic` |

### MCP — the highest-leverage one

It covers every side-effecting tool a server exposes, in one call:

```python
from agentguard.adapters.mcp import guard_mcp_server

guard_mcp_server(server, guard=Guard(), side_effecting={"charge_card", "send_email"})
```

Only the tools you list are deduped. **Read-only tools pass through untouched** — deduping a second legitimate read would hand back stale data.

---

## The 13 built-in canonicalizers

`book_flight` · `charge_card` · `payment` · `create_order` · `place_order` · `create_subscription` · `subscribe` · `send_email` · `send_slack` · `slack_message` · `send_sms` · `create_calendar_event` · `http_request`

For any unregistered action type, the default canonicalizer strips the usual volatile suspects: `timestamp`, `ts`, `time`, `now`, `request_id`, `req_id`, `trace_id`, `correlation_id`, `idempotency_key`, `nonce`, `uuid`, `attempt`, `retry_count`.

Writing your own: [`CANONICALIZER_GUIDE.md`](CANONICALIZER_GUIDE.md). Every new canonicalizer needs **at least two tests** — a same-intent collision and a legit-different divergence.

---

## Policy DSL

Declare dedup rules per action type instead of writing code:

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

A malformed policy raises `PolicyError` **at load time, never at run time** — a typo cannot silently widen a dedup window. YAML needs `pip install 'agentguard[policy]'`; JSON policies need nothing.

---

## Human approvals

```python
from agentguard.approval import SlackApproval, confirm_hook

guard = Guard(
    confirm_hook=confirm_hook(SlackApproval(...), timeout_seconds=300),
    destructive_actions=["charge_card"],
)
```

Asked **once**, on first execution. A retry replays the stored result and never re-prompts a human. Timeouts and delivery failures **fail closed** — the action does not run. Backends: Webhook, Slack, Email, Callback, AutoApprove.

> The approval gate hangs off *winning the claim*, not off a prior `store.get()`. That ordering is the fix for a real bug: an expired-but-unswept record used to skip the prompt, after which `try_claim` swept it and executed anyway — one approval, two charges. See D024.

---

## Audit trail

```python
from agentguard.audit_v1 import HashChainSink

guard = Guard(audit_hook=HashChainSink("trail.jsonl").as_audit_hook())
```

```bash
agentguard verify trail.jsonl   # exit 1 if the chain is broken
agentguard show   trail.jsonl   # list entries
```

Each entry carries the previous entry's hash, and a sidecar `.anchor` file makes end-of-file truncation detectable. Results are stored as a **digest, never the payload**, so trails cannot leak customer data.

This is tamper-**evident**, not tamper-proof: whoever can rewrite the trail can recompute the chain. Signing is not shipped.

---

## Observability

```python
from agentguard.metrics import Metrics, metrics_audit_hook

m = Metrics()
guard = Guard(audit_hook=metrics_audit_hook(m))
print(m.render())   # Prometheus text/plain exposition
```

Counters for executed / replayed / failed / persist-failed per action type, plus a latency histogram. Structured JSON logs via `structured_log_hook`. Optional OpenTelemetry tracing (`agentguard[otel]`) that no-ops when the package is absent.

---

## Proxy mode — no code changes at all

```bash
python -m agentguard.proxy --target https://api.stripe.com --port 8787
```

Point your SDK at `http://127.0.0.1:8787`. Any upstream honoring `Idempotency-Key` is covered without touching your agent. The proxy forwards the header upstream, refuses to follow redirects (no SSRF to internal or metadata hosts), and drains oversized bodies up to 8 MiB so the client gets a real 400 instead of a connection reset.

---

## TypeScript SDK — byte-identical keys

[`packages/agentguard-js`](packages/agentguard-js) produces **byte-identical keys** to the Python SDK, so a Python → Node handoff of the same intent does not double-execute.

```ts
import { Guard, MemoryStore } from "agentguard";

const guard = new Guard({ store: new MemoryStore() });
await guard.run({
  actionType: "charge_card", resource: "stripe",
  businessParams: { recipient: "acme", amount: 10, currency: "USD" },
  fn: () => chargeCard(),
});
```

Parity is **enforced, not asserted**: `scripts/gen_key_vectors.py` is the source of truth, and 34 adversarial golden vectors (non-ASCII, CJK, emoji, half-cent amounts, exponent floats, malformed amounts, empty params) plus 6 equivalence pairs are checked by *both* test suites. If either canonicalizer drifts, one of them goes red.

> This is also why key construction is deliberately conservative. `amount: 10` and `amount: 10.0` must hash identically, because JavaScript has a single number type — without that, a handoff double-executes (D015).

---

<details>
<summary><b>Shared store over HTTP (provisional)</b> — click to expand</summary>

When several machines must dedup against one store, run the service and point `RemoteStore` at it. Both are stdlib-only — no extra to install.

```bash
python -m agentguard.cloud.service --port 8900 --db agentguard.db --tenant acme:acme-key
```

```python
from agentguard.cloud.remote_store import RemoteStore
guard = Guard(store=RemoteStore(base_url="http://127.0.0.1:8900", api_key="acme-key"))
```

Each tenant's records are namespaced by the authenticated tenant, API keys are stored only as SHA-256 hashes, a 401 never echoes the presented key, and redirects are refused so the bearer token is not re-sent. `RemoteStore` raises `StoreError` on anything it cannot confirm — an unreachable service blocks execution rather than allowing a double charge.

**Provisional:** outside the v1.0 freeze; the Python API and HTTP wire format may change in a minor release (D021). Never run against Kubernetes or a hosted database.

</details>

<details>
<summary><b>SSO, RBAC and retention (provisional)</b> — click to expand</summary>

```python
from agentguard.enterprise.sso import OIDCVerifier

verifier = OIDCVerifier(
    issuer="https://idp.example.com",
    audience="agentguard",
    jwks_url="https://idp.example.com/.well-known/jwks.json",
)
identity = verifier.verify(id_token)  # raises on anything it cannot verify
```

Rejects `alg: none` (in any casing, even if a caller explicitly allows it), algorithm confusion, unknown and missing `kid`, wrong issuer or audience, expired and not-yet-valid tokens, and short moduli. The signature is verified *before* any claim is trusted, JWKS is forced to https, and a failed JWKS fetch is never cached and never bypassed. RBAC is deny-by-default.

The default verifier is stdlib-only and re-encodes the whole PKCS#1 block; `cryptography` is optional behind the `crypto` extra.

**Provisional,** and never tested against a real identity provider. The signature arithmetic is verified against an independently written signer; the end-to-end IdP flow is not.

</details>

---

## Install matrix

```bash
pip install agentguard                    # core — zero dependencies
pip install 'agentguard[postgres]'        # psycopg + pool
pip install 'agentguard[redis]'           # redis>=5
pip install 'agentguard[dynamodb]'        # boto3
pip install 'agentguard[policy]'          # PyYAML, for YAML policies
pip install 'agentguard[otel]'            # OpenTelemetry tracing
pip install 'agentguard[crypto]'          # faster/stricter RSA
pip install 'agentguard[dev]'             # pytest, ruff, mypy, hypothesis
```

`agentguard.cloud` deliberately has **no extra** — it is stdlib-only (`http.server`, `urllib`, `sqlite3`).

Console scripts: `agentguard`, `agentguard-proxy`. Python `>=3.10`; CI runs 3.10, 3.11 and 3.12.

---

## Testing

| | |
|---|---|
| Tests passing | **387** across 38 files |
| Type checking | `mypy --strict` clean, 48 source files |
| Lint | `ruff check .` clean |
| Harness recall / false-block | **1.000 / 0.000** |
| Cross-language parity | 34 golden vectors + 6 equivalence pairs, both SDKs |
| Public API | 34 symbols frozen, snapshot-checked in CI |

Beyond unit tests, the suite includes **Hypothesis property tests** (volatile fields never change the key; field order never changes the key; distinct intents never collide), a **fuzz suite** against `inf`, `nan`, `None`, nested objects and 100k-char strings, and **chaos tests** with 2/8/32 concurrent workers, store outages and skewed clocks. CI runs the chaos job against **real Postgres and Redis containers**.

```bash
PYTHONPATH=. python -m pytest tests/ -q
python -m mypy agentguard --strict
python -m ruff check .
PYTHONPATH=. python tests/harness.py
```

---

## Benchmarks (honest)

Added latency per `Guard.run`, first-write (no cache hit), single-threaded, n=1000 — **median of three runs on one busy Windows 11 laptop, not a server**:

| Backend | p50 | p99 |
|---|---|---|
| MemoryStore | ~155 μs | 13–20 ms |
| SQLiteStore (`:memory:`) | ~250 μs | 17–29 ms |
| SQLiteStore (disk) | ~3.2 ms | 7.6–9.5 ms |
| PostgresStore / RedisStore | *measure on your network* | |

Under 8 concurrent workers, n=1000 — generated by `python benchmarks/bench_throughput.py`:

<!-- BENCH:BEGIN -->
| Backend | throughput | p50 | p99 | p99.9 |
|---|---|---|---|---|
| MemoryStore | 5892.5 rps | 146.9 μs | 3514.7 μs | 11898.3 μs |
| SQLiteStore(:memory:) | 3736.5 rps | 272.4 μs | 14534.6 μs | 20919.2 μs |
| SQLiteStore(disk) | 357.2 rps | 20944.8 μs | 66724.0 μs | 120135.1 μs |
<!-- BENCH:END -->

**Read the tails sceptically.** Those p99s are OS scheduling and GC on a loaded laptop, not the library — the SHA-256 itself is microseconds. The store round-trip is everything. Run `benchmarks/bench_latency.py` and `benchmarks/bench_throughput.py` on your own box before planning capacity.

---

## Security

- **No `eval`, `exec`, `pickle`, `os.system`, `subprocess`, `yaml.load` or `marshal`** anywhere in `agentguard/`.
- All SQL is parameterized; all HTML is escaped; secret comparisons use `hmac.compare_digest`.
- Two self-conducted red-team passes over the whole codebase: **10 vulnerabilities found and fixed**, each pinned with a regression test. Full table in [`AGENTGUARD-A-to-Z.md`](AGENTGUARD-A-to-Z.md#p-vulnerabilities-found-and-fixed-2026-12-30).
- Threat model: [`docs/threat-model.md`](docs/threat-model.md). Reporting: [`SECURITY.md`](SECURITY.md).

No **external** security review has been done. Both audits so far were self-conducted.

---

## Known limitations

Honest list, kept current:

- **`agentguard.cloud` and `agentguard.enterprise` are provisional** — outside the v1.0 API freeze, and neither has run against real infrastructure or a real identity provider (D021).
- **Deploy artifacts are unverified.** The Dockerfile, Helm chart and Terraform in `deploy/` and `charts/` are written but have **never been applied** — there is no Docker or Kubernetes on the build machine.
- **Not yet on PyPI or npm.** Install from source until then.
- **`GuardedMCPClient` guards only `call_tool`.** Every other attribute proxies straight through to the raw client, unguarded. Route side-effecting calls through `call_tool`.
- **Audit trail is tamper-evident, not tamper-proof.** Signing is not shipped.
- **Semantic matching ships with a deterministic stand-in embedder.** Its precision/recall scores are *not* a claim about any real model's accuracy, and it can only ever return `review` or `distinct` — it can never block (D016).
- **Benchmarks come from one laptop.** Treat them as shape, not capacity.
- **No real users yet.** Nothing here has been load-bearing in production.

Tracked in [`BUGS.md`](BUGS.md) and [`ROADMAP.md`](ROADMAP.md).

---

## The honest hard part

Not the plumbing. The **false-block rate**.

The fingerprint must be loose enough to catch a reworded retry yet tight enough to let a genuine repeat purchase through — and that boundary is action-specific. The real product is the per-action canonicalization library plus the `scope` / `dedup_window` semantics that let you tune it.

---

## Documentation

| Document | What it covers |
|---|---|
| [`AGENTGUARD-A-to-Z.md`](AGENTGUARD-A-to-Z.md) | Everything, in one file — start here |
| [`ARCHITECTURE.md`](ARCHITECTURE.md) | Layer map, components, call flow, backend contract |
| [`DECISIONS.md`](DECISIONS.md) | Why things are the way they are (D001–D024) |
| [`CANONICALIZER_GUIDE.md`](CANONICALIZER_GUIDE.md) | How to write a canonicalizer |
| [`CONSTRAINTS.md`](CONSTRAINTS.md) | The hard nos |
| [`CHANGELOG.md`](CHANGELOG.md) | Full release history |
| [`docs/`](docs/) | mkdocs site: api, stores, adapters, policy, approvals, audit, fingerprinting, api-freeze, threat-model |

## What's out of scope

Rate limiting, auth and spend caps (Portkey / LiteLLM own that). Prompt-injection filtering (Lakera / Guardrails own that). AgentGuard does one thing.

## Contributing

See [`CONTRIBUTING.md`](CONTRIBUTING.md). Every PR must keep `pytest` and `ruff check` green, and must not worsen harness recall or the false-block rate.

## License

[Apache-2.0](LICENSE) · © Abhay Sachan
