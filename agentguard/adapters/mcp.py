"""MCP guard — the highest-leverage adapter.

Wraps an MCP tool server's call_tool handler (or a client's call_tool) so any
MCP tool invocation with side effects gets execute-once semantics.

Server side:
    from agentguard.adapters.mcp import guard_mcp_server
    guard_mcp_server(server, guard=Guard(), side_effecting={"charge_card", "send_email"})

Client side:
    from agentguard.adapters.mcp import GuardedMCPClient
    client = GuardedMCPClient(raw_client, guard=Guard(), side_effecting={"book_flight"})
"""
from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from typing import Any

from agentguard.guard import Guard


def _default_extract(tool_name: str, arguments: Mapping[str, Any]) -> Mapping[str, Any]:
    return dict(arguments)


def guard_mcp_server(
    server: Any,
    *,
    guard: Guard,
    side_effecting: Iterable[str],
    resource_prefix: str = "mcp",
    extract_params: Callable[[str, Mapping[str, Any]], Mapping[str, Any]] = _default_extract,
    scope: str = "",
) -> Any:
    """Patch an MCP server's `call_tool` so listed tools run exactly once.

    Tools not in `side_effecting` pass through untouched — read-only MCP tools
    must never be deduped, or a second legitimate read returns stale data.
    """
    names = set(side_effecting)
    original = getattr(server, "call_tool", None)
    if not callable(original):
        raise TypeError(f"{type(server)} has no callable call_tool")

    def _wrapped(name: str, arguments: Mapping[str, Any] | None = None, *a, **kw):
        args = dict(arguments or {})
        if name not in names:
            return original(name, arguments, *a, **kw)
        return guard.run(
            action_type=name,
            resource=f"{resource_prefix}.{name}",
            business_params=extract_params(name, args),
            scope=scope,
            fn=lambda: original(name, arguments, *a, **kw),
        )

    server.call_tool = _wrapped
    return server


class GuardedMCPClient:
    """Wraps an MCP client so side-effecting tool calls dedup across retries.

    Only `call_tool` is intercepted. Every other attribute (including any
    `call_tool_async`, batch, or vendor-specific entrypoint) proxies straight
    to the raw client WITHOUT idempotency — route all side-effecting calls
    through `call_tool`, or guard those paths separately.
    """

    def __init__(
        self,
        client: Any,
        *,
        guard: Guard,
        side_effecting: Iterable[str],
        resource_prefix: str = "mcp",
        extract_params: Callable[[str, Mapping[str, Any]], Mapping[str, Any]] = _default_extract,
        scope: str = "",
    ) -> None:
        self._client = client
        self._guard = guard
        self._side_effecting = set(side_effecting)
        self._prefix = resource_prefix
        self._extract = extract_params
        self._scope = scope

    def call_tool(self, name: str, arguments: Mapping[str, Any] | None = None, *a, **kw):
        args = dict(arguments or {})
        if name not in self._side_effecting:
            return self._client.call_tool(name, arguments, *a, **kw)
        return self._guard.run(
            action_type=name,
            resource=f"{self._prefix}.{name}",
            business_params=self._extract(name, args),
            scope=self._scope,
            fn=lambda: self._client.call_tool(name, arguments, *a, **kw),
        )

    def __getattr__(self, item: str) -> Any:
        return getattr(self._client, item)
