from __future__ import annotations

from agentguard import Guard, idempotent
from agentguard.stores.memory import MemoryStore


def test_decorator_dedups():
    executions = []
    guard = Guard(store=MemoryStore())

    @idempotent(
        action_type="charge_card",
        resource="stripe",
        extract_params=lambda recipient, amount, currency: {
            "recipient": recipient, "amount": amount, "currency": currency,
        },
        guard=guard,
    )
    def charge(recipient, amount, currency):
        executions.append((recipient, amount, currency))
        return {"id": f"ch_{len(executions)}"}

    r1 = charge("acme", 10.00, "USD")
    r2 = charge("acme", "10.0", "usd")  # same semantic payment, different serialization
    assert r1 == r2
    assert len(executions) == 1
