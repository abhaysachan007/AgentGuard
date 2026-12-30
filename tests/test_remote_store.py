"""RemoteStore against the real service, and against servers that misbehave.

The fail-safe rule is the point of this file: anything other than a well-formed
answer must raise StoreError, and the guarded function must not run.
"""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from agentguard.cloud.remote_store import RemoteStore
from agentguard.cloud.service import CloudService, make_server
from agentguard.errors import StoreError
from agentguard.guard import Guard
from agentguard.store import Status

API_KEY = "fleet-key"
OTHER_KEY = "other-key"


@pytest.fixture(scope="module")
def cloud():
    service = CloudService(rate_per_second=0.0)
    service.register_tenant("fleet", API_KEY)
    service.register_tenant("other", OTHER_KEY)
    httpd = make_server(service, port=0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_port}"
    httpd.shutdown()


@pytest.fixture
def store(cloud):
    return RemoteStore(cloud, API_KEY, timeout=10.0)


def test_store_protocol_round_trip(store):
    assert store.try_claim("k1", actor_id="agent-a", trace_id="t-1") is None
    pending = store.get("k1")
    assert pending is not None and pending.status == Status.IN_FLIGHT
    assert pending.actor_id == "agent-a" and pending.trace_id == "t-1"

    store.mark_succeeded("k1", {"booking": "AB123"})
    replay = store.try_claim("k1")
    assert replay is not None
    assert replay.status == Status.SUCCEEDED and replay.result == {"booking": "AB123"}
    assert store.get("missing-key") is None


def test_mark_failed_does_not_cache_the_failure(store):
    assert store.try_claim("k-fail") is None
    store.mark_failed("k-fail", "RuntimeError('boom')")
    assert store.get("k-fail") is None
    assert store.try_claim("k-fail") is None


def test_non_json_serialisable_result_matches_sqlite_behaviour(store):
    class _Opaque:
        def __repr__(self) -> str:
            return "<opaque>"

    assert store.try_claim("k-opaque") is None
    store.mark_succeeded("k-opaque", {"obj": _Opaque()})
    record = store.get("k-opaque")
    assert record is not None and record.result == {"obj": "<opaque>"}


def test_guard_with_remote_store_is_a_drop_in(cloud):
    guard = Guard(store=RemoteStore(cloud, API_KEY))
    calls: list[int] = []

    def book() -> dict[str, str]:
        calls.append(1)
        return {"ref": "PNR-1"}

    params = {"passenger": "pat", "flight": "AA100"}
    first = guard.run(
        action_type="book_flight", resource="amadeus", business_params=params, fn=book
    )
    second = guard.run(
        action_type="book_flight", resource="amadeus", business_params=params, fn=book
    )
    assert first == second == {"ref": "PNR-1"}
    assert len(calls) == 1, "the retry must replay, not execute again"


