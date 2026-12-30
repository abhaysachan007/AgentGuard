# ENV.template.md

Every env var and secret AgentGuard reads or will read, in plain English.
Copy to `.env` (git-ignored) and fill in real values.

## Engine (none required)

The core SDK reads **zero** environment variables. It works out of the box.

## Postgres backend

Only needed if you use `PostgresStore`.

| Variable | What it is | Example |
|---|---|---|
| `AGENTGUARD_PG_DSN` | Postgres connection string | `postgresql://agentguard:secret@localhost:5432/agentguard` |

Usage:
```python
import os
from agentguard.stores import PostgresStore
store = PostgresStore(os.environ["AGENTGUARD_PG_DSN"])
```

## Redis backend

Only needed if you use `RedisStore`.

| Variable | What it is | Example |
|---|---|---|
| `AGENTGUARD_REDIS_URL` | Redis URL | `redis://localhost:6379/0` |
| `AGENTGUARD_REDIS_PREFIX` | Key prefix (optional) | `agentguard:` |

## Proxy mode

Only needed if you run `python -m agentguard.proxy`.

| Variable | What it is | Example |
|---|---|---|
| `AGENTGUARD_PROXY_TARGET` | Upstream base URL | `https://api.stripe.com` |
| `AGENTGUARD_PROXY_PORT` | Local listen port | `8787` |
| `AGENTGUARD_PROXY_DB` | SQLite path for dedup state | `./agentguard-proxy.db` |

## Observability (v0.2+)

Not read yet; reserved.

| Variable | What it will be | Example |
|---|---|---|
| `AGENTGUARD_METRICS_URL` | Push metrics endpoint | `https://metrics.agentguard.io` |
| `AGENTGUARD_API_KEY` | For hosted dedup store | `ag_live_...` |

## Development

| Variable | What it is | Example |
|---|---|---|
| `PYTHONPATH` | Project root (for running examples) | `.` |

## Secrets never read by AgentGuard

The following are OWNED BY THE USER, never by us:
- Stripe keys, airline API keys, SMTP passwords → used inside the wrapped `fn`, never in the Guard.
- OpenAI / Anthropic API keys → used by the agent, not the Guard.

**AgentGuard never logs, stores, or transmits user credentials.** It stores only
the fingerprint hash and the function return value.
