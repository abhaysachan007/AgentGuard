# Contributing

Thanks for looking at AgentGuard. The product lives or dies on **false-block rate** — CI fails any PR that worsens it.

## Setup

```bash
pip install -e ".[dev]"
pytest -v
python tests/harness.py
```

## Adding a canonicalizer

A new action type needs:

1. A `_<action>_canonicalizer` function in `agentguard/canonicalizers.py` that returns only identity-defining fields, normalized.
2. `register_canonicalizer("<action_type>", _<action>_canonicalizer)` at module scope.
3. **At least two tests in `tests/test_fingerprint.py`:**
   - Reworded/reordered duplicate → same fingerprint.
   - Legitimately different payload → different fingerprint.
4. **A harness case in `tests/harness.py`:** add to `duplicate_cases` and `legitimate_cases`.

## Adding a store backend

Implement the `Store` Protocol (`try_claim`, `mark_succeeded`, `mark_failed`, `get`). The atomicity guarantee for `try_claim` is non-negotiable — document how your backend achieves it (atomic INSERT, SET NX, CAS, etc.).

## Adding a framework adapter

Keep it a thin wrapper in `agentguard/adapters/<framework>.py`. Framework churn must never touch the engine.
