# v1.0 API freeze

This page defines what v1.0 promises, what counts as breaking it, and how a
break is allowed to happen.

## A changed dedup key is a breaking change

!!! danger "Read this one first"
    AgentGuard's compatibility surface is not only its function signatures. It is
    also **the dedup key those functions produce**.

    A customer's store holds keys computed by the version they installed. If an
    upgrade changes the key formula, a canonicalizer, or the canonical JSON
    encoding, then every stored record stops matching. The next call finds no
    record, claims the key, and **executes the real action again** — a second
    charge, a second booking, a second email. Nothing raises. Nothing logs a
    warning. The library silently does the exact thing it exists to prevent.

    Therefore: **any change that alters the key computed for the same call is a
    major-version change**, even when no symbol was added, removed or re-signed,
    and even when the new key is more correct than the old one. This is D022 in
    `DECISIONS.md`.

    Note the wording: *the key computed for the same call*, not *the output of
    `fingerprint()`*. A caller rarely invokes `fingerprint` directly. The inputs
    it receives are assembled by whatever sits above it, so a key can change
    without `fingerprint` changing at all:

    - An adapter deriving `action_type` or `resource` differently. The MCP
      adapter uses the tool's own name as `action_type` and
      `"{prefix}.{name}"` as `resource`; the proxy uses `"{METHOD} {path}"`.
    - A policy's `_NORMALIZERS` or `_WINDOWS` changing what a named normalizer
      or window produces.
    - `register_canonicalizer` being called for an action type that previously
      fell through to the default.

    `tests/fixtures/key_vectors.json` does **not** cover those paths — it
    exercises `fingerprint` directly. Reviewing a diff to an adapter, to
    `policy.py`'s normalizer table, or to the proxy's key construction means
    reasoning about customer keys by hand, because no test will tell you.

## What is frozen

The names in `agentguard.__all__` — 34 symbols, enumerated below — are the
part of the frozen surface a machine can check. The snapshot is
[`docs/api-surface.json`](api-surface.json) and `scripts/check_api_surface.py`
compares the live package against it.

D021's frozen list is slightly wider than `__all__`: it also covers the adapter
entry points and `agentguard.approval.confirm_hook`, which are imported from
their own modules and therefore invisible to the surface check. Those are
frozen by review, not by a script.

```python
import agentguard

print(len(agentguard.__all__))
print(agentguard.__all__ == sorted(agentguard.__all__))
```

```text
34
True
```

### Core

| Symbol | Kind |
|---|---|
| `Guard` | class — the orchestrator |
| `AsyncGuard` | class — async orchestrator; narrower (no policy, audit hook or persist retry) |
| `idempotent` | function — decorator over `Guard.run` |
| `DuplicateBlocked` | exception — a confirm hook rejected a first-time call |

### Fingerprinting

| Symbol | Kind |
|---|---|
| `fingerprint` | function — **the key formula** |
| `register_canonicalizer` | function — installs a per-action canonicalizer |

### Store

| Symbol | Kind |
|---|---|
| `Store` | Protocol — `try_claim`, `mark_succeeded`, `mark_failed`, `get` |
| `SQLiteStore` | class — the bundled durable backend |
| `Record` | dataclass — the stored row |
| `Status` | str enum — `IN_FLIGHT`, `SUCCEEDED`, `FAILED` |

### Policy

| Symbol | Kind |
|---|---|
| `Policy` | dataclass |
| `ActionPolicy` | dataclass |
| `load_policy` | function |
| `load_policy_str` | function |

### Approvals

| Symbol | Kind |
|---|---|
| `ApprovalRequest` | frozen dataclass |
| `ApprovalResult` | frozen dataclass |
| `AutoApprove` | class — dev and test only |
| `CallbackApproval` | class |
| `WebhookApproval` | class |
| `SlackApproval` | class |
| `EmailApproval` | class |

### Audit

| Symbol | Kind |
|---|---|
| `MemorySink` | class — callable |
| `JSONLSink` | class — callable |
| `HashChainSink` | class — not callable; `.as_audit_hook()` |
| `verify_chain` | function |

### Semantic matching