def test_concurrent_agents_execute_exactly_once(cloud):
    calls: list[str] = []
    lock = threading.Lock()
    results: list[object] = []
    params = {"invoice": "INV-9", "amount": 100}

    def agent(name: str) -> None:
        guard = Guard(store=RemoteStore(cloud, API_KEY), in_flight_wait_seconds=20.0)

        def charge() -> dict[str, str]:
            with lock:
                calls.append(name)
            return {"charge": "ch_1"}

        value = guard.run(
            action_type="charge_card", resource="stripe", business_params=params, fn=charge
        )
        with lock:
            results.append(value)

    threads = [threading.Thread(target=agent, args=(f"a{i}",)) for i in range(12)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    assert len(calls) == 1, f"expected one execution across the fleet, got {calls}"
    assert results == [{"charge": "ch_1"}] * 12


def test_each_tenant_sees_only_its_own_records(cloud):
    fleet = RemoteStore(cloud, API_KEY)
    other = RemoteStore(cloud, OTHER_KEY)
    assert fleet.try_claim("tenant-split") is None
    fleet.mark_succeeded("tenant-split", "fleet-result")
    assert other.get("tenant-split") is None
    assert other.try_claim("tenant-split") is None


def test_unreachable_service_fails_safe_without_executing():
    guard = Guard(store=RemoteStore("http://127.0.0.1:9", API_KEY, timeout=2.0))
    calls: list[int] = []

    with pytest.raises(StoreError, match="unreachable"):
        guard.run(
            action_type="charge_card",
            resource="stripe",
            business_params={"a": 1},
            fn=lambda: calls.append(1),
        )
    assert calls == [], "a store that cannot be reached must block execution"


def test_a_rejected_api_key_fails_safe_without_executing(cloud):
    guard = Guard(store=RemoteStore(cloud, "not-a-real-key"))
    calls: list[int] = []

    with pytest.raises(StoreError, match="HTTP 401"):
        guard.run(
            action_type="charge_card",
            resource="stripe",
            business_params={"a": 2},
            fn=lambda: calls.append(1),
        )
    assert calls == []


def test_rate_limited_claim_fails_safe_without_executing():
    service = CloudService(rate_per_second=1.0, burst=1.0, clock=lambda: 0.0)
    service.register_tenant("fleet", API_KEY)
    httpd = make_server(service, port=0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_port}"
    try:
        store = RemoteStore(base, API_KEY)
        assert store.try_claim("rl-1") is None
        calls: list[int] = []
        guard = Guard(store=RemoteStore(base, API_KEY))
        with pytest.raises(StoreError, match="HTTP 429"):
            guard.run(
                action_type="charge_card",
                resource="stripe",
                business_params={"a": 3},
                fn=lambda: calls.append(1),
            )
        assert calls == []
    finally:
        httpd.shutdown()


class _MisbehavingHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args: object) -> None:
        pass

    def _send(self, code: int, body: bytes) -> None:
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self) -> None:
        self.rfile.read(int(self.headers.get("Content-Length", "0") or 0))
        route = self.path.rsplit("/", 1)[-1]
        if route == "empty":
            return self._send(200, b"{}")
        if route == "garbage":
            return self._send(200, b"<html>not json at all</html>")
        if route == "list":
            return self._send(200, b"[1, 2, 3]")
        if route == "wrongtype":
            return self._send(200, json.dumps({"claimed": "yes"}).encode())
        if route == "badrecord":
            return self._send(
                200, json.dumps({"claimed": False, "record": {"status": "weird"}}).encode()
            )
        if route == "norecord":
            return self._send(200, json.dumps({"claimed": False, "record": None}).encode())
        if route == "notimestamps":
            return self._send(
                200,
                json.dumps({"claimed": False, "record": {"status": "in_flight"}}).encode(),
            )
        if route == "boom":
            return self._send(500, json.dumps({"error": "kaboom"}).encode())
        return self._send(404, b"{}")


@pytest.fixture(scope="module")
def misbehaving():
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _MisbehavingHandler)
    httpd.daemon_threads = True
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_port}"
    httpd.shutdown()


@pytest.mark.parametrize(
    "route",
    ["empty", "garbage", "list", "wrongtype", "badrecord", "norecord", "notimestamps", "boom"],
)
def test_a_malformed_answer_fails_safe_without_executing(misbehaving, route):
    """A 200 that isn't a well-formed claim answer must never let fn run."""
    calls: list[int] = []

    # The stub routes by suffix, so pin every endpoint onto the one under test.
    class _Pinned(RemoteStore):
        def _post(self, path: str, payload: dict[str, object]) -> dict[str, object]:
            return RemoteStore._post(self, f"/{route}", payload)

    guard = Guard(store=_Pinned(misbehaving, API_KEY))
    with pytest.raises(StoreError):
        guard.run(
            action_type="charge_card",
            resource="stripe",
            business_params={"route": route},
            fn=lambda: calls.append(1),
        )
    assert calls == [], f"{route}: a malformed answer must not permit execution"


def test_get_rejects_a_response_without_a_record_field(misbehaving):
    class _Pinned(RemoteStore):
        def _post(self, path: str, payload: dict[str, object]) -> dict[str, object]:
            return RemoteStore._post(self, "/empty", payload)

    with pytest.raises(StoreError, match="missing a 'record' field"):
        _Pinned(misbehaving, API_KEY).get("k")


def test_an_empty_api_key_is_a_config_error(cloud):
    with pytest.raises(ValueError, match="api_key must not be empty"):
        RemoteStore(cloud, "")


def test_redirects_are_refused_so_the_bearer_token_is_not_re_sent():
    class _Redirector(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt: str, *args: object) -> None:
            pass

        def do_POST(self) -> None:
            self.rfile.read(int(self.headers.get("Content-Length", "0") or 0))
            self.send_response(302)
            self.send_header("Location", "http://example.invalid/v1/claim")
            self.send_header("Content-Length", "0")
            self.end_headers()

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Redirector)
    httpd.daemon_threads = True
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        store = RemoteStore(f"http://127.0.0.1:{httpd.server_port}", API_KEY)
        with pytest.raises(StoreError):
            store.try_claim("k")
    finally:
        httpd.shutdown()
