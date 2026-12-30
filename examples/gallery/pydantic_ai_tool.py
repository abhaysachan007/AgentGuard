"""Pydantic AI: guard an agent Tool so a duplicate order is placed once.

pydantic-ai is not installed here, so `_StubTool` stands in for the Tool
contract the adapter touches (`function`).
"""
from __future__ import annotations

from agentguard import Guard
from agentguard.adapters.pydantic_ai import guarded_pydantic_tool
from agentguard.stores.memory import MemoryStore


class _StubTool:
    def __init__(self, fn):
        self.function = fn


orders: list[str] = []


def place_order(sku, qty):
    orders.append(sku)
    return {"order_id": f"ORD-{len(orders)}"}


plain = _StubTool(place_order)
plain.function("SKU-42", 3)
plain.function("sku-42", "3")   # same order, re-serialized by the model
before = len(orders)

orders.clear()
tool = _StubTool(place_order)
guarded_pydantic_tool(
    guard=Guard(store=MemoryStore()),
    action_type="place_order",
    resource="shop.orders",
    extract_params=lambda sku, qty: {"sku": sku, "quantity": qty},
)(tool)
tool.function("SKU-42", 3)
tool.function("sku-42", "3")
after = len(orders)

print("Pydantic AI / place_order - same order, re-serialized by the model")
print(f"  before (no guard): {before} orders placed")
print(f"  after  (guarded):  {after} order placed")
assert (before, after) == (2, 1)
