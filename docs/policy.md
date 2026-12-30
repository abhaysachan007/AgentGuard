# Policy DSL

A policy declares per-action dedup rules in YAML or JSON instead of Python. It
covers the common canonicalizer shape — pick fields, normalize them, set a
window and a TTL, flag the action destructive — without writing a function.

YAML needs `pip install 'agentguard[policy]'`. JSON needs nothing; `load_policy`
decides by file extension.

## A policy file

```yaml title="policy.yaml"
actions:
  charge_card:
    key_fields: [recipient, amount, currency]
    normalize:
      recipient: lower_strip
      amount: minor_units
      currency: upper_strip
    dedup_window: daily
    ttl_seconds: 86400
    destructive: true

  send_email:
    ignore_fields: [body, request_id, timestamp]
    normalize:
      to: email
      subject: lower_strip
    dedup_window: hourly
```

Load it and hand it to a `Guard`:

```python title="reads policy.yaml from disk"
from agentguard import Guard, SQLiteStore, load_policy

guard = Guard(store=SQLiteStore("agentguard.db"), policy=load_policy("policy.yaml"))
```

`load_policy_str` does the same from a string, with `fmt="yaml"` (the default) or
`fmt="json"`.

## Keys

| Key | Type | Default | Meaning |
|---|---|---|---|
| `key_fields` | list of strings | `[]` | Allow-list: only these fields enter the key |
| `ignore_fields` | list of strings | `[]` | Deny-list: everything except these enters the key |
| `normalize` | map of field to normalizer | `{}` | Per-field normalization |
| `dedup_window` | `none`/`hourly`/`daily`/`weekly`/`monthly` | `none` | Time bucket |
| `ttl_seconds` | non-negative int | `0` | Record lifetime in seconds; `0` means "no policy opinion", so the Guard's own `default_ttl_seconds` applies |
| `destructive` | bool | `false` | Requires confirmation before first execution |

`key_fields` and `ignore_fields` are mutually exclusive. An allow-list and a
deny-list together make the resulting key ambiguous, so supplying both is a load
error rather than a precedence rule you have to remember.

Prefer `key_fields`. With a deny-list, a new field the model starts emitting
silently joins the key and splits one intent into two.

## Normalizers

| Name | Effect |
|---|---|
| `lower_strip` | `str(v).strip().lower()` |
| `upper_strip` | `str(v).strip().upper()` |
| `strip` | `str(v).strip()` |
| `date` | First 10 characters — `YYYY-MM-DD` |
| `int` | `int(float(v))`, falling back to `repr(v)` |
| `minor_units` | `round(float(v) * 100)`, falling back to `repr(v)` |
| `email` | Lowercase and strip, drop any `+tag` on every domain, and drop dots in the local part for `gmail.com` and `googlemail.com` only |
| `digits` | Every non-digit character removed |

An unknown normalizer name is a load error that lists the known ones.

```python
from agentguard import load_policy_str

POLICY = """
actions:
  charge_card:
    key_fields: [recipient, amount, currency]
    normalize:
      recipient: lower_strip
      amount: minor_units
      currency: upper_strip
    dedup_window: daily
    ttl_seconds: 86400
    destructive: true
"""

action = load_policy_str(POLICY).get("charge_card")
print(action.canonicalize({"recipient": " Acct_1 ", "amount": "12.5",
                           "currency": "usd", "memo": "ignored"}))
print(action.ttl_seconds, action.destructive, action.dedup_window)
```

```text
{'recipient': 'acct_1', 'amount': 1250, 'currency': 'USD'}
86400 True daily
```

Note that `memo` is gone: `key_fields` dropped it. `minor_units` turned the
string `"12.5"` into the integer `1250`, so `12.5`, `"12.50"` and `12.500` are
one intent.

## Validation happens at load time

A malformed policy raises `PolicyError` when you load it, never when an action
runs. A typo must not be able to silently widen a dedup window in production.

