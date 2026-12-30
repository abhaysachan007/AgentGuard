"""Plain Python decorator for the 90% case."""
from __future__ import annotations

import functools
from collections.abc import Callable, Mapping
from typing import Any

from agentguard.guard import Guard


def idempotent(
    *,
    action_type: str,
    resource: str,
    extract_params: Callable[..., Mapping[str, Any]],
    guard: Guard | None = None,
    scope: str = "",
) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Decorator that makes a function execute-once for a given intent.

    extract_params: callable receiving the wrapped function's (*args, **kwargs)
    and returning the business params to fingerprint.
    """
    _guard = guard or Guard()

    def deco(fn: Callable[..., Any]) -> Callable[..., Any]:
        @functools.wraps(fn)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            params = extract_params(*args, **kwargs)
            return _guard.run(
                action_type=action_type,
                resource=resource,
                business_params=params,
                scope=scope,
                fn=lambda: fn(*args, **kwargs),
            )
        return wrapper
    return deco
