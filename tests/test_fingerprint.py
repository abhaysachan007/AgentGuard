"""Fingerprinter tests — the hardest part of the product."""
from __future__ import annotations

from agentguard.fingerprint import fingerprint


def test_reordered_fields_same_fingerprint():
    a = fingerprint(
        action_type="book_flight", resource="x",
        business_params={"passenger": "Ada", "from": "LHR", "to": "JFK", "date": "2027-01-15"},
    )
    b = fingerprint(
        action_type="book_flight", resource="x",
        business_params={"to": "JFK", "date": "2027-01-15", "from": "LHR", "passenger": "Ada"},
    )
    assert a == b


def test_volatile_fields_ignored():
    a = fingerprint(
        action_type="book_flight", resource="x",
        business_params={"passenger": "Ada", "from": "LHR", "to": "JFK", "date": "2027-01-15",
                          "request_id": "req_1", "timestamp": "t1"},
    )
    b = fingerprint(
        action_type="book_flight", resource="x",
        business_params={"passenger": "Ada", "from": "LHR", "to": "JFK", "date": "2027-01-15",
                          "request_id": "req_2", "timestamp": "t2"},
    )
    assert a == b


def test_case_insensitive_passenger():
    a = fingerprint(
        action_type="book_flight", resource="x",
        business_params={"passenger": "Ada Lovelace", "from": "LHR", "to": "JFK", "date": "2027-01-15"},
    )
    b = fingerprint(
        action_type="book_flight", resource="x",
        business_params={"passenger": "ADA LOVELACE", "from": "LHR", "to": "JFK", "date": "2027-01-15"},
    )
    assert a == b


def test_different_destination_different_fingerprint():
    a = fingerprint(
        action_type="book_flight", resource="x",
        business_params={"passenger": "Ada", "from": "LHR", "to": "JFK", "date": "2027-01-15"},
    )
    b = fingerprint(
        action_type="book_flight", resource="x",
        business_params={"passenger": "Ada", "from": "LHR", "to": "LAX", "date": "2027-01-15"},
    )
    assert a != b


def test_scope_isolates_runs():
    params = {"passenger": "Ada", "from": "LHR", "to": "JFK", "date": "2027-01-15"}
    a = fingerprint(action_type="book_flight", resource="x", business_params=params, scope="run-1")
    b = fingerprint(action_type="book_flight", resource="x", business_params=params, scope="run-2")
    assert a != b


def test_payment_amount_normalized():
    a = fingerprint(
        action_type="charge_card", resource="stripe",
        business_params={"recipient": "acme", "amount": 10.00, "currency": "USD"},
    )
    b = fingerprint(
        action_type="charge_card", resource="stripe",
        business_params={"recipient": "acme", "amount": "10.0", "currency": "usd"},
    )
    assert a == b


_HTTP = {"method": "POST", "url": "https://api.stripe.com/v1/charges", "body": {"amount": 1000}}


def _http_fp(**extra):
    return fingerprint(action_type="http_request", resource="stripe",
                       business_params={**_HTTP, **extra})


def test_two_client_idempotency_keys_stay_distinct():
    """A caller sending two keys is declaring two operations; honour that.

    The canonicalizer used to drop `_client_key`, so the proxy collapsed them
    and returned the first result for the second request — a false block.
    """
    assert _http_fp(_client_key="key-AAA") != _http_fp(_client_key="key-BBB")


def test_the_same_client_idempotency_key_still_dedups():
    assert _http_fp(_client_key="key-AAA") == _http_fp(_client_key=" key-AAA ")


def test_http_request_without_a_client_key_dedups_on_method_url_body():
    assert _http_fp() == _http_fp(**{"user-agent": "curl/8.0", "timestamp": "123"})
    assert _http_fp() != _http_fp(url="https://api.stripe.com/v1/refunds")


def test_non_json_param_raises_not_silent_collision():
    # default=str would collide a datetime with its str() (false block) and give
    # two object instances different keys (recall break). Fail loud instead.
    import datetime as _dt

    import pytest

    from agentguard.errors import CanonicalizerError

    with pytest.raises(CanonicalizerError):
        fingerprint(action_type="x", resource="r",
                    business_params={"when": _dt.datetime(2026, 1, 1)})

    class _Obj:
        pass

    with pytest.raises(CanonicalizerError):
        fingerprint(action_type="x", resource="r", business_params={"o": _Obj()})