```python
from agentguard import PolicyError, load_policy_str

for bad in (
    "actions:\n  pay:\n    dedup_window: dayly\n",
    "actions:\n  pay:\n    key_fields: [a]\n    ignore_fields: [b]\n",
    "actions:\n  pay:\n    normalize:\n      amount: cents\n",
    "actions:\n  pay:\n    ttl_seconds: -1\n",
    "actions:\n  pay:\n    typo_key: 1\n",
    "settings: {}\n",
):
    try:
        load_policy_str(bad)
    except PolicyError as exc:
        print(str(exc).split(" — ")[0])
```

```text
actions.pay.dedup_window must be one of ['daily', 'hourly', 'monthly', 'none', 'weekly'], got 'dayly'
actions.pay: key_fields and ignore_fields are mutually exclusive
actions.pay.normalize.amount: unknown normalizer 'cents'
actions.pay.ttl_seconds must be a non-negative int
actions.pay: unknown keys ['typo_key']
policy must have an 'actions' mapping
```

## What a policy does to a Guard

`Guard(policy=...)` does four things at construction and on each run:

1. Calls `policy.register_all()`, installing each action's `canonicalize` into
   the global canonicalizer registry.
2. Adds every action flagged `destructive: true` to `destructive_actions`.
3. On a run with no explicit `dedup_window=`, supplies the policy's computed
   window value.
4. On a run where the policy sets a non-zero `ttl_seconds`, uses it for the
   claim's TTL in place of `default_ttl_seconds`.

```python
from agentguard import Guard, load_policy_str
from agentguard.stores import MemoryStore

POLICY = """
actions:
  charge_card:
    key_fields: [recipient, amount, currency]
    normalize:
      recipient: lower_strip
      amount: minor_units
      currency: upper_strip
    dedup_window: daily
    ttl_seconds: 86400
    destructive: true
"""

log = []
guard = Guard(
    store=MemoryStore(),
    policy=load_policy_str(POLICY),
    confirm_hook=lambda action, params: log.append(("confirm", action)) or True,
)
first = guard.run(action_type="charge_card", resource="stripe.charges.create",
                  business_params={"recipient": "acct_1", "amount": 12.5,
                                   "currency": "usd"},
                  fn=lambda: log.append("charged") or {"id": "ch_1"})
second = guard.run(action_type="charge_card", resource="stripe.charges.create",
                   business_params={"recipient": "ACCT_1 ", "amount": "12.50",
                                    "currency": "USD", "request_id": "r2"},
                   fn=lambda: log.append("charged") or {"id": "ch_2"})
print(first, second)
print(log)
print("destructive:", sorted(guard.destructive_actions))
```

```text
{'id': 'ch_1'} {'id': 'ch_1'}
[('confirm', 'charge_card'), 'charged']
destructive: ['charge_card']
```

The confirmation was asked once, on the first execution. The replay returned the
stored result without asking a human again — that is the point of putting the
approval behind the dedup layer.

An explicit `dedup_window=` argument to `Guard.run` still wins over the policy's.
The policy fills the gap; it does not override the caller.

## Window values

`ActionPolicy.window_value()` formats the current UTC time:

| `dedup_window` | Format | Example |
|---|---|---|
| `none` | empty string | `""` |
| `hourly` | `%Y-%m-%dT%H` | `2026-12-26T14` |
| `daily` | `%Y-%m-%d` | `2026-12-26` |
| `weekly` | `%G-W%V` (ISO week) | `2026-W52` |
| `monthly` | `%Y-%m` | `2026-12` |

Windows are wall-clock buckets, not sliding ones. Two calls three minutes apart
either side of midnight UTC fall in different `daily` buckets and both execute.
Set `dedup_window: none` and use an explicit `scope` when you need a sliding
guarantee.

## A policy changes your keys

`register_all` *replaces* the canonicalizer for each action it names, including
a built-in. Writing a policy for `charge_card` overrides the built-in payment
canonicalizer, so every key for that action type changes and the first call
after the policy lands re-executes. Decide on a policy before you have records
you care about, or flush the store when you introduce one.
