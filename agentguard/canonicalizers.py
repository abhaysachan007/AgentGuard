"""Expanded per-action-type canonicalizers.

The product's edge. Each canonicalizer answers: "which fields define identity
for this action type, and how do we normalize them so cosmetic variation
doesn't matter?"
"""
from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from agentguard.fingerprint import register_canonicalizer

_WHITESPACE = re.compile(r"\s+")


def _norm_text(s: Any) -> str:
    return _WHITESPACE.sub(" ", str(s).strip().lower())


def _email_canonicalizer(params: Mapping[str, Any]) -> Mapping[str, Any]:
    keep: dict[str, Any] = {}
    for key in ("to", "recipient", "email"):
        if key in params:
            # strip gmail dots and +tags
            addr = str(params[key]).strip().lower()
            local, _, domain = addr.partition("@")
            if domain in ("gmail.com", "googlemail.com"):
                local = local.split("+", 1)[0].replace(".", "")
            keep["to"] = f"{local}@{domain}"
            break
    for key in ("subject", "title"):
        if key in params:
            keep["subject"] = _norm_text(params[key])
            break
    for key in ("body", "content", "text"):
        if key in params:
            # body is deliberately dropped from the fingerprint — LLMs rewrite it.
            # If identity matters for body, callers should pass a stable template_id.
            keep["body_len_bucket"] = len(str(params[key])) // 100
            break
    for key in ("template_id", "template"):
        if key in params:
            keep["template_id"] = str(params[key])
            break
    return keep


def _http_request_canonicalizer(params: Mapping[str, Any]) -> Mapping[str, Any]:
    keep: dict[str, Any] = {}
    if "method" in params:
        keep["method"] = str(params["method"]).upper()
    if "url" in params:
        keep["url"] = str(params["url"]).strip()
    # A client-supplied Idempotency-Key is the caller stating intent identity
    # outright, so it outranks anything inferred from the request. Dropping it
    # made two deliberately distinct operations collapse into one false block.
    if params.get("_client_key"):
        keep["_client_key"] = str(params["_client_key"]).strip()
    # Drop headers, user-agent, auth, timestamps.
    if "body" in params and isinstance(params["body"], dict):
        keep["body"] = {k: v for k, v in params["body"].items()
                        if k.lower() not in ("timestamp", "nonce", "request_id")}
    elif "body" in params:
        keep["body"] = params["body"]
    return keep


register_canonicalizer("send_email", _email_canonicalizer)
register_canonicalizer("http_request", _http_request_canonicalizer)
