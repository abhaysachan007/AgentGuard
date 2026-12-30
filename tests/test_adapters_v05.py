"""v0.5 adapters: MCP, AutoGen, Semantic Kernel, Pydantic AI, Haystack, LangGraph."""
from __future__ import annotations

import pytest

from agentguard import Guard
from agentguard.adapters.autogen import guarded_autogen_tool
from agentguard.adapters.haystack import guarded_haystack_tool
from agentguard.adapters.langgraph import guarded_node
from agentguard.adapters.mcp import GuardedMCPClient, guard_mcp_server
from agentguard.adapters.pydantic_ai import guarded_pydantic_tool
from agentguard.adapters.semantic_kernel import guarded_kernel_function
from agentguard.stores.memory import MemoryStore


class _FakeMCPServer:
    def __init__(self):
        self.calls = []

    def call_tool(self, name, arguments=None, *a, **kw):
        self.calls.append((name, dict(arguments or {})))
        return {"content": [{"type": "text", "text": f"{name} done #{len(self.calls)}"}]}


def test_mcp_server_dedups_side_effecting_tool():
    srv = _FakeMCPServer()
    guard_mcp_server(srv, guard=Guard(store=MemoryStore()),
                      side_effecting={"charge_card"})
    srv.call_tool("charge_card", {"recipient": "acme", "amount": 10, "currency": "USD"})
    srv.call_tool("charge_card", {"recipient": "ACME", "amount": "10.0", "currency": "usd"})
    assert len(srv.calls) == 1


def test_mcp_server_passes_through_read_only_tools():
    srv = _FakeMCPServer()
    guard_mcp_server(srv, guard=Guard(store=MemoryStore()), side_effecting={"charge_card"})
    srv.call_tool("search_docs", {"q": "x"})
    srv.call_tool("search_docs", {"q": "x"})
    assert len(srv.calls) == 2, "read-only MCP tools must never be deduped"


def test_mcp_client_dedups():
    srv = _FakeMCPServer()
    client = GuardedMCPClient(srv, guard=Guard(store=MemoryStore()),
                               side_effecting={"book_flight"})
    p = {"passenger": "Ada", "from": "LHR", "to": "JFK", "date": "2027-01-15"}
    client.call_tool("book_flight", p)
    client.call_tool("book_flight", {**p, "passenger": "ADA", "request_id": "r2"})
    assert len(srv.calls) == 1


@pytest.mark.parametrize("wrapper,attr", [
    (guarded_autogen_tool, "_func"),
    (guarded_kernel_function, "_function"),
    (guarded_pydantic_tool, "function"),
    (guarded_haystack_tool, "function"),
])
def test_framework_adapters_dedup(wrapper, attr):
    state = {"n": 0}

    def real(recipient, amount):
        state["n"] += 1
        return {"id": state["n"]}

    class _Tool: pass
    tool = _Tool()
    setattr(tool, attr, real)

    wrapper(
        guard=Guard(store=MemoryStore()),
        action_type="charge_card", resource="bank",
        extract_params=lambda r, a: {"recipient": r, "amount": a, "currency": "USD"},
    )(tool)

    getattr(tool, attr)("acme", 100)
    getattr(tool, attr)("ACME", 100.0)
    assert state["n"] == 1


def test_langgraph_node_dedups_within_run_but_not_across_runs():
    state_counter = {"n": 0}

    @guarded_node(
        guard=Guard(store=MemoryStore()),
        action_type="charge_card", resource="graph.charge",
        param_keys=("recipient", "amount", "currency"),
        scope_key="thread_id",
    )
    def charge_node(state):
        state_counter["n"] += 1
        return {**state, "charge_id": state_counter["n"]}

    base = {"recipient": "acme", "amount": 10, "currency": "USD"}
    charge_node({**base, "thread_id": "run-1"})
    charge_node({**base, "thread_id": "run-1"})  # retry — must dedup
    assert state_counter["n"] == 1

    charge_node({**base, "thread_id": "run-2"})  # new run — must execute
    assert state_counter["n"] == 2
