# Threat model

AgentGuard's job is narrow: an agent tries the same side-effecting action twice,
and AgentGuard returns the first result instead of executing again. This document
asks what an attacker gains by breaking that, what in the code stops them, and
what is left over.

Every mitigation below names the module that implements it. Where nothing
implements it, the row says so. **Nothing here is a compliance claim.** AgentGuard
has not been audited and holds no certification; the last section says what a
deployer would still have to do.

## Scope

| | |
|---|---|
| **Asset** | The dedup record. Whoever controls it controls whether a real-world action executes once, twice, or not at all. |
| **Second asset** | The audit trail (`agentguard/audit_v1.py`). It is the only evidence of what executed. |
| **Trust boundary (library mode)** | None. `Guard` runs in the agent's process; the store is local or a DSN the deployer owns. Everything in-process is already trusted. |
| **Trust boundary (cloud mode)** | Real. `agentguard/cloud/service.py` accepts HTTP from many tenants; `agentguard/cloud/remote_store.py` is the client. The API key is the whole boundary. |
| **Out of scope** | The security of the wrapped `fn`; what the agent decides to do; the LLM itself. If `fn` is insecure, AgentGuard executes it insecurely exactly once. |

Cloud mode is where the interesting threats live, because it is the first time
AgentGuard has an attacker who is not already inside the process.

---

## STRIDE by component

### 1. Tampered dedup store — *Tampering, Denial of Service*

**Threat.** An attacker with write access to the dedup store sets a record for a
not-yet-executed intent to `SUCCEEDED` with a forged result. `Guard.run` takes the
replay branch and the real action never happens — a refund is reported as paid and
never paid. The reverse is worse: delete a `SUCCEEDED` record and the next retry
executes a second charge.

**Mitigation in the code.**
- `agentguard/store.py` — the claim is an atomic `INSERT` on a `UNIQUE` primary key. Two concurrent writers cannot both win. This stops *races*, not an authorised writer.
- `agentguard/cloud/service.py` — `CloudService._scoped` prefixes every key with the authenticated tenant id, and `_TENANT_ID_RE` excludes the `|` separator so `("a", "b|c")` and `("a|b", "c")` cannot collide. One tenant cannot reach another's records.
- `agentguard/cloud/remote_store.py` — every malformed or unexpected response raises `StoreError`; there is no path that treats a garbled record as absent.
- `CONSTRAINTS.md` forbids fail-open, and `guard.py` honours it: a store error propagates and `fn` is never called.

**Residual risk — not mitigated.** The dedup store has **no integrity protection at
all**. Records are not signed, not chained, and not cross-checked against the audit
trail. Anyone with write access to the SQLite file, the Postgres row, or the Redis
key can forge or delete a record and nothing detects it. This is the single largest
unmitigated risk in the system. The store is assumed to be trusted infrastructure,
which is a real assumption and not a mitigation. A deployer must protect it with
database-level access control, and should treat a divergence between store contents
and the audit trail as an incident.

### 2. Forged API key — *Spoofing, Elevation of Privilege*

**Threat.** Cloud mode authenticates a tenant by a bearer token. Forge or steal one
and you read and write that tenant's dedup state: suppress their claims so every
retry double-executes, or poison replays with forged results.

**Mitigation in the code.**
- `agentguard/cloud/service.py` — `hash_api_key` stores only `sha256(key)`; the plaintext is never retained by `TenantRegistry`.
- `TenantRegistry.authenticate` compares with `hmac.compare_digest` and deliberately does not break out of the loop on a match, so the comparison does not leak which tenant matched through timing.
- `_Handler.log_message` is a no-op, so the access log does not carry `Authorization` headers into operator logs.
- `RemoteStore` installs `_NoRedirect`, which refuses redirects so the `Authorization` header is never replayed to a host the service did not intend.
- `RateLimiter` throttles `/v1/claim` and `/v1/get` per *authenticated* tenant. It deliberately does **not** throttle `/v1/succeeded` or `/v1/failed`: a 429 there would leave an action executed but unrecorded, or strand a key `IN_FLIGHT`.
- `main()` exits if no tenant is registered rather than serving unauthenticated.

