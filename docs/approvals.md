# Approvals

An approval puts a human in front of a destructive action's *first* execution.
A replay of that same intent returns the stored result and never prompts anyone
again — which is the reason approvals belong behind the dedup layer rather than
in front of it.

## How it wires up

`Guard` has one gate: `confirm_hook`, a
`Callable[[str, Mapping[str, Any]], bool]`. It is consulted when the action type
is in `destructive_actions` **and** the store holds no record for the key yet. A
`False` return raises `DuplicateBlocked` and `fn()` never runs.

`agentguard.approval.confirm_hook` adapts any approval backend to that shape.

```python
from agentguard import CallbackApproval, DuplicateBlocked, Guard
from agentguard.approval import confirm_hook
from agentguard.stores import MemoryStore

asked = []
backend = CallbackApproval(
    lambda req: asked.append(req.action_type) or req.params["amount"] < 100
)

guard = Guard(
    store=MemoryStore(),
    destructive_actions=("charge_card",),
    confirm_hook=confirm_hook(backend, timeout_seconds=300, requested_by="agent-a"),
)

params = {"recipient": "acct_1", "amount": 42, "currency": "usd"}
print(guard.run(action_type="charge_card", resource="stripe.charges.create",
                business_params=params, fn=lambda: {"id": "ch_1"}))
print(guard.run(action_type="charge_card", resource="stripe.charges.create",
                business_params={**params, "request_id": "r2"},
                fn=lambda: {"id": "ch_2"}))
print("times a human was asked:", len(asked))

try:
    guard.run(action_type="charge_card", resource="stripe.charges.create",
              business_params={"recipient": "acct_9", "amount": 5000,
                               "currency": "usd"},
              fn=lambda: {"id": "ch_3"})
except DuplicateBlocked as exc:
    print("blocked:", exc)
```

```text
{'id': 'ch_1'}
{'id': 'ch_1'}
times a human was asked: 1
blocked: Confirm hook rejected charge_card
```

Mark an action destructive either by listing it in `destructive_actions=(...)`
or by setting `destructive: true` in a [policy](policy.md).

## Request and result

```python
from agentguard import ApprovalRequest, ApprovalResult

req = ApprovalRequest(action_type="charge_card",
                      params={"recipient": "acct_1", "amount": 5000},
                      key="charge_card-9f3c", requested_by="agent-a")
print(req.action_type, req.key, req.requested_by)

print(ApprovalResult(state="approved", approver="ada@example.com").ok)
print(ApprovalResult(state="timed_out").ok)
```

```text
charge_card charge_card-9f3c agent-a
True
False
```

`state` is one of `pending`, `approved`, `denied`, `timed_out` — the module-level
constants `PENDING`, `APPROVED`, `DENIED` and `TIMED_OUT` in
`agentguard.approval`. Only `approved` makes `.ok` true.

!!! note "The key in an ApprovalRequest is not the dedup key"
    `Guard` does not pass the dedup key to `confirm_hook`, so the adapter mints a
    fresh id per request: `f"{action_type}-{uuid4().hex}"`. Polling backends need
    a unique id, otherwise every request polls the same endpoint and one approval
    could satisfy a different action. Do not treat `ApprovalRequest.key` as the
    fingerprint.

## Backends

All five implement the `ApprovalBackend` protocol:

```python title="agentguard/approval.py"
class ApprovalBackend(Protocol):
    def request(self, req: ApprovalRequest, *,
                timeout_seconds: float) -> ApprovalResult: ...
```

### `AutoApprove`

Development and tests only. `AutoApprove()` approves everything;
`AutoApprove(approve=False)` denies everything.

```python
from agentguard import ApprovalRequest, AutoApprove

req = ApprovalRequest(action_type="charge_card", params={"amount": 5000})
print(AutoApprove().request(req, timeout_seconds=1).state)
print(AutoApprove(approve=False).request(req, timeout_seconds=1).state)
```

```text
approved
denied
```

### `CallbackApproval`

Wraps any `Callable[[ApprovalRequest], bool]` — a CLI prompt, an internal
service client, a test double. A callback that raises becomes `ApprovalError`.

```python
from agentguard import ApprovalError, ApprovalRequest, CallbackApproval


def broken(req):
    raise OSError("approval service down")


try:
    CallbackApproval(broken).request(
        ApprovalRequest(action_type="charge_card", params={}), timeout_seconds=1)
except ApprovalError as exc:
    print("ApprovalError:", exc)
```

