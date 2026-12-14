"""Who is on the call.

Policy is scoped to a session rather than to the process, so the same kernel can
serve a verified caller and an unverified one with different rules. The
prototype's global allowlists could not express that.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Session:
    call_id: str
    appointment_id: str
    caller_verified: bool
    registered_contact: str  # the number on the booking, E.164
    agent_name: str = "reception"

    def is_own_contact(self, number: str) -> bool:
        return _normalise(number) == _normalise(self.registered_contact)


def _normalise(number: str) -> str:
    digits = "".join(ch for ch in number if ch.isdigit())
    if len(digits) > 10:
        digits = digits[-10:]
    return digits
