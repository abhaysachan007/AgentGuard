"""LangGraph: guard a node so a replayed step charges once per run.

langgraph is not installed here - a node is a plain `fn(state) -> state`, which
is what the adapter wraps. `scope_key` keeps two different runs apart, so a
legitimate repeat in a later run still executes.
"""
from __future__ import annotations

from agentguard import Guard
from agentguard.adapters.langgraph import guarded_node
from agentguard.stores.memory import MemoryStore

charges: list[str] = []


def charge_node(state):
    charges.append(state["recipient"])
    return {**state, "charge_id": len(charges)}


base = {"recipient": "acme", "amount": 10, "currency": "USD"}

charge_node({**base, "thread_id": "run-1"})
charge_node({**base, "thread_id": "run-1"})   # graph replayed the step
charge_node({**base, "thread_id": "run-2"})   # a genuinely new run
before = len(charges)

charges.clear()
guarded = guarded_node(
    guard=Guard(store=MemoryStore()),
    action_type="charge_card",
    resource="graph.charge",
    param_keys=("recipient", "amount", "currency"),
    scope_key="thread_id",
)(charge_node)
guarded({**base, "thread_id": "run-1"})
guarded({**base, "thread_id": "run-1"})
guarded({**base, "thread_id": "run-2"})
after = len(charges)

print("LangGraph / charge_card - step replayed in run-1, run-2 is a new run")
print(f"  before (no guard): {before} charges (run-1 twice, run-2 once)")
print(f"  after  (guarded):  {after} charges (run-1 once, run-2 once)")
assert (before, after) == (3, 2)