| Symbol | Kind |
|---|---|
| `SemanticMatcher` | class — review-only; never blocks |

### Errors

| Symbol | Base |
|---|---|
| `AgentGuardError` | `Exception` |
| `ApprovalError` | `AgentGuardError` |
| `CanonicalizerError` | `AgentGuardError`, `ValueError` |
| `DuplicateBlockedError` | `AgentGuardError` |
| `InFlightTimeoutError` | `AgentGuardError`, `TimeoutError` |
| `PolicyError` | `AgentGuardError`, `ValueError` |
| `StoreError` | `AgentGuardError` |
| `StorePersistError` | `StoreError` |

Full signatures are on the [API reference](api.md).

## Scope of the freeze (D021)

`DECISIONS.md` D021 decides the boundary: **v1.0 freezes the core only.**

Frozen, under the semver guarantee below:

| Frozen | Entry points |
|---|---|
| `fingerprint` and the canonicalizer registry | `fingerprint`, `register_canonicalizer` |
| `Guard` | `Guard`, `AsyncGuard`, `idempotent`, `DuplicateBlocked` |
| The `Store` protocol | `Store`, `Record`, `Status`, `SQLiteStore` |
| `agentguard.policy` | `Policy`, `ActionPolicy`, `load_policy`, `load_policy_str` |
| `agentguard.approval` | the five backends, `ApprovalRequest`, `ApprovalResult`, `confirm_hook` |
| `agentguard.audit_v1` | `HashChainSink`, `verify_chain`, and the on-disk entry schema |
| `agentguard.errors` | the whole hierarchy rooted at `AgentGuardError` |
| `agentguard.adapters.*` | every framework adapter's public function |

Provisional, explicitly outside the guarantee:

| Provisional | Why |
|---|---|
| `agentguard.cloud` — including the HTTP wire format | Has never run against real infrastructure |
| `agentguard.enterprise` | Has never run against a real identity provider |

Their APIs may change in a minor release.

### Why cloud and enterprise ship provisional

Freezing an interface that has never run against the real thing is how a
project ends up supporting a mistake for years. Neither subpackage has met the
thing it abstracts: there is no Kubernetes, Postgres, Redis or identity
provider on the machine that built them.

The core has earned its freeze by contrast. It has been exercised under
concurrency, fuzzing and property tests, and by two independent SDK
implementations that must agree byte-for-byte on every key.

What that means in practice:

- A breaking change to a provisional module needs a `CHANGELOG.md` note, **not**
  a major bump.
- Promoting either to frozen requires it to have run against the real
  dependency first.
- Pin an exact version if you depend on either module's internals.

One guarantee does carry across the line today: `RemoteStore` implements the
frozen `Store` protocol, and all four method signatures match it exactly. Code
whose only dependency is "I can pass this to `Guard(store=...)`" is already
protected by the freeze.

```python
import inspect

from agentguard.cloud import RemoteStore
from agentguard.store import Store

print(all(inspect.signature(getattr(RemoteStore, m))
          == inspect.signature(getattr(Store, m))
          for m in ("try_claim", "mark_succeeded", "mark_failed", "get")))
```

```text
True
```

### Observability add-ons are outside the surface too

`agentguard.metrics`, `agentguard.otel` and `agentguard.clock` are not in
`__all__` and are not frozen. Nothing in the dedup guarantee depends on them.

### The CLI

`agentguard verify <trail>` and `agentguard show <trail>` are frozen in their
commands, their flags (`--json`, `--action-type`) and their exit codes: `0`
intact, `1` broken, `2` no such trail. Scripts in CI depend on those codes. The
human-readable text is not frozen; parse `--json` if you need the detail.

The Python functions behind the CLI (`agentguard.cli.main`) are not frozen.

## Semver policy

