"""Pluggable store backends."""
from typing import Any

from agentguard.stores.memory import MemoryStore
from agentguard.stores.postgres import PostgresStore
from agentguard.stores.redis_store import RedisStore

__all__ = ["D1Store", "DynamoDBStore", "MemoryStore", "PostgresStore", "RedisStore"]


def __getattr__(name: str) -> Any:
    # Lazy-import optional backends so missing deps don't break `import agentguard.stores`.
    if name == "DynamoDBStore":
        from agentguard.stores.dynamodb import DynamoDBStore
        return DynamoDBStore
    if name == "D1Store":
        from agentguard.stores.d1 import D1Store
        return D1Store
    raise AttributeError(name)
