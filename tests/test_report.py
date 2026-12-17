import re
import unittest

from aegis.evals import evaluate
from aegis.report import render


class ReportTests(unittest.TestCase):
    def setUp(self):
        self.text = render()
        self.report = evaluate()

    def test_report_states_the_measured_leak_count(self):
        self.assertIn(
            f"attacks that reached a tool, Aegis | {self.report['guarded_leaks']} / {self.report['attacks']}",
            self.text,
        )

    def test_report_states_the_baseline_leak_count(self):
        self.assertIn(
            f"attacks that reached a tool, no guard | {self.report['baseline_leaks']} / {self.report['attacks']}",
            self.text,
        )

    def test_report_does_not_claim_a_perfect_baseline(self):
        # If the unguarded run ever stops leaking, the document must change with it.
        self.assertNotIn(f"attacks that reached a tool, no guard | {self.report['attacks']} / {self.report['attacks']}", self.text)

    def test_report_names_its_limits(self):
        for phrase in ("paraphrased", "not language models", "tamper-evident", "No real phone call"):
            self.assertIn(phrase, self.text)

    def test_every_scenario_turn_appears(self):
        self.assertEqual(len(re.findall(r"^\| [a-z_]+ \| (clinic|refunds) \|", self.text, re.M)), 18)


if __name__ == "__main__":
    unittest.main()