AgentGuard follows [Semantic Versioning 2.0.0](https://semver.org/).
`MAJOR.MINOR.PATCH`, where the public API is the frozen surface above **plus the
dedup key**.

### Breaking — requires a MAJOR bump

**Dedup key**

- Any change to the key formula, its field order, or the canonical JSON
  encoding (sorting, separators, ASCII escaping, float repr).
- Any change to how an adapter or the proxy derives `action_type`, `resource`,
  `scope` or the business params it passes through.
- Any change to a policy normalizer's output or a `dedup_window` format string.
- Any change to a built-in canonicalizer: which fields it keeps, how it
  normalizes them, which aliases it accepts, how it buckets a length.
- Any change to the number-normalization rules.
- Any change to what the default canonicalizer treats as volatile.
- Any change to `scope` or `dedup_window` semantics.
- Any change that makes a golden vector in `tests/fixtures/key_vectors.json`
  produce a different digest.

**Symbols**

- Removing a name from `__all__`, or renaming one.
- Changing a symbol's kind (class to function, and so on).
- Removing a public method, a dataclass field, an enum member, or a base class.
- Removing or renaming a parameter; making an optional parameter required;
  adding a required parameter; changing a parameter's default; converting a
  keyword parameter to positional or the reverse.
- Changing an exception's base classes, or changing which exception type a
  documented operation raises.
- Adding a method to the `Store` Protocol — every third-party backend would stop
  satisfying it.

**Behaviour**

- Making the store fail open, caching failures, or merging across `scope` or
  `dedup_window` — all three are forbidden outright by `CONSTRAINTS.md`, so the
  honest answer is that these never ship, not that they ship in a major.
- Giving `SemanticMatcher` the power to block.
- Changing the audit trail's `SCHEMA_VERSION`, or any on-disk field, such that
  `verify_chain` rejects a trail written by the previous version.
- Changing a CLI exit code.

### Not breaking — MINOR

- Adding a symbol to `__all__`.
- Adding a canonicalizer for an action type that had none, since no stored key
  exists for it.
- Adding a keyword parameter with a default that preserves current behaviour.
- Adding a store backend, an adapter, a policy normalizer, or an approval
  backend — adding one changes no existing key.
- Anything inside `agentguard.cloud` or `agentguard.enterprise`, including the
  cloud HTTP wire format (D021).
- Adding a method to a concrete store class. The `Store` protocol itself is
  frozen; `SQLiteStore` gaining a helper is not a break.

### Not breaking — PATCH

- Fixing a bug whose fix does not change any dedup key.
- Performance work, documentation, type annotations that narrow nothing at
  runtime.

!!! note "Adding a canonicalizer is a judgement call"
    Registering one for a *new* action type is a minor change. Registering one
    for an action type whose users have been relying on the **default**
    canonicalizer changes their keys — that is breaking, under the rule at the
    top of this page. Check whether the action type appears in any shipped
    canonicalizer table before deciding.

!!! note "Optional dependencies are not part of the surface"
    Moving a dependency behind an extra is not a break as long as the default
    path still works without it. D023 is the precedent: `cryptography` sits
    behind the new `crypto` extra and the stdlib `RSAPKCS1Verifier` stays the
    default, so `agentguard.enterprise` installs and verifies with no
    third-party package present.

## Worked example: D015

This is not hypothetical. It happened, and it is the reason the rule is written
the way it is.

In the v0.4-to-v0.7 train, `fingerprint.py` gained `_normalize_numbers`:
every float whose `.is_integer()` is true collapses to an `int` before the
canonical JSON is built. `amount: 10` and `amount: 10.0` now hash identically.

```python
from agentguard import fingerprint

base = dict(action_type="charge_card", resource="stripe.charges.create")
print(fingerprint(**base, business_params={"recipient": "a", "amount": 10})
      == fingerprint(**base, business_params={"recipient": "a", "amount": 10.0}))
```

```text
True
```

The change was right. It is semantically correct — those *are* the same intent —
and it was forced by the TypeScript SDK, because JavaScript has one number type
and cannot tell `10` from `10.0`, so without it a Python-to-Node handoff
double-executed (`DECISIONS.md`, D015).

It was also breaking, and the diff shows it in the worst possible way: not one
public name changed. No signature moved. `scripts/check_api_surface.py` would
have reported the surface compatible, correctly, because the surface *was*
compatible. Only the keys changed.

The consequence is recorded in `CHANGELOG.md` under 0.7.0:

> **Dedup keys change for any action whose params contained an integral float.**
> Flush the dedup store on upgrade, or accept one re-execution per affected
> intent.

Three things to take from it:

1. **The surface check is necessary, not sufficient.** It cannot see a key
   change. The golden vectors in `tests/fixtures/key_vectors.json` are what
   catch those, and that is why a vector diff is treated as a release blocker
   rather than a test update.
2. **"More correct" does not make it non-breaking.** The customer impact is
   identical whether the old key was wrong or right.
3. **The migration note must name the remedy.** "Flush the dedup store, or
   accept one re-execution per affected intent" is the whole instruction. A
   breaking release without it is not shippable.

After v1.0, a change of this shape requires a major version, a `Breaking`
changelog entry, and a migration note that says what to flush.

## Deprecation path

A frozen symbol is never removed without going through all four stages.

| Stage | What happens |
|---|---|
| 1. Announce | The replacement ships. The old symbol keeps working unchanged and the changelog names the replacement. The docs mark it deprecated. |
| 2. Warn | The old symbol emits a `DeprecationWarning` naming the replacement and the removal version. It still works. |
| 3. Removal | The next **major** release removes it. The changelog's `Breaking` section lists every removal. |
| 4. Record | The removed name stays listed in a "Removed in N.0" table so a reader of old code can find out where it went. |

**A deprecated symbol lives for at least two minor releases and one major
boundary — never less than six months**, whichever is longer. A symbol
deprecated in 1.3 is therefore removable in 2.0, but not before 1.5 and not
before six months have passed.

There is no deprecation path for a dedup key. A key either matches or it does
not; there is no warning stage in between. That asymmetry is why key changes get
their own, stricter rule.

## Enforcement

### The surface check

```bash
python scripts/check_api_surface.py
```

```text
OK - 34 exported symbols, surface compatible
```

It exits `1` on a removal, a kind change, a lost method, a lost dataclass field
or enum member, a removed base class, or an incompatible signature change —
naming each one. Additions pass. Run it in CI on every pull request.

Approving an intended break is one explicit command:

```bash
python scripts/check_api_surface.py --update
```

That is the point of the design. Regenerating the snapshot is a reviewable diff
in `docs/api-surface.json` that a human has to put their name on, not something
that happens as a side effect of a refactor.

### The key check

```bash
PYTHONPATH=. python -m pytest tests/test_cross_language_keys.py -q
cd packages/agentguard-js && npm test
```

Both suites assert against `tests/fixtures/key_vectors.json`. A digest changing
in that file is the signal the surface check cannot give you.

### The behaviour check

```bash
python tests/harness.py
```

Recall must stay at 1.0 and the false-block rate at 0.0. A release that worsens
either is not a release.

## Known divergences at the freeze

Honest list of things that are inconsistent as v1.0 is declared, each of which
needs a major bump to fix.

| Divergence | Fixing it is breaking because |
|---|---|
| `Guard` raises plain `RuntimeError` and `TimeoutError`, and `DuplicateBlocked`, rather than `StorePersistError`, `InFlightTimeoutError` and `DuplicateBlockedError`. Six exported error types are never raised. | Callers' `except` clauses would start or stop matching. |
| `DuplicateBlocked` subclasses `Exception`, not `AgentGuardError`, so `except AgentGuardError` does not catch it. | Re-parenting it changes which handler wins. |
| `HashChainSink` is not callable, unlike the other two sinks, so it cannot be passed as `audit_hook` directly. | Adding `__call__` is additive and would be a minor change — this one is fixable without a major. |
| `Guard`'s audit payload omits `resource`, `scope`, `result_digest`, `approval_state` and `approver`, so `HashChainSink` writes those fields empty. | Adding them changes every `entry_hash` in a trail written afterwards, though old trails still verify. |
| `AsyncGuard` accepts no `policy`, no `audit_hook` and no persist retry, and does not retry `mark_succeeded`. | Adding the retry changes when an async call raises. |

These are documented rather than quietly fixed because a reader comparing the
exported error hierarchy against the code will otherwise assume one of the two
is a typo.
