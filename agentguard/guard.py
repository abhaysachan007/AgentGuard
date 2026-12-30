"""The Guard: wraps a call, fingerprints the intent, and enforces execute-once."""
from __future__ import annotations

import time
from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Any

from agentguard.errors import (
    AgentGuardError,
    InFlightTimeoutError,
    StoreError,
    StorePersistError,
)
from agentguard.fingerprint import fingerprint
from agentguard.store import SQLiteStore, Status, Store

if TYPE_CHECKING:
    from agentguard.policy import Policy


class DuplicateBlocked(Exception):
    """Raised when a destructive action is blocked pending confirmation."""


class Guard:
    """Enforces execute-once for a side-effecting action."""

    def __init__(
        self,
        store: Store | None = None,
        *,
        confirm_hook: Callable[[str, Mapping[str, Any]], bool] | None = None,
        destructive_actions: tuple[str, ...] = (),
        in_flight_wait_seconds: float = 30.0,
        default_ttl_seconds: float | None = None,
        persist_retry_attempts: int = 5,
        persist_retry_initial_delay: float = 0.05,
        audit_hook: Callable[[str, Mapping[str, Any]], None] | None = None,
        policy: Policy | None = None,
    ) -> None:
        self.store: Store = store or SQLiteStore()
        self.confirm_hook = confirm_hook
        self.policy = policy
        self.destructive_actions = set(destructive_actions)
        if policy is not None:
            policy.register_all()
            self.destructive_actions |= {
                name for name, ap in policy.actions.items() if ap.destructive
            }
        self.in_flight_wait_seconds = in_flight_wait_seconds
        self.default_ttl_seconds = default_ttl_seconds
        self.persist_retry_attempts = persist_retry_attempts
        self.persist_retry_initial_delay = persist_retry_initial_delay
        self.audit_hook = audit_hook

    def run(
        self,
        *,
        action_type: str,
        resource: str,
        business_params: Mapping[str, Any],
        fn: Callable[[], Any],
        scope: str = "",
        dedup_window: str = "",
        actor_id: str = "",
        trace_id: str = "",
    ) -> Any:
        action_policy = self.policy.get(action_type) if self.policy else None
        if action_policy is not None and not dedup_window:
            # A policy window the caller did not override. Without this the
            # window is validated and then ignored, which dedups forever —
            # a silent merge across dedup_window.
            dedup_window = action_policy.window_value()

        key = fingerprint(
            action_type=action_type, resource=resource,
            business_params=business_params, scope=scope, dedup_window=dedup_window,
        )

        ttl_seconds = self.default_ttl_seconds
        if action_policy is not None and action_policy.ttl_seconds:
            ttl_seconds = action_policy.ttl_seconds
        ttl = (time.time() + ttl_seconds) if ttl_seconds else None
        existing = self.store.try_claim(key, actor_id=actor_id, trace_id=trace_id, ttl=ttl)

        if existing is None:
            # Winning the claim is the only authoritative signal that fn will run,
            # so the gate hangs off it. Asking the store beforehand asked the wrong
            # question: an expired-but-unswept record made `get` non-None, skipped
            # the prompt, and then try_claim swept it and executed anyway — one
            # approval, two charges.
            if action_type in self.destructive_actions and self.confirm_hook is not None:
                try:
                    approved = self.confirm_hook(action_type, business_params)
                except BaseException:
                    # Release the claim or this intent is wedged until the ttl lapses.
                    self.store.mark_failed(key, "approval backend raised")
                    raise
                if not approved:
                    self.store.mark_failed(key, "confirm hook rejected")
                    self._audit("blocked", {"key": key, "action_type": action_type})
                    raise DuplicateBlocked(f"Confirm hook rejected {action_type}")
            try:
                result = fn()
            except Exception as exc:
                self.store.mark_failed(key, repr(exc))
                self._audit("failed", {"key": key, "action_type": action_type, "error": repr(exc)})
                raise
            self._persist_success(key, result, action_type, actor_id, trace_id)
            return result

        if existing.status == Status.SUCCEEDED:
            self._audit("replay", {"key": key, "action_type": action_type, "actor_id": actor_id})
            return existing.result

        if existing.status == Status.IN_FLIGHT:
            return self._wait_for_completion(key)

        return self.run(
            action_type=action_type, resource=resource,
            business_params=business_params, fn=fn, scope=scope,
            dedup_window=dedup_window, actor_id=actor_id, trace_id=trace_id,
        )

    def _persist_success(self, key: str, result: Any, action_type: str, actor_id: str, trace_id: str) -> None:
        """Retry mark_succeeded with exponential backoff. Fixes R004.

        Silent failure would leave the real action done but not recorded —
        the next retry would re-execute. If all attempts fail we raise so
        the operator can reconcile.
        """
        delay = self.persist_retry_initial_delay
        last_exc: BaseException | None = None
        for attempt in range(self.persist_retry_attempts):
            try:
                self.store.mark_succeeded(key, result)
                self._audit("executed", {
                    "key": key, "action_type": action_type,
                    "actor_id": actor_id, "trace_id": trace_id,
                    "persist_attempts": attempt + 1,
                })
                return
            except Exception as exc:  # noqa: BLE001 — any store failure must be retried
                last_exc = exc
                if attempt < self.persist_retry_attempts - 1:
                    time.sleep(delay)
                    delay = min(delay * 2, 2.0)
        self._audit("persist_failed", {
            "key": key, "action_type": action_type, "error": repr(last_exc),
        })
        raise StorePersistError(
            f"Action executed but mark_succeeded failed after "
            f"{self.persist_retry_attempts} attempts: {last_exc!r}. "
            f"Manual reconciliation needed for key {key}."
        )

    def _audit(self, event: str, payload: Mapping[str, Any]) -> None:
        if self.audit_hook is None:
            return
        try:
            self.audit_hook(event, {**payload, "ts": time.time()})
        except Exception:  # noqa: S110, BLE001 — a broken audit sink must never fail the action
            pass

    def _wait_for_completion(self, key: str) -> Any:
        deadline = time.time() + self.in_flight_wait_seconds
        sleep = 0.01
        while time.time() < deadline:
            rec = self.store.get(key)
            if rec is None:
                raise StoreError(f"Dedup record for {key} vanished mid-wait")
            if rec.status == Status.SUCCEEDED:
                return rec.result
            if rec.status == Status.FAILED:
                raise AgentGuardError(f"Original call failed: {rec.error}")
            time.sleep(sleep)
            sleep = min(sleep * 2, 0.5)
        raise InFlightTimeoutError(
            f"In-flight call for {key} did not complete in "
            f"{self.in_flight_wait_seconds}s"
        )
