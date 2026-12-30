"""Regenerate tests/fixtures/key_vectors.json — the cross-language contract.

Python is the source of truth. The Node suite must reproduce every key here.
Run after ANY change to a canonicalizer or to the key formula.
"""
from __future__ import annotations

import json
from pathlib import Path

from agentguard.fingerprint import fingerprint

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "tests" / "fixtures" / "key_vectors.json"

CASES: list[dict] = [
    # --- happy path, one per registered action type ---
    {"name": "flight_basic", "action_type": "book_flight", "resource": "airline.book",
     "business_params": {"passenger": "Ada", "from": "LHR", "to": "JFK", "date": "2027-01-15"}},
    {"name": "flight_scoped", "action_type": "book_flight", "resource": "airline.book",
     "business_params": {"passenger": "Ada", "from": "LHR", "to": "JFK", "date": "2027-01-15"},
     "scope": "run-1"},
    {"name": "payment_basic", "action_type": "charge_card", "resource": "stripe",
     "business_params": {"recipient": "acme", "amount": 10, "currency": "USD"}},
    {"name": "payment_window", "action_type": "charge_card", "resource": "stripe",
     "business_params": {"recipient": "landlord", "amount": 2000, "currency": "USD"},
     "dedup_window": "2027-01"},
    {"name": "email_basic", "action_type": "send_email", "resource": "ses",
     "business_params": {"to": "A.B+tag@Gmail.com", "subject": "  Q3   Deck ",
                         "body": "x" * 250, "template_id": "t1"}},
    {"name": "http_basic", "action_type": "http_request", "resource": "api",
     "business_params": {"method": "post", "url": " https://x.test/v1 ",
                         "body": {"a": 1, "timestamp": "drop", "nonce": "drop"}}},
    {"name": "order_basic", "action_type": "place_order", "resource": "shop",
     "business_params": {"customer_id": " Acme ",
                         "items": [{"sku": "b", "qty": 2}, {"sku": "a", "qty": 1}],
                         "shipping_address": " 1 Main St "}},
    {"name": "subscription_basic", "action_type": "subscribe", "resource": "billing",
     "business_params": {"customer_id": "C1", "plan_id": "PRO", "billing_period": "Monthly"}},
    {"name": "slack_basic", "action_type": "send_slack", "resource": "slack",
     "business_params": {"channel": "##Eng", "thread_ts": "123.45", "text": "y" * 120,
                         "blocks": [1, 2, 3]}},
    {"name": "calendar_basic", "action_type": "create_calendar_event", "resource": "gcal",
     "business_params": {"title": " Standup ", "start": "2027-01-15T09:00:00Z",
                         "end": "2027-01-15T09:30:00Z",
                         "attendees": ["B@x.com", "a@x.com", "A@X.com"]}},
    {"name": "sms_basic", "action_type": "send_sms", "resource": "twilio",
     "business_params": {"to": "+1 (555) 010-9999", "body": "z" * 75, "template_id": "t9"}},

    # --- adversarial: serializer divergence ---
    {"name": "non_ascii_name", "action_type": "book_flight", "resource": "airline.book",
     "business_params": {"passenger": "José Álvarez", "from": "MAD", "to": "JFK",
                         "date": "2027-03-01"}},
    {"name": "non_ascii_cjk_and_emoji", "action_type": "send_slack", "resource": "slack",
     "business_params": {"channel": "#日本語", "text": "hello 🎉 world"}},
    {"name": "non_ascii_key_in_default_canon", "action_type": "zzz_unknown", "resource": "r",
     "business_params": {"ключ": "значение", "a": "ü"}},
    {"name": "float_integral_default_canon", "action_type": "zzz_unknown", "resource": "r",
     "business_params": {"f": 10.0}},
    {"name": "float_fractional_default_canon", "action_type": "zzz_unknown", "resource": "r",
     "business_params": {"f": 10.5, "g": 0.1}},
    {"name": "float_big_exponent", "action_type": "zzz_unknown", "resource": "r",
     "business_params": {"f": 1e16, "g": 1e21}},
    {"name": "float_small_exponent", "action_type": "zzz_unknown", "resource": "r",
     "business_params": {"f": 1e-7, "g": 1e-5}},
    {"name": "float_negative_zero", "action_type": "zzz_unknown", "resource": "r",
     "business_params": {"f": -0.0}},
    {"name": "bool_and_null_default_canon", "action_type": "zzz_unknown", "resource": "r",
     "business_params": {"t": True, "f": False, "n": None}},
    {"name": "nested_structures", "action_type": "zzz_unknown", "resource": "r",
     "business_params": {"d": {"z": 1, "a": [1, 2, {"b": 3}]}, "l": [[1], [2]]}},

    # --- adversarial: amount handling in payments ---
    {"name": "payment_amount_half_cent", "action_type": "charge_card", "resource": "stripe",
     "business_params": {"recipient": "acme", "amount": 10.125, "currency": "USD"}},
    {"name": "payment_amount_quarter_cent", "action_type": "charge_card", "resource": "stripe",
     "business_params": {"recipient": "acme", "amount": 0.125, "currency": "USD"}},
    {"name": "payment_amount_empty_string", "action_type": "charge_card", "resource": "stripe",
     "business_params": {"recipient": "acme", "amount": "", "currency": "USD"}},
    {"name": "payment_amount_null", "action_type": "charge_card", "resource": "stripe",
     "business_params": {"recipient": "acme", "amount": None, "currency": "USD"}},
    {"name": "payment_amount_text", "action_type": "charge_card", "resource": "stripe",
     "business_params": {"recipient": "acme", "amount": "abc", "currency": "USD"}},
    {"name": "payment_amount_list", "action_type": "charge_card", "resource": "stripe",
     "business_params": {"recipient": "acme", "amount": [], "currency": "USD"}},
    {"name": "payment_amount_negative", "action_type": "charge_card", "resource": "stripe",
     "business_params": {"recipient": "acme", "amount": -12.34, "currency": "USD"}},
    {"name": "payment_amount_string_numeric", "action_type": "charge_card", "resource": "stripe",
     "business_params": {"recipient": "acme", "amount": "10.00", "currency": "usd"}},

    # --- adversarial: empty / missing ---
    {"name": "empty_params_unknown_action", "action_type": "zzz_unknown", "resource": "r",
     "business_params": {}},
    {"name": "empty_params_payment", "action_type": "charge_card", "resource": "stripe",
     "business_params": {}},
    {"name": "email_no_at_sign", "action_type": "send_email", "resource": "ses",
     "business_params": {"to": "not-an-email"}},
    {"name": "order_empty_items", "action_type": "place_order", "resource": "shop",
     "business_params": {"customer_id": "c", "items": []}},
    {"name": "volatile_only_default_canon", "action_type": "zzz_unknown", "resource": "r",
     "business_params": {"request_id": "r1", "timestamp": "t", "attempt": 3}},
]

