"""Redis backend. Install with: pip install 'agentguard[redis]'.

Uses SET NX for first-writer-wins atomicity.
"""
from __future__ import annotations

import json
import time
from typing import Any

from agentguard.store import Record, Status


class RedisStore:
    def __init__(self, url: str = "redis://localhost:6379/0", key_prefix: str = "agentguard:") -> None:
        try:
            import redis  # type: ignore
        except ImportError as exc:
            raise ImportError("RedisStore needs redis — pip install 'agentguard[redis]'") from exc
        self._r = redis.Redis.from_url(url, decode_responses=True)
        self._prefix = key_prefix

    def _k(self, key: str) -> str:
        return f"{self._prefix}{key}"

    def try_claim(self, key: str, *, actor_id: str = "", trace_id: str = "", ttl: float | None = None) -> Record | None:
        now = time.time()
        payload = {
            "key": key, "status": Status.IN_FLIGHT.value,
            "created_at": now, "updated_at": now, "ttl": ttl,
            "actor_id": actor_id, "trace_id": trace_id,
        }
        px = int((ttl - now) * 1000) if ttl else None
        won = self._r.set(self._k(key), json.dumps(payload), nx=True, px=px)
        if won:
            return None
        raw = self._r.get(self._k(key))
        return _parse(raw) if raw else None

    def mark_succeeded(self, key: str, result: Any) -> None:
        raw = self._r.get(self._k(key))
        if raw is None:
            return
        payload = json.loads(raw)
        payload.update(status=Status.SUCCEEDED.value, result=result, updated_at=time.time())
        # keepttl: a plain set() clears the dedup-window TTL from try_claim, so
        # the result would never expire (unbounded growth + replay past window).
        self._r.set(self._k(key), json.dumps(payload, default=str), keepttl=True)

    def mark_failed(self, key: str, error: str) -> None:
        self._r.delete(self._k(key))

    def get(self, key: str) -> Record | None:
        raw = self._r.get(self._k(key))
        return _parse(raw) if raw else None


def _parse(raw: str) -> Record:
    d = json.loads(raw)
    return Record(
        key=d["key"], status=Status(d["status"]),
        result=d.get("result"), error=d.get("error"),
        created_at=d["created_at"], updated_at=d["updated_at"],
        ttl=d.get("ttl"), actor_id=d.get("actor_id"), trace_id=d.get("trace_id"),
    )
