"""LlamaIndex adapter. Wraps a FunctionTool or BaseTool."""
from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from agentguard.guard import Guard


def guarded_llama_tool(
    *,
    guard: Guard,
    action_type: str,
    resource: str,
    extract_params: Callable[..., Mapping[str, Any]],
    scope: str = "",
):
    def wrap(tool_obj):
        for attr in ("fn", "_fn", "call", "_call"):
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
        raise TypeError(f"Can't wrap {type(tool_obj)}")
    return wrap
