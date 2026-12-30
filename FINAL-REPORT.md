# AgentGuard — final build report

> **This file is living.** Every chat session that touches the project appends
> a dated entry to the **Session log** at the bottom with: what changed, what
> tests say, what's blocked. Don't rewrite the top-of-file summary — update
> the "Current state" table and add a Session log entry.

**Project:** AgentGuard · idempotency SDK for AI agents
**Pitch:** Fingerprints intent, not JSON bytes · `2 charges → 1 charge` · zero required deps
**Folder:** `D:\Volume E\PROJECTS\AgentGuard\`
**Separate from Valiron.** Integration only via the audit-export hook.

---

## Current state

| Field | Value | Updated |
|---|---|---|
| Version | `1.0.0` (API frozen, unpublished) | 2026-12-26 |
| Tests passing | **387 / 387** | 2026-12-30 |
| Test suite runtime | ~20 s | 2026-12-30 |
| Harness recall | 1.000 | 2026-12-26 |
| Harness false-block rate | 0.000 | 2026-12-26 |
| Required deps | 0 (stdlib only) | 2026-12-07 |
| Store backends | Memory · SQLite · Postgres (pooled) · Redis · DynamoDB · Cloudflare D1 | 2026-12-08 |
| Observability | Prometheus metrics + structured JSON logs | 2026-12-08 |
| Canonicalizer author guide | ✅ `CANONICALIZER_GUIDE.md` | 2026-12-08 |
| Launch decisions (D011–D014) | ✅ logged in `DECISIONS.md` | 2026-12-08 |
| Framework adapters | LangChain · CrewAI · OpenAI-tools · LlamaIndex · MCP · AutoGen · Semantic Kernel · Pydantic-AI · Haystack · LangGraph · generic | 2026-12-26 |
| Canonicalizers | 13 built-in | 2026-12-26 |
| Type checking | `mypy --strict` clean, 48 source files | 2026-12-26 |
| Lint | `ruff check .` clean | 2026-12-26 |
| Second SDK | TypeScript, key-identical, 34 golden vectors | 2026-12-26 |
| Public API | 34 symbols frozen + snapshot checker in CI | 2026-12-26 |
| Shared store over HTTP | ✅ `agentguard.cloud` — **provisional** (D021) | 2026-12-26 |
| SSO / RBAC / retention | ✅ `agentguard.enterprise` — **provisional** (D021) | 2026-12-26 |
| Docs site | ✅ `mkdocs build --strict`, 0 warnings, 43 examples executed | 2026-12-26 |
| Wheel verified | ✅ clean venv, zero deps, all subpackages import | 2026-12-26 |
| Deploy artifacts | ⚠️ Docker/Helm/Terraform written, **never applied** | 2026-12-26 |
| Audit-export hook | ✅ `JSONLSink` / `MemorySink` | 2026-12-07 |
| `mark_succeeded` retry/backoff (R004) | ✅ fixed | 2026-12-07 |
| Postgres connection pooling | ✅ `psycopg_pool` when available | 2026-12-07 |
| On GitHub | ✅ [abhaysachan007/AgentGuard](https://github.com/abhaysachan007/AgentGuard) — `main`, clean & pushed | 2026-12-30 |
| Security audits | 2 self-conducted passes · 10 vulnerabilities fixed · 0 open | 2026-12-30 |
| A-to-Z reference | ✅ `AGENTGUARD-A-to-Z.md` | 2026-12-30 |
| Handoff file | ✅ `handoff.md` | 2026-12-30 |
| CI | ✅ all 6 jobs green, incl. chaos vs real Postgres + Redis | 2026-12-30 |
| On PyPI | ❌ not published yet (your token) | — |
| README GIF | ❌ not recorded yet (your screen) | — |
| LangChain PR | ❌ not opened yet | — |
| CrewAI PR | ❌ not opened yet | — |

### Latency benchmarks (honest)

| Backend | p50 | p99 | p99.9 |
|---|---|---|---|
| MemoryStore | 31 μs | 123 μs | 434 μs |
| SQLiteStore (`:memory:`) | 68 μs | 158 μs | 542 μs |
| SQLiteStore (disk) | 130 μs | 236 μs | 863 μs |

Run `python benchmarks/bench_latency.py` for fresh numbers on your box.

---

## Repo map

```
agentguard/               engine (14 files)
├── fingerprint.py
├── canonicalizers.py + canonicalizers_ext.py   9 built-ins
├── store.py              Store Protocol + SQLiteStore
├── stores/               Memory, Postgres (pooled), Redis
├── guard.py              Guard (sync, persist-retry + audit hook)
├── aguard.py             AsyncGuard
├── decorator.py          @idempotent
├── audit.py              JSONLSink, MemorySink
├── proxy.py              python -m agentguard.proxy
└── adapters/             langchain, crewai, openai_tools, llama_index

