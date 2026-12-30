# CONSTRAINTS

Strict blacklist. The AI must NEVER touch these.

## Files it must never modify
- `LICENSE` — Apache-2.0, don't rewrite
- `.github/workflows/ci.yml` — only `/CI` task may change
- `agentguard/store.py` → `Record`, `Status` schema (breaking change = all backends break)
- `agentguard/fingerprint.py` → the `fingerprint()` signature (breaks every stored key)

## Dependencies it must never add to the core
- No `requests`, `httpx`, `aiohttp` in core — use stdlib `urllib`
- No `pydantic` in core — plain dataclasses
- No `cryptography` — SHA-256 from stdlib is enough
- No ORM (sqlalchemy, tortoise) — raw SQL only
- No framework imports at module level anywhere outside `agentguard/adapters/<name>.py`

## Logic it must never introduce
- **No fail-open on store failure.** If the dedup store is unreachable, we RAISE. Never execute the real action without a successful claim.
- **No caching failures.** `mark_failed` deletes the record so retries can proceed.
- **No cross-scope dedup.** `scope` and `dedup_window` isolate — never merge across them silently.
- **No byte hashing fallback.** The whole product is intent fingerprinting; a byte-hash shortcut defeats the point.
- **No LLM calls inside the engine.** Canonicalization is deterministic Python only.

## Tests it must never skip
- The 48h demo (`tests/test_48h_demo.py`) is the acceptance gate. If it breaks, nothing merges.
- The harness recall must stay ≥ 1.0 and false-block rate ≤ 0.0 on the seeded cases.
