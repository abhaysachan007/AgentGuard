"""Postgres backend. Install with: pip install 'agentguard[postgres]'.

Uses INSERT ... ON CONFLICT DO NOTHING for first-writer-wins atomicity.
"""
from __future__ import annotations

import json
import time
from typing import Any

from agentguard.store import Record, Status

_SCHEMA = """
CREATE TABLE IF NOT EXISTS agentguard_dedup (
    key         TEXT PRIMARY KEY,
    status      TEXT NOT NULL,
    result      JSONB,
    error       TEXT,
    created_at  DOUBLE PRECISION NOT NULL,
    updated_at  DOUBLE PRECISION NOT NULL,
    ttl         DOUBLE PRECISION,
    actor_id    TEXT,
    trace_id    TEXT
);
CREATE INDEX IF NOT EXISTS agentguard_dedup_ttl_idx ON agentguard_dedup(ttl);
"""


class PostgresStore:
    def __init__(self, dsn: str) -> None:
        try:
            import psycopg  # type: ignore
        except ImportError as exc:
            raise ImportError("PostgresStore needs psycopg — pip install 'agentguard[postgres]'") from exc
        self._psycopg = psycopg
        self._dsn = dsn
        with self._conn() as conn, conn.cursor() as cur:
            cur.execute(_SCHEMA)

    def _conn(self):
        return self._psycopg.connect(self._dsn, autocommit=True)

    def try_claim(self, key: str, *, actor_id: str = "", trace_id: str = "", ttl: float | None = None) -> Record | None:
        now = time.time()
        with self._conn() as conn, conn.cursor() as cur:
            cur.execute("DELETE FROM agentguard_dedup WHERE ttl IS NOT NULL AND ttl < %s", (now,))
            cur.execute(
                """
                INSERT INTO agentguard_dedup (key, status, created_at, updated_at, ttl, actor_id, trace_id)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (key) DO NOTHING
                RETURNING key
                """,
                (key, Status.IN_FLIGHT.value, now, now, ttl, actor_id, trace_id),
            )
            if cur.fetchone() is not None:
                return None
            cur.execute(
                "SELECT key, status, result, error, created_at, updated_at, ttl, actor_id, trace_id FROM agentguard_dedup WHERE key = %s",
                (key,),
            )
            row = cur.fetchone()
            return _row(row) if row else None

    def mark_succeeded(self, key: str, result: Any) -> None:
        now = time.time()
        with self._conn() as conn, conn.cursor() as cur:
            cur.execute(
                "UPDATE agentguard_dedup SET status=%s, result=%s::jsonb, updated_at=%s WHERE key=%s",
                (Status.SUCCEEDED.value, json.dumps(result, default=str), now, key),
            )

    def mark_failed(self, key: str, error: str) -> None:
        with self._conn() as conn, conn.cursor() as cur:
            cur.execute("DELETE FROM agentguard_dedup WHERE key=%s", (key,))

    def get(self, key: str) -> Record | None:
        with self._conn() as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT key, status, result, error, created_at, updated_at, ttl, actor_id, trace_id FROM agentguard_dedup WHERE key=%s",
                (key,),
            )
            row = cur.fetchone()
        return _row(row) if row else None


def _row(row) -> Record:
    key, status, result, error, created_at, updated_at, ttl, actor_id, trace_id = row
    return Record(
        key=key, status=Status(status),
        result=result if isinstance(result, (dict, list)) else (json.loads(result) if result else None),
        error=error, created_at=created_at, updated_at=updated_at,
        ttl=ttl, actor_id=actor_id, trace_id=trace_id,
    )
