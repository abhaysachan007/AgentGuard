# DEPENDENCIES

Approved file list. If it's not here, don't install it.

## Core (always installed)

**NONE.** The engine is stdlib-only.
- `hashlib` — SHA-256
- `sqlite3` — SQLiteStore
- `json` — serialization
- `threading` — concurrency primitives
- `http.server` + `urllib` — proxy mode
- `dataclasses`, `enum`, `typing`, `functools`

**Rationale:** adoption friction is the enemy. Zero required deps = `pip install agentguard` and it works.

## Optional extras

### `agentguard[postgres]`
- `psycopg[binary]>=3.1` — Postgres driver. `[binary]` skips the local build.

### `agentguard[redis]`
- `redis>=5.0` — official client. Already async-capable for future `arun`.

### `agentguard[dev]`
- `pytest>=8.0`
- `pytest-cov>=5.0`
- `ruff>=0.6`

## Banned from core

| Package | Why banned |
|---|---|
| `requests`, `httpx`, `aiohttp` | Core uses `urllib` only. Avoid pulling a big HTTP client into every install. |
| `pydantic` | Dataclasses are enough. Pydantic v1↔v2 churn hurts users. |
| `sqlalchemy`, `tortoise` | Raw SQL is clearer and matches the atomicity primitive we need. |
| `cryptography` | `hashlib.sha256` is enough. |
| `langchain`, `crewai`, `llama-index`, `openai` | Adapters import these but they must be USER-supplied, never our deps. |

## Approval process for a new dep

1. Open a `DECISIONS.md` entry explaining why stdlib isn't enough.
2. Add it as an **optional extra**, not a core dep, unless you can prove every user needs it.
3. Pin a lower bound, no upper bound.
4. Confirm it installs cleanly on Windows + macOS + Linux and Python 3.10–3.12.

## Current full lockfile (as of v0.1)

Core: `[]`
Postgres extra: `[psycopg[binary]]`
Redis extra: `[redis]`
Dev extra: `[pytest, pytest-cov, ruff]`

That's it. No transitive bloat, no `node_modules`-style tree.
