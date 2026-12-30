# ARCHITECTURE

## Layer map

```
          ┌──────────────────────────────────────────┐
  user →  │  Adapter   (langchain / crewai / openai) │
          └──────────────────┬───────────────────────┘
                             ↓
          ┌──────────────────────────────────────────┐
          │  Guard     run(action, params, fn)       │
          └─────┬────────────────────────┬───────────┘
                ↓                        ↓
     ┌────────────────────┐    ┌────────────────────┐
     │  Fingerprinter     │    │  Store             │
     │  (canonicalizers)  │    │  SQLite/PG/Redis   │
     └────────────────────┘    └────────────────────┘
```

## Components

| File | Role | Key invariant |
|---|---|---|
| `fingerprint.py` | Build the idempotency key from business params | Reorder/rename volatile fields → same hash |
| `canonicalizers.py` | Per-action-type field pickers | Must be deterministic, no I/O |
| `store.py` + `stores/*` | Dedup state backend | Atomic first-writer-wins on `try_claim` |
| `guard.py` | Orchestrates fingerprint → store → execute → replay | Fail-safe on store errors |
| `decorator.py` | `@idempotent` for Python callables | Thin wrapper over `Guard.run` |
| `adapters/*` | Framework hooks | Zero engine imports beyond `Guard` |
| `proxy.py` | HTTP shim for frameworkless cases | Honors `Idempotency-Key` header |

## Data model

```python
# agentguard/store.py
Record(key, status, result, error, created_at, updated_at, ttl, actor_id, trace_id)
Status = {IN_FLIGHT, SUCCEEDED, FAILED}
```

`key` = `SHA-256(action_type, resource, canonical(business_params), scope, dedup_window)`

## Call flow

1. Adapter extracts params → calls `Guard.run(action_type, params, fn)`.
2. Guard fingerprints → `store.try_claim(key)`.
3. Won race → execute `fn()` → `mark_succeeded` → return result.
4. Lost race, SUCCEEDED → return stored result (replay).
5. Lost race, IN_FLIGHT → poll store until SUCCEEDED or timeout.
6. Fn raised → `mark_failed` (deletes record) → re-raise.

## Backend contract

Every store must implement `Store` Protocol with:
- `try_claim`: atomic insert. Returns `None` on win, existing `Record` on loss.
- `mark_succeeded`, `mark_failed`, `get`.

## What does NOT live here

- Rate limiting, auth, spend caps → out of scope (Portkey/LiteLLM own that)
- Prompt-injection filtering → out of scope (Lakera/Guardrails own that)
- Audit export → eventual paid layer, separate module
