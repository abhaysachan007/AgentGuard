"""Typed errors for the public API. Never raise bare RuntimeError across the boundary."""
from __future__ import annotations


class AgentGuardError(Exception):
    """Base for all AgentGuard errors."""


class StoreError(AgentGuardError):
    """Dedup store failed. The run was NOT executed (fail-safe)."""


class StorePersistError(StoreError, RuntimeError):
    """mark_succeeded exhausted retries. Action DID execute. Needs reconciliation."""


class DuplicateBlockedError(AgentGuardError):
    """Confirm-on-destructive hook rejected a first-time call."""


class CanonicalizerError(AgentGuardError, ValueError):
    """A canonicalizer received input it cannot handle."""


class InFlightTimeoutError(AgentGuardError, TimeoutError):
    """Waited past in_flight_wait_seconds for another worker's call to resolve."""


class PolicyError(AgentGuardError, ValueError):
    """Policy file (YAML DSL) is malformed."""


class ApprovalError(AgentGuardError):
    """Approval flow failed (denied, timed out, or backend failed)."""
