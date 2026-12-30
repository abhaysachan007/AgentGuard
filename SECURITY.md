# Security Policy

## Reporting a vulnerability

Email **abhaysachan007@protonmail.com** with a reproducer. Do **not** open a public issue.

A response within 48 hours. Coordinated disclosure after a fix ships.

## What AgentGuard stores

- Fingerprint hash (SHA-256 of canonicalized intent)
- The return value of the wrapped function
- Timestamps, actor_id, trace_id (caller-supplied, optional)

## What it does NOT store

- User credentials, API keys, OAuth tokens
- Raw request bodies
- Agent prompts or LLM responses
- PII beyond what the wrapped `fn` returns

## Threat model

AgentGuard is a **trust-local** component. It runs in your process, inside
your trust boundary. It is not a shared service unless you deploy the proxy
behind a shared endpoint — which you own.

### In scope

- Fingerprint collisions across action types → prevented by `(action_type,
  resource)` being first in the hash payload.
- Store failure → fail-safe (raises, never executes).
- Timing attacks on the dedup store → out of scope (store is trusted infra).

### Out of scope

- The security of the wrapped `fn`. If `fn` is insecure, AgentGuard faithfully
  executes it insecurely exactly once.
- The security of the agent's reasoning. We don't filter what the agent decides.
- Store encryption at rest. Use your backend's encryption (Postgres TDE, Redis
  AUTH + TLS).

## Supported versions

| Version | Supported |
|---|---|
| 0.1.x | Yes |
| < 0.1 | No |

## Supply-chain

- Core has zero deps.
- Extras (`[postgres]`, `[redis]`) pin lower bounds only.
- Published to PyPI from GitHub Actions with sigstore signing (v0.2+).
