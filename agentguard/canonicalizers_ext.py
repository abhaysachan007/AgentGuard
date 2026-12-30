"""Extended canonicalizers: orders, subscriptions, slack, calendar, SMS."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from agentguard.fingerprint import register_canonicalizer


def _order_canon(p: Mapping[str, Any]) -> Mapping[str, Any]:
    keep: dict[str, Any] = {}
    for k in ("customer_id", "customer", "buyer"):
        if k in p:
            keep["customer"] = str(p[k]).strip().lower()
            break
    if "items" in p and isinstance(p["items"], list):
        keep["items"] = sorted(
            [(str(i.get("sku", "")).upper(), int(i.get("qty", 1))) for i in p["items"]]
        )
    for k in ("shipping_address", "address"):
        if k in p:
            keep["shipping"] = str(p[k]).strip().lower()
            break
    return keep


def _subscription_canon(p: Mapping[str, Any]) -> Mapping[str, Any]:
    keep: dict[str, Any] = {}
    for k in ("customer_id", "user_id", "customer"):
        if k in p:
            keep["customer"] = str(p[k]).strip().lower()
            break
    for k in ("plan_id", "plan", "tier"):
        if k in p:
            keep["plan"] = str(p[k]).strip().lower()
            break
    if "billing_period" in p:
        keep["period"] = str(p["billing_period"]).strip().lower()
    return keep


def _slack_message_canon(p: Mapping[str, Any]) -> Mapping[str, Any]:
    keep: dict[str, Any] = {}
    for k in ("channel", "channel_id"):
        if k in p:
            keep["channel"] = str(p[k]).strip().lower().lstrip("#")
            break
    if "thread_ts" in p:
        keep["thread"] = str(p["thread_ts"])
    if "text" in p:
        keep["text_len_bucket"] = len(str(p["text"])) // 50
    if "blocks" in p:
        keep["blocks_count"] = len(p["blocks"]) if isinstance(p["blocks"], list) else 1
    return keep


def _calendar_event_canon(p: Mapping[str, Any]) -> Mapping[str, Any]:
    keep: dict[str, Any] = {}
    for k in ("title", "summary", "subject"):
        if k in p:
            keep["title"] = str(p[k]).strip().lower()
            break
    if "start" in p:
        keep["start"] = str(p["start"])[:16]  # YYYY-MM-DDTHH:MM
    if "end" in p:
        keep["end"] = str(p["end"])[:16]
    if "attendees" in p and isinstance(p["attendees"], list):
        keep["attendees"] = sorted({str(a).strip().lower() for a in p["attendees"]})
    return keep


def _sms_canon(p: Mapping[str, Any]) -> Mapping[str, Any]:
    keep: dict[str, Any] = {}
    for k in ("to", "recipient", "phone"):
        if k in p:
            num = str(p[k])
            keep["to"] = "".join(c for c in num if c.isdigit() or c == "+")
            break
    if "body" in p:
        keep["body_len_bucket"] = len(str(p["body"])) // 50
    if "template_id" in p:
        keep["template_id"] = str(p["template_id"])
    return keep


register_canonicalizer("place_order", _order_canon)
register_canonicalizer("create_order", _order_canon)
register_canonicalizer("subscribe", _subscription_canon)
register_canonicalizer("create_subscription", _subscription_canon)
register_canonicalizer("send_slack", _slack_message_canon)
register_canonicalizer("slack_message", _slack_message_canon)
register_canonicalizer("create_calendar_event", _calendar_event_canon)
register_canonicalizer("send_sms", _sms_canon)
