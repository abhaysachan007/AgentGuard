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


def test_proxy_refuses_to_follow_an_upstream_redirect() -> None:
    """A malicious upstream must not steer the proxy to a third host (SSRF).

    urllib follows 3xx by default; the proxy pins itself to the configured
    upstream the way RemoteStore does, so a redirect is relayed to the caller
    rather than chased into the internal network.
    """
    import urllib.error
    import urllib.request

    internal_hits: list[str] = []

    class Internal(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            internal_hits.append(self.path)
            payload = b"SECRET"
            self.send_response(200)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, fmt: str, *args: object) -> None:
            pass

    internal = ThreadingHTTPServer(("127.0.0.1", 0), Internal)
    threading.Thread(target=internal.serve_forever, daemon=True).start()
    internal_url = f"http://127.0.0.1:{internal.server_address[1]}"

    class Redirector(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(302)
            self.send_header("Location", internal_url + "/secret")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, fmt: str, *args: object) -> None:
            pass

    evil_upstream = ThreadingHTTPServer(("127.0.0.1", 0), Redirector)
    threading.Thread(target=evil_upstream.serve_forever, daemon=True).start()
    evil_url = f"http://127.0.0.1:{evil_upstream.server_address[1]}"

    evil_proxy = ThreadingHTTPServer(
        ("127.0.0.1", 0), _handler_factory(evil_url, Guard(store=MemoryStore()))
    )
    threading.Thread(target=evil_proxy.serve_forever, daemon=True).start()
    evil_proxy_url = f"http://127.0.0.1:{evil_proxy.server_address[1]}"

    no_follow = urllib.request.build_opener(
        type("_NR", (urllib.request.HTTPRedirectHandler,),
             {"redirect_request": lambda *a, **k: None})
    )
    try:
        try:
            resp = no_follow.open(evil_proxy_url + "/x", timeout=10)
            status, body = resp.status, resp.read().decode()
        except urllib.error.HTTPError as exc:
            status, body = exc.code, exc.read().decode(errors="replace")
        assert internal_hits == [], "SSRF: the proxy reached the internal host"
        assert "SECRET" not in body
        assert status == 302, "the redirect should be relayed to the caller, not chased"
    finally:
        internal.shutdown()
        evil_upstream.shutdown()
        evil_proxy.shutdown()
