"""Show the LangChain adapter in use.

Runs even without langchain installed — we stub the minimum BaseTool contract.
"""
from __future__ import annotations

from agentguard import Guard
from agentguard.adapters.langchain import guarded_tool
from agentguard.stores.memory import MemoryStore


class _StubTool:
    """Minimum LangChain tool-like object."""
    def __init__(self, fn): self._run = fn
    def run(self, *a, **kw): return self._run(*a, **kw)


state = {"charges": 0}

def _real_charge(recipient, amount, currency):
    state["charges"] += 1
    return {"id": f"ch_{state['charges']}", "recipient": recipient, "amount": amount}

tool = _StubTool(_real_charge)

guarded_tool(
    guard=Guard(store=MemoryStore()),
    action_type="charge_card",
    resource="stripe.charge",
    extract_params=lambda r, a, c: {"recipient": r, "amount": a, "currency": c},
)(tool)

tool._run("acme", 10.00, "USD")
tool._run("acme", "10.0", "usd")   # same payment, different serialization
tool._run("acme", 10.00, "USD")    # exact duplicate

print(f"Real charges executed: {state['charges']}")
assert state["charges"] == 1
