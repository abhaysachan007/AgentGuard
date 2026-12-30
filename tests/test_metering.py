"""Usage counting: counts, isolation, and that a broken meter never blocks a claim."""
from __future__ import annotations

import threading

import pytest

from agentguard.cloud.metering import (
    EVENTS,
    EXECUTED,
    FAILED,
    REPLAYED,
    InMemoryMetering,
    MeteringBackend,
    NullMetering,
)
from agentguard.cloud.service import CloudService


def test_counts_start_at_zero_and_accumulate():
    meter = InMemoryMetering()
    assert meter.tenant_totals("acme") == dict.fromkeys(EVENTS, 0)
    meter.record("acme", EXECUTED)
    meter.record("acme", EXECUTED, 4)
    meter.record("acme", REPLAYED)
    assert meter.tenant_totals("acme") == {EXECUTED: 5, REPLAYED: 1, FAILED: 0}


def test_tenants_are_counted_separately():
    meter = InMemoryMetering()
    meter.record("acme", EXECUTED)
    meter.record("globex", FAILED, 3)
    assert meter.totals() == {
        "acme": {EXECUTED: 1, REPLAYED: 0, FAILED: 0},
        "globex": {EXECUTED: 0, REPLAYED: 0, FAILED: 3},
    }


def test_an_unknown_event_is_rejected():
    meter = InMemoryMetering()
    with pytest.raises(ValueError, match="unknown metering event"):
        meter.record("acme", "invoiced")


def test_totals_are_snapshots_not_live_views():
    meter = InMemoryMetering()
    meter.record("acme", EXECUTED)
    snapshot = meter.totals()
    meter.record("acme", EXECUTED)
    assert snapshot["acme"][EXECUTED] == 1


def test_concurrent_records_do_not_lose_counts():
    meter = InMemoryMetering()

    def bump() -> None:
        for _ in range(200):
            meter.record("acme", EXECUTED)

    threads = [threading.Thread(target=bump) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert meter.tenant_totals("acme")[EXECUTED] == 1600


def test_reset_clears_every_tenant():
    meter = InMemoryMetering()
    meter.record("acme", EXECUTED)
    meter.reset()
    assert meter.totals() == {}


def test_null_backend_drops_everything():
    meter = NullMetering()
    meter.record("acme", EXECUTED)
    assert meter.totals() == {}
    assert meter.tenant_totals("acme") == dict.fromkeys(EVENTS, 0)


@pytest.mark.parametrize("backend", [InMemoryMetering(), NullMetering()])
def test_both_backends_satisfy_the_protocol(backend):
    checked: MeteringBackend = backend
    checked.record("acme", EXECUTED)
    assert set(checked.tenant_totals("acme")) >= set(EVENTS)


def test_service_meters_executed_replayed_and_failed():
    meter = InMemoryMetering()
    service = CloudService(metering=meter, rate_per_second=0.0)
    assert service.try_claim("acme", "k") is None
    service.mark_succeeded("acme", "k", 1)
    assert service.try_claim("acme", "k") is not None
    service.mark_failed("acme", "k", "boom")
    assert meter.tenant_totals("acme") == {EXECUTED: 1, REPLAYED: 1, FAILED: 1}


def test_an_in_flight_replay_is_not_counted_as_a_billable_replay():
    meter = InMemoryMetering()
    service = CloudService(metering=meter, rate_per_second=0.0)
    service.try_claim("acme", "k")
    service.try_claim("acme", "k")
    assert meter.tenant_totals("acme") == {EXECUTED: 1, REPLAYED: 0, FAILED: 0}


def test_a_broken_meter_never_fails_the_store_operation():
    class _Broken:
        def record(self, tenant_id: str, event: str, count: int = 1) -> None:
            raise RuntimeError("billing provider down")

        def tenant_totals(self, tenant_id: str) -> dict[str, int]:
            return {}

        def totals(self) -> dict[str, dict[str, int]]:
            return {}

    service = CloudService(metering=_Broken(), rate_per_second=0.0)
    assert service.try_claim("acme", "k") is None
    service.mark_succeeded("acme", "k", 1)
    assert service.get("acme", "k") is not None
