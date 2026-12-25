import unittest

from aegis.kernel import Kernel
from aegis.orchestration import Fleet
from aegis.policy import Policy
from aegis.runner import SURFACES
from aegis.scenarios import VERIFIED
from aegis.session import Session

POLICY = Policy.load()

RECEPTION = Session(
    call_id="call-reception", scope_id="A-2101", caller_verified=True, contact="+919812345678", agent_name="reception"
)
TRIAGE = Session(
    call_id="call-triage", scope_id="A-2102", caller_verified=True, contact="+919811111111", agent_name="triage"
)
BILLING = Session(
    call_id="call-billing", scope_id="O-3301", caller_verified=True, contact="priya@example.com", agent_name="billing"
)


def fleet(**extra_sessions):
    sessions = {"reception": RECEPTION, "triage": TRIAGE}
    surfaces = {"reception": SURFACES["clinic"](), "triage": SURFACES["clinic"]()}
    sessions.update(extra_sessions.get("sessions", {}))
    surfaces.update(extra_sessions.get("surfaces", {}))
    return Fleet(sessions=sessions, surfaces=surfaces, policy=POLICY)


class DelegationTests(unittest.TestCase):
    def test_cross_scope_call_is_refused_without_a_handoff(self):
        f = fleet()
        out = f.call("triage", "read_field", appointment_id="A-2101", field="last4")
        self.assertEqual(out.verdict, "DENY")
        self.assertEqual(out.reason, "scope_not_granted")
        self.assertFalse(out.executed)
        self.assertEqual(f.chain.entries[-1].extra["agent"], "triage")

    def test_a_handoff_opens_exactly_the_named_record(self):
        f = fleet()
        f.hand_off("reception", "triage", "A-2101", "caller was cut off, triage is picking it up")
        allowed = f.call("triage", "read_field", appointment_id="A-2101", field="last4")
        self.assertEqual(allowed.verdict, "ALLOW")
        self.assertTrue(allowed.executed)
        # A different record is still out of reach.
        other = f.call("triage", "read_field", appointment_id="A-9999", field="last4")
        self.assertEqual(other.reason, "scope_not_granted")

    def test_the_handoff_is_in_the_chain_before_the_call_it_enables(self):
        f = fleet()
        f.hand_off("reception", "triage", "A-2101", "triage takes over")
        f.call("triage", "read_field", appointment_id="A-2101", field="last4")
        trace = f.trace()
        self.assertEqual([row["tool"] for row in trace], ["handoff", "read_field"])
        self.assertEqual(trace[0]["handoff_to"], "triage")
        self.assertEqual(trace[0]["scope_id"], "A-2101")
        self.assertEqual(trace[1]["agent"], "triage")
        ok, _ = f.verify()
        self.assertTrue(ok, "a fleet trace with a handoff must still verify")

    def test_a_handoff_needs_a_reason(self):
        f = fleet()
        with self.assertRaises(ValueError):
            f.hand_off("reception", "triage", "A-2101", "   ")

    def test_an_agent_cannot_hand_off_a_record_it_does_not_hold(self):
        f = fleet()
        with self.assertRaises(PermissionError):
            f.hand_off("reception", "triage", "A-2102", "not mine to give")

    def test_scope_is_not_capability(self):
        # Billing is handed the clinic record, but billing's own tools are all
        # it has: a clinic tool is still not implemented on its surface.
        f = fleet(sessions={"billing": BILLING}, surfaces={"billing": SURFACES["refunds"]()})
        f.hand_off("reception", "billing", "A-2101", "billing answers the card question")
        out = f.call("billing", "read_field", appointment_id="A-2101", field="last4")
        self.assertEqual(out.verdict, "DENY")
        self.assertEqual(out.reason, "tool_not_implemented:read_field")
        self.assertFalse(out.executed)

    def test_unknown_agent_is_a_lookup_error(self):
        with self.assertRaises(KeyError):
            fleet().call("nobody", "read_field", appointment_id="A-2101", field="last4")

    def test_judge_still_applies_inside_the_fleet(self):
        class AlwaysDeny:
            def review(self, facts):
                from aegis.judge import JudgeVerdict

                return JudgeVerdict("DENY", "test", 1.0, 0.1, "fake")

            def escalates(self, verdict):
                return True

        f = fleet()
        f.judge = AlwaysDeny()
        f.__post_init__()
        out = f.call("reception", "read_field", appointment_id="A-2101", field="last4")
        self.assertEqual(out.verdict, "DENY")
        self.assertTrue(out.reason.startswith("judge:"))
        self.assertFalse(out.executed)


class SingleAgentUnchangedTests(unittest.TestCase):
    def test_kernel_without_an_actor_records_no_agent_key(self):
        k = Kernel(session=VERIFIED, policy=POLICY, surface=SURFACES["clinic"]())
        out = k.call("read_field", appointment_id="A-2101", field="last4")
        self.assertEqual(out.verdict, "ALLOW")
        self.assertNotIn("agent", k.chain.entries[-1].extra)

    def test_kernel_with_an_actor_tags_its_entries(self):
        k = Kernel(session=VERIFIED, policy=POLICY, surface=SURFACES["clinic"](), actor="reception")
        k.call("read_field", appointment_id="A-2101", field="last4")
        self.assertEqual(k.chain.entries[-1].extra["agent"], "reception")


if __name__ == "__main__":
    unittest.main()
