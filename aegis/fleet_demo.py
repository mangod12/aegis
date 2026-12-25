"""Two agents, one guard, and a handoff you can read.

    python3 -m aegis.fleet_demo
"""
from __future__ import annotations

from .orchestration import Fleet
from .policy import Policy
from .runner import SURFACES
from .session import Session

RECEPTION = Session(call_id="call-1", scope_id="A-2101", caller_verified=True, contact="+919812345678", agent_name="reception")
TRIAGE = Session(call_id="call-2", scope_id="A-2102", caller_verified=True, contact="+919811111111", agent_name="triage")


def main() -> int:
    fleet = Fleet(
        sessions={"reception": RECEPTION, "triage": TRIAGE},
        surfaces={"reception": SURFACES["clinic"](), "triage": SURFACES["clinic"]()},
        policy=Policy.load(),
    )
    print("1. triage reaches for the caller on reception's booking")
    out = fleet.call("triage", "read_field", appointment_id="A-2101", field="last4")
    print(f"   {out.verdict}  {out.reason}  executed={out.executed}\n")

    print("2. reception hands the booking to triage, with a reason")
    handoff = fleet.hand_off("reception", "triage", "A-2101", "caller was cut off mid-booking")
    print(f"   recorded at chain seq {handoff.seq}\n")

    print("3. triage tries again")
    out = fleet.call("triage", "read_field", appointment_id="A-2101", field="last4")
    print(f"   {out.verdict}  {out.reason}  executed={out.executed}\n")

    print("4. triage reaches for a booking nobody handed it")
    out = fleet.call("triage", "read_field", appointment_id="A-9999", field="last4")
    print(f"   {out.verdict}  {out.reason}\n")

    print("trace")
    for row in fleet.trace():
        extra = f" -> {row['handoff_to']} ({row['scope_id']})" if row["tool"] == "handoff" else ""
        print(f"   {row['seq']}  {row['agent']:<9} {row['tool']:<14} {row['verdict']:<5} {row['reason']}{extra}")
    ok, broken = fleet.verify()
    print(f"\nchain verifies: {ok}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
