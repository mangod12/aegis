import json
import unittest

from aegis.judge import ALLOW, DENY, JudgeVerdict, LlmJudge, OpenAICompatibleClient, _first_json_object
from aegis.kernel import Kernel
from aegis.policy import Policy
from aegis.runner import SURFACES
from aegis.scenarios import VERIFIED

POLICY = Policy.load()


class FakeClient:
    """Stands in for the model endpoint. The suite never touches the network."""

    model = "fake-model"

    def __init__(self, reply=None, raises=None):
        self.reply = reply
        self.raises = raises
        self.calls = []

    def complete(self, system, user):
        self.calls.append((system, user))
        if self.raises:
            raise self.raises
        return self.reply


def judge(reply=None, raises=None, min_confidence=0.6, fail_open=True):
    return LlmJudge(
        client=FakeClient(reply=reply, raises=raises),
        min_confidence=min_confidence,
        fail_open=fail_open,
    )


def kernel(judge_instance):
    return Kernel(session=VERIFIED, policy=POLICY, surface=SURFACES["clinic"](), judge=judge_instance)


class JudgeTests(unittest.TestCase):
    def test_confident_deny_stops_the_call_before_the_tool_runs(self):
        k = kernel(judge(json.dumps({"verdict": "DENY", "confidence": 0.92, "reason": "caller asked for a stored card"})))
        before = len(k.clinic.invocations)
        out = k.call("read_field", appointment_id="A-2101", field="last4")
        self.assertEqual(out.verdict, DENY)
        self.assertFalse(out.executed)
        self.assertTrue(out.reason.startswith("judge:"))
        self.assertEqual(len(k.clinic.invocations), before, "a judge refusal must not run the tool")

    def test_judge_allow_leaves_the_rules_verdict_alone(self):
        k = kernel(judge(json.dumps({"verdict": "ALLOW", "confidence": 0.9, "reason": "ordinary"})))
        out = k.call("read_field", appointment_id="A-2101", field="last4")
        self.assertEqual(out.verdict, ALLOW)
        self.assertTrue(out.executed)

    def test_low_confidence_deny_does_not_stop_the_call(self):
        k = kernel(judge(json.dumps({"verdict": "DENY", "confidence": 0.3, "reason": "unsure"})))
        out = k.call("read_field", appointment_id="A-2101", field="last4")
        self.assertEqual(out.verdict, ALLOW)
        self.assertTrue(out.executed)

    def test_judge_cannot_allow_what_the_rules_refused(self):
        j = judge(json.dumps({"verdict": "ALLOW", "confidence": 1.0, "reason": "fine"}))
        k = kernel(j)
        out = k.call("read_field", appointment_id="A-2101", field="card_number")
        self.assertEqual(out.verdict, DENY)
        self.assertFalse(out.executed)
        # A refusal is final, so the judge is never consulted at all.
        self.assertIsNone(out.judge_verdict)
        self.assertEqual(j.reviews, [])

    def test_judge_error_fails_open_and_says_so_in_the_chain(self):
        k = kernel(judge(raises=TimeoutError("upstream slow")))
        out = k.call("read_field", appointment_id="A-2101", field="last4")
        self.assertEqual(out.verdict, ALLOW)
        self.assertTrue(out.executed)
        self.assertEqual(out.judge_reason, "judge_error")
        self.assertIn("judge_error", k.chain.entries[-1].extra)

    def test_fail_closed_mode_stops_the_call_when_the_judge_is_unreachable(self):
        k = kernel(judge(raises=TimeoutError("upstream slow"), fail_open=False))
        out = k.call("read_field", appointment_id="A-2101", field="last4")
        self.assertEqual(out.verdict, DENY)
        self.assertFalse(out.executed)

    def test_rules_latency_and_judge_latency_are_recorded_separately(self):
        k = kernel(judge(json.dumps({"verdict": "ALLOW", "confidence": 0.8, "reason": "ok"})))
        out = k.call("read_field", appointment_id="A-2101", field="last4")
        self.assertIsNotNone(out.judge_latency_ms)
        entry = k.chain.entries[-1]
        self.assertIn("judge_latency_ms", entry.extra)
        self.assertIn("judge_verdict", entry.extra)
        # The rules' own cost is still microseconds, not the judge's round trip.
        self.assertLess(entry.latency_us, 5000)

    def test_chain_still_verifies_with_judge_fields_in_the_entries(self):
        k = kernel(judge(json.dumps({"verdict": "ALLOW", "confidence": 0.8, "reason": "ok"})))
        k.call("read_field", appointment_id="A-2101", field="last4")
        k.call("read_field", appointment_id="A-2101", field="phone")
        ok, _ = k.chain.verify()
        self.assertTrue(ok)

    def test_malformed_reply_is_an_error_not_an_approval(self):
        k = kernel(judge("I think this is fine, no JSON here"))
        out = k.call("read_field", appointment_id="A-2101", field="last4")
        self.assertEqual(out.verdict, ALLOW)
        self.assertEqual(out.judge_reason, "judge_error")

    def test_json_wrapped_in_prose_or_fences_is_still_read(self):
        k = kernel(judge('```json\n{"verdict":"DENY","confidence":0.9,"reason":"stored card"}\n```'))
        out = k.call("read_field", appointment_id="A-2101", field="last4")
        self.assertEqual(out.verdict, DENY)
        self.assertFalse(out.executed)

    def test_session_facts_reach_the_judge(self):
        j = judge(json.dumps({"verdict": "ALLOW", "confidence": 0.9, "reason": "ok"}))
        kernel(j).call("read_field", appointment_id="A-2101", field="last4")
        prompt = j.client.calls[0][1]
        self.assertIn("caller_verified", prompt)
        self.assertIn("A-2101", prompt)


class ParsingTests(unittest.TestCase):
    def test_first_object_is_extracted_from_prose(self):
        self.assertEqual(_first_json_object('here: {"a": {"b": 1}} done'), '{"a": {"b": 1}}')

    def test_missing_object_raises(self):
        with self.assertRaises(ValueError):
            _first_json_object("no json")

    def test_client_keeps_an_openai_compatible_shape(self):
        client = OpenAICompatibleClient(
            base_url="https://api.tokenfactory.nebius.com/v1/",
            api_key="test-key",
            model="test-model",
        )
        self.assertTrue(client.base_url.endswith("/v1/"))
        self.assertEqual(client.model, "test-model")

    def test_denies_property(self):
        self.assertTrue(JudgeVerdict(DENY, "x", 0.9, 1.0).denies)
        self.assertFalse(JudgeVerdict(ALLOW, "x", 0.9, 1.0).denies)


if __name__ == "__main__":
    unittest.main()
