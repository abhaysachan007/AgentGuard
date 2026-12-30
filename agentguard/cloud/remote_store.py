"""Store Protocol client for AgentGuard Cloud. Fails safe: unreachable means raise."""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from http.client import HTTPException, HTTPMessage
from typing import IO, Any

from agentguard.errors import StoreError
from agentguard.store import Record, Status


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Refuses redirects so the Authorization header is never re-sent elsewhere."""

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: IO[bytes],
        code: int,
        msg: str,
        headers: HTTPMessage,
        newurl: str,
    ) -> urllib.request.Request | None:
        return None


class RemoteStore:
    """Drop-in Store backed by the cloud service; raises StoreError, never fails open."""

    def __init__(self, base_url: str, api_key: str, *, timeout: float = 10.0) -> None:
        if not api_key:
            raise ValueError("api_key must not be empty")
        self.base_url = base_url.rstrip("/")
        self._api_key = api_key
        self.timeout = timeout
        self._opener = urllib.request.build_opener(_NoRedirect)

    def try_claim(
        self,
        key: str,
        *,
        actor_id: str = "",
        trace_id: str = "",
        ttl: float | None = None,
    ) -> Record | None:
        body = self._post(
            "/v1/claim",
            {"key": key, "actor_id": actor_id, "trace_id": trace_id, "ttl": ttl},
        )
        claimed = body.get("claimed")
        if not isinstance(claimed, bool):
            raise StoreError("cloud claim response missing a boolean 'claimed' field")
        if claimed:
            return None
        return self._parse_record(body.get("record"), key)

    def mark_succeeded(self, key: str, result: Any) -> None:
        self._post(
            "/v1/succeeded",
            {"key": key, "result_json": json.dumps(result, default=str)},
        )

    def mark_failed(self, key: str, error: str) -> None:
        self._post("/v1/failed", {"key": key, "error": error})

    def get(self, key: str) -> Record | None:
        body = self._post("/v1/get", {"key": key})
        if "record" not in body:
            raise StoreError("cloud get response missing a 'record' field")
        raw = body["record"]
        if raw is None:
            return None
        return self._parse_record(raw, key)

    def _post(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        blob = json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(self.base_url + path, data=blob, method="POST")
        request.add_header("Content-Type", "application/json")
        request.add_header("Authorization", f"Bearer {self._api_key}")
        try:
            with self._opener.open(request, timeout=self.timeout) as response:
                status = int(response.status)
                raw = response.read()
        except urllib.error.HTTPError as exc:
            # HTTPError subclasses OSError, so it must be caught first: a 401 or
            # 429 is a reachable service refusing us, not an unreachable one.
            raise StoreError(f"agentguard cloud returned HTTP {exc.code} for {path}") from exc
        except (OSError, HTTPException) as exc:
            raise StoreError(f"agentguard cloud unreachable at {self.base_url}: {exc!r}") from exc
        if status != 200:
            raise StoreError(f"agentguard cloud returned HTTP {status} for {path}")
        try:
            parsed = json.loads(raw)
        except ValueError as exc:
            raise StoreError(f"agentguard cloud returned non-JSON for {path}") from exc
        if not isinstance(parsed, dict):
            raise StoreError(f"agentguard cloud returned a non-object body for {path}")
        return parsed

    @staticmethod
    def _parse_record(raw: Any, key: str) -> Record:
        if not isinstance(raw, dict):
            raise StoreError("cloud response did not carry a record object")
        status = raw.get("status")
        if not isinstance(status, str):
            raise StoreError("cloud record has no status")
        try:
            parsed_status = Status(status)
        except ValueError as exc:
            raise StoreError(f"cloud record has unknown status {status!r}") from exc
        created_at = raw.get("created_at")
        updated_at = raw.get("updated_at")
        if not isinstance(created_at, (int, float)) or not isinstance(updated_at, (int, float)):
            raise StoreError("cloud record is missing timestamps")
        ttl = raw.get("ttl")
        if ttl is not None and not isinstance(ttl, (int, float)):
            raise StoreError("cloud record has a non-numeric ttl")
        error = raw.get("error")
        if error is not None and not isinstance(error, str):
            raise StoreError("cloud record has a non-string error")
        return Record(
            key=key,
            status=parsed_status,
            result=raw.get("result"),
            error=error,
            created_at=float(created_at),
            updated_at=float(updated_at),
            ttl=float(ttl) if ttl is not None else None,
            actor_id=raw.get("actor_id") if isinstance(raw.get("actor_id"), str) else None,
            trace_id=raw.get("trace_id") if isinstance(raw.get("trace_id"), str) else None,
        )
