"""CrewAI-style example. Runs without crewai installed (plain callable)."""
from __future__ import annotations

from agentguard import Guard
from agentguard.adapters.crewai import guarded_crewai_tool
from agentguard.stores.memory import MemoryStore

state = {"charges": 0}


def charge_card(recipient: str, amount_usd: float) -> dict:
    state["charges"] += 1
    return {"id": f"ch_{state['charges']}", "recipient": recipient, "amount": amount_usd}


wrapped = guarded_crewai_tool(
    guard=Guard(store=MemoryStore()),
    action_type="charge_card",
    resource="stripe.charge",
    extract_params=lambda r, a: {"recipient": r, "amount": a, "currency": "USD"},
)(charge_card)

# Agent A charges once.
print(wrapped("acme", 42.00))
# Agent B retries the same intent after handoff.
print(wrapped("ACME", "42.0"))
# Exact duplicate.
print(wrapped("acme", 42.00))

print(f"\nReal charges executed: {state['charges']}")
assert state["charges"] == 1, "CrewAI adapter should have deduped"
