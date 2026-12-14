import unittest

from aegis.audit import Chain


def built(n=3):
    c = Chain()
    for i in range(n):
        c.add(call_id="c", tool=f"t{i}", verdict="ALLOW", reason="r", findings=[], latency_us=i)
    return c


class ChainTests(unittest.TestCase):
    def test_verifies(self):
        self.assertEqual(built().verify(), (True, None))

    def test_links(self):
        c = built()
        self.assertEqual(c.entries[0].prev_hash, "0" * 64)
        self.assertEqual(c.entries[1].prev_hash, c.entries[0].hash)

    def test_edit_detected(self):
        c = built()
        c.entries[1].verdict = "DENY"
        self.assertEqual(c.verify(), (False, 1))

    def test_delete_detected(self):
        c = built(4)
        del c.entries[1]
        self.assertFalse(c.verify()[0])

    def test_export_verifies_independently(self):
        c = built(4)
        exported = c.export()
        self.assertEqual(Chain.verify_export(exported), (True, None))

    def test_export_tamper_detected(self):
        c = built(4)
        exported = c.export()
        exported["entries"][2]["verdict"] = "DENY"
        self.assertFalse(Chain.verify_export(exported)[0])


if __name__ == "__main__":
    unittest.main()
