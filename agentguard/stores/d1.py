"""Cloudflare D1 backend. Install: pip install 'agentguard[d1]'.

Talks to D1 via the Workers REST API. Atomicity: SQLite `INSERT OR IGNORE`
plus a follow-up SELECT when the insert found a conflict. D1 is strongly
consistent within a session, so first-writer-wins holds.
"""
from __future__ import annotations

import json
import time
from typing import Any

from agentguard.store import Record, Status

_SCHEMA = """
CREATE TABLE IF NOT EXISTS agentguard_dedup (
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


class D1Store:
    def __init__(
        self,
        *,
        account_id: str,
        database_id: str,
        api_token: str,
        timeout: float = 10.0,
    ) -> None:
        try:
            import urllib.request  # noqa: F401
        except ImportError as exc:
            raise ImportError("stdlib urllib missing — unsupported env") from exc
        self._endpoint = (
            f"https://api.cloudflare.com/client/v4/accounts/{account_id}"
            f"/d1/database/{database_id}/query"
        )
        self._headers = {
            "Authorization": f"Bearer {api_token}",
            "Content-Type": "application/json",
        }
        self._timeout = timeout
        self._exec(_SCHEMA)

    def _exec(self, sql: str, params: list[Any] | None = None) -> list[dict[str, Any]]:
        return self._exec_meta(sql, params)[0]

    def _exec_meta(
        self, sql: str, params: list[Any] | None = None,
    ) -> tuple[list[dict[str, Any]], int]:
        import urllib.request as _r
        body = json.dumps({"sql": sql, "params": params or []}).encode("utf-8")
        req = _r.Request(self._endpoint, data=body, headers=self._headers, method="POST")
        with _r.urlopen(req, timeout=self._timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        if not data.get("success"):
            raise RuntimeError(f"D1 query failed: {data.get('errors')}")
        result = data["result"][0]
        changes = int(result.get("meta", {}).get("changes", 0))
        return result.get("results", []), changes

    def try_claim(
        self, key: str, *, actor_id: str = "", trace_id: str = "", ttl: float | None = None,
    ) -> Record | None:
        now = time.time()
        self._exec("DELETE FROM agentguard_dedup WHERE ttl IS NOT NULL AND ttl < ?", [now])
        # meta.changes tells us whether OUR insert wrote the row; a wall-clock
        # heuristic cannot distinguish our insert from a racing caller's, which
        # let two retries within 1s both believe they won and execute twice.
        _, changes = self._exec_meta(
            "INSERT OR IGNORE INTO agentguard_dedup "
            "(key, status, created_at, updated_at, ttl, actor_id, trace_id) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            [key, Status.IN_FLIGHT.value, now, now, ttl, actor_id, trace_id],
        )
        if changes == 1:
            return None
        rows = self._exec(
            "SELECT key, status, result, error, created_at, updated_at, ttl, actor_id, trace_id "
            "FROM agentguard_dedup WHERE key = ?",
            [key],
        )
        if not rows:
            return None
        return _row_to_record(rows[0])

    def mark_succeeded(self, key: str, result: Any) -> None:
        self._exec(
            "UPDATE agentguard_dedup SET status=?, result=?, updated_at=? WHERE key=?",
            [Status.SUCCEEDED.value, json.dumps(result, default=str), time.time(), key],
        )

    def mark_failed(self, key: str, error: str) -> None:
        self._exec("DELETE FROM agentguard_dedup WHERE key=?", [key])

    def get(self, key: str) -> Record | None:
        rows = self._exec(
            "SELECT key, status, result, error, created_at, updated_at, ttl, actor_id, trace_id "
            "FROM agentguard_dedup WHERE key=?",
            [key],
        )
        return _row_to_record(rows[0]) if rows else None


def _row_to_record(row: dict) -> Record:
    return Record(
        key=row["key"], status=Status(row["status"]),
        result=json.loads(row["result"]) if row.get("result") else None,
        error=row.get("error"),
        created_at=row["created_at"], updated_at=row["updated_at"],
        ttl=row.get("ttl"), actor_id=row.get("actor_id"), trace_id=row.get("trace_id"),
    )
