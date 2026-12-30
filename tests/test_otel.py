"""OTel tracer is a no-op without the opentelemetry package."""
from __future__ import annotations

from agentguard import Guard
from agentguard.otel import get_tracer, is_available, otel_audit_hook
from agentguard.stores.memory import MemoryStore


def test_noop_tracer_does_not_raise():
    tr = get_tracer()
    with tr.start_as_current_span("x") as span:
        span.set_attribute("k", "v")
        span.set_status("ok")


def test_otel_hook_wires_without_otel_installed():
    hook = otel_audit_hook()
    guard = Guard(store=MemoryStore(), audit_hook=hook)
    guard.run(action_type="book_flight", resource="x",
              business_params={"passenger": "Ada", "from": "LHR", "to": "JFK", "date": "2027-01-15"},
              fn=lambda: {"ok": True})


def test_availability_flag_is_bool():
    assert isinstance(is_available(), bool)
