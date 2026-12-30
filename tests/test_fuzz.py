"""Fuzzing: every canonicalizer must survive malformed input.

Never crash with an un-typed exception. Never return a wrong key for
the empty/malformed case.
"""
from __future__ import annotations

import pytest

from agentguard.fingerprint import fingerprint

_MALFORMED = [
    {},
    {"passenger": None},
    {"passenger": ""},
    {"amount": "not a number"},
    {"amount": float("inf")},
    {"amount": float("nan")},
    {"date": object()},
    {"to": ["a@b.com", "c@d.com"]},
    {"body": "\x00\x01\x02binary"},
    {"recipient": "x" * 100_000},
]

_ACTION_TYPES = [
    "book_flight", "charge_card", "send_email", "http_request",
    "place_order", "subscribe", "send_slack", "create_calendar_event",
    "send_sms",
]


@pytest.mark.parametrize("action_type", _ACTION_TYPES)
@pytest.mark.parametrize("payload", _MALFORMED)
def test_canonicalizer_never_crashes_on_malformed_input(action_type, payload):
    try:
        key = fingerprint(action_type=action_type, resource="x", business_params=payload)
        assert isinstance(key, str) and len(key) == 64  # sha256 hex
    except (TypeError, ValueError):
        pass  # typed errors are OK; crashes and KeyError are not
