"""LangChain: guard a BaseTool so a retried charge executes once.

langchain is not installed here, so `_StubTool` stands in for the BaseTool
contract the adapter actually touches (`_run`).
"""
from __future__ import annotations

from agentguard import Guard
from agentguard.adapters.langchain import guarded_tool
from agentguard.stores.memory import MemoryStore


class _StubTool:
    def __init__(self, fn):
        self._run = fn


def charge(recipient, amount, currency):
    calls.append(recipient)
    return {"id": f"ch_{len(calls)}", "recipient": recipient}


calls: list[str] = []
plain = _StubTool(charge)
plain._run("acme", 10.00, "USD")
plain._run("ACME", "10.0", "usd")   # the agent reworded its own retry
before = len(calls)

calls.clear()
tool = _StubTool(charge)
guarded_tool(
    guard=Guard(store=MemoryStore()),
    action_type="charge_card",
    resource="stripe.charge",
    extract_params=lambda r, a, c: {"recipient": r, "amount": a, "currency": c},
)(tool)
tool._run("acme", 10.00, "USD")
tool._run("ACME", "10.0", "usd")
after = len(calls)

print("LangChain / charge_card - same intent, reworded retry")
print(f"  before (no guard): {before} real charges")
print(f"  after  (guarded):  {after} real charge")
assert (before, after) == (2, 1)
