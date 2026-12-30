# AgentGuard — A to Z

Everything about this project in one file: what it is, why it exists, how it
works, every version, every component, what is proven, and what is not.

**Project:** AgentGuard — idempotency SDK for AI agents
**Author:** Abhay Sachan · **License:** Apache-2.0
**Repo:** https://github.com/abhaysachan007/AgentGuard (branch `main`)
**Folder:** `D:\Volume E\PROJECTS\AgentGuard\`
**Version:** `1.0.0` — API frozen, **not yet published to PyPI**
**Last updated:** 2026-12-30

---

## A. What it is, in one paragraph

An AI agent sometimes does the same real-world action twice — books the same
flight, charges the same card, sends the same email. It happens when a request
is retried after a dropped acknowledgement, when a process crashes mid-execution,
or when one agent hands work to another. AgentGuard sits between the agent and
the action: the first call executes and the result is stored; every later call
with the *same intent* gets that stored result back instead of executing again.

One line of the pitch: **2 charges become 1 charge.**

## B. Why byte-hashing does not solve it

The obvious fix is to hash the request and dedup on the hash. It fails because
an LLM regenerates its tool call slightly differently each time — fields in a
new order, prose reworded, a fresh `request_id`, a new timestamp. Identical
intent, different bytes, different hash, so the duplicate sails through.

AgentGuard instead **canonicalizes business fields per action type** and hashes
only those. `{"passenger": "Ada", ...}` and `{"passenger": "ADA", ...,
"request_id": "req_b"}` produce the *same* key.

## C. The core idea — the idempotency key

```
key = SHA-256( action_type, resource, canonical(business_params), scope, dedup_window )
```

| Field | What it does |
|---|---|
| `action_type` | What kind of action — `book_flight`, `charge_card`, `send_email`. Picks the canonicalizer. |
| `resource` | Which endpoint/tool — `stripe.charges.create`. |
| `business_params` | The real parameters, after the canonicalizer strips volatile noise. |
| `scope` | Tenant or workflow-run id. Isolates *legitimate* repeats across different runs. |
| `dedup_window` | Optional coarse time bucket (`"2026-12-07"`) for time-bounded dedup. |

## D. How a call flows

1. Adapter extracts params → calls `Guard.run(action_type, resource, params, fn)`.
2. Guard builds the fingerprint → calls `store.try_claim(key)`.
3. **Won the race** → run `fn()` → `mark_succeeded` → return the result.
4. **Lost, status SUCCEEDED** → return the stored result (a replay).
5. **Lost, status IN_FLIGHT** → poll the store until SUCCEEDED or timeout.
6. **`fn` raised** → `mark_failed` (deletes the record) → re-raise.

Failures are never cached — a failed action must be retryable.

## E. The two metrics that define success

| Metric | Meaning | Current |
|---|---|---|
| **Recall** | Of true duplicates, how many were caught | **1.000** |
| **False-block rate** | Of genuinely distinct actions, how many were wrongly blocked | **0.000** |

False-block is the loud failure: it silently *drops a real action the user
wanted*. The project treats it as worse than a missed duplicate. Both are
enforced gates — run `python tests/harness.py`.

## F. Hard rules (from `CLAUDE.md` / `CONSTRAINTS.md`)

Never:
- Add a byte-hash fallback "in case canonicalization fails"
- Make the store fail-open
- Cache failures
- Merge across `scope` or `dedup_window` silently
- Call an LLM from inside the engine
- Import framework packages from `agentguard/` (only `adapters/` may)

## G. Version history — what shipped when

### `0.1.0` — 2026-12-07 · Initial release
The engine.
- Intent fingerprinter with built-in canonicalizers for flights and payments
- `Guard.run` — atomic first-writer-wins + in-flight replay
- Stores: SQLite, Memory, Postgres, Redis
- Adapters: LangChain, CrewAI, OpenAI tool-calling
- HTTP proxy mode (`python -m agentguard.proxy`)
- `@idempotent` decorator
- Confirm-on-destructive hook
- Fault-injection harness with recall / false-block / latency metrics
- **22 tests**

### `0.2.0` — 2026-12-08 · Async, more canonicalizers, more backends
- `AsyncGuard` — async variant of `Guard`
- `canonicalizers_ext.py` — orders, subscriptions, Slack messages, calendar
  events, SMS
- LlamaIndex adapter
- `benchmarks/` — latency benchmarks
- (same release train, v0.3-dev): **DynamoDB** store (conditional put) and
  **Cloudflare D1** store (stdlib urllib, zero deps)
- `agentguard.metrics` — Prometheus text rendering + audit-hook adapters
- `CANONICALIZER_GUIDE.md`; decisions D011–D014

### `0.7.0` — 2026-12-26 · Bulletproof core, everywhere agents run, policy, approvals
Covers v0.4 → v0.7.

**v0.4 — bulletproof core**
- Hypothesis property tests, a fuzz suite against malformed input
  (`inf`, `nan`, `None`, 100k-char strings), chaos tests (2/8/32 concurrent
  workers, store outage, skewed clocks)
- `otel.py` — optional OpenTelemetry tracing, no-op when absent
- `errors.py` — typed error hierarchy rooted at `AgentGuardError`
- `mypy.ini` strict; throughput benchmarks

**v0.5 — everywhere agents run**
- **MCP adapter** (server + client) — the highest-leverage one
- Adapters for AutoGen, Semantic Kernel, Pydantic AI, Haystack, LangGraph
- **TypeScript SDK** (`packages/agentguard-js`) — all 13 canonicalizers ported
- **34 adversarial golden vectors** (non-ASCII, CJK, emoji, half-cent amounts,
  exponent floats, malformed amounts) asserted by *both* SDKs — cross-language
  key equality is enforced

**v0.6 — policy DSL + opt-in semantic matching**
- `policy.py` — YAML/JSON DSL: `key_fields`, `ignore_fields`, `normalize`,
  `dedup_window`, `ttl_seconds`, `destructive`. Malformed policies raise at
  *load* time, never at run time.
- `semantic.py` — opt-in embedding-similarity matcher. Returns `review` or
  `distinct` only — **it can never block** (D016).

**v0.7 — approvals + audit export v1**
- `approval.py` — Webhook, Slack, Email, Callback, AutoApprove backends.
  Timeouts and delivery failures **fail closed** (D019).
- `audit_v1.py` — versioned audit schema with a SHA-256 **hash chain**. Results
  are digested, never stored, so trails cannot leak payloads.
- Sidecar `.anchor` file so end-of-file truncation is detectable (D018)
- `cli.py` — `agentguard verify <trail>` / `agentguard show <trail>`

**Breaking:** `amount: 10` and `amount: 10.0` now hash identically (D015) —
flush the dedup store on upgrade.
**Verified:** 210 tests, ruff clean, mypy clean across 38 files.

### `1.0.0` — 2026-12-26 · Shared store, enterprise, API freeze
Covers v0.8 → v1.0. The public surface in `docs/api-freeze.md` — **34 symbols** —
is now frozen under semver.

**Added**
- `agentguard.cloud` — multi-tenant dedup service over HTTP + a `RemoteStore`
  client. Stdlib only. Tenant records namespaced by authenticated tenant, API
  keys stored only as SHA-256 hashes, a 401 never echoes the presented key,
  redirects refused so the bearer token is not re-sent.
- `agentguard.enterprise` — OIDC verification, RBAC, retention sweeper. The
  default RSA verifier is stdlib-only and re-encodes the whole PKCS#1 block.
- TypeScript Postgres and Redis stores (Node SDK at parity)
- Eleven-example gallery, docs site (`mkdocs`), `docs/threat-model.md`
- `scripts/check_api_surface.py` with a committed snapshot, SBOM, dep scan
- CI `packaging` job that installs the built wheel into a clean venv
- Helm chart, Dockerfile, Terraform — **written but unverified**

**Breaking**
- Two different client `Idempotency-Key` values no longer collapse (the
  `http_request` canonicalizer dropped `_client_key`, so the proxy served the
  first response to a deliberately distinct second operation — a false block). See D022.
- `Guard` raises typed errors (`StorePersistError`, `InFlightTimeoutError`,
  `StoreError`). Each subclasses the builtin it replaces, so existing
  `except RuntimeError` / `except TimeoutError` handlers still work.

**Fixed**
- **An expired record let a destructive action execute with no approval.** The
  confirm gate asked `store.get(key) is None`; `SQLiteStore.get` applies no TTL
  filter, so an expired-but-unswept record skipped the prompt and `try_claim`
  then swept it and executed — one approval, two charges. The gate now hangs off
  `try_claim` winning. See D024.
- Proxy forwards `Idempotency-Key` upstream; oversized bodies drained (capped at
  8 MiB) before the 400; retention cuts a contiguous prefix instead of punching
  holes in the hash chain.

**Provisional:** `cloud` and `enterprise` are *outside* the v1.0 freeze and may
change in a minor release — neither has run against real infrastructure or a
real identity provider (D021).

### Post-1.0.0 security work — 2026-12-30 (unreleased, on `main`)
Two red-team passes over the whole codebase. **10 vulnerabilities fixed.** See
section P.

---

## H. Every module

### Core engine
| File | Role |
|---|---|
| `fingerprint.py` | Builds the key; holds the payment + flight canonicalizers |
| `canonicalizers.py` / `canonicalizers_ext.py` | Per-action-type field pickers |
| `guard.py` | Sync orchestrator; `DuplicateBlocked` |
| `aguard.py` | `AsyncGuard` — same guarantees, `async`/`await` |
| `store.py` | `Store` protocol, `Record`, `Status`, `SQLiteStore` |
| `decorator.py` | `@idempotent` |
| `errors.py` | Typed error hierarchy |
| `clock.py` | Clock-skew warning (warn-only, never a gate) |
| `semantic.py` | Opt-in embedding similarity — can never block |
| `policy.py` | YAML/JSON policy DSL |
| `approval.py` | Human-in-the-loop approvals; fails closed |
| `audit.py` / `audit_v1.py` | Audit sinks; hash-chained tamper-evident trail |
| `metrics.py` | Prometheus exposition + log hooks |
| `otel.py` | Optional OpenTelemetry tracing |
| `proxy.py` | HTTP shim for frameworkless callers |
| `cli.py` | `agentguard verify` / `agentguard show` |

### Stores (6 backends)
| Backend | Atomicity mechanism | Install |
|---|---|---|
| `MemoryStore` | In-process lock | built in |
| `SQLiteStore` | `INSERT OR IGNORE` | built in |
| `PostgresStore` | `INSERT … ON CONFLICT DO NOTHING RETURNING`, pooled | `agentguard[postgres]` |
| `RedisStore` | `SET NX` | `agentguard[redis]` |
| `DynamoDBStore` | `attribute_not_exists(pk)` condition | `agentguard[dynamodb]` |
| `D1Store` | `INSERT OR IGNORE` + `meta.changes` | `agentguard[d1]` (stdlib) |

Every backend must implement `try_claim` (atomic insert — `None` on win, the
existing `Record` on loss), `mark_succeeded`, `mark_failed`, `get`.

### Adapters (11)
`langchain` · `langgraph` · `crewai` · `autogen` · `openai_tools` ·
`llama_index` · `haystack` · `pydantic_ai` · `semantic_kernel` · `mcp` ·
`generic` (shared tool-wrapper the others build on)

MCP is the highest-leverage: `guard_mcp_server(server, guard=..., side_effecting={...})`
covers every listed tool. Read-only tools pass through untouched — deduping a
second legitimate read would return stale data.

### Cloud / enterprise (provisional)
`cloud/service.py` (multi-tenant HTTP dedup service) · `cloud/remote_store.py`
(client) · `cloud/dashboard.py` · `cloud/metering.py` ·
`enterprise/sso.py` (OIDC/JWT) · `enterprise/rbac.py` · `enterprise/retention.py`

## I. The 13 built-in canonicalizers

`book_flight` · `charge_card` · `payment` · `create_order` · `place_order` ·
`create_subscription` · `subscribe` · `send_email` · `send_slack` ·
`slack_message` · `send_sms` · `create_calendar_event` · `http_request`

The default canonicalizer (for unregistered action types) strips: `timestamp`,
`ts`, `time`, `now`, `request_id`, `req_id`, `trace_id`, `correlation_id`,
`idempotency_key`, `nonce`, `uuid`, `attempt`, `retry_count`.

Writing your own: see `CANONICALIZER_GUIDE.md`. Rule from `CLAUDE.md` — every new
canonicalizer needs **at least two tests**: a same-intent collision and a
legit-different divergence.

## J. Install and extras

```bash
pip install agentguard            # zero required dependencies
```

| Extra | Pulls in | For |
|---|---|---|
| `postgres` | `psycopg[binary]`, `psycopg_pool` | Postgres store |
| `redis` | `redis>=5.0` | Redis store |
| `dynamodb` | `boto3` | DynamoDB store |
| `d1` | *(nothing — stdlib)* | Cloudflare D1 |
| `otel` | OpenTelemetry API+SDK | Tracing |
| `policy` | `PyYAML` | YAML policies (JSON needs nothing) |
| `crypto` / `enterprise` | `cryptography` | Faster/stricter RSA |
| `docs` | `mkdocs`, `mkdocs-material` | Docs site |
| `dev` | pytest, ruff, hypothesis, mypy, types-PyYAML | Development |

`agentguard.cloud` deliberately has **no extra** — it is stdlib-only
(`http.server`, `urllib`, `sqlite3`).

Console scripts: `agentguard`, `agentguard-proxy`.
Python `>=3.10`; CI tests 3.10, 3.11, 3.12.

## K. Minimal usage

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

Run the demo: `python -m agentguard` (the 20-second 2-charges→1-charge pitch).

## L. TypeScript SDK

`packages/agentguard-js` produces **byte-identical keys** to the Python SDK, so a
Python→Node handoff of the same intent does not double-execute. It has `Guard`,
`MemoryStore`, Postgres + Redis stores, the fingerprinter, all 13 canonicalizers,
and Vercel AI SDK + LangChain.js adapters. Parity is enforced by 34 shared golden
vectors plus 6 equivalence pairs, asserted in both test suites.

**Consequence:** any change to key construction must land in *both* SDKs
simultaneously, or the golden vectors fail. (This is exactly why a proposed
`Decimal` rounding change to payments was reverted — see `handoff.md` §5.)

## M. Testing

| Thing | Value |
|---|---|
| Test files | 38 |
| Tests passing | **387** |
| Runtime | ~20 s |
| Type checking | `mypy --strict` clean, 48 source files |
| Lint | `ruff check .` clean (line length 100) |
| Harness recall | 1.000 |
| Harness false-block rate | 0.000 |

Notable suites: `test_48h_demo.py` (the acceptance gate), `test_property.py`
(Hypothesis), `test_fuzz.py` (malformed input), `test_chaos.py` (2/8/32
concurrent workers, store outage, clock skew), `test_cross_language_keys.py`
(Python≡TS golden vectors), `test_concurrency.py`, `test_fault_injection.py`,
`test_stale_recovery.py`.

Commands:
```bash
PYTHONPATH=. python -m pytest tests/ -q
python -m mypy agentguard --strict
python -m ruff check .
PYTHONPATH=. python tests/harness.py
```

## N. Performance (measured on this machine)

| Backend | p50 | p99 | p99.9 |
|---|---|---|---|
| MemoryStore | 31 μs | 123 μs | 434 μs |
| SQLiteStore (`:memory:`) | 68 μs | 158 μs | 542 μs |
| SQLiteStore (disk) | 130 μs | 236 μs | 863 μs |

Fresh numbers: `python benchmarks/bench_latency.py`.

## O. Security posture

**Audited clean:**
- `enterprise/sso.py` — `alg=none` stripped and re-checked, RS-only allowlist (no
  HMAC/RSA confusion), full EMSA-PKCS1-v1_5 block rebuilt and compared with
  `hmac.compare_digest` (Bleichenbacher-safe), 2048-bit modulus floor,
  `exp`/`nbf`/`iss`/`aud` all enforced, signature verified *before* claims are
  trusted, JWKS forced to https, `kid` must exist in the configured JWKS (not
  token-supplied). SAML rejects `DOCTYPE`/`ENTITY` (XXE).
- `enterprise/rbac.py` — deny-by-default; unknown roles grant nothing.
- `stores/postgres.py`, `stores/dynamodb.py` — fully parameterized and atomic.
- `cloud/service.py` — constant-time auth, body drain capped at 8 MiB,
  charset-constrained tenant ids. `cloud/dashboard.py` — `html.escape` throughout.
- `approval.py` — fails closed on every timeout/error path.
- **No `eval`, `exec`, `pickle`, `os.system`, `subprocess`, `yaml.load`, or
  `marshal` anywhere in `agentguard/`.**

**Threat model:** `docs/threat-model.md`. **Policy:** `SECURITY.md`.

## P. Vulnerabilities found and fixed (2026-12-30)

| # | Module | Severity | Issue | Fix |
|---|---|---|---|---|
| 1 | `proxy.py` | Medium | Followed upstream 3xx redirects → SSRF to internal/metadata hosts | `_NoRedirect` opener |
| 2 | `cli.py` | Low | Printed raw trail fields → ANSI escape injection | Control chars → U+FFFD |
| 3 | `aguard.py` | **High** | Pre-claim `get()` skipped the confirm hook on an expired record → approval bypass, double charge | Gate off the winning claim |
| 4 | `stores/d1.py` | **High** | 1-second wall-clock heuristic for "did I insert?" → two retries both won, executed twice | Use INSERT `meta.changes` |
| 5 | `fingerprint.py` | Medium | `default=str` coerced non-JSON params → `datetime` collided with its `str()`; two objects got different keys | Raise `CanonicalizerError` |
| 6 | `metrics.py` | Medium | Prometheus label injection via tool-derived `action_type` on public `/metrics` | Escape `\`, `"`, newline |
| 7 | `stores/redis_store.py` | Medium | `mark_succeeded` dropped the dedup TTL → permanent keys, replay past window | `keepttl=True` |
| 8 | `approval.py` | Low | Unencoded `action_type` in the poll URL → path/query injection | Percent-encode |
| 9 | `adapters/langchain.py` | Low | Capture/patch attribute mismatch → `run → _run → run` recursion | Patch the captured attribute |
| 10 | `adapters/mcp.py` | Low | Blanket `__getattr__` silently proxies unguarded entrypoints | Documented (no speculative block-list) |