```text
ApprovalError: approval callback failed: approval service down
```

### `WebhookApproval`

POSTs the request to `request_url`, then polls `poll_url_template` until the
state is `approved` or `denied`, or the timeout expires.

```python title="needs a running approval service"
from agentguard.approval import WebhookApproval

backend = WebhookApproval(
    request_url="https://approvals.internal/requests",
    poll_url_template="https://approvals.internal/requests/{id}",
    poll_interval_seconds=2.0,
    headers={"Authorization": "Bearer ..."},
)
```

The POST body is `{"action_type", "params", "key", "requested_by"}`. If the POST
response itself carries `{"state": "approved"}` the backend returns immediately
and never polls — that is the synchronous mode. Otherwise the response's `"id"`
(falling back to the request key) is substituted into `poll_url_template`, which
may use `{id}` and `{key}`.

A pending POST response with no `poll_url_template` configured raises
`ApprovalError` rather than hanging.

### `SlackApproval`

A `WebhookApproval` subclass for Slack incoming webhooks.

```python title="needs a Slack webhook and a status endpoint"
from agentguard import SlackApproval

backend = SlackApproval(
    webhook_url="https://hooks.slack.com/services/...",
    status_url_template="https://approvals.internal/slack/{key}",
    poll_interval_seconds=3.0,
)
```

Slack's incoming webhooks are fire-and-forget: there is no way to read a button
click back from the webhook. You must run an interactivity handler that records
the decision and a status endpoint that `status_url_template` points at. The
message Slack receives is the action type, the sorted parameters, and the
request key.

### `EmailApproval`

Sends via SMTP, then polls a status endpoint for the same reason.

```python title="needs an SMTP server and a status endpoint"
from agentguard import EmailApproval

backend = EmailApproval(
    smtp_host="smtp.example.com",
    smtp_port=587,
    to_addrs=["oncall@example.com"],
    from_addr="agentguard@example.com",
    status_url_template="https://approvals.internal/email/{key}",
    username="agentguard",
    password="...",          # from your secret store, never a literal
    use_tls=True,
)
```

Credentials come from the caller. Nothing in the module reads an environment
variable or a credentials file.

## Timeouts fail closed

An approval that times out, is denied, cannot be delivered, or whose backend
errors all mean the same thing: the action does not run.

| Outcome | `ApprovalResult.state` | `Guard.run` |
|---|---|---|
| Approved | `approved` | Executes |
| Denied | `denied` | Raises `DuplicateBlocked` |
| No answer within `timeout_seconds` | `timed_out` | Raises `DuplicateBlocked` |
| Backend unreachable or raised | — | Raises `ApprovalError` |

There is no fail-open mode and adding one would defeat the purpose. An
unapproved charge that did not happen is a retry; one that happened is a refund
and an apology.

!!! warning "The confirm hook blocks the calling thread"
    `Guard.run` calls `confirm_hook` synchronously, so a `timeout_seconds` of 300
    can park a worker for five minutes. `WebhookApproval`, `SlackApproval` and
    `EmailApproval` poll in a `time.sleep` loop. Size your worker pool for that,
    or run approvals out of band and call `Guard.run` once the decision is in.

## Observing decisions

`confirm_hook` takes an optional `on_result` callback that receives both the
request and the result. Use it to write approvals into the
[audit trail](audit.md).

```python
from agentguard import AutoApprove, Guard
from agentguard.approval import confirm_hook
from agentguard.stores import MemoryStore

decisions = []
guard = Guard(
    store=MemoryStore(),
    destructive_actions=("charge_card",),
    confirm_hook=confirm_hook(
        AutoApprove(),
        on_result=lambda req, res: decisions.append(
            (req.action_type, res.state, res.approver)),
    ),
)
guard.run(action_type="charge_card", resource="stripe.charges.create",
          business_params={"recipient": "acct_1", "amount": 42, "currency": "usd"},
          fn=lambda: {"id": "ch_1"})
print(decisions)
```

```text
[('charge_card', 'approved', 'auto')]
```

`Guard` does not populate the audit payload's `approval_state` or `approver`
fields itself, so this callback is how those fields get a value.

## Async

`AsyncGuard` also takes a `confirm_hook`, but it must be an async callable
returning `bool`. The `agentguard.approval` backends are synchronous and are not
directly usable there; wrap one in `asyncio.to_thread` or implement the async
hook yourself.
