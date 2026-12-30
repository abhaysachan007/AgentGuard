"""Generic tool-wrapper used by AutoGen, Semantic Kernel, Pydantic AI, Haystack
and LangGraph adapters.

Every one of these frameworks exposes a tool as "an object with a callable
attribute" or "a plain callable". One finder covers all of them; the per-
framework modules just pick the right attribute order and name the resource.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any

from agentguard.guard import Guard

_DEFAULT_ATTRS: tuple[str, ...] = ("_run", "run", "func", "fn", "call", "_call", "invoke", "__call__")


def wrap_callable_tool(
    tool_obj: Any,
    *,
    guard: Guard,
    action_type: str,
    resource: str,
    extract_params: Callable[..., Mapping[str, Any]],
    scope: str = "",
    attr_order: Sequence[str] = _DEFAULT_ATTRS,
) -> Any:
    """Patch the first callable attribute found, or wrap a plain callable."""
    for attr in attr_order:
        if attr == "__call__":
            continue
        original = getattr(tool_obj, attr, None)
        if callable(original):
            def make(orig: Callable[..., Any]) -> Callable[..., Any]:
                def _wrapped(*args: Any, **kwargs: Any) -> Any:
                    return guard.run(
                        action_type=action_type, resource=resource,
                        business_params=extract_params(*args, **kwargs),
                        scope=scope, fn=lambda: orig(*args, **kwargs),
                    )
                return _wrapped
            setattr(tool_obj, attr, make(original))
            return tool_obj

    if callable(tool_obj):
        def _wrapped(*args: Any, **kwargs: Any) -> Any:
            return guard.run(
                action_type=action_type, resource=resource,
                business_params=extract_params(*args, **kwargs),
                scope=scope, fn=lambda: tool_obj(*args, **kwargs),
            )
        return _wrapped

    raise TypeError(f"Can't wrap {type(tool_obj)} — no callable attribute in {attr_order}")
