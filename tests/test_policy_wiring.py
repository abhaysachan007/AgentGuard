"""The policy's dedup_window / ttl_seconds / destructive must actually reach Guard.

Validating them and then ignoring them is worse than not supporting them: a
`dedup_window: daily` that silently dedups forever is a false block.
"""
from __future__ import annotations

import json

import pytest

from agentguard import DuplicateBlocked, Guard
from agentguard.approval import AutoApprove, confirm_hook
from agentguard.policy import load_policy_str
from agentguard.stores.memory import MemoryStore

_POLICY = json.dumps({
    "actions": {
        "charge_card": {
            "key_fields": ["recipient", "amount", "currency"],
            "normalize": {"recipient": "lower_strip", "amount": "minor_units"},
            "dedup_window": "daily",
            "ttl_seconds": 3600,
            "destructive": True,
        },
        "ping": {"ignore_fields": ["request_id"]},
    }
})

_PARAMS = {"recipient": "acme", "amount": 10, "currency": "USD"}


def _policy():
    return load_policy_str(_POLICY, fmt="json")


def test_same_window_dedups():
    guard = Guard(store=MemoryStore(), policy=_policy())
    n = {"c": 0}
    for _ in range(2):
        guard.run(action_type="charge_card", resource="s", business_params=_PARAMS,
                  fn=lambda: n.__setitem__("c", n["c"] + 1))
    assert n["c"] == 1


def test_different_window_executes_again(monkeypatch):
    """A daily window must let the same charge through on the next day."""
    pol = _policy()
    guard = Guard(store=MemoryStore(), policy=pol)
    n = {"c": 0}

    days = iter(["2027-01-15", "2027-01-16"])
    monkeypatch.setattr(type(pol.actions["charge_card"]), "window_value",
                        lambda self, now=None: next(days))

    for _ in range(2):
        guard.run(action_type="charge_card", resource="s", business_params=_PARAMS,
                  fn=lambda: n.__setitem__("c", n["c"] + 1))
    assert n["c"] == 2, "dedup_window was validated but never applied"


def test_explicit_dedup_window_overrides_policy():
    pol = _policy()
    guard = Guard(store=MemoryStore(), policy=pol)
    n = {"c": 0}
    guard.run(action_type="charge_card", resource="s", business_params=_PARAMS,
              dedup_window="w1", fn=lambda: n.__setitem__("c", n["c"] + 1))
    guard.run(action_type="charge_card", resource="s", business_params=_PARAMS,
              dedup_window="w2", fn=lambda: n.__setitem__("c", n["c"] + 1))
    assert n["c"] == 2


def test_policy_destructive_flag_triggers_confirm_hook():
    guard = Guard(store=MemoryStore(), policy=_policy(),
                  confirm_hook=confirm_hook(AutoApprove(approve=False)))
    ran = []
    with pytest.raises(DuplicateBlocked):
        guard.run(action_type="charge_card", resource="s", business_params=_PARAMS,
                  fn=lambda: ran.append(1))
    assert ran == []
    assert "charge_card" in guard.destructive_actions


def test_non_destructive_policy_action_is_not_gated():
    asked = []
    guard = Guard(store=MemoryStore(), policy=_policy(),
                  confirm_hook=lambda a, p: asked.append(a) or True)
    guard.run(action_type="ping", resource="s", business_params={"x": 1},
              fn=lambda: {"ok": True})
    assert asked == []


def test_policy_ttl_reaches_the_store():
    seen = {}

    class _Spy(MemoryStore):
        def try_claim(self, key, **kw):
            seen.update(kw)
            return super().try_claim(key, **kw)

    Guard(store=_Spy(), policy=_policy()).run(
        action_type="charge_card", resource="s", business_params=_PARAMS,
        fn=lambda: {"ok": True},
    )
    assert seen.get("ttl") is not None, "policy ttl_seconds never reached the store"
