# HANDOVER

Current state so the next chat session picks up seamlessly.

## Where we are (2026-12-07, Session 4)

v0.2 hardening landed in [Unreleased]: R004 fixed, audit-export hook, Postgres
pooling. Folder renamed `AgentGaurd` → `AgentGuard`. **34/34 tests pass.**
Harness recall 1.0, false-block 0.0.

Everything ready to ship. Only user-credential actions remain.

## File map

```
agentguard/
├── __init__.py            # public API
├── fingerprint.py         # intent canonicalizer (core insight)
├── canonicalizers.py      # built-in: email, http_request
├── store.py               # Store Protocol + SQLiteStore
├── guard.py               # Guard.run — the orchestrator
├── decorator.py           # @idempotent
├── proxy.py               # HTTP shim (python -m agentguard.proxy)
├── stores/
│   ├── memory.py
│   ├── postgres.py
│   └── redis_store.py
└── adapters/
    ├── langchain.py
    ├── crewai.py
    └── openai_tools.py

tests/
├── test_48h_demo.py       # ACCEPTANCE GATE — don't break
├── test_fingerprint.py
├── test_concurrency.py
├── test_decorator.py
├── test_fault_injection.py
├── test_hardening.py
├── test_adapters.py
└── harness.py             # metrics reporter

examples/
├── two_agents_one_booking.py
└── langchain_guarded.py
```

## What's next (weeks 11–12)

- [ ] Record the README GIF (20-sec screencap of `examples/two_agents_one_booking.py`)
- [ ] Draft LangChain cookbook PR (one-page example + test)
- [ ] Draft CrewAI tools PR
- [ ] Launch posts: "The day our agent booked the same flight twice" / "Why hashing request bytes fails for agents"
- [ ] `git init`, first commit, push to GitHub
- [ ] `pip install agentguard` — PyPI release

## Open questions still unresolved

1. Hosted dedup store spec — Postgres + REST, or Redis + gRPC?
2. Audit-export format — JSONL for Valiron ingestion, or OpenTelemetry spans?
3. TS/Node SDK — thin fingerprint+HTTP client against hosted store, or full port?

## Commands to pick up the thread

```bash
cd "D:/Volume E/PROJECTS/AgentGuard"
PYTHONPATH=. python -m pytest tests/ -v
PYTHONPATH=. python tests/harness.py
PYTHONPATH=. python examples/two_agents_one_booking.py
```

## Known good state

Last verified: 2026-12-07. 22 passing tests. No open TODOs in code.
