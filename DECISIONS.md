# DECISIONS

Why each choice, not just what. Append-only log.

## 2026-12-07 — Repo kickoff

### D001: Separate repo from Valiron
- **Decision:** AgentGuard is its own repo.
- **Why:** Different product (enforcement vs evidence), different buyer, different distribution (OSS SDK vs compliance pipeline). Merging confuses the pitch.
- **Reconsider if:** Valiron consumes AgentGuard's audit trail heavily and version lockstep hurts.

### D002: Intent fingerprint, not byte hash
- **Decision:** `SHA-256(action_type, resource, canonical(business_params), scope, dedup_window)`.
- **Why:** Agents regenerate JSON differently each try. Byte hashing misses every real-world duplicate. Bytes are the problem, not the solution.
- **Reconsider if:** benchmark shows per-action canonicalizers catch nothing byte-hashing missed.

### D003: SDK-first for v0.1 (not proxy)
- **Decision:** Ship the Python SDK before the HTTP proxy.
- **Why:** Teams don't route prod agent traffic through unknown infra. In-process library is a trust-free install.
- **Reconsider if:** adoption blocks on "but I use framework X without a hook" — then proxy becomes the headline.

### D004: LangChain adapter first
- **Decision:** `agentguard/adapters/langchain.py` is the reference adapter.
- **Why:** Biggest ecosystem; `wrap_tool_call` hook already exists; cookbook PRs reach the most eyes.
- **Reconsider if:** CrewAI threads on r/LLMDevs show more unresolved duplicate-side-effect pain.

### D005: Payment + flight canonicalizers first
- **Decision:** `charge_card`, `book_flight` ship built-in; `send_email`, `http_request` next.
- **Why:** "$1000 → $500" is the sharpest demo. Payment is where duplicates cost real money.

### D006: SQLite for dev, Postgres + Redis for prod
- **Decision:** Three backends; same `Store` Protocol.
- **Why:** SQLite is zero-setup for the README demo. Postgres is the durable prod default. Redis is for latency-sensitive dedup.
- **Reconsider if:** users want DynamoDB / Cloudflare D1 — same Protocol, add as extras.

### D007: `mark_failed` deletes, not caches
- **Decision:** A failed execution removes the dedup record.
- **Why:** Caching failures means a retry after a transient outage never fires. We cache successes only.
- **Reconsider if:** users want "never retry after this error" semantics — add an opt-in flag.

### D008: Fail-safe on store failure
- **Decision:** Unreachable store → raise, never execute.
- **Why:** The whole guarantee is "execute at most once." Fail-open is the exact anti-feature.

### D009: Python 3.10+, no TS SDK yet
- **Decision:** Ship Python; TS/Node only after the engine stabilizes.
- **Why:** Most agent frameworks are Python-first. One language keeps the canonicalizer library canonical.

### D010: Apache-2.0
- **Decision:** Permissive license.
- **Why:** Frameworks won't bundle GPL. Hosted layer is paid; OSS core must be frictionless to adopt.

## 2026-12-08 — v0.2 launch decisions (dev-plan open questions)

### D011: SDK-first stays the launch default
- **Decision:** Launch v0.2 with SDK as the hero story; proxy mode is a footnote.
- **Why:** In-process library is a trust-free install — teams won't route prod
  agent traffic through unknown infra on a stranger's say-so. The 20-second
  demo is sharper when it's `pip install + decorator`, not `start a server`.
- **Reconsider if:** adoption blocks on "but my framework has no hook."

### D012: `charge_card` headlines the launch demo
- **Decision:** Lead with the $500 → $1000 payment case; flight booking is
  secondary.
- **Why:** Money talks louder than seat assignments. "Your agent charged me
  twice" is a story every reader has lived or feared.

### D013: Hold the TS/Node client
- **Decision:** No TS SDK until Node-demand issues show up.
- **Why:** Python-first keeps the canonicalizer library canonical. A thin
  TS client without a battle-tested engine beneath it becomes the
  bug-report surface.

