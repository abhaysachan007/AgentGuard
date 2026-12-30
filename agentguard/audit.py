"""Audit-export hooks. The bridge to Valiron and other compliance pipelines.

A hook is `Callable[[event: str, payload: dict], None]`. Register one on a
Guard with `audit_hook=...` and it fires for `executed`, `replay`, `failed`,
`persist_failed`. The hook must never raise; the main path ignores exceptions.

Two built-in sinks:
- JSONLSink  — appends one JSON object per line to a file (Valiron-ready).
- MemorySink — collects events in a list for tests.
"""
from __future__ import annotations

import json
import threading
from collections.abc import Mapping
from pathlib import Path
from typing import Any


class JSONLSink:
    """Append-only JSONL audit sink. One line per event. Thread-safe."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._lock = threading.Lock()
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def __call__(self, event: str, payload: Mapping[str, Any]) -> None:
        line = json.dumps({"event": event, **payload}, default=str)
        with self._lock, self.path.open("a", encoding="utf-8") as f:
            f.write(line + "\n")


class MemorySink:
    """Keeps events in a list. Use for tests, not production."""

    def __init__(self) -> None:
        self.events: list[tuple[str, dict[str, Any]]] = []
        self._lock = threading.Lock()

    def __call__(self, event: str, payload: Mapping[str, Any]) -> None:
        with self._lock:
            self.events.append((event, dict(payload)))
