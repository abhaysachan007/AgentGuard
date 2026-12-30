# API reference

Everything on this page is exported from the top-level `agentguard` package.
All of it is covered by the [v1.0 API freeze](api-freeze.md), which also covers
two things that are *not* in `__all__`: the framework adapters and
`agentguard.approval.confirm_hook`.

Outside the freeze: `agentguard.cloud` and `agentguard.enterprise`, which ship
provisional, and the observability add-ons `agentguard.metrics`,
`agentguard.otel` and `agentguard.clock`.

```python
import agentguard

print(len(agentguard.__all__), "exported symbols")
print(agentguard.__all__ == sorted(agentguard.__all__))
```

```text
34 exported symbols
True
```

## Core

### `Guard`

```python title="signature"
Guard(
    store: Store | None = None,
    *,
    confirm_hook: Callable[[str, Mapping[str, Any]], bool] | None = None,
    destructive_actions: tuple[str, ...] = (),
    in_flight_wait_seconds: float = 30.0,
    default_ttl_seconds: float | None = None,
    persist_retry_attempts: int = 5,
    persist_retry_initial_delay: float = 0.05,
    audit_hook: Callable[[str, Mapping[str, Any]], None] | None = None,
    policy: Policy | None = None,
)
```

With no `store`, the default is `SQLiteStore()`, which is `":memory:"` and
therefore dedups nothing across a restart.

```python title="signature"
Guard.run(
    *,
    action_type: str,
    resource: str,
    business_params: Mapping[str, Any],
    fn: Callable[[], Any],
    scope: str = "",
    dedup_window: str = "",
    actor_id: str = "",
    trace_id: str = "",
) -> Any
```