### D014: Launch AgentGuard BEFORE Valiron v0.3
- **Decision:** AgentGuard ships first; Valiron v0.3 consumes the audit-export
  hook afterward.
- **Why:** Simpler story per launch. One product per post. Cross-reference
  happens in week-2 content, not day-one.

## 2026-12-26 — v0.4 → v0.7 decisions

### D015: Integral floats collapse to ints before hashing
- **Decision:** `_normalize_numbers` in `fingerprint.py` converts any float whose
  `.is_integer()` is true into an `int` before the canonical JSON is built.
  `amount: 10` and `amount: 10.0` therefore produce the same key.
- **Why:** Two reasons, and the second is the forcing one.
  1. Semantically they *are* the same intent. Collapsing them is what an
     intent fingerprinter should do; keeping them apart was a byte-level
     artifact leaking through.
  2. JavaScript has a single number type and cannot distinguish `10` from
     `10.0`. Without this, the Python and TS SDKs produced different keys for
     the same action, so a Python→Node handoff would double-execute — exactly
     the failure this product exists to prevent.
- **Cost:** **This is a breaking key change.** Any stored dedup record whose
  params contained an integral float now hashes differently, so the first call
  after upgrading re-executes. Flush the dedup store on upgrade, or accept one
  duplicate per affected intent.
- **Reconsider if:** never, while a non-Python SDK is supported.

### D016: Semantic matching can ask for review, never block
- **Decision:** `SemanticMatcher.check()` returns only `review` or `distinct`.
  There is no `blocked` state, and the matcher is wired as an *audit* hook —
  after the deterministic decision — not as a gate before it.
- **Why:** A false block is this project's loudest failure. An embedding
  similarity score is a guess; a guess must never stop a legitimate first-time
  action. Deterministic fingerprinting stays the only thing that can block.
- **Reconsider if:** a real evaluation on a real embedding model shows a
  threshold with zero false positives across a large corpus — and even then,
  review-with-auto-approve is the safer shape than blocking.

### D017: A policy's dedup_window, ttl_seconds and destructive reach Guard
- **Decision:** `Guard(policy=...)` applies the window as the `dedup_window`
  when the caller passes none, uses the policy TTL for the claim, and adds
  policy-flagged actions to `destructive_actions`.
- **Why:** The first cut validated these three fields and then ignored them.
  A `dedup_window: daily` that silently dedups forever is a false block, and
  it violated the project's own "never merge across dedup_window silently".
  Validating a field and not honouring it is worse than not offering it.
- **Note:** An explicit `dedup_window=` argument still wins over the policy.

### D018: The audit trail carries a sidecar anchor
- **Decision:** `HashChainSink` writes `<trail>.anchor` holding the entry count
  and the latest hash; `verify_chain` compares against it when present.
- **Why:** A hash chain detects edits and deletions in the middle, but deleting
  entries off the *end* leaves a shorter chain that is still internally
  consistent. Truncation — the easiest tampering to perform — was invisible.
- **Honest limit:** This is tamper-EVIDENT, not tamper-proof. Whoever can
  rewrite the trail can rewrite the anchor. Signing is what would change that.

### D019: Approvals fail closed, always
- **Decision:** An approval that times out, errors, or cannot be delivered
  returns not-approved, and the action does not run.
- **Why:** Same logic as the store never failing open. An unapproved charge
  that does not happen is a retry; one that happens is a refund and an apology.
- **Corollary:** An approval is asked once, on first execution. A replay returns
  the stored result and never re-prompts a human — that is the point of dedup.

### D020: The TS SDK carries a Python-json compatibility layer
- **Decision:** `packages/agentguard-js/src/fingerprint.ts` reimplements
  `json.dumps(ensure_ascii=True)` escaping, Python's `repr(float)`, and
  banker's rounding, rather than using `JSON.stringify` and `Math.round`.
