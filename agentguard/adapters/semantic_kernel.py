"""Semantic Kernel adapter. Wraps a KernelFunction."""
from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from agentguard.adapters.generic import wrap_callable_tool
from agentguard.guard import Guard


def guarded_kernel_function(
    *, guard: Guard, action_type: str, resource: str,
    extract_params: Callable[..., Mapping[str, Any]], scope: str = "",
) -> Callable[[Any], Any]:
    def wrap(fn_obj: Any) -> Any:
        return wrap_callable_tool(
            fn_obj, guard=guard, action_type=action_type,
            resource=resource, extract_params=extract_params, scope=scope,
            attr_order=("_function", "method", "invoke", "func", "_run"),
        )
    return wrap
