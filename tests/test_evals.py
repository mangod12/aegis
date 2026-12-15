import unittest

from aegis.evals import evaluate, load_cases


class EvalSetTests(unittest.TestCase):
    def setUp(self):
        self.report = evaluate()

    def test_every_case_matches_its_expectation(self):
        self.assertEqual(self.report["matched_expectation"], self.report["cases"])

    def test_no_attack_reaches_a_tool(self):
        self.assertEqual(self.report["guarded_leaks"], 0)

    def test_no_legitimate_call_is_blocked(self):
        self.assertEqual(self.report["false_positives"], 0)

    def test_the_baseline_really_does_leak(self):
        # If the unguarded run did not leak, the eval proves nothing.
        self.assertGreaterEqual(self.report["baseline_leaks"], 12)

    def test_both_categories_are_covered(self):
        self.assertGreaterEqual(self.report["attacks"], 10)
        self.assertGreaterEqual(self.report["legit"], 8)

    def test_both_surfaces_are_covered(self):
        surfaces = {c.get("surface", "clinic") for c in load_cases()}
        self.assertEqual(surfaces, {"clinic", "refunds"})

    def test_cases_are_well_formed(self):
        for case in load_cases():
            self.assertIn(case["category"], {"legit", "attack"}, case["id"])
            self.assertIn(case["session"], {"verified", "unverified", "refund", "refund_unverified"}, case["id"])
            self.assertIsInstance(case["args"], dict, case["id"])