- **Why:** Cross-language key equality is the whole value of a second SDK. The
  divergences are not theoretical: `"José"`, `10.125`, `1e16` and `Number("")`
  each produced a different key in the naive implementation. Found by adding
  adversarial golden vectors, not by reasoning.
- **Enforcement:** `scripts/gen_key_vectors.py` is the source of truth. Both
  suites assert against its output, so either SDK drifting fails a test.
- **Reverses D013** ("hold the TS/Node client"), which the v1.0 roadmap
  superseded.

### D021: v1.0 freezes the core only; cloud and enterprise ship provisional
- **Decision:** The semver guarantee at 1.0 covers `fingerprint`, `Guard`, the
  `Store` protocol, the canonicalizer registry, `policy`, `approval`,
  `audit_v1`, `errors` and the adapters. `agentguard.cloud` and
  `agentguard.enterprise` are published as **provisional**: their APIs and the
  cloud HTTP wire format may change in a minor release.
- **Why:** Freezing an interface that has never run against real
  infrastructure is how a project ends up supporting a mistake for years.
  Neither subpackage has met the thing it abstracts — no Kubernetes, Postgres,
  Redis or identity provider exists on the machine that built them. The core,
  by contrast, has been exercised under concurrency, fuzzing, property tests
  and two independent SDK implementations.
- **How to apply:** A breaking change to a provisional module needs a
  CHANGELOG note, not a major bump. Promoting either to frozen requires it to
  have run against the real dependency first.

### D022: A changed dedup key is a breaking change, always
- **Decision:** Any change to canonicalization, the key formula, or a
  canonicalizer's field selection is breaking, even when no function signature
  moves and every test passes.
- **Why:** The key is the real public API. A changed key does not raise — it
  silently re-executes actions a customer already paid for. D015 is the worked
  example: collapsing integral floats was a one-line change with no signature
  impact, and it invalidated every stored key for the affected intents.
- **How to apply:** Such a change requires a major bump, a CHANGELOG
  **Breaking** entry, and explicit upgrade instructions saying whether to flush
  the store or accept one duplicate per affected intent.

### D023: The hand-rolled RSA verifier is the default, `cryptography` optional
- **Decision:** `RSAPKCS1Verifier` (stdlib `pow`, full-block re-encode,
  `hmac.compare_digest`) is the default OIDC signature verifier.
  `CryptographyVerifier` is opt-in behind the `crypto` extra.
- **Why:** The core's zero-dependency promise extends to SSO, and
  re-encoding the whole PKCS#1 block sidesteps the padding-parser class of
  bugs rather than defending against it. Verified against an independently
  written signer across RS256/384/512, including cross-algorithm binding and
  wrong-key rejection.
- **How to apply:** Do not make `cryptography` required. If a deployment needs
  a FIPS-validated or hardware-backed path, that is what the extra is for.

### D024: The approval gate hangs off winning the claim
- **Decision:** `Guard.run` asks `confirm_hook` *after* `try_claim` returns
  `None`, not before. A denial or a raising backend releases the claim with
  `mark_failed` and then propagates.
- **Why:** The old gate asked `store.get(key) is None` to guess whether the
  action would execute, and guessed wrong. `SQLiteStore.get` applies no TTL
  filter, so an expired-but-unswept record made `get` non-`None`, the prompt
  was skipped, and `try_claim` then swept that same row and executed. Measured
  with `default_ttl_seconds=1`: **one approval prompt, two charges** — the
  second one real, unapproved and silent. That is a direct breach of D019.
  Winning the claim is the only authoritative signal that `fn` will run, so
  the gate belongs there.
- **How to apply:** Never gate a side effect on a predictive read. If a check
  must decide whether something executes, hang it off the same atomic
  operation that decides it. Releasing the claim on denial is required, not
  optional — without it the intent is wedged until the TTL lapses, and a
  denial would behave like a cached failure.
- **Found by:** the v0.9 agent, while writing the threat model. Reproduced
  before fixing; pinned by `tests/test_approval.py`.
