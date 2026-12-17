"""The guard as a function: decide one tool call, write the decision, return it.

It does not run the tool. The caller runs the tool only if this returns ALLOW,
which is the whole architecture in one sentence: the decision is a separate
service from the capability.

    event = {
      "session": {"call_id": "call-1", "scope_id": "A-2101", "verified": true,
                  "contact": "+919812345678"},
      "tool": "read_field",
      "args": {"appointment_id": "A-2101", "field": "card_number"}
    }
"""
from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any

from ..audit import GENESIS, Entry
from ..policy import Policy
from ..session import Session
from .store import DynamoStore, MemoryStore, verify_entries

_POLICY: Policy | None = None
_STORE: Any = None


def policy() -> Policy:
    global _POLICY
    if _POLICY is None:
        path = os.environ.get("AEGIS_POLICY", str(Path(__file__).resolve().parents[2] / "policy.json"))
        _POLICY = Policy.load(path)
    return _POLICY


def store() -> Any:
    global _STORE
    if _STORE is None:
        table = os.environ.get("AEGIS_TABLE")
        _STORE = DynamoStore(table) if table else MemoryStore()
    return _STORE


def decide(event: dict[str, Any], chain_store: Any | None = None, policy_obj: Policy | None = None) -> dict[str, Any]:
    raw = event.get("session", {})
    session = Session(
        call_id=str(raw.get("call_id", "unknown")),
        scope_id=str(raw.get("scope_id", "")),
        caller_verified=bool(raw.get("verified", False)),
        contact=str(raw.get("contact", "")),
    )
    tool = str(event.get("tool", ""))
    args = event.get("args", {}) or {}

    t0 = time.perf_counter_ns()
    verdict = (policy_obj or policy()).check(session, tool, args)
    latency_us = (time.perf_counter_ns() - t0) // 1000

    # The chain lives in the store, so the next position comes from there, not
    # from a counter in this process. A cold Lambda starts at whatever the table
    # already holds.
    target = chain_store or store()
    existing = target.entries()
    entry = Entry(
        seq=len(existing),
        ts=time.time(),
        call_id=session.call_id,
        tool=tool,
        verdict=verdict.verdict,
        reason=verdict.reason,
        findings=verdict.findings,
        latency_us=latency_us,
        prev_hash=existing[-1]["hash"] if existing else GENESIS,
        extra={"arg_keys": sorted(args)},
    )
    entry.hash = entry.digest()
    target.append(entry)
    return {
        "verdict": verdict.verdict,
        "reason": verdict.reason,
        "findings": verdict.findings,
        "latency_us": latency_us,
        "seq": entry.seq,
        "hash": entry.hash,
        "prev_hash": entry.prev_hash,
    }


def lambda_handler(event: dict[str, Any], context: Any = None) -> dict[str, Any]:
    return decide(event)


def verify(chain_store: Any | None = None) -> dict[str, Any]:
    items = (chain_store or store()).entries()
    ok, bad = verify_entries(items)
    return {"verified": ok, "first_bad": bad, "count": len(items)}
