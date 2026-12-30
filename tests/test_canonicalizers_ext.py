from __future__ import annotations

import agentguard.canonicalizers_ext  # noqa: F401 — register
from agentguard.fingerprint import fingerprint


def _fp(action, params, scope=""):
    return fingerprint(action_type=action, resource="r", business_params=params, scope=scope)


def test_order_dedup_ignores_item_order():
    a = _fp("place_order", {
        "customer_id": "C-1",
        "items": [{"sku": "shirt", "qty": 2}, {"sku": "hat", "qty": 1}],
        "shipping_address": "1 Lane, NY",
    })
    b = _fp("place_order", {
        "customer_id": "c-1",
        "items": [{"sku": "HAT", "qty": 1}, {"sku": "SHIRT", "qty": 2}],
        "shipping_address": "1 LANE, NY",
    })
    assert a == b


def test_subscription_dedup_case_insensitive():
    a = _fp("subscribe", {"customer_id": "U-1", "plan_id": "PRO_MONTHLY"})
    b = _fp("subscribe", {"customer_id": "u-1", "plan_id": "pro_monthly"})
    assert a == b


def test_slack_same_channel_similar_text_dedups():
    a = _fp("send_slack", {"channel": "#general", "text": "deploy complete"})
    b = _fp("send_slack", {"channel": "general", "text": "deploy complete!"})
    # same length bucket (<50)
    assert a == b


def test_calendar_dedup_attendee_order():
    a = _fp("create_calendar_event", {
        "title": "1:1 Ada+Bob", "start": "2027-01-15T10:00:00",
        "end": "2027-01-15T10:30:00", "attendees": ["ada@x.io", "bob@x.io"],
    })
    b = _fp("create_calendar_event", {
        "title": "1:1 ada+bob", "start": "2027-01-15T10:00:00",
        "end": "2027-01-15T10:30:00", "attendees": ["BOB@x.io", "ada@x.io"],
    })
    assert a == b


def test_sms_normalizes_phone_formatting():
    a = _fp("send_sms", {"to": "+1 (555) 123-4567", "body": "hi"})
    b = _fp("send_sms", {"to": "+15551234567", "body": "hi"})
    assert a == b
