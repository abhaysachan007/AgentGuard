# ROADMAP

Scoped atomic tasks. One feature per prompt. Don't batch.

## Shipped

- [x] Engine: fingerprinter + SQLite store + atomic first-writer-wins
- [x] 48h demo as passing test
- [x] Record/replay with TTL
- [x] In-flight concurrency (one executes, waiters replay)
- [x] Postgres backend
- [x] Redis backend
- [x] Memory backend
- [x] LangChain adapter
- [x] CrewAI adapter
- [x] OpenAI-tools adapter
- [x] `@idempotent` decorator
- [x] Confirm-on-destructive hook
- [x] Per-action-type canonicalizers (flight, payment, email, http)
- [x] HTTP proxy mode
- [x] Fault-injection harness + metrics
- [x] Hardening tests (clock skew, store failure, stale in_flight)

## v0.1 (next)

- [ ] README GIF — literal 20-sec screencap
- [ ] `pip install agentguard` — PyPI publish
- [ ] `git init` + first commit + push to GitHub
- [ ] LangChain cookbook PR
- [ ] CrewAI tools PR
- [ ] Launch post: "The day our agent booked the same flight twice"
- [ ] Launch post: "Why hashing request bytes fails for agents"
- [ ] Show HN, r/LocalLLaMA, r/LLMDevs threads

## v0.2 (hardening) — SHIPPED

- [x] `mark_succeeded` retry with backoff (fixes R004)
- [x] Connection pooling for `PostgresStore`
- [x] Clock-skew mitigation docs + optional NTP check on startup
- [x] Audit-export hook (JSONL for Valiron ingestion)
- [x] LlamaIndex adapter
- [x] AsyncIO variant of `Guard.run` (`AsyncGuard`)

## v0.3 (distribution + observability) — SHIPPED in-tree

- [x] DynamoDB backend
- [x] Cloudflare D1 backend
- [x] Prometheus metrics + structured logging
- [x] Canonicalizer authoring guide
- [x] Explicit stale-in-flight recovery tests

## v0.4+ (post-launch, demand-gated)

- [ ] Hosted dedup store (Postgres + REST) — the monetization layer
- [ ] On-prem Postgres installer
- [ ] TS/Node thin client — only if Node demand shows up (Decision D013)

## Backlog

- [ ] DynamoDB backend
- [ ] Cloudflare D1 backend
- [ ] gRPC proxy variant
- [ ] Rate-limited retry semantics (opt-in cache of specific failures)

## v0.4 (bulletproof core) — SHIPPED 2026-12-26

- [x] Hypothesis property tests for fingerprint invariants
- [x] Canonicalizer fuzzing (malformed input never crashes un-typed)
- [x] Chaos suite: concurrent workers, store outage, clock skew
- [x] OpenTelemetry tracing as an optional extra (`agentguard[otel]`)
- [x] Typed error hierarchy (`agentguard/errors.py`)
- [x] `mypy --strict` clean across the package
- [x] Throughput benchmark writing `benchmarks/results.json`
- [ ] Chaos matrix against real Postgres/Redis in CI — *CI job written; never
      executed, no Postgres or Redis on this machine*

## v0.5 (everywhere agents run) — SHIPPED 2026-12-26

- [x] MCP guard (server + client), read-only tools never deduped
- [x] AutoGen, Semantic Kernel, Pydantic AI, Haystack, LangGraph adapters
- [x] TypeScript SDK `packages/agentguard-js` (Guard, MemoryStore, adapters)
- [x] Cross-language key equality enforced by 34 adversarial golden vectors
- [x] Example gallery, one runnable example per adapter

## v0.6 (policy DSL + opt-in semantic matching) — SHIPPED 2026-12-26

- [x] YAML/JSON policy DSL, validated at load time
- [x] Policy wired into `Guard` (window, TTL, destructive)
- [x] Opt-in semantic matcher — review-only, can never block
- [x] Evaluation harness reporting precision/recall per threshold
- [ ] Real-embedding evaluation — *stand-in embedder only; needs a real model
      and a real corpus before any accuracy claim*

## v0.7 (human approvals + audit export v1) — SHIPPED 2026-12-26

- [x] Webhook, Slack, email and callback approval backends
- [x] Timeouts fail closed; replays never re-prompt
- [x] Versioned audit schema with SHA-256 hash chain
- [x] Tail-truncation detection via sidecar anchor
- [x] `agentguard verify` / `agentguard show` CLI
- [ ] Signed audit trails — *deferred to v0.9; the chain is tamper-evident,
      not tamper-proof*

## v0.8 — shared store over HTTP — SHIPPED

- [x] Multi-tenant dedup service (`agentguard.cloud.service`), stdlib only
- [x] `RemoteStore` implementing the `Store` protocol, fail-safe on every path
- [x] Tenant namespacing, SHA-256 key hashes, constant-time compare
- [x] Rate limiting against an injected clock; 401s never echo the key
- [x] Redirects refused so the bearer token is not re-sent
- [x] Per-tenant metering and a dashboard that escapes tenant ids
- [x] Dockerfile, docker-compose, Terraform — *written, never applied*

## v0.9 — enterprise hardening — SHIPPED

- [x] OIDC verification: `alg: none` in any casing, algorithm confusion,
      unknown/missing `kid`, issuer, audience, `exp`, `nbf`, short moduli
- [x] Stdlib RSA verifier that re-encodes the whole PKCS#1 block
- [x] RBAC and a retention sweeper that cuts a contiguous prefix
- [x] CycloneDX SBOM; OSV scan that separates our closure from the environment
- [x] STRIDE threat model citing real modules
- [x] Helm chart — *written, never rendered; no Helm on the build machine*
- [ ] Signed audit trails — *still deferred; needs a key the project does not have*

## v1.0 — API freeze — SHIPPED

- [x] 34-symbol public surface frozen, with a committed snapshot and a checker
      that fails CI on removal, signature change, or enum change
- [x] `cloud` and `enterprise` published provisional, outside the freeze (D021)
- [x] A changed dedup key is documented as breaking, always (D022)
- [x] Documentation site; 43 doc examples executed and matched verbatim
- [x] Release-notes generator and a signed-release procedure
- [x] `packaging` CI job installing the wheel into a clean venv

## What 1.0 does not mean

Being honest about the frozen label:

- No production users. The API is stable; the operational record is empty.
- `cloud` has never served a request outside this machine's loopback.
- `enterprise` has never met a real identity provider.
- The Helm chart, Dockerfile and Terraform have never been applied.
- The semantic evaluation uses a stand-in embedder, so its precision and
  recall are not a claim about any real model.

## Still blocked on a human

These need an account, a credential, or a person — no agent can do them.

- [ ] `git commit` + `gh repo create` + push
- [ ] PyPI publish (`agentguard`) and npm publish (`agentguard`)
- [ ] README GIF screencap
- [ ] LangChain cookbook PR, CrewAI tools PR
- [ ] Show HN + Reddit threads
- [ ] Slack app + webhook for the approval demo
- [ ] A real embedding model for the semantic evaluation
- [ ] Docker/Kubernetes to validate the deploy artifacts and Helm chart
- [ ] An external security review
- [ ] Actual users
