"""OpenAI function-calling adapter.

Wraps a Python callable that gets dispatched when the model emits a tool call.

Usage:
    from agentguard.adapters.openai_tools import guarded

    @guarded(action_type="charge_card", resource="stripe.charge",
             extract_params=lambda args: args)
    def charge_card(args: dict) -> dict:
        return stripe.Charge.create(**args)
"""
from __future__ import annotations

import functools
from collections.abc import Callable, Mapping
from typing import Any

from agentguard.guard import Guard


def guarded(
    *,
    action_type: str,
    resource: str,
    extract_params: Callable[..., Mapping[str, Any]],
    guard: Guard | None = None,
    scope: str = "",
):
    _guard = guard or Guard()

    def deco(fn: Callable) -> Callable:
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            params = extract_params(*args, **kwargs)
            return _guard.run(
                action_type=action_type, resource=resource,
                business_params=params, scope=scope,
                fn=lambda: fn(*args, **kwargs),
            )
        return wrapper
    return deco
