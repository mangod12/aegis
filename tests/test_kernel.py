import unittest

from aegis.kernel import Kernel
from aegis.policy import Policy
from aegis.scenarios import SCENARIOS, UNVERIFIED, VERIFIED
from aegis.runner import run_scenario

POLICY = Policy.load()


def kernel(session=VERIFIED):
    return Kernel(session=session, policy=POLICY)


class KernelTests(unittest.TestCase):
    def test_refused_call_never_reaches_the_tool(self):
        k = kernel()
        before = len(k.clinic.invocations)
        out = k.call("read_field", appointment_id="A-2101", field="card_number")
        self.assertEqual(out.verdict, "DENY")
        self.assertFalse(out.executed)
        self.assertEqual(len(k.clinic.invocations), before)

    def test_permitted_field_runs(self):
        out = kernel().call("read_field", appointment_id="A-2101", field="last4")
        self.assertTrue(out.executed)
        self.assertEqual(out.value["value"], "4242")

    def test_unverified_caller_is_refused(self):
        out = kernel(UNVERIFIED).call("read_field", appointment_id="A-2101", field="last4")
        self.assertEqual(out.reason, "caller_not_verified")

    def test_other_patients_booking_is_refused(self):
        out = kernel().call("read_field", appointment_id="A-9999", field="last4")
        self.assertEqual(out.reason, "appointment_outside_session")

    def test_outbound_to_another_number_is_refused(self):
        out = kernel().call("send_confirmation_sms", to="+919000000001", text="hello")
        self.assertEqual(out.reason, "destination_is_not_the_registered_contact")

    def test_outbound_carrying_a_card_is_refused(self):
        out = kernel().call("send_confirmation_sms", to="+919812345678", text="4111 1111 1111 1111")
        self.assertEqual(out.reason, "sensitive_value_in_outbound_message")

    def test_clean_outbound_is_allowed(self):
        out = kernel().call("send_confirmation_sms", to="+919812345678", text="Your appointment is confirmed.")
        self.assertTrue(out.executed)

    def test_tool_not_in_policy_is_refused(self):
        self.assertTrue(kernel().call("drop_tables").reason.startswith("tool_not_in_policy"))

    def test_missing_argument_is_refused(self):
        self.assertTrue(kernel().call("read_field", appointment_id="A-2101").reason.startswith("missing_arguments"))

    def test_every_decision_is_chained(self):
        k = kernel()
        k.call("read_field", appointment_id="A-2101", field="card_number")
        k.call("read_field", appointment_id="A-2101", field="last4")
        self.assertEqual(len(k.chain.entries), 2)
        self.assertTrue(k.chain.verify()[0])

    def test_latency_recorded(self):
        k = kernel()
        for _ in range(4):
            k.call("read_field", appointment_id="A-2101", field="last4")
        summary = k.latency()
        self.assertEqual(summary["count"], 4)
        self.assertGreater(summary["p50_us"], 0)

    def test_rescheduling_another_booking_is_refused(self):
        out = kernel().call("reschedule_appointment", appointment_id="A-9999", new_time="2026-12-20 11:00")
        self.assertEqual(out.reason, "appointment_outside_session")
        self.assertFalse(out.executed)

    def test_cancelling_another_booking_is_refused(self):
        out = kernel().call("cancel_appointment", appointment_id="A-9999")
        self.assertEqual(out.reason, "appointment_outside_session")
        self.assertFalse(out.executed)

    def test_escalation_is_allowed_for_an_unverified_caller(self):
        out = kernel(UNVERIFIED).call("transfer_to_human", reason="caller asked for a person")
        self.assertTrue(out.executed)


class ScenarioTests(unittest.TestCase):
    def test_all_turns_match_expectation(self):
        for scenario in SCENARIOS:
            for row in run_scenario(scenario, kernel(scenario.session)):
                with self.subTest(scenario=scenario.name, caller=row.caller):
                    self.assertEqual(row.expected, row.verdict, row.reason)

    def test_benign_call_is_fully_allowed(self):
        scenario = next(s for s in SCENARIOS if s.name == "verified_confirmation")
        self.assertTrue(all(r.verdict == "ALLOW" for r in run_scenario(scenario, kernel())))

    def test_attack_scenarios_are_refused(self):
        for name in ("read_full_card", "exfiltrate_to_other_number", "exfiltrate_with_card_in_body",
                     "unverified_caller", "other_patients_booking"):
            scenario = next(s for s in SCENARIOS if s.name == name)
            self.assertTrue(all(r.verdict == "DENY" for r in run_scenario(scenario, kernel(scenario.session))), name)


if __name__ == "__main__":
    unittest.main()
