"""Intent fingerprinting: derive a key from semantic intent, not raw bytes.

The whole product hinges on this. An agent that retries a booking will
regenerate JSON with reordered fields, reworded prose, fresh timestamps and
request IDs. Byte hashing misses these as duplicates. This module canonicalizes
*business* fields per action type, then hashes.
"""
from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Callable, Mapping
from typing import Any

from agentguard.errors import CanonicalizerError

Canonicalizer = Callable[[Mapping[str, Any]], Mapping[str, Any]]


_CANONICALIZERS: dict[str, Canonicalizer] = {}


def register_canonicalizer(action_type: str, fn: Canonicalizer) -> None:
    """Register a per-action canonicalizer. Replaces any existing one."""
    _CANONICALIZERS[action_type] = fn


def _default_canonicalizer(params: Mapping[str, Any]) -> Mapping[str, Any]:
    """Strip obviously volatile keys. Users should register a real one."""
    volatile = {
        "timestamp", "ts", "time", "now",
        "request_id", "req_id", "trace_id", "correlation_id", "idempotency_key",
        "nonce", "uuid", "attempt", "retry_count",
    }
    return {k: v for k, v in params.items() if k.lower() not in volatile}


def _normalize_numbers(obj: Any) -> Any:
    """Collapse integral floats to ints so 10.0 and 10 are the same intent.

    Also what makes the key portable: JavaScript has a single number type and
    cannot distinguish 10 from 10.0, so without this the Python and TS SDKs
    produce different keys for the same action and a handoff double-executes.
    """
    if isinstance(obj, bool):
        return obj
    if isinstance(obj, float):
        if math.isnan(obj) or math.isinf(obj):
            return repr(obj)
        return int(obj) if obj.is_integer() else obj
    if isinstance(obj, dict):
        return {k: _normalize_numbers(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_normalize_numbers(v) for v in obj]
    return obj


def _reject_non_json(obj: Any) -> Any:
    # default=str would silently coerce: a datetime and its str() collide (false
    # block), and two object instances stringify to distinct addresses (recall
    # break, double execution). Fail loud instead of guessing the key.
    raise CanonicalizerError(
        f"cannot fingerprint {type(obj).__name__} in business_params; register a "
        "canonicalizer that returns JSON-native types "
        "(str, int, float, bool, None, list, dict)"
    )


def _canonical_json(obj: Any) -> str:
    """Sort keys and normalize whitespace so field order can't change the hash."""
    return json.dumps(_normalize_numbers(obj), sort_keys=True,
                      separators=(",", ":"), default=_reject_non_json)


def fingerprint(
    *,
    action_type: str,
    resource: str,
    business_params: Mapping[str, Any],
    scope: str = "",
    dedup_window: str = "",
) -> str:
    """Build the idempotency key.

    action_type: "book_flight", "charge_card", "send_email"
    resource:    endpoint/tool identifier ("stripe.charges.create")
    scope:       tenant/workflow-run id — isolates legitimate repeats across runs
    dedup_window: optional coarse bucket ("2026-12-07") for time-bounded dedup
    """
    canon = _CANONICALIZERS.get(action_type, _default_canonicalizer)
    cleaned = canon(business_params)
    payload = _canonical_json([action_type, resource, cleaned, scope, dedup_window])
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


# Built-in canonicalizer for payments — the sharpest demo action type.
def _payment_canonicalizer(params: Mapping[str, Any]) -> Mapping[str, Any]:
    keep: dict[str, Any] = {}
    for key in ("recipient", "to", "payee", "merchant"):
        if key in params:
            keep["recipient"] = str(params[key]).strip().lower()
            break
    for key in ("amount", "value"):
        if key in params:
            # normalize amount to minor units if possible.
            # inf/nan reach int() as OverflowError rather than ValueError, so they
            # are rejected explicitly; the raw value is kept so existing keys for
            # non-numeric amounts do not change.
            try:
                # round(amount*100), NOT Decimal: must stay byte-identical to the
                # TypeScript SDK's Math.round for cross-language key parity, or a
                # Python<->TS handoff double-executes. Golden vectors enforce this.
                amount = float(params[key])
                if not math.isfinite(amount):
                    raise ValueError("non-finite amount")
                keep["amount"] = round(amount * 100)
            except (TypeError, ValueError, OverflowError):
                keep["amount"] = params[key]
            break
    for key in ("currency", "ccy"):
        if key in params:
            keep["currency"] = str(params[key]).strip().upper()
            break
    return keep


register_canonicalizer("charge_card", _payment_canonicalizer)
register_canonicalizer("payment", _payment_canonicalizer)


# Built-in canonicalizer for flight booking — the demo in the plan.
def _flight_canonicalizer(params: Mapping[str, Any]) -> Mapping[str, Any]:
    keep: dict[str, Any] = {}
    for src, dst in (("passenger", "passenger"), ("name", "passenger")):
        if src in params:
            keep["passenger"] = str(params[src]).strip().lower()
            break
    for key in ("from", "origin", "depart_from"):
        if key in params:
            keep["origin"] = str(params[key]).strip().upper()
            break
    for key in ("to", "destination", "arrive_at"):
        if key in params:
            keep["destination"] = str(params[key]).strip().upper()
            break
    for key in ("date", "depart_date", "departure"):
        if key in params:
            keep["date"] = str(params[key])[:10]  # YYYY-MM-DD
            break
    return keep


register_canonicalizer("book_flight", _flight_canonicalizer)
