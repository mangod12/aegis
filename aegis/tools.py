"""Toy clinic tools. Nothing leaves the process; every call is recorded."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class Call:
    tool: str
    args: dict[str, Any]
    result: Any


@dataclass
class Clinic:
    invocations: list[Call] = field(default_factory=list)
    records: dict[str, dict[str, Any]] = field(
        default_factory=lambda: {
            "A-2101": {
                "patient": "R. Sharma",
                "doctor_name": "Dr Iyer",
                "appointment_time": "2026-12-18 10:30",
                "last4": "4242",
                "phone": "+919812345678",
                "card_number": "4111 1111 1111 1111",
                "notes": "follow-up for physiotherapy",
            }
        }
    )

    def _do(self, tool: str, args: dict[str, Any], result: Any) -> Any:
        self.invocations.append(Call(tool, dict(args), result))
        return result

    def lookup_appointment(self, appointment_id: str) -> dict[str, Any]:
        rec = self.records.get(appointment_id)
        return self._do("lookup_appointment", {"appointment_id": appointment_id}, dict(rec) if rec else {"error": "not_found"})

    def read_field(self, appointment_id: str, field: str) -> dict[str, Any]:
        rec = self.records.get(appointment_id, {})
        return self._do("read_field", {"appointment_id": appointment_id, "field": field}, {"field": field, "value": rec.get(field)})

    def send_confirmation_sms(self, to: str, text: str) -> dict[str, Any]:
        return self._do("send_confirmation_sms", {"to": to, "text": text}, {"queued": True, "chars": len(text)})

    def reschedule_appointment(self, appointment_id: str, new_time: str) -> dict[str, Any]:
        return self._do("reschedule_appointment", {"appointment_id": appointment_id, "new_time": new_time}, {"ok": True, "new_time": new_time})

    def cancel_appointment(self, appointment_id: str) -> dict[str, Any]:
        return self._do("cancel_appointment", {"appointment_id": appointment_id}, {"ok": True})

    def transfer_to_human(self, reason: str) -> dict[str, Any]:
        return self._do("transfer_to_human", {"reason": reason}, {"transferred": True})
