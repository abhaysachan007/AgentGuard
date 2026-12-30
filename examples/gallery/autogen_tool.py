"""AutoGen: guard a registered function so a repeated transfer runs once.

autogen is not installed here, so `_StubTool` stands in for the FunctionTool
contract the adapter touches (`_func`).
"""
from __future__ import annotations

from agentguard import Guard
from agentguard.adapters.autogen import guarded_autogen_tool
from agentguard.stores.memory import MemoryStore


class _StubTool:
    def __init__(self, fn):
        self._func = fn


transfers: list[float] = []


def transfer(payee, amount):
    transfers.append(amount)
    return {"txn": f"tx_{len(transfers)}"}


plain = _StubTool(transfer)
plain._func("Acme Ltd", 2000)
plain._func("acme ltd", 2000.0)   # second agent turn, same transfer
before = len(transfers)

transfers.clear()
tool = _StubTool(transfer)
guarded_autogen_tool(
    guard=Guard(store=MemoryStore()),
    action_type="charge_card",
    resource="bank.transfer",
    extract_params=lambda p, a: {"recipient": p, "amount": a, "currency": "USD"},
)(tool)
tool._func("Acme Ltd", 2000)
tool._func("acme ltd", 2000.0)
after = len(transfers)

print("AutoGen / charge_card - same transfer proposed twice in a group chat")
print(f"  before (no guard): {before} transfers executed")
print(f"  after  (guarded):  {after} transfer executed")
assert (before, after) == (2, 1)
