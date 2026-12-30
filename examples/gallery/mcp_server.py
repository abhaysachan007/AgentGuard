"""MCP: guard a tool server so side-effecting tools execute once.

No MCP server is running here, so `_FakeMCPServer` stands in for the
`call_tool` contract the adapter patches. Read-only tools stay unguarded -
deduping a second legitimate read would return stale data.
"""
from __future__ import annotations

from agentguard import Guard
from agentguard.adapters.mcp import guard_mcp_server
from agentguard.stores.memory import MemoryStore


class _FakeMCPServer:
    def __init__(self):
        self.calls: list[tuple[str, dict]] = []

    def call_tool(self, name, arguments=None, *a, **kw):
        self.calls.append((name, dict(arguments or {})))
        return {"content": [{"type": "text", "text": f"{name} #{len(self.calls)}"}]}


first = {"recipient": "acme", "amount": 10, "currency": "USD"}
retry = {"recipient": "ACME", "amount": "10.0", "currency": "usd"}

plain = _FakeMCPServer()
plain.call_tool("charge_card", first)
plain.call_tool("charge_card", retry)
plain.call_tool("search_docs", {"q": "invoices"})
plain.call_tool("search_docs", {"q": "invoices"})
before_charges = sum(1 for n, _ in plain.calls if n == "charge_card")
before_reads = sum(1 for n, _ in plain.calls if n == "search_docs")

srv = _FakeMCPServer()
guard_mcp_server(srv, guard=Guard(store=MemoryStore()), side_effecting={"charge_card"})
srv.call_tool("charge_card", first)
srv.call_tool("charge_card", retry)
srv.call_tool("search_docs", {"q": "invoices"})
srv.call_tool("search_docs", {"q": "invoices"})
after_charges = sum(1 for n, _ in srv.calls if n == "charge_card")
after_reads = sum(1 for n, _ in srv.calls if n == "search_docs")

print("MCP server / charge_card guarded, search_docs passed through")
print(f"  before (no guard): {before_charges} charges, {before_reads} reads")
print(f"  after  (guarded):  {after_charges} charge, {after_reads} reads")
assert (before_charges, before_reads) == (2, 2)
assert (after_charges, after_reads) == (1, 2)
