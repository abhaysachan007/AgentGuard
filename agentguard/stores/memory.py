"""Pure in-memory store. Tests and ephemeral workloads only."""
from __future__ import annotations

import threading
import time
from typing import Any

from agentguard.store import Record, Status


class MemoryStore:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._data: dict[str, Record] = {}

    def try_claim(self, key: str, *, actor_id: str = "", trace_id: str = "", ttl: float | None = None) -> Record | None:
        now = time.time()
        with self._lock:
            # expire old
            for k in list(self._data):
                rec = self._data[k]
                if rec.ttl is not None and rec.ttl < now:
                    del self._data[k]
            existing = self._data.get(key)
            if existing is not None:
                return existing
            self._data[key] = Record(
                key=key, status=Status.IN_FLIGHT,
                created_at=now, updated_at=now, ttl=ttl,
                actor_id=actor_id, trace_id=trace_id,
            )
            return None

    def mark_succeeded(self, key: str, result: Any) -> None:
        now = time.time()
        with self._lock:
            if key in self._data:
                rec = self._data[key]
                rec.status = Status.SUCCEEDED
                rec.result = result
                rec.updated_at = now

    def mark_failed(self, key: str, error: str) -> None:
        with self._lock:
            self._data.pop(key, None)

    def get(self, key: str) -> Record | None:
        with self._lock:
            return self._data.get(key)
