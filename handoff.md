# Handoff — AgentGuard — 2026-12-30

## 1. The goal

Ship **AgentGuard**, an idempotency SDK for AI agents: when an agent retries a
side-effecting action (dropped ack, crash, or agent-A→agent-B handoff), return
the first result instead of executing the action again. It fingerprints
**intent** (canonicalized business params), not JSON bytes.

Immediate goal now: get `1.0.0` published to PyPI so `pip install agentguard`
works. The code is done and frozen; publishing is the gap.

## 2. Where we are now

- Version `1.0.0`, API frozen under semver, **not yet on PyPI**.
- **387 tests pass.** `mypy --strict` clean (48 source files). `ruff check` clean.
- Acceptance harness: **recall 1.000, false_block_rate 0.000** (both are gates).
- Live on GitHub at `abhaysachan007/AgentGuard`, branch `main`, working tree
  clean and fully pushed. All 6 CI jobs green, including chaos tests against
  real Postgres + Redis containers.
- Two security audits completed this session; 10 vulnerabilities found and fixed
  (details in section 4). Nothing known-broken is outstanding.
- `agentguard.cloud` and `agentguard.enterprise` ship **provisional** — outside
  the v1.0 freeze, never run against real infra or a real identity provider (D021).
- Deploy artifacts (Docker, Helm, Terraform) are **written but never applied** —
  there is no Docker/Kubernetes/Helm on this machine.

## 3. Files it's working on

Nothing is mid-edit. Everything below is committed and pushed.

| Path | What it is | State |
|---|---|---|
| `agentguard/guard.py` | Sync orchestrator: fingerprint → claim → execute → replay | Stable |
| `agentguard/aguard.py` | Async variant (`AsyncGuard`) | Fixed this session (confirm-hook bypass) |
| `agentguard/fingerprint.py` | Builds the idempotency key; 13 canonicalizers | Fixed this session (rejects non-JSON params) |
| `agentguard/store.py` + `agentguard/stores/*` | 6 dedup backends | `d1.py` and `redis_store.py` fixed this session |
| `agentguard/adapters/*` | 11 framework adapters | `langchain.py` + `mcp.py` touched this session |
| `agentguard/metrics.py` | Prometheus exposition | Fixed this session (label injection) |
| `agentguard/approval.py` | Human-in-the-loop approvals, fails closed | Fixed this session (poll-URL encoding) |
| `agentguard/proxy.py`, `agentguard/cli.py` | HTTP shim, `verify`/`show` CLI | Fixed in session 11 (SSRF, ANSI escapes) |
| `tests/` (38 files, 387 tests) | Full suite incl. property/fuzz/chaos | All green |
| `tests/harness.py` | Acceptance gate — recall + false-block | Green |
| `FINAL-REPORT.md` | Living state table + session log | Updated through session 12 |
| `AGENTGUARD-A-to-Z.md` | Full project reference, everything in one file | New this session |

## 4. What changed

**Session 11 — first security pass (2 fixes):**
- `proxy.py`: followed upstream 3xx redirects via `urlopen` → SSRF to internal /
  metadata hosts. Now uses the `_NoRedirect` opener.
- `cli.py`: printed raw trail fields → ANSI escape injection from a hostile
  trail. Control chars now neutralized to U+FFFD.

**Session 12 — deep A-to-Z audit of all 49 modules (8 fixes):**
- `aguard.py` **(HIGH)**: checked `store.get()` before `try_claim` and skipped
  the confirm hook when non-None. An expired-but-unswept record skipped approval,
  then `try_claim` swept it and executed → one approval, two charges. Now gates
  off the winning claim (mirrors the sync `Guard` fix).
- `stores/d1.py` **(HIGH)**: used a 1-second wall-clock heuristic to detect
  whether its own INSERT wrote the row; two retries inside 1s both "won" and
  executed twice. Now uses the INSERT's `meta.changes`.
- `fingerprint.py` (MED): `default=str` silently coerced non-JSON params — a
  `datetime` collided with its own `str()` (false block) and two object instances
  produced different keys (recall break). Now raises `CanonicalizerError`.
