# Changelog

All notable changes to AgentGuard.

Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
This project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.0.0] — 2026-12-26

Covers v0.8 (shared store over HTTP) through v1.0 (API freeze). The public
surface named in `docs/api-freeze.md` is now frozen under semver.

### Breaking

- **Two different client `Idempotency-Key` values no longer collapse.** The
  `http_request` canonicalizer dropped `_client_key`, so the proxy served the
  first response to a deliberately distinct second operation — a false block,
  the metric this project treats as loudest. Keys for proxied requests that
  carry an `Idempotency-Key` therefore change. Flush the dedup store for
  `http_request` intents on upgrade, or accept one duplicate per affected
  intent. Non-proxied `http_request` keys are unchanged. See D022.
- **`Guard` now raises typed errors instead of bare ones.** `StorePersistError`
  replaces `RuntimeError` on exhausted persist retries, `InFlightTimeoutError`
  replaces `TimeoutError`, and `StoreError` replaces the mid-wait
  `RuntimeError`. Each subclasses the builtin it replaces, so existing
  `except RuntimeError` / `except TimeoutError` handlers keep working.

### Fixed

- **An expired record let a destructive action execute with no approval.** The
  confirm gate asked `store.get(key) is None` to predict whether the action
  would run. `SQLiteStore.get` applies no TTL filter, so an expired-but-unswept
  record skipped the prompt and `try_claim` then swept that row and executed:
  one approval, two charges, the second silent and unapproved. The gate now
  hangs off `try_claim` winning the claim, which is the only authoritative
  signal that the action will run. A denial or a raising backend releases the
  claim so the intent is not wedged. See D024.
- The proxy now forwards `Idempotency-Key` upstream, so an upstream honouring
  it dedups too if the local record is ever lost.
- Oversized request bodies are drained (capped at 8 MiB) before the 400, so the
  client receives the response instead of a connection reset.
- Retention cuts a contiguous prefix rather than filtering by timestamp, which
  punched holes in the hash chain; it checks the `.anchor`, logs before
  deleting, and replaces the trail atomically.

### Added

- `agentguard.cloud` — a multi-tenant dedup service over HTTP and a
  `RemoteStore` client implementing the `Store` protocol. Stdlib only. Tenant
  records are namespaced by the authenticated tenant, API keys are stored only
  as SHA-256 hashes, a 401 never echoes the presented key, and redirects are
  refused so the bearer token is not re-sent.
- `agentguard.enterprise` — OIDC verification, RBAC, and a retention sweeper.
  The default RSA verifier is stdlib-only and re-encodes the whole PKCS#1
  block; `cryptography` is optional behind the new `crypto` extra.
- TypeScript Postgres and Redis stores, bringing the Node SDK to parity.
- An eleven-example gallery covering every adapter.
- A documentation site (`mkdocs.yml`, `docs/`), `docs/api-freeze.md`,
  `docs/threat-model.md`, and the `docs` extra.
- `scripts/check_api_surface.py` with a committed snapshot, `scripts/sbom.py`,
  `scripts/dep_scan.py`, and `scripts/release_notes.py`.
- CI gains a `packaging` job that installs the built wheel into a clean venv,
  plus `mypy`, the acceptance harness, and the API-surface check.
- Helm chart, Dockerfile and Terraform under `deploy/` and `charts/` —
  **written but unverified**: no Docker, Kubernetes or Helm on the build machine.

### Notes

- `agentguard.cloud` and `agentguard.enterprise` ship **provisional**: they are
  outside the v1.0 freeze and may change in a minor release, because neither has
  yet run against real infrastructure or a real identity provider. See D021.

## [0.7.0] — 2026-12-26

Covers v0.4 (bulletproof core) through v0.7 (approvals + audit export v1).

### Breaking
- **Dedup keys change for any action whose params contained an integral float.**
  `amount: 10` and `amount: 10.0` now hash identically (see D015). Flush the
  dedup store on upgrade, or accept one re-execution per affected intent.

### Added — v0.4 bulletproof core
- `tests/test_property.py` — Hypothesis property tests: volatile fields never
  change the key, field order never changes the key, distinct intents never
  collide. Requires `agentguard[dev]`.
- `tests/test_fuzz.py` — every canonicalizer against malformed input
  (`inf`, `nan`, `None`, nested objects, 100k-char strings). Crashes are
  failures; typed `TypeError`/`ValueError` are acceptable.
- `tests/test_chaos.py` — 2/8/32 concurrent workers on one intent, store
  outage fails safe, skewed-clock stale records still expire.
- `agentguard/otel.py` — optional OpenTelemetry tracing, a no-op when the
  package is absent. `pip install 'agentguard[otel]'`.
- `agentguard/errors.py` — typed error hierarchy rooted at `AgentGuardError`.
- `mypy.ini` — strict config; the package is strict-clean.
- `benchmarks/bench_throughput.py` — concurrent throughput per backend,
  writes `benchmarks/results.json`.
- `scripts/update_readme_bench.py` — regenerates the README table from it.

### Added — v0.5 everywhere agents run
- `agentguard/adapters/mcp.py` — MCP guard, server and client side. Read-only
  MCP tools are never deduped; only listed side-effecting tools are.
- Adapters for AutoGen, Semantic Kernel, Pydantic AI, Haystack and LangGraph,
  over a shared `adapters/generic.py` tool-wrapper.
