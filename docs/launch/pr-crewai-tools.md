# PR draft — CrewAI: idempotent tool example

**Title:** `docs: add idempotent tool example with AgentGuard`

**Repo:** `joaomdmoura/crewAI` (and/or `crewAIInc/crewAI-tools`)

**Path:** `docs/en/concepts/idempotent-tools.mdx` + runnable example in
`examples/idempotent-booking/`.

---

## PR body

Multi-agent crews are especially prone to double-executing side effects:
Agent A runs a booking tool, hands off to Agent B before the ack returns,
Agent B retries the same tool. Two bookings, two charges.

This PR adds a short docs page and a runnable example showing how to wrap
a CrewAI tool with AgentGuard, a small idempotency library.

### What the example demonstrates

```python
from crewai_tools import tool
from agentguard import Guard
from agentguard.adapters.crewai import guarded_crewai_tool

guard = Guard()

@guarded_crewai_tool(
    guard=guard,
    action_type="charge_card",
    resource="stripe.charge",
    extract_params=lambda recipient, amount_usd: {
        "recipient": recipient,
        "amount":    amount_usd,
        "currency":  "USD",
    },
)
@tool("charge_card")
def charge_card(recipient: str, amount_usd: float) -> dict:
    return stripe.Charge.create(
        amount=int(amount_usd * 100),
        currency="usd",
        customer=recipient,
    )
```

A crew where Agent A calls `charge_card` and Agent B retries the same intent
executes exactly one charge instead of two.

### Scope

- Documentation + runnable example only; no changes to `crewAI` or
  `crewAI-tools` internals.
- AgentGuard is an optional user install (Apache-2.0).
- Example runs offline against an in-memory stand-in for Stripe.

### Testing

Runs with `pytest examples/idempotent-booking/` and prints
`1 charge executed` after two agent calls.

### Follow-ups

If the maintainers want, I can land a similar page for emails and generic
HTTP tools, or propose a native hook interface so wrapper adapters like this
one don't need to patch `_run`.