Returns `fn()`'s result on a first execution, or the stored result on a replay.
See [the quickstart](index.md#quickstart) and [store backends](stores.md).

Public attributes set at construction: `store`, `confirm_hook`, `policy`,
`destructive_actions` (a `set`, not the tuple you passed),
`in_flight_wait_seconds`, `default_ttl_seconds`, `persist_retry_attempts`,
`persist_retry_initial_delay`, `audit_hook`.

### `AsyncGuard`

```python title="signature"
AsyncGuard(
    store: Store | None = None,
    *,
    confirm_hook: Callable[[str, Mapping[str, Any]], Awaitable[bool]] | None = None,
    destructive_actions: tuple[str, ...] = (),
    in_flight_wait_seconds: float = 30.0,
    default_ttl_seconds: float | None = None,
)
```

`await guard.run(...)` takes the same keyword arguments as `Guard.run`, with
`fn` an async callable. It accepts no `policy`, no `audit_hook` and no persist
retry; see [the async section](adapters.md#async).

### `idempotent`

```python title="signature"
idempotent(
    *,
    action_type: str,
    resource: str,
    extract_params: Callable[..., Mapping[str, Any]],
    guard: Guard | None = None,
    scope: str = "",
) -> Callable[[Callable[..., Any]], Callable[..., Any]]
```

Decorator over `Guard.run`. Pass `guard=` — otherwise the decorated function
gets a private in-memory store.

### `DuplicateBlocked`

Raised by `Guard.run` and `AsyncGuard.run` when `confirm_hook` returns false for
a first-time call. It subclasses `Exception` directly, **not**
`AgentGuardError`.

## Fingerprinting

### `fingerprint`

```python title="signature"
fingerprint(
    *,
    action_type: str,
    resource: str,
    business_params: Mapping[str, Any],
    scope: str = "",
    dedup_window: str = "",
) -> str
```

Returns the 64-character hex dedup key. See
[intent fingerprinting](fingerprinting.md).

### `register_canonicalizer`

```python title="signature"
register_canonicalizer(action_type: str, fn: Canonicalizer) -> None
```

`Canonicalizer` is `Callable[[Mapping[str, Any]], Mapping[str, Any]]`. Replaces
any existing entry for that action type, built-ins included. See
[writing a canonicalizer](canonicalizers.md).

## Store

### `Store`

The `Protocol` every backend satisfies: `try_claim`, `mark_succeeded`,
`mark_failed`, `get`. See [the contract](stores.md#the-contract).

### `SQLiteStore`

```python title="signature"
SQLiteStore(path: str = ":memory:")
```

Also has `close()`. The bundled durable default.

### `Record`

A dataclass: `key`, `status`, `result`, `error`, `created_at`, `updated_at`,
`ttl`, `actor_id`, `trace_id`. `ttl` is an absolute Unix expiry time.

### `Status`

A `str` enum: `IN_FLIGHT`, `SUCCEEDED`, `FAILED`, with values `"in_flight"`,
`"succeeded"`, `"failed"`.

```python
from agentguard import Status

print(Status.SUCCEEDED, Status.SUCCEEDED.value, Status("in_flight").name)
```

```text
Status.SUCCEEDED succeeded IN_FLIGHT
```

## Policy

### `load_policy`, `load_policy_str`

```python title="signature"
load_policy(path: str | Path) -> Policy
load_policy_str(text: str, *, fmt: str = "yaml") -> Policy
```

`load_policy` picks YAML or JSON from the file extension. Both raise
`PolicyError` on a malformed file. See [the policy DSL](policy.md).

### `Policy`

Dataclass holding `actions: dict[str, ActionPolicy]`, with `get(action_type)`
and `register_all()`.

### `ActionPolicy`

```python title="signature"
ActionPolicy(
    action_type: str,
    key_fields: list[str] = [],
    ignore_fields: list[str] = [],
    normalize: dict[str, str] = {},
    dedup_window: str = "none",
    ttl_seconds: int = 0,
    destructive: bool = False,
)
```

With `canonicalize(params)` and `window_value(now=None)`.

## Approvals

| Symbol | Shape |
|---|---|
| `ApprovalRequest` | `(action_type, params, key="", requested_by="")`, frozen |
| `ApprovalResult` | `(state, approver="", reason="", waited_seconds=0.0)`, frozen, with `.ok` |
| `AutoApprove` | `(*, approve=True)` |
| `CallbackApproval` | `(fn: Callable[[ApprovalRequest], bool])` |
| `WebhookApproval` | `(*, request_url, poll_url_template="", poll_interval_seconds=2.0, headers=None)` |
| `SlackApproval` | `(*, webhook_url, status_url_template, poll_interval_seconds=3.0)` |
| `EmailApproval` | `(*, smtp_host, to_addrs, from_addr, status_url_template, smtp_port=587, username="", password="", use_tls=True, poll_interval_seconds=5.0)` |

Each backend exposes `request(req, *, timeout_seconds) -> ApprovalResult`. The
`confirm_hook` adapter that wires one into a `Guard` lives in
`agentguard.approval`, not at the top level. See [approvals](approvals.md).

## Audit

| Symbol | Shape |
|---|---|
| `MemorySink` | `()`, callable, collects into `.events` |
| `JSONLSink` | `(path)`, callable, appends one JSON object per line |
| `HashChainSink` | `(path)`, **not** callable; use `.append()` or `.as_audit_hook()` |
| `verify_chain` | `(path) -> VerifyReport` |

`VerifyReport` is returned by `verify_chain` but is not itself exported; import
it from `agentguard.audit_v1` if you need to annotate it. See
[the audit trail](audit.md).

## Semantic matching

### `SemanticMatcher`

```python title="signature"
SemanticMatcher(
    *,
    embed_fn: Callable[[str], Sequence[float]],
    threshold: float = 0.95,
    max_matches: int = 5,
    cache: bool = True,
)
```

```python title="signature"
SemanticMatcher.check(
    *, action_type: str, text: str, candidates: Iterable[tuple[str, str]]
) -> Verdict
```

`candidates` are `(dedup_key, descriptive_text)` pairs for recent actions of the
same type. The returned `Verdict.state` is `"review"` or `"distinct"` — there is
no `"blocked"` state and there will not be one. An embedding score is a guess,
and a guess must never stop a legitimate first-time action.

```python
from agentguard import SemanticMatcher


def embed(text):
    words = set(text.lower().replace(",", " ").split())
    vocab = ["send", "bob", "the", "q3", "deck", "cancel", "invoice"]
    return [1.0 if w in words else 0.0 for w in vocab]


matcher = SemanticMatcher(embed_fn=embed, threshold=0.85)
verdict = matcher.check(
    action_type="send_email",
    text="Email Bob the Q3 deck",
    candidates=[("key1", "Send Bob the Q3 deck"),
                ("key2", "Cancel the Q3 invoice")],
)
print(verdict.state, verdict.needs_review)
print(verdict.best.key, round(verdict.best.score, 4))
```

```text
review True
key1 0.8944
```

`Match`, `Verdict`, `cosine` and `semantic_review_hook` live in
`agentguard.semantic` and are not exported at the top level. Threshold tuning
numbers from `benchmarks/eval_semantic.py` come from a deterministic stand-in
embedder and say nothing about a real model's accuracy.

## Errors

```text
Exception
├── AgentGuardError
│   ├── ApprovalError
│   ├── CanonicalizerError      (also ValueError)
│   ├── DuplicateBlockedError
│   ├── InFlightTimeoutError    (also TimeoutError)
│   ├── PolicyError             (also ValueError)
│   └── StoreError
│       └── StorePersistError
└── DuplicateBlocked
```

```python
from agentguard import (AgentGuardError, InFlightTimeoutError, PolicyError,
                        StorePersistError)

print(issubclass(StorePersistError, AgentGuardError))
print(issubclass(InFlightTimeoutError, TimeoutError))
print(issubclass(PolicyError, ValueError))
```

```text
True
True
True
```

!!! warning "`Guard` does not raise most of these"
    Three of the exported error types are raised somewhere in the package:
    `PolicyError` by the policy loader, `ApprovalError` by the approval
    backends, and `StoreError` by `RemoteStore` in `agentguard.cloud`.

    `Guard` itself raises none of them. It raises a plain `RuntimeError` when
    `mark_succeeded` exhausts its retries, a plain `TimeoutError` when an
    in-flight wait expires, and `DuplicateBlocked` — not
    `DuplicateBlockedError` — when a confirm hook rejects a call.
    `StorePersistError`, `InFlightTimeoutError`, `CanonicalizerError`,
    `DuplicateBlockedError` and `AgentGuardError` are declared but never
    raised anywhere.

    Catch the concrete exceptions as well as the typed ones until that is fixed:

    ```python title="illustrative"
    try:
        guard.run(...)
    except (AgentGuardError, DuplicateBlocked, RuntimeError, TimeoutError):
        ...
    ```

    The TypeScript SDK does throw its equivalents. Making the Python engine raise
    the typed hierarchy would change which exception callers catch, so it is
    tracked as a breaking change — see
    [the API freeze](api-freeze.md#known-divergences-at-the-freeze).

## Not exported

Real, supported, documented — but imported from a submodule and therefore
outside the freeze.

| Import | Covered in |
|---|---|
| `agentguard.stores.MemoryStore`, `PostgresStore`, `RedisStore`, `DynamoDBStore`, `D1Store` | [Store backends](stores.md) |
| `agentguard.adapters.*` — frozen, but imported per framework | [Framework adapters](adapters.md) |
| `agentguard.approval.confirm_hook` — frozen — plus `ApprovalBackend` and `PENDING`/`APPROVED`/`DENIED`/`TIMED_OUT` | [Approvals](approvals.md) |
| `agentguard.audit_v1.AuditEntry`, `VerifyReport`, `read_entries`, `digest_result`, `SCHEMA_VERSION` | [Audit trail](audit.md) |
| `agentguard.semantic.Verdict`, `Match`, `cosine`, `semantic_review_hook` | Above |
| `agentguard.metrics.Metrics`, `metrics_audit_hook`, `structured_log_hook` | [Audit trail](audit.md#metrics-and-tracing) |
| `agentguard.otel.otel_audit_hook`, `get_tracer`, `is_available` | [Audit trail](audit.md#metrics-and-tracing) |
| `agentguard.clock.check_clock_skew` | — |
| `agentguard.cli.main`, `agentguard.proxy.serve` | [Audit trail](audit.md#agentguard-verify), [adapters](adapters.md#proxy-mode) |
| `agentguard.cloud.*`, `agentguard.enterprise.*` — provisional | [API freeze](api-freeze.md#scope-of-the-freeze-d021) |
