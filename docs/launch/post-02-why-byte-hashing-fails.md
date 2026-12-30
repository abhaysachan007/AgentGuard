# Why hashing request bytes fails for agents

*A technical dive. 5 minutes.*

---

Every API provider worth using supports an `Idempotency-Key` header. The client
sends a deterministic key; the server guarantees that two requests with the
same key produce the same outcome, no matter how many times the client
retries. It's the right primitive. It works beautifully for software calling
software.

For agents it fails. Here's exactly why.

## How clients normally build the key

```python
def make_idempotency_key(request_body: dict) -> str:
    serialized = json.dumps(request_body, sort_keys=True)
    return hashlib.sha256(serialized.encode()).hexdigest()
```

Sort the keys, hash the bytes. For traditional clients this is bulletproof:
the retry sends exactly the same bytes because the request body was built
deterministically from the same inputs.

## Why agents break it

An agent calling a tool goes through four layers of nondeterminism before
the HTTP request leaves the box:

### 1. The LLM

The LLM generates the arguments. Even at temperature 0 with a fixed seed,
whitespace, punctuation, and trailing-zero handling vary between calls.
"10.00" vs "10.0". `"2027-01-15"` vs `"2027-01-15T00:00:00"`. Field order
in a JSON tool-call argument object.

### 2. The agent runtime

Frameworks wrap tool calls. LangChain adds a `run_id`. CrewAI adds a
`task_id`. OpenAI attaches a `tool_call_id`. These IDs make it into the
request body of many SDK calls. They are new on every attempt.

### 3. The SDK

The destination SDK often injects its own `Idempotency-Key` or `Request-Id`
header *from inside the library* if the caller didn't provide one. A naive
hash of the full request will include it — and it'll be different every time.

### 4. The retry layer

The retrying wrapper itself may add `retry-count`, `attempt`, or a per-attempt
timestamp. These are the loudest signal that this is a retry — and they
poison a byte hash of the full request.

## A worked example

```python
first_attempt = {
  "action": "book_flight",
  "passenger": "Ada Lovelace",
  "origin": "LHR",
  "destination": "JFK",
  "date": "2027-01-15",
  "request_id": "req_a9c8f1",
  "attempt": 0,
}

retry = {
  "action": "book_flight",
  "destination": "JFK",            # reordered
  "passenger": "ADA LOVELACE",     # recase
  "origin": "LHR",
  "date": "2027-01-15T00:00:00",   # reserialized
  "request_id": "req_b4d6e2",       # new id
  "attempt": 1,                     # explicit retry marker
}
```

Both sorted and hashed:

```
sha256(sorted(first_attempt)) = 8a7c...
sha256(sorted(retry))         = f29e...
```

Different hashes. Two bookings.

## What fixes it: canonicalize before hashing

Strip everything that isn't identity-defining. For a flight booking the
identity is `(passenger, origin, destination, date)`. Everything else is noise.

```python
def canonicalize(action_type, params):
    if action_type == "book_flight":
        return {
            "passenger":    str(params["passenger"]).strip().lower(),
            "origin":       str(params.get("from") or params["origin"]).strip().upper(),
            "destination":  str(params.get("to") or params["destination"]).strip().upper(),
            "date":         str(params["date"])[:10],
        }
    ...

key = sha256(json.dumps([action_type, resource, canonicalize(action_type, params)], sort_keys=True))
```

Both calls now hash the same.

## The three design parameters

A real canonicalizer has three tunable parameters per action type. Get them
right and the false-block rate drops to zero.

### 1. Identity fields

Which fields define "same action"? For payments: `(recipient, amount,
currency)`. For emails: `(to, subject, template_id)` (not body — LLMs rewrite
bodies). For HTTP: `(method, path, significant_query_params)`.

### 2. Normalization

How do we strip cosmetic differences without changing meaning?

- Lowercase names.
- Uppercase currencies, airport codes.
- Parse dates and emit only the day.
- Multiply amounts by 100 and cast to int (floating-point ambiguity).
- Gmail addresses: strip dots and `+tag` from the local part.
- URLs: strip tracking params, canonicalize path.

### 3. Scope

Two legitimate repeats of the same intent exist. How do we tell them apart?

- **Scope:** isolates workflow runs. Caller passes `scope=workflow_run_id`.
  Same intent in a new workflow run is NOT a duplicate.
- **Dedup window:** isolates time buckets. Caller passes
  `dedup_window="2026-12"` for a monthly recurring charge.

Without these, a user who deliberately rebooks the same flight next month
gets silently blocked. False blocks erode trust faster than duplicates.

## The uncomfortable truth

There is no universal canonicalizer. Every action type is different. The
product is the canonicalizer library plus the discipline to keep it tested
on both duplicate-catching recall and false-block rate.

Byte hashing is not "almost right" or "mostly works." For agent traffic it
catches close to zero real duplicates. Measure yours. The hashing you're
already doing in your Idempotency-Key almost certainly catches nothing on
your retry traffic.

## Try it

```bash
pip install agentguard
```

Built-in canonicalizers for flights, payments, emails, and generic HTTP.
Add your own in 10 lines:

```python
from agentguard.fingerprint import register_canonicalizer

def _subscription(params):
    return {
        "customer_id": params["customer_id"],
        "plan_id":     params["plan_id"],
    }

register_canonicalizer("subscribe", _subscription)
```

Send the good ones back as PRs.

---

*`github.com/abhaysachan007/agentguard` — Apache-2.0.*
