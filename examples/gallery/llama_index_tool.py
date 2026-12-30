"""LlamaIndex: guard a FunctionTool so a duplicate refund runs once.

llama-index is not installed here, so `_StubTool` stands in for the
FunctionTool contract the adapter touches (`fn`).

refund_payment has no registered canonicalizer, so the default one applies:
it strips volatile keys such as request_id, which is what a retrying agent
regenerates.
"""
from __future__ import annotations

from agentguard import Guard
from agentguard.adapters.llama_index import guarded_llama_tool
from agentguard.stores.memory import MemoryStore


class _StubTool:
    def __init__(self, fn):
        self.fn = fn


refunds: list[str] = []


def refund(order_id, amount, request_id):
    refunds.append(order_id)
    return {"refund_id": f"re_{len(refunds)}"}


plain = _StubTool(refund)
plain.fn("ORD-9", 4200, "req-aaa")
plain.fn("ORD-9", 4200, "req-bbb")   # same refund, fresh request id
before = len(refunds)

refunds.clear()
tool = _StubTool(refund)
guarded_llama_tool(
    guard=Guard(store=MemoryStore()),
    action_type="refund_payment",
    resource="stripe.refund",
    extract_params=lambda o, a, rid: {
        "order_id": o, "amount": a, "request_id": rid,
    },
)(tool)
tool.fn("ORD-9", 4200, "req-aaa")
tool.fn("ORD-9", 4200, "req-bbb")
after = len(refunds)

print("LlamaIndex / refund_payment - same refund, fresh request_id on the retry")
print(f"  before (no guard): {before} refunds issued")
print(f"  after  (guarded):  {after} refund issued")
assert (before, after) == (2, 1)