**Residual risk.**
- **Keys are hashed with bare SHA-256, uniterated and unsalted.** That is correct for a high-entropy random token and wrong for anything guessable. If the registry leaks, a weak key falls to offline brute force in seconds. There is no enforced minimum entropy — `TenantRegistry.add` rejects only the empty string.
- **Keys reach the process through `--tenant` on the command line** (and `AGENTGUARD_TENANTS` in `deploy/Dockerfile`). Argv is world-readable via `ps` and `/proc/<pid>/cmdline`, and environment variables are visible to anything that can exec into the container. `charts/agentguard` sources the value from a Kubernetes Secret rather than its ConfigMap, which keeps it out of `kubectl describe` — it does not keep it out of the pod's environment.
- **No TLS.** `serve()` is plain `http.server`. The bearer token crosses the wire in cleartext unless something terminates TLS in front; the chart's `templates/ingress.yaml` refuses to render without a `tls` block for exactly this reason.
- **No key rotation, revocation, or expiry.** A leaked key is valid until someone restarts the process with a different argv.
- **Failed authentication is not rate limited at all.** In `_post`, `self._authenticate()` runs first and an unrecognised key returns 401 *before* `limiter.allow` is consulted, and the bucket is keyed by `tenant.tenant_id` — which a failed guess does not have. Online key guessing is therefore throttled only by network and CPU. Put a rate limit on 401s in front of this service.
- Rate limiting is an in-process token bucket, so N replicas means N times the limit. The chart therefore pins `replicaCount: 1` and fails the render above it.

### 3. Replayed approval — *Spoofing, Repudiation*

**Threat.** A human approves one destructive action; an attacker reuses that
approval for a different one, or replays an "approved" response to get an
unapproved charge through.

**Mitigation in the code.**
- `agentguard/approval.py` — timeouts fail **closed**. `ApprovalResult.ok` is true only for the literal `APPROVED` state; a denial, a timeout, or a backend exception all return falsy or raise `ApprovalError`, and `guard.py` raises `DuplicateBlocked` rather than executing.
- `confirm_hook` mints a fresh `uuid4` per request. Its docstring is explicit about why: without it, polling backends would poll the same empty id for every request and one approval could satisfy a different action.
- `agentguard/guard.py` — the hook fires only when `self.store.get(key)` is `None`, so a replay of an already-approved intent never re-prompts. The approval is consumed once.

**Residual risk — partly mitigated.**
- **Nothing cryptographically binds an approval to an intent.** `Guard` does not pass the dedup key to `confirm_hook`, so the approval is bound to a per-request uuid, not to the fingerprint of the action approved. A compromised approval backend, or anyone who can forge its HTTP response, can approve anything.
- `WebhookApproval` and `EmailApproval` read the verdict from an HTTP poll. `WebhookApproval.__init__` does accept a `headers` mapping, and both `_post` and `_get` send it, so a caller can supply a static bearer token — but there is no default, the token is static with no rotation, and **the verdict body carries no signature and nothing binds it to the request that was approved**. Whoever can answer that URL decides. The approver's identity in the audit trail is whatever the backend reported.
- **An expired TTL skips the approval prompt and then executes.** `Guard.run` gates `confirm_hook` on `self.store.get(key) is None`, but `SQLiteStore.get` applies **no TTL filter** while `try_claim` sweeps expired rows first. So once a record's `ttl` has passed: `get` still returns it (hook skipped), then `try_claim` deletes it and the claim is won, and `fn` executes. Measured on this tree with `default_ttl_seconds=1`: one `charge_card` intent, **1 approval prompt and 2 executions**. The second charge is real, unapproved, and silent. Anyone who can advance a worker's clock past the TTL turns this into a deliberate approval bypass, which also links this row to clock skew below. A `get` that filtered expired rows, or gating the hook on the claim rather than a prior read, would close it.
- There is also a plain TOCTOU window between `store.get(key)` and `store.try_claim(key)`. That one is a correctness nuisance rather than an escalation: losing the claim means replaying, not executing.
- `AutoApprove` exists and approves everything. Its docstring says dev/test only; nothing in the code stops it reaching production.

### 4. Poisoned canonicalizer — *Tampering, Elevation of Privilege*

**Threat.** The canonicalizer decides which parameters are "the same intent". Make
it ignore `amount`, and a $1 charge and a $10,000 charge collide — the second is
replayed as the first. Make it include a volatile field and every retry looks new,
so every retry executes.

**Mitigation in the code.**
- `agentguard/fingerprint.py` — canonicalizers are pure Python, deterministic, and forbidden from doing I/O. `CONSTRAINTS.md` bans LLM calls inside the engine, so no model output can influence a key.
- There is **no byte-hash fallback**, by constraint — the one mitigation here that is absolute. A canonicalizer cannot quietly degrade to hashing raw bytes, because no such path exists.
- `agentguard/policy.py` validates the YAML/JSON DSL at **load** time, not run time, so a typo cannot silently widen a dedup window.
- `guard.py` applies a policy's window when the caller did not override it; the comment there records that the alternative is a silent merge across `dedup_window`.
- `CLAUDE.md` requires two tests per canonicalizer (same-intent collision, legit-different divergence) and `tests/harness.py` gates recall at 1.0 and false-block rate at 0.0.

