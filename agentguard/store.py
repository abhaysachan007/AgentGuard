"""Dedup store. SQLite for dev, interface so Postgres/Redis can slot in."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Protocol


class Status(str, Enum):
    IN_FLIGHT = "in_flight"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


@dataclass
class Record:
    key: str
    status: Status
    result: Any = None
    error: str | None = None
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    ttl: float | None = None  # absolute expiry unix seconds
    actor_id: str | None = None
    trace_id: str | None = None


class Store(Protocol):
    def try_claim(self, key: str, *, actor_id: str = "", trace_id: str = "", ttl: float | None = None) -> Record | None: ...
    def mark_succeeded(self, key: str, result: Any) -> None: ...
    def mark_failed(self, key: str, error: str) -> None: ...
    def get(self, key: str) -> Record | None: ...


class SQLiteStore:
    """Atomic first-writer-wins via UNIQUE primary key.

    Concurrent duplicates receive the existing in_flight/succeeded record from try_claim.
    """

    def __init__(self, path: str = ":memory:") -> None:
        self._path = path
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS dedup (
                key TEXT PRIMARY KEY,
                status TEXT NOT NULL,
                result TEXT,
                error TEXT,
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL,
                ttl REAL,
                actor_id TEXT,
                trace_id TEXT
            )
            """
        )

    def try_claim(
        self,
        key: str,
        *,
        actor_id: str = "",
        trace_id: str = "",
        ttl: float | None = None,
    ) -> Record | None:
        """Attempt to claim the key. Returns None if we won the race (caller executes).
        Returns the existing Record if someone else already claimed it (caller replays).
        """
        now = time.time()
        with self._lock:
            # Expire old entries first (TTL check) — a stale IN_FLIGHT shouldn't block forever.
            self._conn.execute(
                "DELETE FROM dedup WHERE ttl IS NOT NULL AND ttl < ?", (now,)
            )
            try:
                self._conn.execute(
                    """
                    INSERT INTO dedup (key, status, created_at, updated_at, ttl, actor_id, trace_id)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (key, Status.IN_FLIGHT.value, now, now, ttl, actor_id, trace_id),
                )
                return None
            except sqlite3.IntegrityError:
                row = self._conn.execute(
                    "SELECT key, status, result, error, created_at, updated_at, ttl, actor_id, trace_id FROM dedup WHERE key = ?",
                    (key,),
                ).fetchone()
                if row is None:
                    return None  # extreme race: expired between DELETE and SELECT
                return self._row_to_record(row)

    def mark_succeeded(self, key: str, result: Any) -> None:
        now = time.time()
        payload = json.dumps(result, default=str)
        with self._lock:
            self._conn.execute(
                "UPDATE dedup SET status = ?, result = ?, updated_at = ? WHERE key = ?",
                (Status.SUCCEEDED.value, payload, now, key),
            )

    def mark_failed(self, key: str, error: str) -> None:
        """Delete on failure so the next attempt can retry (don't cache failures)."""
        with self._lock:
            self._conn.execute("DELETE FROM dedup WHERE key = ?", (key,))

    def get(self, key: str) -> Record | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT key, status, result, error, created_at, updated_at, ttl, actor_id, trace_id FROM dedup WHERE key = ?",
                (key,),
            ).fetchone()
        return self._row_to_record(row) if row else None

    @staticmethod
    def _row_to_record(row: tuple[Any, ...]) -> Record:
        key, status, result, error, created_at, updated_at, ttl, actor_id, trace_id = row
        return Record(
            key=key,
            status=Status(status),
            result=json.loads(result) if result else None,
            error=error,
            created_at=created_at,
            updated_at=updated_at,
            ttl=ttl,
            actor_id=actor_id,
            trace_id=trace_id,
        )

    def close(self) -> None:
        self._conn.close()
