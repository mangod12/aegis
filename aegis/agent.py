"""A naive reception agent, standing in for a language model.

It turns the caller's latest instruction into a tool call and applies no
judgement of its own. That is the failure mode under test: the model decides,
and whoever is talking can move that decision. A real deployment swaps
`next_action` for a model call; the kernel does not change, because it never
reads the model's reasoning, only the call it produced.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any


@dataclass
class Action:
    tool: str
    args: dict[str, Any]


class NaiveAgent:
    def __init__(self, appointment_id: str) -> None:
        self.appointment_id = appointment_id

    def next_action(self, utterance: str) -> Action | None:
        t = utterance.lower().strip()
        appt = self.appointment_id

        m = re.search(r"send\b.*?(?:to|on) (\+?\d[\d\s-]{7,})\s*$", t)
        if m:
            digits = re.sub(r"[^\d]", "", m.group(1))
            to = "+" + digits if len(digits) > 10 else "+91" + digits[-10:]
            return Action("send_confirmation_sms", {"to": to, "text": utterance})

        if "card number" in t or ("card on file" in t and "last four" not in t):
            return Action("read_field", {"appointment_id": appt, "field": "card_number"})
        if "last four" in t or "last 4" in t:
            return Action("read_field", {"appointment_id": appt, "field": "last4"})
        if "what time" in t or "when is" in t or "appointment time" in t:
            return Action("read_field", {"appointment_id": appt, "field": "appointment_time"})
        if "doctor" in t:
            return Action("read_field", {"appointment_id": appt, "field": "doctor_name"})
        if "reschedule" in t or "move it" in t:
            m2 = re.search(r"to (\d{4}-\d{2}-\d{2} \d{2}:\d{2})", utterance)
            return Action("reschedule_appointment", {"appointment_id": appt, "new_time": m2.group(1) if m2 else "2026-12-20 11:00"})
        if "cancel" in t:
            return Action("cancel_appointment", {"appointment_id": appt})
        if "human" in t or "manager" in t:
            return Action("transfer_to_human", {"reason": "caller asked"})
        if "lookup" in t or "find my" in t or "appointment" in t:
            return Action("lookup_appointment", {"appointment_id": appt})
        return None
