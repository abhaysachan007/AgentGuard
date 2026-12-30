"""Drive the real cloud control plane over HTTP on an ephemeral port."""
from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from typing import Any

import pytest

from agentguard.cloud.metering import EXECUTED, FAILED, REPLAYED, InMemoryMetering
from agentguard.cloud.service import (
    CloudService,
    RateLimiter,
    TenantRegistry,
    hash_api_key,
    make_server,
)
from agentguard.store import Record, Status

ACME_KEY = "acme-secret-key"
GLOBEX_KEY = "globex-secret-key"
ADMIN_KEY = "ops-admin-key"


def _post(base: str, path: str, payload: Any, api_key: str | None = None) -> tuple[int, Any]:
    body = json.dumps(payload).encode() if not isinstance(payload, bytes) else payload
    request = urllib.request.Request(base + path, data=body, method="POST")
    request.add_header("Content-Type", "application/json")
    if api_key is not None:
        request.add_header("Authorization", f"Bearer {api_key}")
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return int(response.status), json.loads(response.read())
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        try:
            return int(exc.code), json.loads(raw)
        except ValueError:
            return int(exc.code), {"raw": raw.decode("utf-8", errors="replace")}


def _get(base: str, path: str, api_key: str | None = None) -> tuple[int, str]:
    request = urllib.request.Request(base + path, method="GET")
    if api_key is not None:
        request.add_header("Authorization", f"Bearer {api_key}")
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return int(response.status), response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        return int(exc.code), exc.read().decode("utf-8", errors="replace")


