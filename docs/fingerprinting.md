# Intent fingerprinting

## The key formula

```text
key = SHA-256(canonical_json([
    action_type,
    resource,
    canonicalize(business_params),
    scope,
    dedup_window,
]))
```

`canonical_json` is `json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str)`
over a value tree that has first had integral floats collapsed to ints. The
result is a 64-character lowercase hex digest.

Everything that matters happens in `canonicalize`. It is a per-`action_type`
function that answers one question: *which fields define identity for this kind
of action, and how do we normalize them so cosmetic variation does not matter?*

```python
from agentguard import fingerprint

print(fingerprint(
    action_type="book_flight",
    resource="airline.book",
    business_params={"passenger": "Ada", "from": "LHR", "to": "JFK",
                     "date": "2027-01-15"},
))
```

```text
451dbe27a4e6cde52568b809594b380908b36bb779d4ea111325acbf85f48d9e
```

That digest is a committed golden vector. The Python SDK, the TypeScript SDK and
`tests/fixtures/key_vectors.json` all agree on it, and a change to it is a
breaking change — see [the API freeze](api-freeze.md#a-changed-dedup-key-is-a-breaking-change).

## Why not hash the bytes

A byte hash of the request is the obvious implementation and it does not work.
An agent that retries regenerates its JSON: field order shifts, the model
rewords prose, a fresh `request_id` and timestamp go in, `10` becomes `10.0`.
Identical intent, different bytes, different hash, second charge.

```python
from agentguard import fingerprint

a = {"passenger": "Ada", "from": "LHR", "to": "JFK",
     "date": "2027-01-15", "request_id": "req_a", "timestamp": 1764000000}
b = {"date": "2027-01-15", "request_id": "req_b", "to": "jfk",
     "from": " lhr ", "passenger": "ADA", "retry_count": 2}

key_a = fingerprint(action_type="book_flight", resource="airline.book",
                    business_params=a)
key_b = fingerprint(action_type="book_flight", resource="airline.book",
                    business_params=b)
print("same intent, same key:", key_a == key_b)

import hashlib
import json
print("byte hashes equal:",
      hashlib.sha256(json.dumps(a).encode()).hexdigest()
      == hashlib.sha256(json.dumps(b).encode()).hexdigest())
```

```text
same intent, same key: True
byte hashes equal: False
```

A byte-hash fallback is explicitly forbidden in this codebase. If
canonicalization cannot decide, the answer is a better canonicalizer, not a
hash of the raw request.

## The five inputs

### `action_type`

Selects the canonicalizer. If no canonicalizer is registered for the name, a
default applies: it keeps every field whose lowercased name is not in this list.

```text
timestamp  ts  time  now  request_id  req_id  trace_id  correlation_id
idempotency_key  nonce  uuid  attempt  retry_count
```

```python
from agentguard import fingerprint

base = dict(action_type="unregistered_action", resource="svc.do")
print(fingerprint(**base, business_params={"widget": 1, "timestamp": 100, "nonce": "a"})
      == fingerprint(**base, business_params={"widget": 1, "TIMESTAMP": 200, "Nonce": "b"}))
print(fingerprint(**base, business_params={"widget": 1, "requestID": "a"})
      == fingerprint(**base, business_params={"widget": 1, "requestID": "b"}))
```

```text
True
False
```

The match is on the lowercased name, so `TIMESTAMP` is stripped — but
`requestID` is not, because `requestid` is not in the list. The default
canonicalizer is a starting point, not a production answer. Register a real one
for every action type that matters.

### `resource`

The endpoint or tool identifier: `"stripe.charges.create"`, `"airline.book"`,
`"mcp.send_email"`. It is part of the key, so the same intent sent to two
different backends is two different intents. That is deliberate — charging a
card on Stripe and charging it on Adyen are not the same action.

### `business_params`

The parameters that describe what is being done. Pass everything the tool
received; the canonicalizer decides what survives into the key.

### `scope`

A tenant id, a user id, or a workflow-run id. Scope isolates: the same intent in
a different scope is a different key, so a legitimate repeat in a new run is
never falsely blocked.

```python
from agentguard import fingerprint

params = {"recipient": "acct_1", "amount": 42, "currency": "usd"}
k1 = fingerprint(action_type="charge_card", resource="stripe.charges.create",
                 business_params=params, scope="run-1")
k2 = fingerprint(action_type="charge_card", resource="stripe.charges.create",
                 business_params=params, scope="run-2")
print(k1 == k2)
```

```text
False
```

Use scope whenever the same action legitimately repeats and the only thing
distinguishing the repeats is "it is a different run". Without it, a monthly
payroll run would block every month after the first.

### `dedup_window`

A coarse time bucket. Two identical intents in the same window collapse; the
same intent in the next window is allowed through. You can pass the bucket
directly, or have a [policy](policy.md) compute it (`hourly`, `daily`, `weekly`,
`monthly`).

```python
from agentguard import fingerprint

def key(window, request_id):
    return fingerprint(
        action_type="charge_card", resource="stripe.charges.create",
        business_params={"recipient": "acct_1", "amount": 42,
                         "currency": "usd", "request_id": request_id},
        dedup_window=window,
    )


print("retry within the window:", key("2026-12-26", "a") == key("2026-12-26", "b"))
print("same charge next window:", key("2026-12-26", "a") == key("2026-12-27", "a"))
```

```text
retry within the window: True
same charge next window: False
```

`scope` and `dedup_window` are isolation mechanisms, never merge mechanisms.
Nothing in the engine merges two keys that differ in either.

## Number normalization

Before the canonical JSON is built, every float whose `.is_integer()` is true
becomes an `int`. `amount: 10` and `amount: 10.0` therefore produce one key.

```python
from agentguard import fingerprint

base = dict(action_type="charge_card", resource="stripe.charges.create")
print(fingerprint(**base, business_params={"recipient": "a", "amount": 10})
      == fingerprint(**base, business_params={"recipient": "a", "amount": 10.0}))
```

```text
True
```

There are two reasons, and the second one forced it. Semantically they are the
same intent. And JavaScript has a single number type that cannot distinguish
`10` from `10.0`, so without this rule the Python and TypeScript SDKs produced
different keys for the same action and a Python-to-Node handoff double-executed.

`nan` and `inf` are not JSON numbers, so they are replaced with their `repr`
before hashing rather than being emitted as bare `NaN`/`Infinity`.

## What is deliberately not in the key

- **Request bytes.** See above.
- **Headers, auth, user agents.** Volatile and irrelevant to intent.
- **Free-text bodies**, for action types where the model rewrites them. The
  `send_email` and `send_slack` canonicalizers keep a length bucket instead of
  the text. If identity really does depend on the body, pass a stable
  `template_id`.
- **The result.** The key describes the request, not the response.

## The failure mode that matters

The fingerprint must be loose enough to catch a reworded retry and tight enough
to let a genuine repeat purchase through. Of the two directions, the false block
is the loud one: refusing a legitimate first-time action is worse than the
duplicate AgentGuard exists to stop, because the user sees it immediately and
has no workaround.

Two consequences run through the whole design:

- Semantic (embedding) matching can only ask for review, never block. See
  [`SemanticMatcher`](api.md#semanticmatcher).
- `tests/harness.py` reports recall and false-block rate on seeded cases. It is
  not one of CI's three jobs, so run it yourself: a change that worsens the
  false-block rate is a release blocker, enforced by review rather than by a
  workflow.