All ten are pinned with regression tests.

## Q. Key design decisions (`DECISIONS.md`, D001–D024)

Highlights:
- **D015** — `amount: 10` and `amount: 10.0` hash identically (JavaScript has one
  number type; without this a Python→TS handoff double-executes)
- **D016** — semantic matching can return `review` or `distinct` only; it can
  never block
- **D018** — sidecar `.anchor` so audit-trail truncation is detectable
- **D019** — approvals fail closed; an unapproved charge is worse than a missed one
- **D021** — `cloud` and `enterprise` ship provisional, outside the v1.0 freeze
- **D022** — distinct client `Idempotency-Key` values must not collapse
- **D024** — the confirm gate hangs off winning the claim, not off a prior `get()`

## R. What is explicitly out of scope

- Rate limiting, auth, spend caps → Portkey / LiteLLM own that
- Prompt-injection filtering → Lakera / Guardrails own that

## S. Documentation map

| File | What it covers |
|---|---|
| `README.md` | The pitch, quickstart, adapters, TS SDK |
| `ARCHITECTURE.md` | Layer map, components, call flow, backend contract |
| `DECISIONS.md` | Why things are the way they are (D001–D024) |
| `CONSTRAINTS.md` | Hard nos |
| `CANONICALIZER_GUIDE.md` | How to write a canonicalizer |
| `CHANGELOG.md` | Full release history |
| `FINAL-REPORT.md` | Living state table + per-session log |
| `handoff.md` | Cold-start context for the next session |
| `SECURITY.md`, `docs/threat-model.md` | Security policy and threat model |
| `docs/` | mkdocs site: api, stores, adapters, policy, approvals, audit, fingerprinting, api-freeze |
| `BUGS.md`, `ROLLBACK.md`, `CHECKLIST.md` | Bug log, rollback plan, change checklist |

## T. Current blockers (all need a human, not an agent)

| Item | Why blocked |
|---|---|
| **PyPI publish** | Needs Abhay's account + API token. Name `agentguard` confirmed free. No publish workflow in CI — it is manual via `uv build` + `uv publish`. |
| npm publish (TS SDK) | Needs an npm account |
| README GIF | Needs his screen recording |
| LangChain / CrewAI upstream PRs | Not opened |
| `enterprise` validation | Needs a real identity provider |
| Deploy artifacts | No Docker/Kubernetes/Helm on this machine — Helm chart, Dockerfile and Terraform are written but **never applied** |
| External security review | Not done; both audits so far were self-conducted |
| Real users | None yet |

`PUSH.md` is **stale** — it still describes creating the repo and claims 29
tests. It should be rewritten as a PyPI/npm release runbook.

## U. The honest hard part

Not the plumbing. The **false-block rate**. The fingerprint must be loose enough
to catch a reworded retry yet tight enough to let a genuine repeat purchase
through, and that boundary is action-specific. The real product is the per-action
canonicalization library plus the `scope` / `dedup_window` semantics that let
users tune it.
