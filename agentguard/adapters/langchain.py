"""LangChain adapter.

Wraps a LangChain tool so every call goes through a Guard. Works with the
standard BaseTool / StructuredTool contract: we intercept `_run` / `_arun`.

Usage:
    from agentguard import Guard
    from agentguard.adapters.langchain import guarded_tool

    @guarded_tool(
        guard=Guard(),
        action_type="book_flight",
        resource="airline.book",
        extract_params=lambda **kw: kw,
    )
    @tool
    def book_flight(passenger: str, origin: str, destination: str, date: str) -> dict:
        ...
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from agentguard.guard import Guard


def guarded_tool(
    *,
    guard: Guard,
    action_type: str,
    resource: str,
    extract_params: Callable[..., Mapping[str, Any]],
    scope: str = "",
):
    """Decorator that wraps a LangChain `tool` (BaseTool) with idempotency.

    Place ABOVE `@tool`:

        @guarded_tool(...)
        @tool
        def my_action(...): ...
    """
    def wrap(tool_obj):
        original_run = getattr(tool_obj, "_run", None) or getattr(tool_obj, "run", None)
        if original_run is None:
            raise TypeError(f"Expected a LangChain tool-like object with _run or run; got {type(tool_obj)}")

        def _wrapped_run(*args, **kwargs):
            params = extract_params(*args, **kwargs)
            return guard.run(
                action_type=action_type,
                resource=resource,
                business_params=params,
                scope=scope,
                fn=lambda: original_run(*args, **kwargs),
            )

        if hasattr(tool_obj, "_run"):
            tool_obj._run = _wrapped_run
        else:
            tool_obj.run = _wrapped_run
        return tool_obj
    return wrap


def wrap_runnable(runnable, *, guard: Guard, action_type: str, resource: str,
                  extract_params: Callable[[Any], Mapping[str, Any]], scope: str = ""):
    """Wrap a LangChain Runnable's .invoke in a Guard call."""
    original_invoke = runnable.invoke

    def _invoke(input_, config=None, **kwargs):
        params = extract_params(input_)
        return guard.run(
            action_type=action_type, resource=resource,
            business_params=params, scope=scope,
            fn=lambda: original_invoke(input_, config=config, **kwargs),
        )

    runnable.invoke = _invoke
    return runnable