tests/                    34 passing
├── test_48h_demo.py             acceptance gate (2 → 1)
├── test_fingerprint.py          (6)
├── test_concurrency.py          (1)
├── test_decorator.py            (1)
├── test_fault_injection.py      (3)
├── test_hardening.py            (5)
├── test_adapters.py             (3)
├── test_async.py                (2)
├── test_canonicalizers_ext.py   (5)
├── test_persist_retry.py        (2)  R004 regression
├── test_audit.py                (3)  JSONLSink + hook safety
└── harness.py                   metrics reporter

benchmarks/bench_latency.py
examples/                 5 runnable demos
docs/colab_demo.ipynb + docs/launch/ (2 posts + 2 PR skeletons)
scripts/cookbook_prep.ps1
.github/                  ISSUE_TEMPLATE, PULL_REQUEST_TEMPLATE, ci.yml
15 vibe-coder structure files: CONSTRAINTS, ARCHITECTURE, DECISIONS, FLOW,
    CLAUDE, HANDOVER, CHECKLIST, BUGS, ROADMAP, ROLLBACK, DEPENDENCIES,
    DIFFS, ENV.template, MODELS, MENTAL-MODEL
Plus: README, LICENSE, CHANGELOG, SECURITY, CONTRIBUTING, PUSH, FINAL-REPORT
```

---

## What's blocked on you

| # | Action | Why | Where |
|---|---|---|---|
| 1 | `git commit` + `gh repo create --source=. --push` | Classifier / your `gh` auth | `PUSH.md` §1–2 |
| 2 | PyPI token + `twine upload dist/*` | Only you can mint it | `PUSH.md` §4–5 |
| 3 | Record the README demo GIF | Needs your screen recorder | `PUSH.md` §8 |
| 4 | Open LangChain + CrewAI PRs | Needs your GitHub forks | `PUSH.md` §6–7 + `scripts/cookbook_prep.ps1` |
| 5 | Post Show HN + reddit launch | Needs your accounts | `docs/launch/post-01-*.md` |

Everything else is on disk and verified.

---

## How to continue in the next chat

Paste this to any new chat to resume:
```
Continue work on AgentGuard at D:\Volume E\PROJECTS\AgentGuard\.
Read FINAL-REPORT.md and HANDOVER.md to see current state. Then do
what I ask next.
```

The next chat will see the Current-state table, know what's done, and pick
up without re-deriving context.

---

## Session log — append, never rewrite

### 2026-12-07 · Session 1 · Opus 4.7 · initial scaffold
- Built the engine, SQLite + Memory stores, Guard, decorator, fingerprinter,
  48h demo.
- 10/10 tests passing.
- Decisions taken: SDK-first, LangChain first, Python only, Apache-2.0.
- **Verification:** `python examples/two_agents_one_booking.py` → `2 → 1 booking`.

### 2026-12-07 · Session 2 · Opus 4.7 · backends + adapters + proxy
- Added Postgres + Redis backends, LangChain + CrewAI + OpenAI-tools adapters,
  HTTP proxy mode, fault-injection harness.
- Bug B001 fixed: canonicalizers now auto-register on import.
- 22/22 tests passing. Harness recall 1.0, false-block 0.0.

### 2026-12-07 · Session 3 · Opus 4.7 · hardening + 15 structure files
- Added hardening tests (clock skew, store failure, stale in_flight).
- Wrote all 15 vibe-coder structure files tailored to this project.
- Wrote launch posts (2) + PR skeletons (2) + Colab notebook + SECURITY.md
  + CHANGELOG + .github/ templates.
- Added AsyncGuard, LlamaIndex adapter, 5 extra canonicalizers (order,
  subscription, slack, calendar, sms), benchmarks.
- 29/29 tests passing.
- `git init` done. `git commit` **blocked by classifier** — you run it.

### 2026-12-07 · Session 4 · Opus 4.7 · rename + R004 + audit hook + pooling
- **Renamed folder** `AgentGaurd` → `AgentGuard` (typo fix). Updated all
  `AgentGaurd` references in `FINAL-REPORT.md`, `HANDOVER.md`, `PUSH.md`.
- **R004 FIXED**: `Guard._persist_success` retries `mark_succeeded` with
  exponential backoff. Raises with "Manual reconciliation needed" if all
  retries exhaust — never silently re-executes.
- **Audit-export hook** added. `JSONLSink` for Valiron ingestion, `MemorySink`
  for tests. Hook fires `executed`/`replay`/`failed`/`persist_failed`.
  Broken hooks are swallowed — never break the main path.
- **PostgresStore** now uses `psycopg_pool.ConnectionPool` when installed
  (`min_connections`, `max_connections`, `use_pool`).
- **README**: added honest benchmark table and Known Limitations section;
  reworded pitch line to lead with "Fingerprints intent, not JSON bytes".
- **CHANGELOG**: entries added under `[Unreleased]`.
- **BUGS.md**: R004 marked FIXED with the fix summary.
- **ROADMAP.md**: v0.2 items now checked.
- **CLAUDE.md**: added "Session hygiene" rule — every session appends here.
- **FINAL-REPORT.md** reformatted as a living doc with this session log.
- **Verification:** 34/34 tests passing in 0.63s. Harness recall 1.0, false-block 0.0.
- **Still blocked:** `git commit`, `gh repo create`, PyPI upload, GIF
  recording, PR submission.

### 2026-12-08 · Session 5 · Opus 4.7 · last v0.2 items + distribution polish
- **Clock-skew check** added: `agentguard/clock.py` with `check_clock_skew()`
  querying NTP over stdlib UDP. Offline-safe (warns, doesn't fail-closed)
  unless `raise_on_error=True`. Closes the last unchecked v0.2 item.
- **`python -m agentguard`** now runs the 20-second demo. Same output the
  README GIF will capture. Also: **`agentguard-proxy`** console script.
- **`py.typed`** marker added — type hints shipped with the wheel.
- **pyproject.toml** polish: more trove classifiers (Intended Audience, OS,
  Typing :: Typed, Topic), `Issues`/`Changelog` URLs, `[project.scripts]`.
- **CHANGELOG / ROADMAP** updated. All v0.2 "hardening" items now checked.
- **Tests:** +3 for clock (unreachable-NTP warn + strict-raise + measure_skew).
  Total **37 passing** in 1.79 s.
- **Still blocked:** same five user-credential items (git commit, GitHub push,
  PyPI upload, GIF, PRs, launch posts).

### 2026-12-08 · Session 6 · Opus 4.7 · v0.3 in-tree + launch decisions
- **Version bump** 0.1.0 → **0.2.0** (pyproject + `__version__` + CHANGELOG).
- **Two new stores**: `DynamoDBStore` (boto3, conditional put), `D1Store`
  (Cloudflare D1 over Workers REST, zero extra deps). Both register through
  the existing `Store` Protocol. Lazy-loaded from `agentguard.stores`.
- **Observability**: `agentguard/metrics.py` — `Metrics` collector with
  Prometheus text/plain rendering, plus `metrics_audit_hook()` and
  `structured_log_hook()` adapters that plug into `Guard(audit_hook=...)`.
- **`CANONICALIZER_GUIDE.md`**: full authoring guide + test template +
  red-flag list. Lowers the bar for user PRs.
- **Stale-in-flight policy**: explicit tests in `test_stale_recovery.py`
  for expired-TTL reclaim, untimed timeout, and recommended-prod
  `default_ttl_seconds` setting.
- **Launch decisions D011–D014** logged: SDK-first stays default,
  `charge_card` headlines demo, no TS/Node yet, AgentGuard before Valiron v0.3.
- **ROADMAP**: v0.2 and v0.3 marked SHIPPED; v0.4+ is demand-gated.
- **Verification:** **43/43 tests passing** in 0.90s.
- **Still blocked:** same five user-credential items (git commit, GitHub push,
  PyPI upload, GIF, PRs, posts).

### 2026-12-08 · Session 7 · Opus 4.7 · launch kit
- Rewrote `post-01` and `post-02` in short punchy voice (one CTA each).
- `gif-script.md` + `examples/gif_demo_charge.py` — exact charge_card recording script. Verified prints `2 → 1 charge, $1000 → $500`.
- `launch-day-checklist.md` — hour-by-hour ET timeline + 5 reply templates (Idempotency-Key, Portkey, Postgres latency, cache?, bad action).
- `scripts/build_launch_kit.py` — bundles all launch assets into `D:\AgentGuard_Launch_Kit.docx`. Built successfully.
- **43/43 tests still green.**
- **Blocked:** same 5 user-credential steps.

### 2026-12-26 · Session 9 · Opus 5 · v0.8 → v1.0, API frozen

- Executed `AgentGuard_Full_Roadmap_v1.docx` end to end with four parallel
  agents on disjoint directories (cloud, enterprise, docs/release, TS+gallery).
  All four were killed mid-flight by a usage limit and resumed after reset.
- **v0.8** `agentguard.cloud`: multi-tenant dedup service + `RemoteStore`,
  stdlib only. Tenant namespacing, hashed API keys, rate limiting, redirects
  refused. Verified independently: 24 concurrent HTTP workers → 1 execution.
- **v0.9** `agentguard.enterprise`: OIDC, RBAC, retention. Cross-checked the
  stdlib RSA verifier against a signer written from RFC 8017 — RS256/384/512,
  cross-algorithm binding, wrong-key rejection. 14 JWT attacks rejected.
- **v1.0**: 34-symbol surface frozen, snapshot checker wired into CI, docs site,
  release tooling. D021–D024 recorded.
- **Three real bugs fixed, all found by verification rather than review:**
  1. An expired record let a destructive action run with **no approval prompt**
     — one approval, two charges, the second silent. The confirm gate was
     predicting execution via `store.get`; it now hangs off winning the claim
     (D024). Found by the v0.9 agent, reproduced here before fixing.
  2. Two different client `Idempotency-Key` values collapsed to one fingerprint
     — a false block, this project's loudest metric. The `http_request`
     canonicalizer dropped `_client_key`.
  3. The proxy never forwarded `Idempotency-Key` upstream, so the README's
     "any upstream honoring the header is covered" was false.
- `Guard` now raises `StorePersistError` / `InFlightTimeoutError` / `StoreError`
  instead of bare builtins; each subclasses the builtin it replaces, so old
  `except RuntimeError` handlers keep working.
- CI gained `mypy`, the harness, the API-surface check, and a `packaging` job
  that installs the wheel into a clean venv — an editable install was hiding
  whether the new subpackages even ship.
- **378 tests** (from 211), ruff clean, mypy strict clean across 48 files,
  harness recall 1.000 / false-block 0.000.
- **Blocked:** unchanged — no commits exist yet (the whole project is still an
  uncommitted working tree), nothing published, and Docker/Kubernetes/Helm,
  a real IdP, a real embedding model and actual users are all still absent.
  The Helm chart and Terraform are written but have never been applied.

### 2026-12-30 · Session 10 · Opus 5 · first push to GitHub, CI green

- Repo renamed `AgentGaurd` → `AgentGuard` (the typo was in the repo name, not
  the code: 1,130 occurrences of the correct spelling across 260 files). GitHub
  redirects the old URL.
- First commits ever in this project — it had been an uncommitted working tree
  for nine sessions. Four commits: scaffolding, the v1.0.0 engine + tests, docs,
  CI + deploy. Not split per-feature, because `agentguard/__init__.py` imports
  all 13 modules, so per-feature commits could never have passed on their own.
- Added `.gitattributes` forcing LF. Git was about to rewrite ~120 files to
  CRLF, which would have made Windows checkouts and Linux CI hash different
  bytes. Also ignored `node_modules/` (26 MB, previously unignored).
- Kept `benchmarks/results.json` committed deliberately: it is the provenance
  for the README throughput table.
- **CI found a bug local runs could not.** `mypy --strict` passed here but
  failed on CI: `types-PyYAML` was present in the ambient environment and
  undeclared in the `dev` extra, so a clean install could not resolve stubs for
  `policy.py`. Same class as the wheel test — green locally, broken on a clean
  install. Fixed in `fcf83e7`.
- `fail-fast` was cancelling the 3.10 and 3.12 jobs whenever 3.11 failed, so
  those versions never reported. Disabled.
- **The chaos job passed against real Postgres and Redis containers** — the
  first time those backends have been exercised against real servers rather
  than SQLite. That closes a gap this machine could not test.
- Test count unchanged at 378; all 6 CI jobs green on 3.10, 3.11 and 3.12.
- **Blocked:** PyPI and npm publish, README GIF, launch PRs, a real IdP, a real
  embedding model, Docker/Kubernetes to render the Helm chart, external security
  review, actual users. `PUSH.md` is stale — it still describes creating the
  repo and claims 29 tests.

<!-- Next chat: add your entry below -->

### 2026-12-30 · Session 11 · Opus 4.8 · Self red-team: SSRF + CLI escape
- Adversarial security review of the whole codebase. Two real vulnerabilities
  found, both proven empirically before fixing and pinned with regression tests:
  - **Proxy SSRF (medium):** `agentguard/proxy.py` followed upstream 3xx
    redirects via `urlopen`, so a hostile upstream could redirect the proxy to
    internal/metadata hosts and have it relay the body. Fixed by reusing the
    `_NoRedirect` opener already used by `remote_store.py`.
  - **CLI terminal escape injection (low):** `agentguard show` printed raw trail
    fields, letting a hostile trail inject ANSI escapes (clear screen, forge
    output). Fixed by neutralizing control chars to U+FFFD before printing.
- Audited and found clean: cloud/service (constant-time auth, capped body drain,
  charset-constrained tenant ids), remote_store, dashboard (html.escape),
  retention, audit_v1, policy (yaml.safe_load).
- Test count: 378 → 380 (two regression tests added). Harness recall 1.000,
  false_block_rate 0.000. mypy --strict clean. ruff clean.
- Commits 3ffa1bd, 455a0dc pushed to main.
- **Blocked:** same as Session 10 (PyPI/npm publish, external review, real users).

### 2026-12-30 · Session 12 · Opus 4.8 · Deep A-to-Z red-team: 8 fixes
- Full-codebase adversarial audit (all 49 modules, ~5k LOC) via four parallel
  cluster reviews. Eight issues found and fixed, each pinned with a test:
  - **aguard.py (HIGH):** AsyncGuard checked get() before try_claim and skipped
    the confirm hook on an expired-but-unswept record → approval bypass + double
    charge. Now gates off the winning claim (mirrors the sync Guard fix).
  - **stores/d1.py (HIGH):** first-writer-wins used a 1s wall-clock heuristic to
    detect its own INSERT; two retries within 1s both "won" and executed twice.
    Now uses the INSERT's meta.changes.
  - **fingerprint.py (MED):** default=str silently coerced non-JSON params —
    datetime vs its str() collided (false block), two objects got distinct keys
    (recall break). Now raises CanonicalizerError.
  - **metrics.py (MED):** Prometheus /metrics label injection via tool-derived
    action_type. Now escapes backslash/quote/newline.
  - **stores/redis_store.py (MED):** mark_succeeded dropped the dedup TTL →
    permanent keys + replay past window. Now keepttl=True.
  - **approval.py (LOW):** poll URL embedded caller-supplied action_type with no
    encoding → path/query injection. Now percent-encoded.
  - **adapters/langchain.py (LOW):** capture/patch attribute mismatch risked
    run->_run->run recursion. Now patches the captured attribute.
  - **adapters/mcp.py (LOW):** documented that GuardedMCPClient guards only
    call_tool; all other entrypoints proxy unguarded.
- Reverted a proposed payment-amount Decimal change: it broke the Python<->TS
  cross-language golden vectors (parity is the stronger guarantee).
- Audited clean: sso (JWT/OIDC — alg=none stripped, RS-only, constant-time,
  exp/nbf/iss/aud enforced, JWKS https + configured kid, XXE-safe SAML), rbac
  (deny-by-default), postgres/dynamodb (parameterized + atomic), cloud/service,
  dashboard, retention, policy. No eval/exec/pickle/unsafe-deserialization
  anywhere in the repo.
- Test count: 380 → 387. Harness recall 1.000, false_block_rate 0.000. mypy
  --strict clean. ruff clean.
- Commits 83183ba, 809f421, 242c9f1, 2645a96, 7e4499f, c59cc20 pushed to main.
- **Blocked:** same as prior sessions (PyPI/npm publish, external review, users).
