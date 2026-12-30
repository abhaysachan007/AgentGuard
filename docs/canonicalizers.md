# Writing a canonicalizer

A canonicalizer is a pure function from the raw `business_params` to the subset
of normalized fields that define identity for one `action_type`.

```python title="signature"
Canonicalizer = Callable[[Mapping[str, Any]], Mapping[str, Any]]
```

It must be deterministic, do no I/O, and never call an LLM. The whole guarantee
rests on two calls with the same intent producing the same output, in this
process and in a process six months from now.

## Register one

```python
from agentguard import fingerprint, register_canonicalizer


def refund_canon(params):
    keep = {}
    if "charge_id" in params:
        keep["charge_id"] = str(params["charge_id"]).strip()
    if "amount" in params:
        keep["amount"] = round(float(params["amount"]) * 100)
    return keep


register_canonicalizer("issue_refund", refund_canon)

base = dict(action_type="issue_refund", resource="stripe.refunds.create")
print(fingerprint(**base, business_params={"charge_id": "ch_1 ", "amount": 12.5,
                                           "reason": "customer changed mind"})
      == fingerprint(**base, business_params={"charge_id": "ch_1", "amount": "12.50",
                                              "reason": "wrong size"}))
```

```text
True
```

`register_canonicalizer` writes into a module-level registry and **replaces** any
existing entry for that action type, including a built-in. Register at import
time, once, before the first `Guard.run`.

## The two questions

### Which fields define identity?

Keep the fields that, if any of them changed, would make this a genuinely
different action. Drop everything else.

| Keep | Drop |
|---|---|
| Who the money or message goes to | Request ids, nonces, attempt counters |
| How much, in what currency | Timestamps and generated dates |
| Which resource is being changed | Auth headers, user agents, trace context |
| A stable template or product id | Model-authored prose |

If a field is sometimes present and sometimes absent for the same intent,
dropping it is usually right. A canonicalizer that keys on an optional field
produces two keys for one intent, which is a duplicate execution.

### How do we normalize them?

Case, whitespace, numeric representation and alias names are all cosmetic. The
built-in canonicalizers normalize by: lowercasing identifiers and recipients,
uppercasing currency and airport codes, stripping surrounding whitespace,
collapsing internal whitespace runs, converting currency amounts to integer
minor units, truncating dates to `YYYY-MM-DD`, and sorting list fields.

Aliases matter more than they look. Agents call the same field `to`,
`recipient`, `payee` and `merchant` across retries. The payment canonicalizer
accepts all four and emits one `recipient` key.

## Built-in canonicalizers

Registered automatically when the module is imported. `agentguard/__init__.py`
imports `canonicalizers` and `canonicalizers_ext`, so `import agentguard` is
enough.

| `action_type` | Module | Keeps |
|---|---|---|
| `charge_card`, `payment` | `fingerprint` | `recipient` (lowered), `amount` (minor units), `currency` (uppered) |
| `book_flight` | `fingerprint` | `passenger` (lowered), `origin`, `destination` (uppered), `date` (first 10 chars) |
| `send_email` | `canonicalizers` | `to` (Gmail-normalized), `subject` (whitespace-collapsed, lowered), `body_len_bucket`, `template_id` |
| `http_request` | `canonicalizers` | `method` (uppered), `url`, `body` minus `timestamp`/`nonce`/`request_id` |
| `place_order`, `create_order` | `canonicalizers_ext` | `customer`, sorted `(sku, qty)` pairs, `shipping` |
| `subscribe`, `create_subscription` | `canonicalizers_ext` | `customer`, `plan`, `period` |
| `send_slack`, `slack_message` | `canonicalizers_ext` | `channel` (without `#`), `thread`, `text_len_bucket`, `blocks_count` |
| `create_calendar_event` | `canonicalizers_ext` | `title`, `start`/`end` (to the minute), sorted `attendees` |
| `send_sms` | `canonicalizers_ext` | `to` (digits and `+` only), `body_len_bucket`, `template_id` |

### Free text and length buckets

`send_email`, `send_slack` and `send_sms` deliberately do not key on the message
body. An LLM rewords it on every retry, so keying on it would miss every real
duplicate. They keep a coarse length bucket instead — characters divided by 100
for email, 50 for Slack and SMS — which lets a completely different message
through while treating a reword of the same message as the same intent.

