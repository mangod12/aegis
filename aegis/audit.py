"""Hash-chained decision log, with an independent verifier.

Tamper-evident, not tamper-proof: rewriting the whole chain rebuilds it, which
is why the head is meant to be published where the operator cannot reach.
"""
from __future__ import annotations

import hashlib
import json
import time
from dataclasses import asdict, dataclass, field
from typing import Any

GENESIS = "0" * 64


@dataclass
class Entry:
    seq: int
    ts: float
    call_id: str
    tool: str
    verdict: str
    reason: str
    findings: list[str]
    latency_us: int
    prev_hash: str
    hash: str = ""
    extra: dict[str, Any] = field(default_factory=dict)

    def digest(self) -> str:
        body = {
            "seq": self.seq,
            "ts": round(self.ts, 6),
            "call_id": self.call_id,
            "tool": self.tool,
            "verdict": self.verdict,
            "reason": self.reason,
            "findings": list(self.findings),
            "latency_us": self.latency_us,
            "prev_hash": self.prev_hash,
            "extra": self.extra,
        }
        return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


class Chain:
    def __init__(self) -> None:
        self.entries: list[Entry] = []

    def add(self, **kw: Any) -> Entry:
        entry = Entry(
            seq=len(self.entries),
            ts=time.time(),
            prev_hash=self.entries[-1].hash if self.entries else GENESIS,
            **kw,
        )
        entry.hash = entry.digest()
        self.entries.append(entry)
        return entry

    @property
    def head(self) -> str:
        return self.entries[-1].hash if self.entries else GENESIS

    def verify(self) -> tuple[bool, int | None]:
        prev = GENESIS
        for e in self.entries:
            if e.prev_hash != prev or e.digest() != e.hash:
                return False, e.seq
            prev = e.hash
        return True, None

    def export(self) -> dict[str, Any]:
        return {"head": self.head, "entries": [asdict(e) for e in self.entries]}

    @staticmethod
    def verify_export(payload: dict[str, Any]) -> tuple[bool, int | None]:
        """Verify a chain someone else handed you, without trusting this process."""
        prev = GENESIS
        for raw in payload.get("entries", []):
            e = Entry(**{k: raw[k] for k in ("seq", "ts", "call_id", "tool", "verdict", "reason",
                                            "findings", "latency_us", "prev_hash", "hash", "extra")})
            if e.prev_hash != prev or e.digest() != e.hash:
                return False, e.seq
            prev = e.hash
        return True, None