**Residual risk.**
- **`register_canonicalizer` is last-write-wins and unauthenticated.** Its docstring says "Replaces any existing one". Any imported module, including a transitive dependency, can overwrite the canonicalizer for `charge_card` at import time, and nothing logs it. There is no registry freeze, no signature, and no audit of who registered what.
- **`CanonicalizerError` is declared but never raised.** It exists in `agentguard/errors.py` and is exported from `agentguard/__init__.py`, and a grep of `agentguard/` finds no `raise` of it. The typed-rejection path for bad canonicalizer input is therefore available to custom canonicalizers but unused by the shipped ones; a shipped canonicalizer given input it cannot handle fails with whatever Python raises.
- `_default_canonicalizer` applies to any unregistered action type. It strips a fixed list of volatile keys and keeps everything else, so an unregistered destructive action gets whatever dedup behaviour its parameter names happen to produce. Register one explicitly.
- Changing a canonicalizer changes every future key, which silently un-dedups actions claimed under the old one. That is a deployment hazard, not an attack, and nothing in the code warns about it.

### 5. Clock skew between workers — *Denial of Service, Tampering*

**Threat.** TTL is an absolute unix timestamp (`Record.ttl`). A worker whose clock
runs fast considers a live `IN_FLIGHT` record expired, deletes it, and claims the
key — two workers execute the same action. A clock running backwards keeps a stale
claim alive and blocks legitimate retries. An attacker who can move a worker's
clock can force either.

**Mitigation in the code.**
- `agentguard/clock.py` — `check_clock_skew()` queries NTP over UDP (stdlib only) and warns or raises past a drift threshold, naming the consequence: "TTL semantics may disagree across workers."
- `agentguard/store.py` — TTL expiry runs inside `try_claim` under the same lock as the insert, so expiry and claim cannot interleave within one process.
- Cloud mode narrows the problem but does not remove it. One `CloudService` means one clock *comparing* TTLs, but `Guard.run` computes `ttl = time.time() + ttl_seconds` on the **caller's** clock and sends that absolute timestamp, so a skewed caller still submits a skewed expiry.

**Residual risk.**
- **The check is opt-in and off by default**, and `check_clock_skew` is not called from `Guard`. A deployment that never calls it has no skew detection.
- Unreachable NTP is deliberately **not** an error by default — the docstring explains that AgentGuard must not fail closed when a network cannot reach NTP. So the common failure mode of a locked-down container is "no measurement, no warning".
- NTP itself is unauthenticated here: plain UDP, no NTS, median of three public servers. An on-path attacker can shift the measurement. It detects accident, not malice.
- Nothing bounds how far a `mark_succeeded` timestamp may be from the claim it updates.

### 6. Malicious insider with write access to the audit trail — *Repudiation, Tampering*

**Threat.** Someone who executed a charge edits the trail to remove it, or inserts
an entry showing an approval that never happened.

**Mitigation in the code.**
- `agentguard/audit_v1.py` — `HashChainSink` chains every entry by `prev_hash`, so editing or deleting any line breaks verification from that point on. `verify_chain` reports the first broken index and distinguishes the cases: missing fields, schema mismatch, sequence gap, `prev_hash` mismatch, and "entry_hash does not match contents (entry was edited)".
- A sidecar `<path>.anchor` records the entry count and last hash. Without it, deleting entries from the **end** of the file leaves a shorter but internally consistent chain that still verifies; the anchor is what makes end-truncation visible.
- `digest_result` stores a SHA-256 of the result rather than the result, so the trail does not become a second copy of the payload.
- `agentguard/guard.py` `_audit` swallows sink exceptions on purpose — a broken audit sink must never fail the action — and the trail is append-only in normal operation.
- `agentguard/enterprise/rbac.py` gates `READ_AUDIT` separately from `EXECUTE` and `APPROVE`, so an executing agent role does not carry trail access.
- `agentguard/enterprise/retention.py` purges only under an explicit call, logs the purge **into the trail before shortening it**, and leaves a `.purge` checkpoint; `verify_chain_with_purges` verifies the remainder from that checkpoint.

