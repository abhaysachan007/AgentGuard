"""LangGraph adapter — node-level guarding.

A graph node that performs a side effect should execute once per (intent, run).
`guarded_node` wraps the node callable; state keys named in `param_keys` form
the business params.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any

from agentguard.guard import Guard


def guarded_node(
    *,
    guard: Guard,
    action_type: str,
    resource: str,
    param_keys: Sequence[str],
    scope_key: str | None = None,
) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Decorate a LangGraph node fn(state) -> state.

    scope_key: a state key holding the run/thread id, so the same intent in a
    different graph run is not falsely merged.
    """
    def deco(node_fn: Callable[..., Any]) -> Callable[..., Any]:
        def _wrapped(state: Mapping[str, Any], *a: Any, **kw: Any) -> Any:
            params = {k: state.get(k) for k in param_keys}
            scope = str(state.get(scope_key, "")) if scope_key else ""
            return guard.run(
                action_type=action_type, resource=resource,
                business_params=params, scope=scope,
                fn=lambda: node_fn(state, *a, **kw),
            )
        _wrapped.__name__ = getattr(node_fn, "__name__", "guarded_node")
        return _wrapped
    return deco
