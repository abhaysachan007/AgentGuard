"""Policy DSL — declare per-action-type dedup rules in YAML instead of code.

PyYAML is optional. Without it, only JSON policy files load. A malformed file
raises PolicyError at load time, never at run time, so a typo can never
silently widen a dedup window.

    actions:
      charge_card:
        key_fields: [recipient, amount, currency]
        ignore_fields: [memo, request_id]
        dedup_window: daily
        ttl_seconds: 86400
        destructive: true
      send_email:
        key_fields: [to, subject]
        normalize:
          to: email
          subject: lower_strip
"""
from __future__ import annotations

import json
import math
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from agentguard.errors import PolicyError
from agentguard.fingerprint import register_canonicalizer

_WINDOWS = {"none": "", "hourly": "%Y-%m-%dT%H", "daily": "%Y-%m-%d",
            "weekly": "%G-W%V", "monthly": "%Y-%m"}

_NORMALIZERS: dict[str, Callable[[Any], Any]] = {
    "lower_strip": lambda v: str(v).strip().lower(),
    "upper_strip": lambda v: str(v).strip().upper(),
    "strip": lambda v: str(v).strip(),
    "date": lambda v: str(v)[:10],
    "int": lambda v: _to_int(v),
    "minor_units": lambda v: _to_minor(v),
    "email": lambda v: _norm_email(v),
    "digits": lambda v: re.sub(r"\D", "", str(v)),
}


def _to_int(v: Any) -> Any:
    try:
        return int(float(v))
    except (TypeError, ValueError, OverflowError):
        return repr(v)


def _to_minor(v: Any) -> Any:
    try:
        f = float(v)
        if not math.isfinite(f):
            raise ValueError
        return round(f * 100)
    except (TypeError, ValueError, OverflowError):
        return repr(v)


def _norm_email(v: Any) -> str:
    s = str(v).strip().lower()
    if "@" not in s:
        return s
    local, _, domain = s.partition("@")
    local = local.split("+", 1)[0]
    if domain in ("gmail.com", "googlemail.com"):
        local = local.replace(".", "")
    return f"{local}@{domain}"


@dataclass
class ActionPolicy:
    action_type: str
    key_fields: list[str] = field(default_factory=list)
    ignore_fields: list[str] = field(default_factory=list)
    normalize: dict[str, str] = field(default_factory=dict)
    dedup_window: str = "none"
    ttl_seconds: int = 0
    destructive: bool = False

    def canonicalize(self, params: Mapping[str, Any]) -> dict[str, Any]:
        if self.key_fields:
            selected = {k: params[k] for k in self.key_fields if k in params}
        else:
            selected = {k: v for k, v in params.items() if k not in set(self.ignore_fields)}
        out: dict[str, Any] = {}
        for k, v in selected.items():
            norm = self.normalize.get(k)
            out[k] = _NORMALIZERS[norm](v) if norm else v
        return out

    def window_value(self, now: datetime | None = None) -> str:
        fmt = _WINDOWS[self.dedup_window]
        if not fmt:
            return ""
        return (now or datetime.now(timezone.utc)).strftime(fmt)


@dataclass
class Policy:
    actions: dict[str, ActionPolicy] = field(default_factory=dict)

    def get(self, action_type: str) -> ActionPolicy | None:
        return self.actions.get(action_type)

    def register_all(self) -> None:
        """Install every action's canonicalizer into the global registry."""
        for name, ap in self.actions.items():
            register_canonicalizer(name, ap.canonicalize)


def _validate(raw: Any) -> dict[str, ActionPolicy]:
    if not isinstance(raw, dict):
        raise PolicyError("policy root must be a mapping")
    actions_raw = raw.get("actions")
    if not isinstance(actions_raw, dict):
        raise PolicyError("policy must have an 'actions' mapping")

    allowed = {"key_fields", "ignore_fields", "normalize", "dedup_window",
               "ttl_seconds", "destructive"}
    out: dict[str, ActionPolicy] = {}
    for name, spec in actions_raw.items():
        if not isinstance(spec, dict):
            raise PolicyError(f"actions.{name} must be a mapping")
        unknown = set(spec) - allowed
        if unknown:
            raise PolicyError(f"actions.{name}: unknown keys {sorted(unknown)}")

        key_fields = spec.get("key_fields", []) or []
        ignore_fields = spec.get("ignore_fields", []) or []
        if key_fields and ignore_fields:
            raise PolicyError(
                f"actions.{name}: key_fields and ignore_fields are mutually exclusive "
                f"— an allow-list and a deny-list together make the key ambiguous"
            )
        for lst, label in ((key_fields, "key_fields"), (ignore_fields, "ignore_fields")):
            if not isinstance(lst, list) or not all(isinstance(x, str) for x in lst):
                raise PolicyError(f"actions.{name}.{label} must be a list of strings")

        normalize = spec.get("normalize", {}) or {}
        if not isinstance(normalize, dict):
            raise PolicyError(f"actions.{name}.normalize must be a mapping")
        for fld, norm in normalize.items():
            if norm not in _NORMALIZERS:
                raise PolicyError(
                    f"actions.{name}.normalize.{fld}: unknown normalizer {norm!r} "
                    f"— known: {sorted(_NORMALIZERS)}"
                )

        window = spec.get("dedup_window", "none")
        if window not in _WINDOWS:
            raise PolicyError(
                f"actions.{name}.dedup_window must be one of {sorted(_WINDOWS)}, got {window!r}"
            )

        ttl = spec.get("ttl_seconds", 0)
        if not isinstance(ttl, int) or isinstance(ttl, bool) or ttl < 0:
            raise PolicyError(f"actions.{name}.ttl_seconds must be a non-negative int")

        destructive = spec.get("destructive", False)
        if not isinstance(destructive, bool):
            raise PolicyError(f"actions.{name}.destructive must be a bool")

        out[name] = ActionPolicy(
            action_type=name, key_fields=list(key_fields),
            ignore_fields=list(ignore_fields), normalize=dict(normalize),
            dedup_window=window, ttl_seconds=ttl, destructive=destructive,
        )
    return out


def load_policy(path: str | Path) -> Policy:
    p = Path(path)
    text = p.read_text(encoding="utf-8")
    if p.suffix in (".yaml", ".yml"):
        try:
            import yaml
        except ImportError as e:
            raise PolicyError(
                "YAML policies need PyYAML: pip install 'agentguard[policy]'. "
                "JSON policy files load without it."
            ) from e
        try:
            raw = yaml.safe_load(text)
        except Exception as e:
            raise PolicyError(f"{p}: invalid YAML: {e}") from e
    else:
        try:
            raw = json.loads(text)
        except json.JSONDecodeError as e:
            raise PolicyError(f"{p}: invalid JSON: {e}") from e
    return Policy(actions=_validate(raw))


def load_policy_str(text: str, *, fmt: str = "yaml") -> Policy:
    if fmt == "json":
        try:
            raw = json.loads(text)
        except json.JSONDecodeError as e:
            raise PolicyError(f"invalid JSON: {e}") from e
    else:
        try:
            import yaml
        except ImportError as e:
            raise PolicyError("YAML policies need PyYAML") from e
        try:
            raw = yaml.safe_load(text)
        except Exception as e:
            raise PolicyError(f"invalid YAML: {e}") from e
    return Policy(actions=_validate(raw))
