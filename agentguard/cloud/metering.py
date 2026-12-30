"""Usage counting behind an interface. No billing provider is contacted here."""
from __future__ import annotations

import threading
from collections.abc import Mapping
from typing import Protocol

EXECUTED = "executed"
REPLAYED = "replayed"
FAILED = "failed"

EVENTS: tuple[str, ...] = (EXECUTED, REPLAYED, FAILED)


class MeteringBackend(Protocol):
    """Counts billable events per tenant; never raises into the request path."""

    def record(self, tenant_id: str, event: str, count: int = 1) -> None: ...

    def tenant_totals(self, tenant_id: str) -> Mapping[str, int]: ...

    def totals(self) -> Mapping[str, Mapping[str, int]]: ...


class InMemoryMetering:
    """Mock backend: counters in a dict, lost on restart. Not for billing."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._counts: dict[str, dict[str, int]] = {}

    def record(self, tenant_id: str, event: str, count: int = 1) -> None:
        if event not in EVENTS:
            raise ValueError(f"unknown metering event: {event!r}")
        with self._lock:
            tenant = self._counts.setdefault(tenant_id, dict.fromkeys(EVENTS, 0))
            tenant[event] += count

    def tenant_totals(self, tenant_id: str) -> Mapping[str, int]:
        with self._lock:
            return dict(self._counts.get(tenant_id, dict.fromkeys(EVENTS, 0)))

    def totals(self) -> Mapping[str, Mapping[str, int]]:
        with self._lock:
            return {tenant: dict(counts) for tenant, counts in self._counts.items()}

    def reset(self) -> None:
        with self._lock:
            self._counts.clear()


class NullMetering:
    """Drops every event. The default when an operator wants no usage counting."""

    def record(self, tenant_id: str, event: str, count: int = 1) -> None:
        return None

    def tenant_totals(self, tenant_id: str) -> Mapping[str, int]:
        return dict.fromkeys(EVENTS, 0)

    def totals(self) -> Mapping[str, Mapping[str, int]]:
        return {}
