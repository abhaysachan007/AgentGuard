# AgentGuard

AgentGuard is an idempotency SDK for AI agents. An agent retries a side-effecting
action — after a dropped acknowledgement, a crash mid-execution, or an A-to-B
handoff — and AgentGuard returns the first result instead of executing the action
a second time.

It does that by fingerprinting *intent* rather than request bytes. A retry that
reorders JSON fields, lowercases a name, carries a fresh `request_id`, or has the
model reword the wrapper prose still produces the same key.

## Install

AgentGuard has no required dependencies. The core, the SQLite store, the policy
loader (JSON), the audit trail, and the CLI all run on the standard library.

```bash
pip install agentguard
```

Optional extras:

| Extra | Pulls in | For |
|---|---|---|
| `agentguard[postgres]` | `psycopg`, `psycopg_pool` | `PostgresStore` |
| `agentguard[redis]` | `redis` | `RedisStore` |
| `agentguard[dynamodb]` | `boto3` | `DynamoDBStore` |
| `agentguard[d1]` | nothing (stdlib `urllib`) | `D1Store` |
| `agentguard[otel]` | `opentelemetry-api`, `opentelemetry-sdk` | OpenTelemetry spans |
| `agentguard[policy]` | `PyYAML` | YAML policy files |
| `agentguard[crypto]` | `cryptography` | `CryptographyVerifier`, an opt-in alternative to the stdlib RSA verifier |
| `agentguard[enterprise]` | `cryptography` | `agentguard.enterprise` with the optional crypto backend |

`agentguard.cloud` deliberately has no extra: the service and `RemoteStore` are
stdlib-only (`http.server`, `urllib`, `sqlite3`), so they install with the base
package. `agentguard.enterprise` also imports with no third-party package
present — the default OIDC verifier is hand-rolled on the standard library, and
`cryptography` is only needed for a FIPS-validated or hardware-backed path.

!!! note "Not yet published"
    The package is not on PyPI yet. Until the first release, install from a
    checkout with `pip install -e .`. See [Releasing](releasing.md).

## Quickstart

```python
from agentguard import Guard, SQLiteStore

calls = []
guard = Guard(store=SQLiteStore(":memory:"))


def airline_book(passenger, origin, destination, date):
    calls.append(passenger)
    return {"booking_id": "BK-0001", "status": "confirmed"}


def book(params):
    return guard.run(
        action_type="book_flight",
        resource="airline.book",
        business_params=params,
        fn=lambda: airline_book(
            params["passenger"], params["from"], params["to"], params["date"]
        ),
    )


first = book({"passenger": "Ada", "from": "LHR", "to": "JFK",
              "date": "2027-01-15", "request_id": "req_a"})

# The retry: field order changed, case changed, new request_id.
second = book({"date": "2027-01-15", "to": "jfk", "from": "lhr",
               "passenger": "ADA", "request_id": "req_b"})

print(first)
print(second)
print("real calls:", len(calls))
```

```text
{'booking_id': 'BK-0001', 'status': 'confirmed'}
{'booking_id': 'BK-0001', 'status': 'confirmed'}
real calls: 1
```

The second `book()` never reached `airline_book`. It returned the stored result
of the first.

## The decorator

For a plain Python callable, `@idempotent` is the shorter form. `extract_params`
receives the wrapped function's arguments and returns the business params to
fingerprint.

```python
from agentguard import Guard, idempotent
from agentguard.stores import MemoryStore

sent = []


@idempotent(
    action_type="send_email",
    resource="smtp.send",
    extract_params=lambda to, subject, body: {
        "to": to, "subject": subject, "body": body,
    },
    guard=Guard(store=MemoryStore()),
)
def send_email(to, subject, body):
    sent.append(to)
    return {"message_id": f"msg-{len(sent)}"}


print(send_email("Bob@Gmail.com", "Q3 deck", "Here it is."))
# Same person, same subject, body reworded by the model.
print(send_email("b.ob+news@gmail.com", "q3  deck", "Here is the Q3 deck, attached."))
print("sends:", sent)
```

```text
{'message_id': 'msg-1'}
{'message_id': 'msg-1'}
sends: ['Bob@Gmail.com']
```

The built-in `send_email` canonicalizer strips Gmail dots and `+tags`, collapses
whitespace in the subject, and drops the body from the key — see
[Writing a canonicalizer](canonicalizers.md) for why.

!!! warning "Pass a Guard to `@idempotent`"
    Without `guard=`, the decorator constructs its own `Guard()`, which defaults
    to `SQLiteStore(":memory:")`. That store is private to the decorated
    function and disappears with the process, so it dedups nothing across a
    crash. Always pass a Guard with a durable store in production.

## What `Guard.run` takes

| Argument | Meaning |
|---|---|
| `action_type` | Which canonicalizer applies, e.g. `"book_flight"`, `"charge_card"` |
| `resource` | The endpoint or tool being called, e.g. `"stripe.charges.create"` |
| `business_params` | The parameters that define the intent |
| `fn` | Zero-argument callable that performs the real side effect |
| `scope` | Tenant or workflow-run id; isolates legitimate repeats across runs |
| `dedup_window` | Coarse time bucket, e.g. `"2026-12-26"`, for time-bounded dedup |
| `actor_id`, `trace_id` | Recorded on the claim and emitted to the audit hook |

`action_type`, `resource`, `business_params`, `scope` and `dedup_window` feed
the key; `fn`, `actor_id` and `trace_id` do not. Two calls that differ in any of
the first five are different intents.

## How it behaves

1. Fingerprint the intent.
2. `store.try_claim(key)` — one atomic insert. The winner gets `None` back.
3. Winner executes `fn()`, then records the result under the key.
4. A later call that finds a `succeeded` record returns the stored result.
5. A concurrent call that finds an `in_flight` record polls until the first one
   resolves, then returns the same result.
6. If `fn()` raises, the record is deleted and the exception propagates.
   Failures are never cached, so the next attempt genuinely retries.

The store never fails open. If the dedup store is unreachable, `Guard.run`
raises and the real action does not run — an action that did not happen is a
retry; one that happened twice is a refund.

## About the examples

Every fenced `python` block with no title on it was executed against this
source tree, and the `text` block under it is that run's actual output, pasted
verbatim. A block with a title is not run: `signature` marks a declaration,
`illustrative` a fragment, and anything else names what the example needs that
this machine does not have — a Postgres server, a Slack webhook, an installed
framework.

## Where to go next

- [Intent fingerprinting](fingerprinting.md) — the key formula and what each
  input does.
- [Writing a canonicalizer](canonicalizers.md) — the per-action-type rules that
  decide what counts as the same intent.
- [Store backends](stores.md) — SQLite, Postgres, Redis, DynamoDB, D1, memory.
- [Framework adapters](adapters.md) — LangChain, CrewAI, MCP, OpenAI tools and
  six more.
- [Policy DSL](policy.md) — declare dedup rules in YAML instead of code.
- [Approvals](approvals.md) — human-in-the-loop on destructive actions.
- [Audit trail](audit.md) — hash-chained trail and `agentguard verify`.
- [TypeScript SDK](typescript.md) — byte-identical keys from Node.
- [v1.0 API freeze](api-freeze.md) — what is frozen and what counts as breaking.
