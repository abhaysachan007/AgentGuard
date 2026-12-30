"""CrewAI adapter.

CrewAI tools are callables (or BaseTool subclasses) invoked by agents during
a crew's execution. We wrap `.run` / `._run` / the callable itself.

Usage:
    from agentguard.adapters.crewai import guarded_crewai_tool

    @guarded_crewai_tool(
        guard=Guard(),
        action_type="send_email",
        resource="smtp.send",
        extract_params=lambda to, subject, body: {
            "to": to, "subject": subject, "body": body,
        },
    )
    @tool("send_email")
    def send_email(to: str, subject: str, body: str) -> dict:
        ...
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from agentguard.guard import Guard


def guarded_crewai_tool(
    *,
    guard: Guard,
    action_type: str,
    resource: str,
    extract_params: Callable[..., Mapping[str, Any]],
    scope: str = "",
):
    """Wrap a CrewAI tool so every invocation goes through a Guard."""
    def wrap(tool_obj):
        # CrewAI exposes either `_run`, `run`, or the plain callable.
        for attr in ("_run", "run", "func"):
            original = getattr(tool_obj, attr, None)
            if callable(original):
                def make_wrapped(orig):
                    def _wrapped(*args, **kwargs):
                        params = extract_params(*args, **kwargs)
                        return guard.run(
                            action_type=action_type, resource=resource,
                            business_params=params, scope=scope,
                            fn=lambda: orig(*args, **kwargs),
                        )
                    return _wrapped
                setattr(tool_obj, attr, make_wrapped(original))
                return tool_obj
        if callable(tool_obj):
            def _wrapped(*args, **kwargs):
                params = extract_params(*args, **kwargs)
                return guard.run(
                    action_type=action_type, resource=resource,
                    business_params=params, scope=scope,
                    fn=lambda: tool_obj(*args, **kwargs),
                )
            return _wrapped
        raise TypeError(f"Can't wrap {type(tool_obj)} — no callable attribute found")
    return wrap
