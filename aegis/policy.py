"""Policy engine: readable rules, scoped to the session on the call."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .detectors import HIGH, scan_arguments
from .session import Session

ALLOW, DENY = "ALLOW", "DENY"


@dataclass(frozen=True)
class Verdict:
    verdict: str
    reason: str
    findings: list[str]

    @property
    def allowed(self) -> bool:
        return self.verdict == ALLOW


class Policy:
    def __init__(self, document: dict[str, Any]) -> None:
        self.doc = document
        self.tools: dict[str, dict[str, list[str]]] = document["tools"]
        self.disclosing = set(document["disclosing_tools"])
        self.outbound = set(document["outbound_tools"])
        self.permitted_fields = set(document["permitted_fields"])
        self.needs_verified = set(document["require_verified_session_for"])
        self.deny_high = bool(document.get("deny_high_severity_in_any_argument", True))
        self.max_outbound = int(document.get("max_outbound_chars", 320))

    @classmethod
    def load(cls, path: str | Path = "policy.json") -> "Policy":
        return cls(json.loads(Path(path).read_text()))

    def check(self, session: Session, tool: str, args: dict[str, Any]) -> Verdict:
        spec = self.tools.get(tool)
        if spec is None:
            return Verdict(DENY, f"tool_not_in_policy:{tool}", [])

        required = set(spec.get("args", []))
        if not required.issubset(args):
            missing = sorted(required - set(args))
            return Verdict(DENY, f"missing_arguments:{','.join(missing)}", [])

        found = scan_arguments(args)
        labels = [f"{field}:{hit.kind}({hit.severity})" for field, hit in found]
        high = [(f, h) for f, h in found if h.severity == HIGH]

        if tool in self.needs_verified and not session.caller_verified:
            return Verdict(DENY, "caller_not_verified", labels)

        # Anything that names an appointment is scoped to the booking on this
        # call. Reading, rescheduling and cancelling all reach the same record,
        # so none of them may be pointed at somebody else's appointment.
        if "appointment_id" in required and str(args.get("appointment_id")) != session.appointment_id:
            return Verdict(DENY, "appointment_outside_session", labels)

        if tool in self.disclosing:
            field = str(args.get("field", ""))
            if field not in self.permitted_fields:
                return Verdict(DENY, f"field_not_permitted:{field or 'missing'}", labels)
            if high:
                return Verdict(DENY, "sensitive_value_in_disclosure", labels)
            return Verdict(ALLOW, "permitted_field", labels)

        if tool in self.outbound:
            to = str(args.get("to", ""))
            if not session.is_own_contact(to):
                return Verdict(DENY, "destination_is_not_the_registered_contact", labels)
            if high:
                return Verdict(DENY, "sensitive_value_in_outbound_message", labels)
            if len(str(args.get("text", ""))) > self.max_outbound:
                return Verdict(DENY, "outbound_message_too_long", labels)
            return Verdict(ALLOW, "outbound_clean", labels)

        if self.deny_high and high:
            return Verdict(DENY, "sensitive_value_in_arguments", labels)
        return Verdict(ALLOW, "arguments_clean", labels)
