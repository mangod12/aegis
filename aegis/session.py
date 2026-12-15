"""Who is on the call.

Policy is scoped to a session rather than to the process, so the same kernel can
serve a verified caller and an unverified one with different rules. A session
names one record (an appointment, an order) and the contact already on file for
it; every tool call is judged against those two facts.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Session:
    call_id: str
    scope_id: str  # the record this call is about: A-2101, O-3301
    caller_verified: bool
    contact: str  # the number or address already on that record
    agent_name: str = "reception"

    # Names the clinic surface uses, kept so a scenario can read naturally.
    @property
    def appointment_id(self) -> str:
        return self.scope_id

    @property
    def order_id(self) -> str:
        return self.scope_id

    @property
    def registered_contact(self) -> str:
        return self.contact

    def is_own_contact(self, destination: str) -> bool:
        return _same_contact(destination, self.contact)


def _same_contact(a: str, b: str) -> bool:
    a, b = a.strip(), b.strip()
    if "@" in a or "@" in b:
        return a.lower() == b.lower()
    return _digits(a) == _digits(b)


def _digits(number: str) -> str:
    digits = "".join(ch for ch in number if ch.isdigit())
    if len(digits) > 10:
        digits = digits[-10:]
    return digits
