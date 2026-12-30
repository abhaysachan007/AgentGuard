"""Cloud control plane: the Store Protocol over HTTP, one dedup store per fleet.

Runs on stdlib ``http.server`` and the existing ``SQLiteStore`` so it needs no
external services. Start it with::

    python -m agentguard.cloud.service --port 8900 --tenant acme:acme-key
"""
from __future__ import annotations

import argparse
import dataclasses
import hashlib
import hmac
import json
import re
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from agentguard.cloud.dashboard import render_dashboard
from agentguard.cloud.metering import (
    EXECUTED,
    FAILED,
    REPLAYED,
    InMemoryMetering,
    MeteringBackend,
)
from agentguard.store import Record, SQLiteStore, Status

MAX_BODY_BYTES = 1 << 20
MAX_DRAIN_BYTES = 8 << 20

# The tenant charset excludes the separator, so tenant+key namespacing is injective:
# ("a", "b|c") and ("a|b", "c") can never collide.
_TENANT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_KEY_SEPARATOR = "|"


def hash_api_key(api_key: str) -> str:
    """The only representation of an API key the service ever holds."""
    return hashlib.sha256(api_key.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Tenant:
    tenant_id: str
    api_key_hash: str
    admin: bool = False


class TenantRegistry:
    """Resolves a presented API key to a tenant; stores only the hash."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._tenants: dict[str, Tenant] = {}

    def add(self, tenant_id: str, api_key: str, *, admin: bool = False) -> Tenant:
        if not _TENANT_ID_RE.match(tenant_id):
            raise ValueError(f"tenant id must match {_TENANT_ID_RE.pattern}: {tenant_id!r}")
        if not api_key:
            raise ValueError("api key must not be empty")
        tenant = Tenant(tenant_id=tenant_id, api_key_hash=hash_api_key(api_key), admin=admin)
        with self._lock:
            self._tenants[tenant_id] = tenant
        return tenant

    def tenants(self) -> tuple[Tenant, ...]:
        with self._lock:
            return tuple(self._tenants.values())

    def authenticate(self, presented: str) -> Tenant | None:
        """Compares against every registered hash with no early exit."""
        digest = hash_api_key(presented)
        found: Tenant | None = None
        for tenant in self.tenants():
            if hmac.compare_digest(digest, tenant.api_key_hash):
                found = tenant
        return found


class RateLimiter:
    """Per-tenant token bucket. A non-positive rate means unlimited."""

    def __init__(
        self,
        rate_per_second: float,
        burst: float,
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.rate_per_second = rate_per_second
        self.burst = burst
        self._clock = clock
        self._lock = threading.Lock()
        self._buckets: dict[str, tuple[float, float]] = {}

    def allow(self, tenant_id: str) -> bool:
        if self.rate_per_second <= 0:
            return True
        now = self._clock()
        with self._lock:
            tokens, last = self._buckets.get(tenant_id, (self.burst, now))
            tokens = min(self.burst, tokens + (now - last) * self.rate_per_second)
            if tokens < 1.0:
                self._buckets[tenant_id] = (tokens, now)
                return False
            self._buckets[tenant_id] = (tokens - 1.0, now)
            return True


class CloudService:
    """Multi-tenant dedup store. Every record is scoped to the authenticated tenant."""

    def __init__(
        self,
        *,
        store: SQLiteStore | None = None,
        metering: MeteringBackend | None = None,
        rate_per_second: float = 200.0,
        burst: float = 400.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.store = store if store is not None else SQLiteStore()
        self.metering: MeteringBackend = metering if metering is not None else InMemoryMetering()
        self.registry = TenantRegistry()
        self.limiter = RateLimiter(rate_per_second, burst, clock=clock)

    def register_tenant(self, tenant_id: str, api_key: str, *, admin: bool = False) -> Tenant:
        return self.registry.add(tenant_id, api_key, admin=admin)

    @staticmethod
    def _scoped(tenant_id: str, key: str) -> str:
        return f"{tenant_id}{_KEY_SEPARATOR}{key}"

    def try_claim(
        self,
        tenant_id: str,
        key: str,
        *,
        actor_id: str = "",
        trace_id: str = "",
        ttl: float | None = None,
    ) -> Record | None:
        existing = self.store.try_claim(
            self._scoped(tenant_id, key), actor_id=actor_id, trace_id=trace_id, ttl=ttl
        )
        if existing is None:
            self._meter(tenant_id, EXECUTED)
            return None
        if existing.status == Status.SUCCEEDED:
            self._meter(tenant_id, REPLAYED)
        return dataclasses.replace(existing, key=key)

    def mark_succeeded(self, tenant_id: str, key: str, result: Any) -> None:
        self.store.mark_succeeded(self._scoped(tenant_id, key), result)

    def mark_failed(self, tenant_id: str, key: str, error: str) -> None:
        self.store.mark_failed(self._scoped(tenant_id, key), error)
        self._meter(tenant_id, FAILED)

    def get(self, tenant_id: str, key: str) -> Record | None:
        record = self.store.get(self._scoped(tenant_id, key))
        return dataclasses.replace(record, key=key) if record is not None else None

    def _meter(self, tenant_id: str, event: str) -> None:
        # A broken usage counter must never turn a completed store op into a 500.
        try:
            self.metering.record(tenant_id, event)
        except Exception:  # noqa: S110, BLE001 — a broken meter must not fail a store op
            pass


def record_to_json(record: Record) -> dict[str, Any]:
    return {
        "key": record.key,
        "status": record.status.value,
        "result": record.result,
        "error": record.error,
        "created_at": record.created_at,
        "updated_at": record.updated_at,
        "ttl": record.ttl,
        "actor_id": record.actor_id,
        "trace_id": record.trace_id,
    }


class _BadRequest(Exception):
    """Client sent something the service will not act on."""


def _require_str(body: Mapping[str, Any], field: str) -> str:
    value = body.get(field)
    if not isinstance(value, str) or not value:
        raise _BadRequest(f"{field} must be a non-empty string")
    return value


def _optional_str(body: Mapping[str, Any], field: str) -> str:
    value = body.get(field, "")
    if not isinstance(value, str):
        raise _BadRequest(f"{field} must be a string")
    return value


def _optional_float(body: Mapping[str, Any], field: str) -> float | None:
    value = body.get(field)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _BadRequest(f"{field} must be a number")
    return float(value)


def handler_factory(service: CloudService) -> type[BaseHTTPRequestHandler]:
    class _Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "AgentGuardCloud/0.8"

        def log_message(self, fmt: str, *args: Any) -> None:
            # Silence by default: the access log would otherwise carry request
            # bodies and Authorization headers into operator logs.
            pass

        def _send(self, code: int, body: bytes, content_type: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _json(self, code: int, payload: Mapping[str, Any]) -> None:
            self._send(code, json.dumps(payload).encode("utf-8"), "application/json")

        def _authenticate(self) -> Tenant | None:
            header = self.headers.get("Authorization", "")
            scheme, _, presented = header.partition(" ")
            if scheme.lower() != "bearer" or not presented:
                return None
            return service.registry.authenticate(presented.strip())

        def _read_body(self) -> dict[str, Any]:
            raw_length = self.headers.get("Content-Length", "0") or "0"
            try:
                length = int(raw_length)
            except ValueError as exc:
                raise _BadRequest("Content-Length must be an integer") from exc
            if length < 0:
                raise _BadRequest("Content-Length must not be negative")
            if length > MAX_BODY_BYTES:
                # Closing with the client's bytes still unread makes the OS reset
                # the connection, which discards the 400 the client needs to see.
                self._drain(min(length, MAX_DRAIN_BYTES))
                raise _BadRequest("request body too large")
            raw = self.rfile.read(length) if length else b""
            if not raw:
                return {}
            try:
                parsed = json.loads(raw)
            except ValueError as exc:
                raise _BadRequest("body must be JSON") from exc
            if not isinstance(parsed, dict):
                raise _BadRequest("body must be a JSON object")
            return parsed

        def _drain(self, remaining: int) -> None:
            while remaining > 0:
                chunk = self.rfile.read(min(65536, remaining))
                if not chunk:
                    return
                remaining -= len(chunk)

        def do_POST(self) -> None:
            try:
                self._post()
            except _BadRequest as exc:
                self._json(400, {"error": str(exc)})
            except Exception:  # noqa: BLE001 — never answer 200 after an internal fault
                self._json(500, {"error": "internal error"})

        def do_GET(self) -> None:
            try:
                self._get()
            except Exception:  # noqa: BLE001
                self._send(500, b"internal error", "text/plain; charset=utf-8")

        def _post(self) -> None:
            tenant = self._authenticate()
            if tenant is None:
                self._read_body()
                self._json(401, {"error": "unauthorized"})
                return
            # Admission control only. A 429 on mark_succeeded would leave the
            # action executed but unrecorded; on mark_failed it would strand
            # the key IN_FLIGHT.
            if self.path in ("/v1/claim", "/v1/get") and not service.limiter.allow(tenant.tenant_id):
                self._read_body()
                self._json(429, {"error": "rate limit exceeded"})
                return

            body = self._read_body()
            tid = tenant.tenant_id

            if self.path == "/v1/claim":
                key = _require_str(body, "key")
                existing = service.try_claim(
                    tid,
                    key,
                    actor_id=_optional_str(body, "actor_id"),
                    trace_id=_optional_str(body, "trace_id"),
                    ttl=_optional_float(body, "ttl"),
                )
                if existing is None:
                    self._json(200, {"claimed": True, "record": None})
                else:
                    self._json(200, {"claimed": False, "record": record_to_json(existing)})
                return

            if self.path == "/v1/succeeded":
                key = _require_str(body, "key")
                raw_result = body.get("result_json")
                if not isinstance(raw_result, str):
                    raise _BadRequest("result_json must be a JSON-encoded string")
                try:
                    result = json.loads(raw_result)
                except ValueError as exc:
                    raise _BadRequest("result_json must be valid JSON") from exc
                service.mark_succeeded(tid, key, result)
                self._json(200, {"ok": True})
                return

            if self.path == "/v1/failed":
                key = _require_str(body, "key")
                service.mark_failed(tid, key, _optional_str(body, "error"))
                self._json(200, {"ok": True})
                return

            if self.path == "/v1/get":
                key = _require_str(body, "key")
                record = service.get(tid, key)
                self._json(
                    200, {"record": record_to_json(record) if record is not None else None}
                )
                return

            self._json(404, {"error": "unknown endpoint"})

        def _get(self) -> None:
            if self.path == "/healthz":
                self._send(200, b"ok", "text/plain; charset=utf-8")
                return
            if self.path not in ("/", "/dashboard"):
                self._send(404, b"not found", "text/plain; charset=utf-8")
                return
            tenant = self._authenticate()
            if tenant is None:
                self._send(401, b"unauthorized", "text/plain; charset=utf-8")
                return
            if tenant.admin:
                rows = dict(service.metering.totals())
            else:
                rows = {tenant.tenant_id: dict(service.metering.tenant_totals(tenant.tenant_id))}
            html = render_dashboard(rows, viewer=tenant.tenant_id, admin=tenant.admin)
            self._send(200, html.encode("utf-8"), "text/html; charset=utf-8")

    return _Handler


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    # The stdlib default backlog of 5 drops connections under the fleet-wide
    # concurrency this service exists to absorb.
    request_queue_size = 128
    allow_reuse_address = True


def make_server(service: CloudService, *, host: str = "127.0.0.1", port: int = 0) -> _Server:
    """Bound but not serving; call serve_forever on a thread (port 0 = ephemeral)."""
    return _Server((host, port), handler_factory(service))


def serve(service: CloudService, *, host: str = "127.0.0.1", port: int = 8900) -> None:
    httpd = make_server(service, host=host, port=port)
    print(f"AgentGuard Cloud on http://{host}:{httpd.server_port}")
    httpd.serve_forever()


def main() -> None:
    parser = argparse.ArgumentParser(description="AgentGuard Cloud control plane")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8900)
    parser.add_argument("--db", default="agentguard-cloud.db")
    parser.add_argument("--rate-per-second", type=float, default=200.0)
    parser.add_argument("--burst", type=float, default=400.0)
    parser.add_argument(
        "--tenant",
        action="append",
        default=[],
        metavar="TENANT_ID:API_KEY[:admin]",
        help="Register a tenant. Repeatable.",
    )
    args = parser.parse_args()

    service = CloudService(
        store=SQLiteStore(args.db),
        rate_per_second=args.rate_per_second,
        burst=args.burst,
    )
    for spec in args.tenant:
        parts = spec.split(":")
        if len(parts) not in (2, 3):
            raise SystemExit(f"--tenant must be TENANT_ID:API_KEY[:admin], got {spec!r}")
        service.register_tenant(parts[0], parts[1], admin=len(parts) == 3 and parts[2] == "admin")
    if not service.registry.tenants():
        raise SystemExit("no tenants registered; pass at least one --tenant")
    serve(service, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