```python
from agentguard import fingerprint

base = dict(action_type="send_email", resource="smtp.send")
reword = fingerprint(**base, business_params={
    "to": "bob@example.com", "subject": "Q3 deck",
    "body": "Hi Bob, attaching the Q3 deck as promised. Best, Ada"})
original = fingerprint(**base, business_params={
    "to": "bob@example.com", "subject": "Q3  Deck ",
    "body": "Hello Bob — the Q3 deck is attached, as promised. Ada"})
different = fingerprint(**base, business_params={
    "to": "bob@example.com", "subject": "Q3 deck",
    "body": "Bob, cancelling the Q3 review. " + "Details follow. " * 12})
print("reword is the same intent:", reword == original)
print("different message is distinct:", reword != different)
```

```text
reword is the same intent: True
different message is distinct: True
```

This is a trade-off, not a guarantee. If two genuinely different emails land in
the same length bucket with the same recipient and subject, the second is
blocked. Pass a `template_id`, or put the distinguishing value in `scope`, when
that is not acceptable.

## Handling bad input

Canonicalizers see whatever the model emitted, including `None`, `inf`, `nan`,
nested objects and 100 000-character strings.

The payment canonicalizer shows the pattern to copy: a non-finite or non-numeric
amount falls back to the raw value rather than exploding, because raising turns
a malformed retry into an unhandled exception at the top of the agent loop.

```python
from agentguard import fingerprint

base = dict(action_type="charge_card", resource="stripe.charges.create")
for amount in (float("inf"), float("nan"), None, "twelve", [1, 2]):
    print(fingerprint(**base, business_params={"recipient": "a", "amount": amount})[:16])
```

```text
ece5508ec702d109
f3dd37c49e4b3d3f
f19e1c723c52d01d
51bf6cdfa9a7824c
bb6c08502c49858e
```

Not every built-in follows that pattern. `place_order` coerces each item's
`qty` with `int()`, so a non-numeric quantity propagates a `ValueError` out of
`fingerprint`:

```python
from agentguard import fingerprint

try:
    fingerprint(action_type="place_order", resource="shop.orders.create",
                business_params={"customer": "c",
                                 "items": [{"sku": "A", "qty": "x"}]})
except ValueError as exc:
    print("raised:", type(exc).__name__, exc)
```

```text
raised: ValueError invalid literal for int() with base 10: 'x'
```

Guard against that at the boundary — validate the tool's arguments before
calling `Guard.run`, or register your own canonicalizer for the action type.
`CanonicalizerError` exists in the public API for exactly this case, but no
built-in raises it; the ones that fail raise the underlying `ValueError` or
`TypeError` instead.

## Testing a new canonicalizer

The project requires at least two tests per canonicalizer:

1. **Same-intent collision** — two realistically different retries of one
   intent produce one key.
2. **Legit-different divergence** — two genuinely distinct actions produce two
   keys.

```python
from agentguard import fingerprint, register_canonicalizer

register_canonicalizer("issue_refund", lambda p: {
    "charge_id": str(p.get("charge_id", "")).strip(),
    "amount": round(float(p.get("amount", 0)) * 100),
})

base = dict(action_type="issue_refund", resource="stripe.refunds.create")


def key(params):
    return fingerprint(**base, business_params=params)


# 1. same intent, cosmetically different
assert key({"charge_id": " ch_1", "amount": 12.5, "request_id": "a"}) == \
       key({"charge_id": "ch_1 ", "amount": "12.50", "request_id": "b"})

# 2. genuinely different
assert key({"charge_id": "ch_1", "amount": 12.5}) != \
       key({"charge_id": "ch_1", "amount": 25.0})
print("both hold")
```

```text
both hold
```

Then add a case to `tests/harness.py` so the new action type is covered by the
recall and false-block metrics, and run it:

```bash
python tests/harness.py
```

Recall must stay at 1.0 and the false-block rate at 0.0.

## Declaring one without code

For the common shape — pick some fields, normalize them with a named function,
set a window — the [policy DSL](policy.md) does the same job from YAML or JSON
and validates itself at load time.

## Changing an existing canonicalizer

Any change to a built-in canonicalizer changes customers' dedup keys. The first
call after the upgrade finds no record and re-executes the action. That is a
breaking change under this project's semver policy regardless of how the diff
looks — see
[the API freeze](api-freeze.md#a-changed-dedup-key-is-a-breaking-change).
