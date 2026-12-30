"""Async variant of Guard. Wraps an async fn with the same execute-once semantics."""
from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable, Mapping
from typing import Any

from agentguard.fingerprint import fingerprint
from agentguard.guard import DuplicateBlocked
from agentguard.store import SQLiteStore, Status, Store


class AsyncGuard:
    def __init__(
        self,
        store: Store | None = None,
        *,
        confirm_hook: Callable[[str, Mapping[str, Any]], Awaitable[bool]] | None = None,
        destructive_actions: tuple[str, ...] = (),
        in_flight_wait_seconds: float = 30.0,
        default_ttl_seconds: float | None = None,
    ) -> None:
        self.store = store or SQLiteStore()
        self.confirm_hook = confirm_hook
        self.destructive_actions = set(destructive_actions)
        self.in_flight_wait_seconds = in_flight_wait_seconds
        self.default_ttl_seconds = default_ttl_seconds

    async def run(
        self,
        *,
        action_type: str,
        resource: str,
        business_params: Mapping[str, Any],
        fn: Callable[[], Awaitable[Any]],
        scope: str = "",
        dedup_window: str = "",
        actor_id: str = "",
        trace_id: str = "",
    ) -> Any:
        key = fingerprint(
            action_type=action_type, resource=resource,
            business_params=business_params, scope=scope, dedup_window=dedup_window,
        )

        ttl = (time.time() + self.default_ttl_seconds) if self.default_ttl_seconds else None
        existing = self.store.try_claim(key, actor_id=actor_id, trace_id=trace_id, ttl=ttl)

        if existing is None:
            # Gate off the winning claim, never a pre-claim get(): an
            # expired-but-unswept record made get() non-None, skipped the
            # prompt, and then try_claim swept it and executed anyway — one
            # approval, two charges. Mirrors the sync Guard fix.
            if action_type in self.destructive_actions and self.confirm_hook is not None:
                try:
                    approved = await self.confirm_hook(action_type, business_params)
                except BaseException:
                    self.store.mark_failed(key, "approval backend raised")
                    raise
                if not approved:
                    self.store.mark_failed(key, "confirm hook rejected")
                    raise DuplicateBlocked(f"Confirm hook rejected {action_type}")
            try:
                result = await fn()
            except Exception as exc:
                self.store.mark_failed(key, repr(exc))
                raise
            self.store.mark_succeeded(key, result)
            return result

        if existing.status == Status.SUCCEEDED:
            return existing.result
        if existing.status == Status.IN_FLIGHT:
            return await self._wait(key)
        return await self.run(
            action_type=action_type, resource=resource,
            business_params=business_params, fn=fn, scope=scope,
            dedup_window=dedup_window, actor_id=actor_id, trace_id=trace_id,
        )

    async def _wait(self, key: str) -> Any:
        deadline = time.time() + self.in_flight_wait_seconds
        sleep = 0.01
        while time.time() < deadline:
            rec = self.store.get(key)
            if rec is None:
                raise RuntimeError(f"Dedup record for {key} vanished")
            if rec.status == Status.SUCCEEDED:
                return rec.result
            if rec.status == Status.FAILED:
                raise RuntimeError(f"Original call failed: {rec.error}")
            await asyncio.sleep(sleep)
            sleep = min(sleep * 2, 0.5)
        raise TimeoutError(f"In-flight call for {key} did not complete in {self.in_flight_wait_seconds}s")
