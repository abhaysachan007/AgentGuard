# BUGS

Running ledger of hallucinations, edge-cases, and fixes. Append-only.

## 2026-12-07

### B001: Built-in email/http canonicalizers didn't register
- **Symptom:** `test_openai_tools_adapter_dedups` failed — Gmail dots/+tags not normalized.
- **Cause:** `canonicalizers.py` only registers on import; nothing imported it at package load.
- **Fix:** Added `from agentguard import canonicalizers` to `agentguard/__init__.py`.
- **Lesson:** Side-effect imports at the top-level `__init__.py` are the contract for auto-registration.

### B002: Example demo failed when run directly
- **Symptom:** `python examples/two_agents_one_booking.py` → `ModuleNotFoundError: agentguard`.
- **Cause:** Package not installed, PYTHONPATH not set.
- **Fix:** `PYTHONPATH=. python examples/...` in docs; `pip install -e .` for users.
- **Lesson:** README must show the install step; don't assume PYTHONPATH.

### B003: pandoc not installed on Windows
- **Symptom:** Can't convert docx to markdown during planning.
- **Cause:** Not in PATH.
- **Workaround:** Direct XML extraction via Python stdlib zipfile + ElementTree.

## Known risks (not yet observed)

### R001: Clock skew between store writes and TTL expiry
- **Risk:** Different workers with skewed clocks might expire records inconsistently.
- **Mitigation:** TTL is stored absolute, always compared to local `time.time()`. Users must sync NTP.

### R002: Hash collision across action_types
- **Risk:** SHA-256 collision is cryptographically impossible, but a bug in a canonicalizer could normalize two different actions to identical params.
- **Mitigation:** `action_type` and `resource` are first in the hash payload — they cannot collide across types.

### R003: Postgres connection exhaustion in high-QPS workloads
- **Risk:** `PostgresStore` opens a new connection per call.
- **Mitigation:** Pooling is a known next-step (use `psycopg_pool`). Open as issue when needed.

### R004: Store-failure fail-safe only covers `try_claim` raising
- **Risk:** If `mark_succeeded` raises AFTER `fn()` runs, the user is charged but no record exists — next retry re-executes.
- **Mitigation:** Retry `mark_succeeded` with backoff; expose a hook for the caller to log such double-execute windows.
- **Status:** Open. Fix before v0.2.
