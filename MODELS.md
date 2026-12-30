# MODELS

Which AI model wrote which subsystem. Useful when a bug surfaces and style
sniffing points to a specific author's quirks.

## By module

| Module | Built by | Date | Notes |
|---|---|---|---|
| `fingerprint.py` | Claude Opus 4.7 | 2026-12-07 | Core insight — intent hash, not byte hash |
| `store.py` + `stores/memory.py` | Claude Opus 4.7 | 2026-12-07 | SQLite + MemoryStore, atomic claim |
| `stores/postgres.py` | Claude Opus 4.7 | 2026-12-07 | `ON CONFLICT DO NOTHING` |
| `stores/redis_store.py` | Claude Opus 4.7 | 2026-12-07 | `SET NX PX` |
| `guard.py` | Claude Opus 4.7 | 2026-12-07 | Orchestrator, in_flight waiter |
| `decorator.py` | Claude Opus 4.7 | 2026-12-07 | `@idempotent` |
| `canonicalizers.py` | Claude Opus 4.7 | 2026-12-07 | email + http_request |
| `adapters/langchain.py` | Claude Opus 4.7 | 2026-12-07 | `_run` interception |
| `adapters/crewai.py` | Claude Opus 4.7 | 2026-12-07 | Multi-attribute finder |
| `adapters/openai_tools.py` | Claude Opus 4.7 | 2026-12-07 | Decorator form |
| `proxy.py` | Claude Opus 4.7 | 2026-12-07 | `http.server` + `urllib` |
| `tests/harness.py` | Claude Opus 4.7 | 2026-12-07 | Metrics reporter |

## Model notes

- **Claude Opus 4.7** — strong at atomicity primitives (ON CONFLICT, SET NX),
  defaults to standard-library solutions over trendy deps. Sometimes
  over-comments; strip comments on review.

## Future models reserved

| Model | Likely use |
|---|---|
| Claude Sonnet 5.5 | Fast iteration on canonicalizers |
| Fable 5.2 | Launch-post drafting (longer form) |
| GPT-4o | Second-opinion code review |
| o3-mini | Edge-case test generation |

## Context-window policy

- Engine changes: one file at a time, Opus or stronger.
- Adapter additions: Sonnet with the `ARCHITECTURE.md` + `CONSTRAINTS.md` preloaded.
- Docs / launch content: Fable with the README + `DECISIONS.md` preloaded.
- Never feed the whole repo at once; always scope with the file map in `HANDOVER.md`.
