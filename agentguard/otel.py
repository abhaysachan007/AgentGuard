"""Optional OpenTelemetry tracing. One span per guarded action.

Install: pip install 'agentguard[otel]'. Without it, the tracer is a no-op
that costs nothing. Wire via audit_hook or wrap_guard().
"""
from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from typing import Any

try:
    from opentelemetry import trace  # type: ignore
    from opentelemetry.trace import Status, StatusCode  # type: ignore
    _OTEL_AVAILABLE = True
except ImportError:
    _OTEL_AVAILABLE = False
    trace = None  # type: ignore


def get_tracer(name: str = "agentguard") -> Any:
    if _OTEL_AVAILABLE:
        return trace.get_tracer(name)
    return _NoopTracer()


class _NoopTracer:
    @contextmanager
    def start_as_current_span(self, name: str, **kwargs) -> Iterator[_NoopSpan]:
        yield _NoopSpan()


class _NoopSpan:
    def set_attribute(self, key: str, value: Any) -> None: pass
    def set_status(self, status: Any) -> None: pass
    def record_exception(self, exc: BaseException) -> None: pass


def otel_audit_hook(tracer: Any | None = None) -> Callable[[str, Mapping[str, Any]], None]:
    """Audit-hook adapter: emit one span per event."""
    tr = tracer or get_tracer()
    def _hook(event: str, payload: Mapping[str, Any]) -> None:
        with tr.start_as_current_span(f"agentguard.{event}") as span:
            for k, v in payload.items():
                if k in ("key", "action_type", "actor_id", "trace_id", "error"):
                    span.set_attribute(f"agentguard.{k}", str(v))
            if event in ("failed", "persist_failed") and _OTEL_AVAILABLE:
                span.set_status(Status(StatusCode.ERROR))
    return _hook


def is_available() -> bool:
    return _OTEL_AVAILABLE
