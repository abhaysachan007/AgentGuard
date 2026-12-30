"""Async guard: same guarantees as sync."""
from __future__ import annotations

import asyncio

from agentguard import AsyncGuard
from agentguard.stores.memory import MemoryStore


async def _dedup():
    guard = AsyncGuard(store=MemoryStore())
    execs = []

    async def book():
        await asyncio.sleep(0.01)
        execs.append(1)
        return {"id": len(execs)}

    r1 = await guard.run(
        action_type="book_flight", resource="x",
        business_params={"passenger": "Ada", "from": "LHR", "to": "JFK", "date": "2027-01-15"},
        fn=book,
    )
    r2 = await guard.run(
        action_type="book_flight", resource="x",
        business_params={"passenger": "ADA", "from": "LHR", "to": "JFK", "date": "2027-01-15"},
        fn=book,
    )
    assert r1 == r2
    assert len(execs) == 1


def test_async_dedups():
    asyncio.run(_dedup())


async def _concurrent():
    guard = AsyncGuard(store=MemoryStore())
    execs = []

    async def book():
        await asyncio.sleep(0.05)
        execs.append(1)
        return {"id": len(execs)}

    params = {"passenger": "Ada", "from": "LHR", "to": "JFK", "date": "2027-01-15"}
    results = await asyncio.gather(*[
        guard.run(action_type="book_flight", resource="x",
                  business_params=params, fn=book)
        for _ in range(5)
    ])
    assert len(execs) == 1
    assert all(r == results[0] for r in results)


def test_async_concurrent():
    asyncio.run(_concurrent())


def _confirm_not_bypassed_by_expired_record():
    # An expired-but-unswept record makes store.get() non-None; the confirm
    # hook must still fire because try_claim sweeps it and wins a fresh claim.
    import time as _t

    from agentguard.fingerprint import fingerprint
    from agentguard.guard import DuplicateBlocked
    from agentguard.store import Record, Status

    store = MemoryStore()
    params = {"amount": 500, "recipient": "acme"}
    key = fingerprint(action_type="charge_card", resource="pay", business_params=params)
    store._data[key] = Record(
        key=key, status=Status.SUCCEEDED, result={"old": 1},
        created_at=_t.time() - 100, updated_at=_t.time() - 100, ttl=_t.time() - 1,
    )

    execs = []

    async def charge():
        execs.append(1)
        return {"charged": True}

    async def deny(_a, _p):
        return False

    guard = AsyncGuard(store=store, confirm_hook=deny, destructive_actions=("charge_card",))

    async def _go():
        try:
            await guard.run(action_type="charge_card", resource="pay",
                            business_params=params, fn=charge)
            raise AssertionError("expected DuplicateBlocked")
        except DuplicateBlocked:
            pass

    asyncio.run(_go())
    assert execs == [], "confirm hook was bypassed — action executed without approval"


def test_async_confirm_not_bypassed_by_expired_record():
    _confirm_not_bypassed_by_expired_record()