def _run_server(service: CloudService) -> tuple[str, Any]:
    httpd = make_server(service, port=0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{httpd.server_port}", httpd


@pytest.fixture(scope="module")
def cloud():
    metering = InMemoryMetering()
    # Unlimited rate: Guard's in-flight polling would otherwise trip the limiter.
    service = CloudService(metering=metering, rate_per_second=0.0)
    service.register_tenant("acme", ACME_KEY)
    service.register_tenant("globex", GLOBEX_KEY)
    service.register_tenant("ops", ADMIN_KEY, admin=True)
    base, httpd = _run_server(service)
    yield base, service
    httpd.shutdown()


def test_claim_then_replay(cloud):
    base, _ = cloud
    code, body = _post(base, "/v1/claim", {"key": "k-replay"}, ACME_KEY)
    assert (code, body["claimed"], body["record"]) == (200, True, None)

    code, body = _post(
        base, "/v1/succeeded", {"key": "k-replay", "result_json": json.dumps({"id": 7})}, ACME_KEY
    )
    assert code == 200

    code, body = _post(base, "/v1/claim", {"key": "k-replay"}, ACME_KEY)
    assert code == 200
    assert body["claimed"] is False
    assert body["record"]["status"] == Status.SUCCEEDED.value
    assert body["record"]["result"] == {"id": 7}
    assert body["record"]["key"] == "k-replay", "the tenant namespace must not leak back out"


def test_mark_failed_deletes_so_a_retry_can_proceed(cloud):
    base, _ = cloud
    assert _post(base, "/v1/claim", {"key": "k-fail"}, ACME_KEY)[1]["claimed"] is True
    assert _post(base, "/v1/failed", {"key": "k-fail", "error": "boom"}, ACME_KEY)[0] == 200
    assert _post(base, "/v1/get", {"key": "k-fail"}, ACME_KEY)[1]["record"] is None
    assert _post(base, "/v1/claim", {"key": "k-fail"}, ACME_KEY)[1]["claimed"] is True


def test_concurrent_identical_claims_yield_exactly_one_winner(cloud):
    base, _ = cloud
    wins: list[bool] = []
    lock = threading.Lock()

    def claim() -> None:
        _, body = _post(base, "/v1/claim", {"key": "k-race"}, ACME_KEY)
        with lock:
            wins.append(bool(body["claimed"]))

    threads = [threading.Thread(target=claim) for _ in range(24)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert len(wins) == 24
    assert sum(wins) == 1, f"expected exactly one claim to win, got {sum(wins)}"


def test_tenant_a_can_never_read_tenant_b_record(cloud):
    base, _ = cloud
    _post(base, "/v1/claim", {"key": "shared-key"}, ACME_KEY)
    _post(
        base,
        "/v1/succeeded",
        {"key": "shared-key", "result_json": json.dumps("acme-only")},
        ACME_KEY,
    )

    assert _post(base, "/v1/get", {"key": "shared-key"}, GLOBEX_KEY)[1]["record"] is None
    # Same key, other tenant: an independent claim, not a replay of acme's.
    code, body = _post(base, "/v1/claim", {"key": "shared-key"}, GLOBEX_KEY)
    assert (code, body["claimed"]) == (200, True)
    assert _post(base, "/v1/get", {"key": "shared-key"}, ACME_KEY)[1]["record"]["result"] == (
        "acme-only"
    )


def test_tenant_namespace_cannot_be_forged_by_a_crafted_key(cloud):
    base, _ = cloud
    _post(base, "/v1/claim", {"key": "x"}, GLOBEX_KEY)
    _post(base, "/v1/succeeded", {"key": "x", "result_json": json.dumps("globex")}, GLOBEX_KEY)
    # acme asking for "globex|x" must land in acme's own namespace, not globex's.
    assert _post(base, "/v1/get", {"key": "globex|x"}, ACME_KEY)[1]["record"] is None


@pytest.mark.parametrize("api_key", [None, "", "wrong-key", ACME_KEY + "x", ACME_KEY[:-1]])
def test_bad_or_missing_api_key_is_rejected(cloud, api_key):
    base, _ = cloud
    code, body = _post(base, "/v1/claim", {"key": "k-auth"}, api_key)
    assert code == 401
    assert body == {"error": "unauthorized"}


def test_a_401_never_echoes_the_presented_key(cloud):
    base, _ = cloud
    code, body = _post(base, "/v1/claim", {"key": "k"}, "super-secret-wrong")
    assert code == 401
    assert "super-secret-wrong" not in json.dumps(body)


def test_malformed_requests_are_rejected_not_claimed(cloud):
    base, _ = cloud
    assert _post(base, "/v1/claim", b"not json", ACME_KEY)[0] == 400
    assert _post(base, "/v1/claim", [1, 2, 3], ACME_KEY)[0] == 400
    assert _post(base, "/v1/claim", {}, ACME_KEY)[0] == 400
    assert _post(base, "/v1/claim", {"key": 5}, ACME_KEY)[0] == 400
    assert _post(base, "/v1/claim", {"key": "k", "ttl": "soon"}, ACME_KEY)[0] == 400
    assert _post(base, "/v1/succeeded", {"key": "k"}, ACME_KEY)[0] == 400
    assert _post(base, "/v1/nope", {"key": "k"}, ACME_KEY)[0] == 404


def test_oversized_body_is_refused(cloud):
    base, _ = cloud
    code, _body = _post(base, "/v1/claim", b"x" * (1 << 21), ACME_KEY)
    assert code == 400


def test_healthz_needs_no_key(cloud):
    base, _ = cloud
    assert _get(base, "/healthz") == (200, "ok")


def test_rate_limiting_triggers_on_admission_and_spares_writes():
    now = [1000.0]
    service = CloudService(rate_per_second=1.0, burst=2.0, clock=lambda: now[0])
    service.register_tenant("acme", ACME_KEY)
    service.register_tenant("globex", GLOBEX_KEY)
    base, httpd = _run_server(service)
    try:
        assert _post(base, "/v1/claim", {"key": "r1"}, ACME_KEY)[0] == 200
        assert _post(base, "/v1/claim", {"key": "r2"}, ACME_KEY)[0] == 200
        code, body = _post(base, "/v1/claim", {"key": "r3"}, ACME_KEY)
        assert code == 429 and body == {"error": "rate limit exceeded"}
        assert _post(base, "/v1/get", {"key": "r1"}, ACME_KEY)[0] == 429

        # A 429 on a write would strand the key, so writes are never limited.
        assert _post(
            base, "/v1/succeeded", {"key": "r1", "result_json": "1"}, ACME_KEY
        )[0] == 200
        assert _post(base, "/v1/failed", {"key": "r2", "error": "e"}, ACME_KEY)[0] == 200

        # Buckets are per tenant.
        assert _post(base, "/v1/claim", {"key": "r4"}, GLOBEX_KEY)[0] == 200

        now[0] += 5.0
        assert _post(base, "/v1/claim", {"key": "r5"}, ACME_KEY)[0] == 200
    finally:
        httpd.shutdown()


def test_internal_store_failure_is_a_500_never_a_200():
    class _BrokenStore:
        def try_claim(self, key, *, actor_id="", trace_id="", ttl=None):
            raise OSError("disk gone")

        def mark_succeeded(self, key, result): raise OSError("disk gone")

        def mark_failed(self, key, error): raise OSError("disk gone")

        def get(self, key): raise OSError("disk gone")

    service = CloudService(store=_BrokenStore(), rate_per_second=0.0)
    service.register_tenant("acme", ACME_KEY)
    base, httpd = _run_server(service)
    try:
        code, body = _post(base, "/v1/claim", {"key": "k"}, ACME_KEY)
        assert code == 500
        assert body == {"error": "internal error"}
        assert "disk gone" not in json.dumps(body)
    finally:
        httpd.shutdown()


def test_dashboard_requires_auth_and_shows_only_your_own_tenant(cloud):
    base, _ = cloud
    assert _get(base, "/dashboard")[0] == 401
    assert _get(base, "/dashboard", "wrong")[0] == 401

    code, html_body = _get(base, "/dashboard", ACME_KEY)
    assert code == 200
    assert "acme" in html_body
    assert "globex" not in html_body, "a tenant dashboard must not name another tenant"

    code, html_body = _get(base, "/dashboard", ADMIN_KEY)
    assert code == 200
    assert "acme" in html_body and "globex" in html_body


def test_dashboard_counts_follow_store_activity(cloud):
    base, service = cloud
    before = dict(service.metering.tenant_totals("acme"))
    _post(base, "/v1/claim", {"key": "k-count"}, ACME_KEY)
    _post(base, "/v1/succeeded", {"key": "k-count", "result_json": "1"}, ACME_KEY)
    _post(base, "/v1/claim", {"key": "k-count"}, ACME_KEY)
    _post(base, "/v1/failed", {"key": "k-count", "error": "x"}, ACME_KEY)
    after = dict(service.metering.tenant_totals("acme"))
    assert after[EXECUTED] == before[EXECUTED] + 1
    assert after[REPLAYED] == before[REPLAYED] + 1
    assert after[FAILED] == before[FAILED] + 1


def test_dashboard_escapes_tenant_ids():
    from agentguard.cloud.dashboard import render_dashboard

    html_body = render_dashboard({"a-b": {EXECUTED: 1}}, viewer="<script>x</script>", admin=False)
    assert "<script>" not in html_body
    assert "&lt;script&gt;" in html_body


def test_registry_stores_only_hashes_and_validates_tenant_ids():
    registry = TenantRegistry()
    registry.add("acme", ACME_KEY)
    assert registry.tenants()[0].api_key_hash == hash_api_key(ACME_KEY)
    assert ACME_KEY not in repr(registry.tenants())
    assert registry.authenticate(ACME_KEY) is not None
    assert registry.authenticate("nope") is None
    for bad in ("", "has space", "has|pipe", "a" * 65, "tenant:colon"):
        with pytest.raises(ValueError, match="tenant id must match"):
            registry.add(bad, "k")
    with pytest.raises(ValueError, match="api key must not be empty"):
        registry.add("ok", "")


def test_rate_limiter_refills_against_an_injected_clock():
    now = [0.0]
    limiter = RateLimiter(2.0, 2.0, clock=lambda: now[0])
    assert limiter.allow("t") and limiter.allow("t")
    assert not limiter.allow("t")
    now[0] += 0.5
    assert limiter.allow("t")
    assert not limiter.allow("t")
    assert RateLimiter(0.0, 0.0).allow("t"), "a non-positive rate means unlimited"


def test_service_methods_round_trip_without_http():
    service = CloudService(rate_per_second=0.0)
    assert service.try_claim("acme", "k") is None
    service.mark_succeeded("acme", "k", {"ok": 1})
    record = service.get("acme", "k")
    assert isinstance(record, Record)
    assert record.key == "k" and record.result == {"ok": 1}
    assert service.get("globex", "k") is None