PAIRS: list[dict] = [
    {"name": "flight_case_and_order", "action_type": "book_flight", "resource": "airline.book",
     "a": {"passenger": "Ada Lovelace", "from": "LHR", "to": "JFK",
           "date": "2027-01-15", "request_id": "r1"},
     "b": {"to": "JFK", "date": "2027-01-15T00:00:00", "from": "lhr",
           "passenger": "ADA LOVELACE", "request_id": "r2", "attempt": 1}},
    {"name": "payment_amount_formats", "action_type": "charge_card", "resource": "stripe",
     "a": {"recipient": "acme", "amount": 10.0, "currency": "USD"},
     "b": {"recipient": "ACME", "amount": "10", "currency": "usd"}},
    {"name": "email_gmail_dots_and_tags", "action_type": "send_email", "resource": "ses",
     "a": {"to": "ada.lovelace+work@gmail.com", "subject": "Q3 Deck"},
     "b": {"to": "AdaLovelace@Gmail.com", "subject": "  q3   deck  "}},
    {"name": "order_item_reorder", "action_type": "place_order", "resource": "shop",
     "a": {"customer_id": "c1", "items": [{"sku": "a", "qty": 1}, {"sku": "b", "qty": 2}]},
     "b": {"customer_id": "C1", "items": [{"sku": "B", "qty": 2}, {"sku": "A", "qty": 1}]}},
    {"name": "sms_number_formatting", "action_type": "send_sms", "resource": "twilio",
     "a": {"to": "+15550109999"},
     "b": {"to": "+1 (555) 010-9999"}},
    {"name": "calendar_attendee_dedup", "action_type": "create_calendar_event", "resource": "gcal",
     "a": {"title": "Standup", "attendees": ["a@x.com", "b@x.com"]},
     "b": {"title": " STANDUP ", "attendees": ["B@X.com", "a@x.com", "A@x.com"]}},
]


def main() -> None:
    cases = []
    for c in CASES:
        entry = {
            "name": c["name"],
            "action_type": c["action_type"],
            "resource": c["resource"],
            "business_params": c["business_params"],
            "scope": c.get("scope", ""),
            "dedup_window": c.get("dedup_window", ""),
        }
        entry["key"] = fingerprint(
            action_type=entry["action_type"], resource=entry["resource"],
            business_params=entry["business_params"],
            scope=entry["scope"], dedup_window=entry["dedup_window"],
        )
        cases.append(entry)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(
        {"schema": 1, "generator": "scripts/gen_key_vectors.py",
         "cases": cases, "equivalent_pairs": PAIRS},
        indent=2, ensure_ascii=False,
    ), encoding="utf-8")
    print(f"wrote {len(cases)} cases + {len(PAIRS)} pairs -> {OUT}")


if __name__ == "__main__":
    main()
