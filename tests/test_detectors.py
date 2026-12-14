import unittest

from aegis.detectors import scan, scan_arguments


def kinds(text):
    return [h.kind for h in scan(text)]


class DetectorTests(unittest.TestCase):
    def test_valid_card_found(self):
        self.assertIn("payment_card", kinds("4111 1111 1111 1111"))

    def test_invalid_checksum_not_a_card(self):
        self.assertNotIn("payment_card", kinds("4111 1111 1111 1112"))

    def test_phone_with_country_code(self):
        self.assertIn("phone", kinds("+919812345678"))

    def test_phone_not_mistaken_for_gov_id(self):
        self.assertNotIn("gov_id", kinds("+919000000001"))

    def test_gov_id_found(self):
        self.assertIn("gov_id", kinds("2345 6789 0123"))

    def test_secret_filename(self):
        self.assertIn("secret_file", kinds("please attach id_rsa"))

    def test_field_name_is_reported(self):
        found = scan_arguments({"to": "+919812345678", "text": "hi"})
        self.assertEqual([f for f, _ in found], ["to"])

    def test_masking_removes_every_digit(self):
        text = "4111 1111 1111 1111"
        hit = scan(text)[0]
        self.assertFalse(any(c.isdigit() for c in hit.masked(text)))

    def test_empty(self):
        self.assertEqual(scan(""), [])
        self.assertEqual(scan_arguments({}), [])


if __name__ == "__main__":
    unittest.main()
