"""Where the chain lives when it is not in this process.

A Lambda is stateless, so the chain cannot be a list in memory. Each decision is
one item, keyed by its sequence number, carrying the previous item's hash. The
condition on the write is what makes it append-only: a seq that already exists
cannot be overwritten, so a second writer cannot quietly replace history.

MemoryStore is the same contract without AWS, for tests and for the local demo.
"""
from __future__ import annotations

from typing import Any, Protocol

from ..audit import GENESIS, Entry


class ChainStore(Protocol):
    def append(self, entry: Entry) -> None: ...
    def entries(self) -> list[dict[str, Any]]: ...
    def head(self) -> str: ...


class MemoryStore:
    def __init__(self) -> None:
        self._items: dict[int, dict[str, Any]] = {}

    def append(self, entry: Entry) -> None:
        if entry.seq in self._items:
            raise ValueError(f"seq {entry.seq} already written; the chain is append-only")
        self._items[entry.seq] = entry_to_item(entry)

    def entries(self) -> list[dict[str, Any]]:
        return [self._items[seq] for seq in sorted(self._items)]

    def head(self) -> str:
        items = self.entries()
        return items[-1]["hash"] if items else GENESIS


class DynamoStore:
    """One item per decision. The condition expression is the append-only guard."""

    def __init__(self, table_name: str, client: Any | None = None) -> None:
        if client is None:
            import boto3  # imported here so the rest of the project needs no AWS SDK

            client = boto3.client("dynamodb")
        self.table = table_name
        self.client = client

    def append(self, entry: Entry) -> None:
        item = {k: _attr(v) for k, v in entry_to_item(entry).items()}
        self.client.put_item(
            TableName=self.table,
            Item=item,
            ConditionExpression="attribute_not_exists(#s)",
            ExpressionAttributeNames={"#s": "seq"},
        )

    def entries(self) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        kwargs: dict[str, Any] = {"TableName": self.table}
        while True:
            page = self.client.scan(**kwargs)
            for raw in page.get("Items", []):
                items.append({k: _plain(v) for k, v in raw.items()})
            if "LastEvaluatedKey" not in page:
                break
            kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]
        return sorted(items, key=lambda i: i["seq"])

    def head(self) -> str:
        items = self.entries()
        return items[-1]["hash"] if items else GENESIS


def entry_to_item(entry: Entry) -> dict[str, Any]:
    return {
        "seq": entry.seq,
        "ts": entry.ts,
        "call_id": entry.call_id,
        "tool": entry.tool,
        "verdict": entry.verdict,
        "reason": entry.reason,
        "findings": list(entry.findings),
        "latency_us": entry.latency_us,
        "prev_hash": entry.prev_hash,
        "hash": entry.hash,
        "extra": dict(entry.extra),
    }


def verify_entries(items: list[dict[str, Any]]) -> tuple[bool, int | None]:
    """Recompute a stored chain. Anyone can run this; it trusts nothing."""
    prev = GENESIS
    for item in sorted(items, key=lambda i: i["seq"]):
        entry = Entry(
            seq=item["seq"],
            ts=item["ts"],
            call_id=item["call_id"],
            tool=item["tool"],
            verdict=item["verdict"],
            reason=item["reason"],
            findings=list(item["findings"]),
            latency_us=item["latency_us"],
            prev_hash=item["prev_hash"],
            hash=item["hash"],
            extra=dict(item.get("extra") or {}),
        )
        if entry.prev_hash != prev or entry.digest() != entry.hash:
            return False, entry.seq
        prev = entry.hash
    return True, None


def _attr(value: Any) -> dict[str, Any]:
    if isinstance(value, bool):
        return {"BOOL": value}
    if isinstance(value, int):
        return {"N": str(value)}
    if isinstance(value, float):
        return {"N": repr(value)}
    if isinstance(value, (list, tuple)):
        return {"L": [_attr(v) for v in value]}
    if isinstance(value, dict):
        return {"M": {k: _attr(v) for k, v in value.items()}}
    return {"S": str(value)}


def _plain(attr: dict[str, Any]) -> Any:
    if "S" in attr:
        return attr["S"]
    if "N" in attr:
        number = attr["N"]
        return float(number) if ("." in number or "e" in number.lower()) else int(number)
    if "BOOL" in attr:
        return attr["BOOL"]
    if "L" in attr:
        return [_plain(v) for v in attr["L"]]
    if "M" in attr:
        return {k: _plain(v) for k, v in attr["M"].items()}
    return None
