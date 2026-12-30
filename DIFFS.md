# DIFFS

Audit trail of approved AI code changes and git commit hashes.

Format: `YYYY-MM-DD | short-sha | summary | approved-by`

## 2026-12-07 — Repo kickoff (pre-git)

Changes are not yet committed; this log tracks the AI diffs applied in-chat.

| Step | Files | Summary | Status |
|---|---|---|---|
| 1 | `pyproject.toml` | Project metadata + optional extras | applied |
| 2 | `agentguard/__init__.py`, `fingerprint.py`, `store.py`, `guard.py`, `decorator.py` | Engine v0 | applied |
| 3 | `tests/test_48h_demo.py`, `test_fingerprint.py`, `test_concurrency.py` | Acceptance tests | 10/10 pass |
| 4 | `examples/two_agents_one_booking.py` | Demo script | prints "1 booking, $500" |
| 5 | `README.md`, `DECISIONS.md`, `.gitignore` | Docs | applied |
| 6 | `agentguard/stores/{memory,postgres,redis_store}.py` | Backends | applied |
| 7 | `agentguard/adapters/{langchain,openai_tools,crewai}.py` | Adapters | applied |
| 8 | `agentguard/canonicalizers.py` | email + http_request | applied |
| 9 | `agentguard/proxy.py` | HTTP shim | applied |
| 10 | `tests/{test_fault_injection,test_hardening,test_adapters}.py`, `tests/harness.py` | Hardening + metrics | 22/22 pass |
| 11 | `LICENSE`, `CONTRIBUTING.md`, `.github/workflows/ci.yml` | Launch prep | applied |
| 12 | `agentguard/__init__.py` | Fix: import canonicalizers for auto-register | fixes B001 |
| 13 | `CONSTRAINTS.md`, `ARCHITECTURE.md`, `FLOW.md`, `CLAUDE.md`, `HANDOVER.md`, `CHECKLIST.md`, `BUGS.md`, `ROADMAP.md`, `ROLLBACK.md`, `DEPENDENCIES.md`, `DIFFS.md`, `ENV.template.md`, `MODELS.md`, `MENTAL-MODEL.md` | Vibe-coder structure files | applied |

## Post-git

After `git init && git add -A && git commit -m "feat: initial scaffold with 22 passing tests"`,
every commit sha lands here with its summary and approver.

Template:
```
2026-12-08 | abc1234 | feat(canonicalizers): add stripe-payment canonicalizer | Abhay
2026-12-08 | def5678 | fix(store): PostgresStore connection pool            | Abhay
```
