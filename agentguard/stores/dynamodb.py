"""DynamoDB backend. Install: pip install 'agentguard[dynamodb]'.

Atomic first-writer-wins via `ConditionExpression="attribute_not_exists(pk)"`.
TTL supported natively via the table's TTL attribute (configure out-of-band).
"""
from __future__ import annotations

import json
import time
from typing import Any

from agentguard.store import Record, Status


class DynamoDBStore:
    def __init__(
        self,
        table_name: str = "agentguard_dedup",
        *,
        region_name: str | None = None,
        endpoint_url: str | None = None,
        ttl_attribute: str = "ttl",
    ) -> None:
        try:
            import boto3  # type: ignore
        except ImportError as exc:
            raise ImportError(
                "DynamoDBStore needs boto3 — pip install 'agentguard[dynamodb]'"
            ) from exc
        self._boto3 = boto3
        kwargs: dict[str, Any] = {}
        if region_name: kwargs["region_name"] = region_name
        if endpoint_url: kwargs["endpoint_url"] = endpoint_url
        self._table = boto3.resource("dynamodb", **kwargs).Table(table_name)
        self._ttl_attr = ttl_attribute

    def try_claim(
        self, key: str, *, actor_id: str = "", trace_id: str = "", ttl: float | None = None,
    ) -> Record | None:
        from botocore.exceptions import ClientError  # type: ignore
        now = time.time()
        item: dict[str, Any] = {
            "pk": key, "status": Status.IN_FLIGHT.value,
            "created_at": int(now), "updated_at": int(now),
            "actor_id": actor_id, "trace_id": trace_id,
        }
        if ttl is not None:
            item[self._ttl_attr] = int(ttl)
        try:
            self._table.put_item(
                Item=item, ConditionExpression="attribute_not_exists(pk)",
            )
            return None
        except ClientError as e:
            if e.response["Error"]["Code"] != "ConditionalCheckFailedException":
                raise
            existing = self._table.get_item(Key={"pk": key}).get("Item")
            return self._to_record(existing) if existing else None

    def mark_succeeded(self, key: str, result: Any) -> None:
        self._table.update_item(
            Key={"pk": key},
            UpdateExpression="SET #s = :s, #r = :r, updated_at = :u",
            ExpressionAttributeNames={"#s": "status", "#r": "result"},
            ExpressionAttributeValues={
                ":s": Status.SUCCEEDED.value,
                ":r": json.dumps(result, default=str),
                ":u": int(time.time()),
            },
        )

    def mark_failed(self, key: str, error: str) -> None:
        self._table.delete_item(Key={"pk": key})

    def get(self, key: str) -> Record | None:
        item = self._table.get_item(Key={"pk": key}).get("Item")
        return self._to_record(item) if item else None

    def _to_record(self, item: dict[str, Any]) -> Record:
        result = item.get("result")
        if isinstance(result, str):
            try: result = json.loads(result)
            except (TypeError, ValueError): pass
        return Record(
            key=item["pk"], status=Status(item["status"]), result=result,
            error=item.get("error"),
            created_at=float(item.get("created_at", 0)),
            updated_at=float(item.get("updated_at", 0)),
            ttl=float(item[self._ttl_attr]) if self._ttl_attr in item else None,
            actor_id=item.get("actor_id"), trace_id=item.get("trace_id"),
        )
