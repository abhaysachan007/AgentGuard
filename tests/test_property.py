"""Property-based tests via Hypothesis. v0.4 bulletproof core.

Install hypothesis to run these. Without it the file imports lazily and
collect-only skips. All tests are opt-in via `agentguard[dev]`.
"""
from __future__ import annotations

import pytest

pytest.importorskip("hypothesis")

from hypothesis import given, settings
from hypothesis import strategies as st

from agentguard.fingerprint import fingerprint

_names = st.text(alphabet="abcdefghijklmnopqrstuvwxyz ", min_size=1, max_size=20)
_codes = st.sampled_from(["LHR", "JFK", "LAX", "CDG", "NRT", "SIN"])
_dates = st.sampled_from(["2027-01-15", "2027-06-01", "2028-12-31"])


@given(name=_names, origin=_codes, dest=_codes, date=_dates,
       req_id=st.text(min_size=1, max_size=20),
       ts=st.text(min_size=1, max_size=20),
       attempt=st.integers(min_value=0, max_value=10))
@settings(max_examples=200, deadline=None)
def test_volatile_fields_never_change_key(name, origin, dest, date, req_id, ts, attempt):
    base = {"passenger": name, "from": origin, "to": dest, "date": date}
    noisy = {**base, "request_id": req_id, "timestamp": ts, "attempt": attempt,
             "trace_id": req_id + "x", "retry_count": attempt}
    assert fingerprint(action_type="book_flight", resource="x", business_params=base) == \
           fingerprint(action_type="book_flight", resource="x", business_params=noisy)


@given(name=_names, origin=_codes, dest=_codes, date=_dates)
@settings(max_examples=100, deadline=None)
def test_field_reorder_never_changes_key(name, origin, dest, date):
    a = {"passenger": name, "from": origin, "to": dest, "date": date}
    b = {"date": date, "to": dest, "from": origin, "passenger": name}
    assert fingerprint(action_type="book_flight", resource="x", business_params=a) == \
           fingerprint(action_type="book_flight", resource="x", business_params=b)


@given(name=_names, origin=_codes, dest=_codes, date=_dates)
@settings(max_examples=100, deadline=None)
def test_case_variation_in_passenger_does_not_change_key(name, origin, dest, date):
    a = {"passenger": name.upper(), "from": origin, "to": dest, "date": date}
    b = {"passenger": name.lower(), "from": origin, "to": dest, "date": date}
    assert fingerprint(action_type="book_flight", resource="x", business_params=a) == \
           fingerprint(action_type="book_flight", resource="x", business_params=b)


@given(st.lists(
    st.tuples(_names, _codes, _codes, _dates),
    min_size=20, max_size=50, unique=True,
))
@settings(max_examples=20, deadline=None)
def test_different_intents_never_collide(trips):
    keys = {fingerprint(action_type="book_flight", resource="x",
                         business_params={"passenger": n, "from": o, "to": d, "date": dt})
            for n, o, d, dt in trips}
    # A collision would mean two SEMANTICALLY different trips hashing to the same key.
    # Hypothesis may still generate equal tuples; dedup by input tuple first.
    unique_inputs = len({(n.lower().strip(), o, d, dt) for n, o, d, dt in trips if n.strip() and n.lower().strip() != ""})
    assert len(keys) >= unique_inputs or len(keys) == len(trips) - (len(trips) - unique_inputs)