**Residual risk — largely NOT mitigated.** This is the weakest row in the model.
- The trail is **tamper-evident, not tamper-proof**, and the module's own docstring says so. Entries are not signed. Whoever can rewrite the file can recompute the whole chain, rewrite the anchor, and produce a trail that verifies perfectly. The anchor sits next to the log with the same permissions and the same writer.
- `audit_v1.py` names signing as the thing that would make this tamper-*resistant*. **It is not implemented.** A grep of `agentguard/` for `signing_key`, `sign_entry`, `ed25519` and `sigstore` returns nothing: there is no key, no signature field, and no external notary or append-only sink anywhere in this repository.
- RBAC is advisory. `agentguard/enterprise/rbac.py` decides who *may* read or purge, but nothing in `HashChainSink` consults it; a caller that skips the check writes anyway. RBAC is not wired into `Guard`.
- A purge is a legitimate deletion that the stock `verify_chain` reports as broken. `verify_chain_with_purges` accepts it on the strength of a checkpoint file that an insider can also rewrite. Retention and tamper-evidence genuinely trade against each other here: once a line is gone its hash cannot be recomputed, and no checkpoint scheme fixes that.
- Because `_audit` swallows exceptions, an insider who makes the sink fail gets silent gaps — the chain stays valid and the entries simply never existed.

**What would actually fix it:** write the trail to an append-only sink the executing
identity cannot rewrite (a WORM bucket, a separate-credential log service), and sign
each entry with a key the executing process does not hold.

---

## Also worth naming

| Threat | Where it stands |
|---|---|
| **Fingerprint collision across action types** | `(action_type, resource)` lead the hash payload in `fingerprint.py`, so a collision needs a SHA-256 collision. |
| **Cross-tenant leakage via the dashboard** | `service.py` `_get` scopes `render_dashboard` to the caller's own tenant unless `tenant.admin`. |
| **Oversized request body** | `_read_body` caps at `MAX_BODY_BYTES` and drains before answering 400, so the client sees the error instead of a reset. |
| **Information disclosure through errors** | `do_POST` answers a flat `{"error": "internal error"}` on any unexpected exception — no tracebacks to the client. |
| **Identity spoofing via SSO** | `agentguard/enterprise/sso.py` verifies RS256 against a JWKS plus `iss`, `aud`, `exp`, `nbf`, `sub`; rejects `alg: none`, HS\*, unknown `kid`, sub-2048-bit moduli, and non-HTTPS JWKS URLs. `CryptographyVerifier`'s missing backend is a typed `CryptoBackendUnavailableError`, never a pass. **SAML XML-DSig is not implemented** — `SAMLVerifier` requires an injected verifier and refuses outright without one, because a hand-rolled canonicalizer would be a signature-wrapping hole. |
| **Residency bypass** | `ResidencyReader` raises on a wrong-region or untagged read rather than returning `None`, because `None` from a store read means "go execute". Tags live in an in-memory `ResidencyIndex`, so they do not survive a restart and are not enforced by any shipped store backend. |
| **Retention used to hide a purge** | `purge_audit` cuts a contiguous prefix rather than filtering by `ts`, so it cannot punch a hole mid-chain; it logs before truncating and rewrites via `os.replace`; and `verify_chain_with_purges` checks the `.anchor` count and last hash, so lines removed from the end are still caught. The checkpoint itself remains rewritable by the same insider. No shipped store backend implements `PurgeableStore`, so dedup purging needs a backend method that does not exist yet. |
| **Supply chain** | `scripts/sbom.py` emits CycloneDX 1.5 from `importlib.metadata`. `scripts/dep_scan.py` queries OSV and exits 2 — "could not check" — on any transport, status, parse, count-mismatch or paging failure, so an unreachable OSV is never reported as clean. It reports AgentGuard's own declared closure (read from `pyproject.toml`) separately from the rest of the interpreter, because the core declares **zero** runtime dependencies and a whole-environment total would read as AgentGuard's. An extra that is declared but not installed is reported as not checked, not as clean. |

## What a deployer would still have to do

AgentGuard is **not** SOC 2, HIPAA, ISO 27001, or PCI compliant, and has passed no
audit. Nothing in this repository should be cited as evidence of any of those. A
deployer pursuing such a certification would, at minimum, still need to:

1. Put the dedup store behind access control that the executing identity does not hold, and monitor for divergence from the audit trail.
2. Sign audit entries and ship them to an append-only sink outside the executing process's write scope.
3. Terminate TLS in front of the cloud control plane and rotate tenant API keys on a schedule, with revocation.
4. Replace `--tenant` argv with a secret delivered out of band, and stop the plaintext key reaching argv or the environment.
5. Deliver its own XML-DSig verifier before enabling SAML, and its own identity-to-role mapping before relying on `rbac.py`.
6. Wire `rbac.py` into the call path. Today it answers questions; it does not enforce. Likewise `ResidencyReader` and `ResidencyIndex` are opt-in wrappers, not something `Guard` consults.
7. Treat the approval/TTL interaction in threat 3 as a bug to fix before relying on human approval for anything irreversible.