- `metrics.py` (MED): Prometheus label injection via tool-derived `action_type`
  on the public `/metrics` endpoint. Now escapes `\`, `"`, newline.
- `stores/redis_store.py` (MED): `mark_succeeded` dropped the dedup TTL, making
  keys permanent. Now passes `keepttl=True`.
- `approval.py` (LOW): poll URL embedded caller-supplied `action_type` unencoded
  → path/query injection. Now percent-encoded via a `_poll_url` helper.
- `adapters/langchain.py` (LOW): could capture `run` but patch `_run`, risking
  `run → _run → run` recursion. Now patches the attribute it captured.
- `adapters/mcp.py` (LOW): documented that `GuardedMCPClient` guards **only**
  `call_tool`; every other attribute proxies unguarded.

**Also this session:**
- GitHub repo renamed `AgentGaurd` → `AgentGuard` (spelling). Old URL redirects.
- First push to GitHub (225 files), CI fixed and made green.
- An `"attack"` trigger was added to `~/.claude/CLAUDE.md`: saying "attack" in any
  project red-teams that project's own code and reports findings.
- 7 regression tests added (380 → 387).

## 5. What failed

- **Payment-amount `Decimal` change — reverted.** An audit suggested replacing
  `round(amount * 100)` with `Decimal(...).quantize(ROUND_HALF_UP)` in
  `_payment_canonicalizer`. It broke `tests/test_cross_language_keys.py` on the
  `payment_amount_half_cent` and `payment_amount_quarter_cent` golden vectors.
  Those vectors are the Python ≡ TypeScript parity contract; diverging from the
  JS SDK's `Math.round` would cause the exact double-execution the vectors exist
  to prevent. **Do not re-apply this without changing the TS SDK in lockstep.**
  The code now carries a comment saying so.
- **`security-review` skill failed to launch** — its preamble ran
  `git log ... origin/HEAD...` and errored with "unknown revision origin/HEAD".
  Fixed once with `git remote set-head origin -a`. If it fails again, run that.
- **Mass-downloading GitHub attack tools into memory — refused, and Abhay
  accepted the reasoning.** Auto-running untrusted offensive code every session
  is the supply-chain/RCE risk this project's own `CLAUDE.md` forbids, and memory
  is a notes store, not a code store. Do not revisit.
- **CI initially failed although mypy passed locally** — `types-PyYAML` was in
  the ambient environment but undeclared in the `dev` extra. Declared it, and
  disabled `fail-fast` (it was cancelling 3.10/3.12 whenever 3.11 failed).
- **MCP blanket `__getattr__` was NOT code-fixed**, deliberately. A block-list of
  "known side-effecting alternates" would be speculative and could break
  legitimate passthrough; it is documented instead.

## 6. What comes next

**The one blocking step is Abhay's, not the agent's: publish `1.0.0` to PyPI.**
The name `agentguard` is confirmed **free** on PyPI (checked 2026-12-30, HTTP 404
on the project JSON API). There is **no** publish workflow in CI — `.github/workflows/`
contains only `ci.yml` (tests). Publishing is manual with `uv`:

1. Abhay creates a PyPI account, enables mandatory 2FA, and creates an API token
   scoped to "Entire account" (the project does not exist on PyPI yet).
2. `uv build` in `D:\Volume E\PROJECTS\AgentGuard` → produces `dist/`.
3. `uv publish --token pypi-<his-token>`.
4. Verify at `https://pypi.org/project/agentguard/`, then `pip install agentguard`.

He was given these steps in layman form and is doing them by hand. **Never ask
for or handle his token.** `1.0.0` can only be uploaded once — a failed partial
upload burns the version number, so if he reports an error, read it before
retrying.

Offered but not yet accepted: adding a GitHub Action to publish future versions
automatically on release (so step 2–3 stop being manual).

Still blocked, unchanged from prior sessions: npm publish of the TS SDK, README
GIF (needs his screen), LangChain/CrewAI upstream PRs, a real IdP to validate
`enterprise`, Docker/K8s to verify the deploy artifacts, external security review,
and actual users. `PUSH.md` is stale — it still describes creating the repo and
claims 29 tests; it should become a PyPI/npm release runbook.
