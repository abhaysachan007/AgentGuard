"""Policy DSL: valid policies apply, malformed ones raise at load time."""
from __future__ import annotations

import json

import pytest

from agentguard import Guard
from agentguard.errors import PolicyError
from agentguard.fingerprint import fingerprint
from agentguard.policy import load_policy, load_policy_str
from agentguard.stores.memory import MemoryStore

_GOOD = {
    "actions": {
        "charge_card": {
            "key_fields": ["recipient", "amount", "currency"],
            "normalize": {"recipient": "lower_strip", "amount": "minor_units",
                          "currency": "upper_strip"},
            "dedup_window": "daily",
            "ttl_seconds": 86400,
            "destructive": True,
        },
        "notify": {"ignore_fields": ["sent_at", "request_id"]},
    }
}


def _write(tmp_path, obj, name="policy.json"):
    p = tmp_path / name
    p.write_text(json.dumps(obj), encoding="utf-8")
    return p


def test_policy_canonicalizer_collapses_formatting(tmp_path):
    pol = load_policy(_write(tmp_path, _GOOD))
    pol.register_all()
    a = fingerprint(action_type="charge_card", resource="s",
                    business_params={"recipient": "Acme", "amount": 10,
                                     "currency": "usd", "memo": "x"})
    b = fingerprint(action_type="charge_card", resource="s",
                    business_params={"recipient": " ACME ", "amount": "10.00",
                                     "currency": "USD", "memo": "totally different"})
    assert a == b


def test_policy_ignore_fields_drops_volatile(tmp_path):
    pol = load_policy(_write(tmp_path, _GOOD))
    pol.register_all()
    ap = pol.get("notify")
    assert ap is not None
    assert ap.canonicalize({"to": "a", "sent_at": 1, "request_id": "r"}) == {"to": "a"}


def test_policy_runs_end_to_end_through_guard(tmp_path):
    pol = load_policy(_write(tmp_path, _GOOD))
    pol.register_all()
    guard = Guard(store=MemoryStore())
    n = {"c": 0}

    def charge():
        n["c"] += 1
        return {"id": n["c"]}

    p = {"recipient": "Acme", "amount": 10, "currency": "usd"}
    guard.run(action_type="charge_card", resource="s", business_params=p, fn=charge)
    guard.run(action_type="charge_card", resource="s",
              business_params={"recipient": "acme", "amount": "10.0", "currency": "USD"},
              fn=charge)
    assert n["c"] == 1


@pytest.mark.parametrize("bad,msg", [
    ({"actions": {"a": {"dedup_window": "fortnightly"}}}, "dedup_window"),
    ({"actions": {"a": {"normalize": {"x": "nope"}}}}, "unknown normalizer"),
    ({"actions": {"a": {"key_fields": ["x"], "ignore_fields": ["y"]}}}, "mutually exclusive"),
    ({"actions": {"a": {"ttl_seconds": -1}}}, "non-negative"),
    ({"actions": {"a": {"destructive": "yes"}}}, "must be a bool"),
    ({"actions": {"a": {"wat": 1}}}, "unknown keys"),
    ({"actions": []}, "'actions' mapping"),
    ({"nope": 1}, "'actions' mapping"),
])
def test_malformed_policy_raises_at_load_time(tmp_path, bad, msg):
    with pytest.raises(PolicyError, match=msg):
        load_policy(_write(tmp_path, bad))


def test_window_values_are_stable_formats(tmp_path):
    pol = load_policy(_write(tmp_path, _GOOD))
    w = pol.get("charge_card").window_value()
    assert len(w) == 10 and w.count("-") == 2


def test_json_string_loader():
    pol = load_policy_str(json.dumps(_GOOD), fmt="json")
    assert set(pol.actions) == {"charge_card", "notify"}


def test_key_field_without_a_normalizer_keeps_case_variants_apart():
    """Documented footgun: normalize is per-field and opt-in.

    A key_field with no normalizer is compared raw, so "USD" and "usd" produce
    different keys. Explicit beats magic, but the failure is silent
    non-dedup, so it is pinned here deliberately.
    """
    pol = load_policy_str(json.dumps({"actions": {"charge_card": {
        "key_fields": ["recipient", "currency"],
        "normalize": {"recipient": "lower_strip"},
    }}}), fmt="json")
    pol.register_all()

    a = fingerprint(action_type="charge_card", resource="s",
                    business_params={"recipient": "Acme", "currency": "USD"})
    b = fingerprint(action_type="charge_card", resource="s",
                    business_params={"recipient": "acme", "currency": "usd"})
    assert a != b

    pol2 = load_policy_str(json.dumps({"actions": {"charge_card": {
        "key_fields": ["recipient", "currency"],
        "normalize": {"recipient": "lower_strip", "currency": "upper_strip"},
    }}}), fmt="json")
    pol2.register_all()
    c = fingerprint(action_type="charge_card", resource="s",
                    business_params={"recipient": "Acme", "currency": "USD"})
    d = fingerprint(action_type="charge_card", resource="s",
                    business_params={"recipient": "acme", "currency": "usd"})
    assert c == d
