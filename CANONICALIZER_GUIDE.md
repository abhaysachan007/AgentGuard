# Writing a canonicalizer

Shipping a canonicalizer is the smallest PR you can send AgentGuard. It's
also the highest-leverage: every new action type the library covers is one
more team that `pip install agentguard` solves for.

## What a canonicalizer does

Given the loose arguments an agent passes to a side-effecting action, return
only the fields that **define identity**, in a normalized form.

> *Identity:* two inputs should hash to the same key iff the same real-world
> action would result.

## The function signature

```python
from typing import Any, Mapping

def _my_action_canon(params: Mapping[str, Any]) -> Mapping[str, Any]:
    return { ... }
```

Then register it:

```python
from agentguard.fingerprint import register_canonicalizer
register_canonicalizer("my_action", _my_action_canon)
```

Put both in `agentguard/canonicalizers_ext.py` so a `from agentguard import *`
auto-registers it.

## The three questions you must answer

For every new action type, write down the answers in the PR description.

### 1. What makes two inputs identical?

List the identity fields. Everything else is noise.

| Action | Identity fields |
|---|---|
| `charge_card` | recipient, amount, currency |
| `book_flight` | passenger, origin, destination, date |
| `send_email` | to, subject, template_id (NOT body) |
| `create_calendar_event` | title, start, end, attendees |

### 2. How do you normalize each field?

Strip cosmetic differences without changing meaning. Common moves:

- **Names:** `.strip().lower()` — "Ada" and "ADA" are the same person.
- **Currency / airport codes:** `.strip().upper()` — "usd" and "USD" match.
- **Dates:** parse and emit only the identifying bits: `str(x)[:10]` for day.
- **Amounts:** multiply to minor units and cast to int — `10.0 == 10.00 == "10"`.
- **Emails:** for Gmail, strip dots and `+tag` from the local part.
- **Lists:** `sorted(...)` so order doesn't matter when it shouldn't.

### 3. What two inputs SHOULD be different?

Pick a pair the canonicalizer MUST distinguish. If it collapses them, your
canon is too loose — users will get silent false blocks.

## The test template

Every canonicalizer needs at least two tests:

```python
# tests/test_canonicalizers_ext.py
from agentguard.fingerprint import fingerprint
import agentguard.canonicalizers_ext  # noqa: F401

def _fp(action, params, scope=""):
    return fingerprint(action_type=action, resource="r",
                        business_params=params, scope=scope)

def test_my_action_dedups_reworded_retry():
    a = _fp("my_action", { ... first serialization ... })
    b = _fp("my_action", { ... second serialization, same intent ... })
    assert a == b, "canonicalizer too tight"

def test_my_action_distinguishes_legit_different_calls():
    a = _fp("my_action", { ... one real action ... })
    c = _fp("my_action", { ... a genuinely different action ... })
    assert a != c, "canonicalizer too loose"
```

Then add to `tests/harness.py`:

```python
duplicate_cases = [
    ...,
    (
        { ... same-intent-a ... },
        { ... same-intent-b ... },
    ),
]
legitimate_cases = [
    ...,
    ({... base ...}, ["scope-1", "scope-2"]),
]
```

The harness fails CI if your addition drops recall below 1.0 or raises
false-block rate above 0.0 on the seeded cases.

## Red flags

- **Including `timestamp`, `request_id`, `trace_id`, `attempt`, `retry_count`.**
  These are per-attempt noise. Your canonicalizer MUST strip them.
- **Including `description`, `comment`, `body`.** LLMs reword prose. If you
  include it, every retry misses. If identity truly includes a body, require
  callers to pass a stable `template_id` instead.
- **Returning the input unchanged.** That's a byte hash with extra steps.
- **Branching on current time.** Canonicalizers must be deterministic.

## Example — walking through `charge_card`

```python
def _payment_canonicalizer(params):
    keep = {}
    for key in ("recipient", "to", "payee", "merchant"):
        if key in params:
            keep["recipient"] = str(params[key]).strip().lower()
            break
    for key in ("amount", "value"):
        if key in params:
            try:
                keep["amount"] = int(round(float(params[key]) * 100))
            except (TypeError, ValueError):
                keep["amount"] = params[key]
            break
    for key in ("currency", "ccy"):
        if key in params:
            keep["currency"] = str(params[key]).strip().upper()
            break
    return keep
```

Why this is right:

- Identity is `(recipient, amount, currency)`. Nothing else matters.
- Accepts alternative field names (agents use whatever the LLM picks today).
- Amount normalized to integer minor units — defeats float jitter.
- Currency always uppercase.
- Strips everything the agent might wrap around it.

## Sending the PR

1. Read `CONSTRAINTS.md`, `CHECKLIST.md`, and `CONTRIBUTING.md`.
2. Add the canon + tests + harness case.
3. Run `pytest -v` and `python tests/harness.py` locally.
4. Open the PR with the three-question answers in the body.
5. If you're adding a whole new action-type *category* (not just a variant),
   open a `.github/ISSUE_TEMPLATE/canonicalizer_request.md` issue first for
   a quick API-shape sanity check before you write the code.
