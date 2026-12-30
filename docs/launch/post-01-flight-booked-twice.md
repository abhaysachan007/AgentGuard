# The day our agent booked the same flight twice

*A 7-minute read about why byte hashing doesn't save you.*

---

A production agent of ours booked Ada Lovelace a flight from London to New York.
Then it booked her the same flight again. Then it charged her credit card twice.

The agent did nothing wrong. It got a timeout on the booking API, retried the
call exactly like the library told it to, and the second call hit a different
instance of the same airline endpoint. The airline, of course, treated the two
requests as two bookings — because to the airline, they were.

We caught it ten minutes later when the second confirmation email arrived.
Two hours later we had refunded the duplicate. A week later we had a Slack
bot watching for repeat-confirmation emails, which caught the next one, and
the one after that, and the one after that. By November we had a four-person
rotation babysitting it.

Everyone shipping agents is on the same rotation. Here's why the obvious fix
doesn't work, and what we did instead.

## The obvious fix: hash the request

Pass an `Idempotency-Key` header. Stripe does it, Square does it, every
reasonable API does it. The client sends a deterministic key; the server
dedups.

The agent makes the key by hashing the request body.

```python
key = sha256(json.dumps(request_body))
```

The agent retries. Does it work?

No. Because here is what the agent actually sends on the first try:

```json
{
  "passenger": "Ada Lovelace",
  "from": "LHR", "to": "JFK",
  "date": "2027-01-15",
  "request_id": "req_a9c8f1",
  "timestamp": "2026-12-07T10:00:00Z"
}
```

And on the retry:

```json
{
  "to": "JFK", "from": "LHR",
  "passenger": "Ada Lovelace",
  "date": "2027-01-15T00:00:00",
  "request_id": "req_b4d6e2",
  "timestamp": "2026-12-07T10:00:04Z",
  "retry_count": 1
}
```

Same intent. **Different bytes.** Different hash. Two bookings.

LLMs don't produce stable JSON. They reorder fields. They reserialize dates.
They attach fresh request IDs because that's what their SDK does. The second
call the agent makes almost never byte-matches the first.

## What we tried next

- **Deterministic sampling.** Lock the model temperature to 0, fix the random
  seed, cross our fingers. Didn't help; the SDK regenerates request IDs
  outside the LLM path.
- **Semantic JSON normalization at the proxy.** Sort keys, strip known-volatile
  fields. Helped for 70% of cases; the other 30% were LLMs rewording
  "please book flight for Ada" into "booking request for Ada Lovelace" in a
  description field we hadn't thought to strip.
- **A review step before every booking.** Slow. Expensive. And the whole
  reason we deployed an agent was to not babysit the booking flow.

## What actually worked

The fix: **fingerprint the intent, not the bytes.**

Per action type (`book_flight`, `charge_card`, `send_email`), you specify which
fields *define identity* and how to normalize them. Everything else is thrown
away before hashing.

```python
def book_flight_canonicalizer(params):
    return {
        "passenger": str(params["passenger"]).strip().lower(),
        "origin":    str(params.get("from") or params["origin"]).strip().upper(),
        "destination": str(params.get("to") or params["destination"]).strip().upper(),
        "date":      str(params["date"])[:10],  # YYYY-MM-DD only
    }

key = sha256(json.dumps(canonicalize(params), sort_keys=True))
```

Both the original call and the retry above canonicalize to:

```json
{"passenger": "ada lovelace", "origin": "LHR", "destination": "JFK", "date": "2027-01-15"}
```

Same bytes. Same hash. The second call sees the first one's stored result
and returns it instead of booking a seat.

We packaged this up as AgentGuard. It's a Python SDK with:

- An intent fingerprinter with per-action-type canonicalizers.
- A dedup store (SQLite for dev, Postgres/Redis for prod) with atomic
  first-writer-wins.
- Record/replay: the first call's response is cached under the fingerprint
  and replayed on duplicate calls.
- Framework adapters for LangChain, CrewAI, OpenAI tool-calling.
- A proxy mode for when you don't have a pre-call hook.

```bash
pip install agentguard
```

```python
from agentguard import Guard, SQLiteStore

guard = Guard(store=SQLiteStore("agentguard.db"))

result = guard.run(
    action_type="book_flight",
    resource="airline.book",
    business_params=params,
    fn=lambda: airline.book(**params),
)
```

The 20-second demo:

```
Without AgentGuard: 2 bookings, $1000 charged
With AgentGuard:    1 booking,  $500 charged
```

## The hard part

The fingerprint has to be **loose enough** to catch a reworded retry and
**tight enough** to let a legitimate repeat purchase through. That boundary
moves per action type. Flight bookings are tight around dates — a reorder
of origin and destination is a different booking, not a duplicate. Payments
are tight around amount and recipient — a change in either is a new payment.
Emails are loose about body but tight about recipient and subject.

There's no universal canonicalizer. The canonicalizer library IS the product.
We ship the sharp ones (flight, payment, email, generic HTTP); users write
their own for action types we don't cover yet, and send the good ones back
as PRs.

The product also has to fail loudly. If the dedup store is unreachable,
AgentGuard raises instead of executing. Fail-open sounds nice until the
first time a Redis blip double-books ten flights in a minute.

## What AgentGuard is not

- Not a cache. Caches store "I computed X, here's the answer." AgentGuard
  stores "I did X in the real world, don't do it again."
- Not a guardrail against bad agent decisions. If the agent decides to book
  the wrong flight, AgentGuard faithfully books the wrong flight exactly once.
- Not an audit log. It stores results, not a trail.
- Not a spend cap, rate limiter, or prompt-injection filter. Those are
  separate products. AgentGuard does one thing.

## Try it

```bash
pip install agentguard
python -m agentguard.demo          # runs the 20-second example
```

The engine is Apache-2.0 on GitHub. A hosted dedup store is coming for teams
that don't want to run their own Postgres. The canonicalizer library is open —
if the one for your action type doesn't exist yet, write it and send a PR.

Ada got her refund. Nobody's on rotation anymore.

---

*AgentGuard: `github.com/abhaysachan007/agentguard`*