- `packages/agentguard-js/` — TypeScript SDK (`agentguard` on npm) with
  `Guard`, `MemoryStore`, the fingerprinter, and Vercel AI SDK + LangChain.js
  adapters. All 13 Python canonicalizers ported.
- `scripts/gen_key_vectors.py` + `tests/fixtures/key_vectors.json` — 34
  adversarial golden vectors (non-ASCII, CJK, emoji, half-cent amounts,
  exponent floats, malformed amounts, empty params) asserted by both the
  Python and the Node suite. Cross-language key equality is now enforced.

### Added — v0.6 policy DSL + opt-in semantic matching
- `agentguard/policy.py` — YAML/JSON policy DSL with `key_fields`,
  `ignore_fields`, `normalize`, `dedup_window`, `ttl_seconds`, `destructive`.
  Malformed policies raise `PolicyError` at load time, never at run time.
  `pip install 'agentguard[policy]'` for YAML; JSON needs nothing.
- `Guard(policy=...)` — applies the policy's window, TTL and destructive flag.
- `agentguard/semantic.py` — opt-in embedding-similarity matcher. Returns
  `review` or `distinct` only; it can never block (D016).
- `benchmarks/eval_semantic.py` — precision/recall per threshold. Ships with a
  deterministic stand-in embedder; its scores are NOT a claim about real-model
  accuracy.

### Added — v0.7 approvals + audit export v1
- `agentguard/approval.py` — `WebhookApproval`, `SlackApproval`,
  `EmailApproval`, `CallbackApproval`, `AutoApprove`, and a `confirm_hook`
  adapter. Timeouts and delivery failures fail closed (D019). An approval is
  asked once on first execution; replays never re-prompt.
- `agentguard/audit_v1.py` — versioned audit schema with a SHA-256 hash chain.
  Results are digested, never stored, so trails cannot leak payloads.
- Sidecar `.anchor` file so end-of-file truncation is detected (D018).
- `agentguard/cli.py` — `agentguard verify <trail>` (exit 1 on a broken chain)
  and `agentguard show <trail>`.

### Fixed
- Payment canonicalizer raised `OverflowError` on `inf`/`nan` amounts. Found by
  the new fuzz suite.
- `Guard(policy=...)` validated `dedup_window`, `ttl_seconds` and `destructive`
  and then ignored all three — a `daily` window deduped forever (D017).
- `confirm_hook` built every `ApprovalRequest` with an empty `key`, so polling
  backends polled one shared id and an approval could satisfy a different
  action. Each request now gets its own id.
- `benchmarks/eval_semantic.py` used `hash()`, which is salted per process, so
  its "deterministic" scores differed between runs. Now `zlib.crc32`.
- Late-binding closure bugs in `bench_throughput.py` and
  `tests/test_hardening.py` (caught by ruff B023).

### Verified
- 210 tests pass; `ruff check` clean; `mypy --config-file mypy.ini` clean
  across 38 source files.
- `tests/harness.py`: recall 1.000, false_block_rate 0.000.
- Cross-language parity: 34 vectors + 6 equivalence pairs match in both SDKs.

## [0.2.0] — 2026-12-08

### Added in v0.3-dev (same release train)
- `agentguard.stores.DynamoDBStore` — DynamoDB backend via boto3
  (conditional put for atomicity). Install: `pip install 'agentguard[dynamodb]'`.
- `agentguard.stores.D1Store` — Cloudflare D1 backend over Workers REST API.
  Zero extra deps (stdlib urllib). Install: `pip install 'agentguard[d1]'`.
- `agentguard.metrics` — `Metrics` collector with Prometheus text/plain
  rendering, plus `metrics_audit_hook()` and `structured_log_hook()` adapters.
- `CANONICALIZER_GUIDE.md` — how to write a per-action canonicalizer.
- `tests/test_stale_recovery.py` — explicit policy for crashed `IN_FLIGHT` rows.
- `psycopg_pool>=3.2` now in `[postgres]` extras.
- Decisions D011–D014 logged (SDK-first launch, charge_card headlines,
  no TS/Node yet, AgentGuard ships before Valiron v0.3).

### Added in v0.2 core
- `AsyncGuard` — async variant of `Guard` for use with `asyncio`.
- `agentguard/canonicalizers_ext.py` — canonicalizers for orders, subscriptions,
  Slack messages, calendar events, SMS.
- `agentguard/adapters/llama_index.py` — LlamaIndex tool wrapper.
- `benchmarks/` — latency benchmarks for SQLite, Memory stores.

## [0.1.0] — 2026-12-07

Initial release.

### Added
- Intent-based fingerprinter (`agentguard/fingerprint.py`) with built-in
  canonicalizers for flights and payments.
- `Guard.run` — orchestrator with atomic first-writer-wins and in-flight replay.
- `SQLiteStore`, `MemoryStore`, `PostgresStore`, `RedisStore`.
- Adapters for LangChain, CrewAI, OpenAI tool-calling.
- HTTP proxy mode (`python -m agentguard.proxy`).
- `@idempotent` decorator.
- Confirm-on-destructive hook.
- Fault-injection harness with recall / false-block / latency metrics.
- 22 passing tests across the 48h demo, concurrency, fault injection,
  hardening (clock skew, store failure, stale in-flight), and adapters.
