"""Proxy mode: a retry replays, a distinct client key passes through."""
from __future__ import annotations

import json
import threading
import urllib.request
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from agentguard import Guard
from agentguard.proxy import _handler_factory
from agentguard.stores.memory import MemoryStore


@pytest.fixture()
def upstream() -> Iterator[tuple[str, list[str | None]]]:
    seen: list[str | None] = []

    class Upstream(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            self.rfile.read(int(self.headers.get("Content-Length", "0") or 0))
            seen.append(self.headers.get("Idempotency-Key"))
            payload = json.dumps({"charge": len(seen)}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, fmt: str, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Upstream)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}", seen
    finally:
        server.shutdown()


@pytest.fixture()
def proxy(upstream: tuple[str, list[str | None]]) -> Iterator[tuple[str, list[str | None]]]:
    target, seen = upstream
    handler = _handler_factory(target, Guard(store=MemoryStore()))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}", seen
    finally:
        server.shutdown()


def _post(base: str, idempotency_key: str) -> dict[str, object]:
    request = urllib.request.Request(
        f"{base}/v1/charges",
        data=b'{"amount":1000}',
        headers={"Content-Type": "application/json", "Idempotency-Key": idempotency_key},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.loads(response.read())


def test_a_retry_with_the_same_key_replays_without_touching_upstream(proxy) -> None:
    base, seen = proxy
    first = _post(base, "key-AAA")
    second = _post(base, "key-AAA")
    assert first == second
    assert len(seen) == 1, "the retry reached upstream a second time"


def test_two_different_client_keys_are_two_operations(proxy) -> None:
    """The canonicalizer dropped `_client_key`, so these collapsed — a false block."""
    base, seen = proxy
    first = _post(base, "key-AAA")
    second = _post(base, "key-BBB")
    assert first != second, "a distinct client key was served the first result"
    assert len(seen) == 2


def test_the_client_key_is_forwarded_so_upstream_dedup_also_applies(proxy) -> None:
    base, seen = proxy
    _post(base, "key-AAA")
    assert seen == ["key-AAA"], "Idempotency-Key was not forwarded upstream"
