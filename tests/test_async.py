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
