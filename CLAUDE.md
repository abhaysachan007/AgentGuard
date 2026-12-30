# CLAUDE.md — AI agent instructions for this repo

## What this project is

AgentGuard is an idempotency SDK for AI agents. The whole product is: an agent
tries the same side-effecting action twice (retry after dropped ack, crash,
or A→B handoff), and we return the first result instead of executing again.

## Code style

- Python 3.10+. Use `from __future__ import annotations` for forward refs.
- No `pydantic` in core — plain `@dataclass`.
- Standard library first. External dep needs justification in `DECISIONS.md`.
- Line length 100 (ruff), not 88.
- Docstrings: one line describing the invariant, not the implementation.
- **No comments explaining what.** Only comments explaining WHY (hidden
  constraints, subtle invariants, workarounds).

## Testing rules

- Every new canonicalizer: at least two tests (same-intent collision,
  legit-different divergence).
- Every new store backend: pass the full `tests/` suite against it.
- The 48h demo (`tests/test_48h_demo.py`) is the acceptance gate.
- Run `python tests/harness.py` after changes — recall must stay 1.0,
  false-block rate must stay 0.0.

## Read these first

| When | Read |
|---|---|
| Before editing any `.py` | `CONSTRAINTS.md` (hard nos) |
| Before adding a module | `ARCHITECTURE.md` (where it belongs) |
| Before changing behavior | `DECISIONS.md` (why it's that way) |
| When stuck on a bug | `BUGS.md` (did it happen before?) |

## Commit conventions

- Conventional commits: `feat:`, `fix:`, `docs:`, `test:`, `refactor:`.
- No AI commits that bundle unrelated changes.
- Every commit passes `pytest` and `ruff check`.

## PR checklist (block merge if any unchecked)

- [ ] All tests pass locally
- [ ] Harness recall ≥ 1.0 and false_block_rate ≤ 0.0
- [ ] New public API documented in README or `ARCHITECTURE.md`
- [ ] If adding a canonicalizer: harness case added
- [ ] `CHECKLIST.md` consulted for the change type

## Never

- Add a byte-hash fallback "in case canonicalization fails"
- Make the store fail-open
- Cache failures
- Merge across scope or dedup_window silently
- Call an LLM from inside the engine
- Import framework packages from `agentguard/` (adapters/ only)

## Attribution

Commits end with:
```
Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
```

## Session hygiene (IMPORTANT)

Every chat session that touches this project **MUST** finish by appending a
dated entry to `FINAL-REPORT.md` → "Session log" section. Format:

```
### YYYY-MM-DD · Session N · <model> · <short title>
- what changed
- test count after the session
- what's blocked
```

Also update the "Current state" table at the top of `FINAL-REPORT.md` for any
metric that changed (test count, latency, feature status). Never rewrite the
top-of-file summary; it's stable across sessions.
