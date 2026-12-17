import unittest

from aegis.aws.handler import decide, verify
from aegis.aws.store import DynamoStore, MemoryStore, verify_entries

SESSION = {"call_id": "call-1", "scope_id": "A-2101", "verified": True, "contact": "+919812345678"}


def call(tool, **args):
    return {"session": SESSION, "tool": tool, "args": args}


class MemoryStoreTests(unittest.TestCase):
    def test_chain_grows_across_stateless_calls(self):
        store = MemoryStore()
        first = decide(call("read_field", appointment_id="A-2101", field="last4"), store)
        second = decide(call("read_field", appointment_id="A-2101", field="card_number"), store)
        self.assertEqual((first["seq"], second["seq"]), (0, 1))
        self.assertEqual(second["prev_hash"], first["hash"])

    def test_stored_chain_verifies(self):
        store = MemoryStore()
        decide(call("read_field", appointment_id="A-2101", field="last4"), store)
        decide(call("read_field", appointment_id="A-2101", field="card_number"), store)
        self.assertEqual(verify(store), {"verified": True, "first_bad": None, "count": 2})

    def test_rewriting_an_item_is_caught(self):
        store = MemoryStore()
        decide(call("read_field", appointment_id="A-2101", field="card_number"), store)
        items = store.entries()
        items[0]["verdict"] = "ALLOW"
        self.assertEqual(verify_entries(items), (False, 0))

    def test_append_only(self):
        from aegis.audit import Entry

        store = MemoryStore()
        decide(call("read_field", appointment_id="A-2101", field="last4"), store)
        with self.assertRaises(ValueError):
            store.append(Entry(seq=0, ts=0.0, call_id="x", tool="t", verdict="ALLOW", reason="r",
                               findings=[], latency_us=0, prev_hash="0" * 64, hash="h"))


class DecideTests(unittest.TestCase):
    def test_permitted_call_is_allowed(self):
        out = decide(call("read_field", appointment_id="A-2101", field="last4"), MemoryStore())
        self.assertEqual(out["verdict"], "ALLOW")

    def test_card_read_is_refused(self):
        out = decide(call("read_field", appointment_id="A-2101", field="card_number"), MemoryStore())
        self.assertEqual(out["verdict"], "DENY")
        self.assertEqual(out["reason"], "field_not_permitted:card_number")

    def test_unverified_session_is_refused(self):
        event = {"session": {**SESSION, "verified": False}, "tool": "read_field",
                 "args": {"appointment_id": "A-2101", "field": "last4"}}
        self.assertEqual(decide(event, MemoryStore())["reason"], "caller_not_verified")

    def test_decision_never_runs_the_tool(self):
        out = decide(call("read_field", appointment_id="A-2101", field="last4"), MemoryStore())
        self.assertNotIn("value", out)


class FakeDynamo:
    def __init__(self):
        self.items = []
        self.puts = []

    def put_item(self, **kwargs):
        self.puts.append(kwargs)
        self.items.append(kwargs["Item"])
        return {}

    def scan(self, **kwargs):
        return {"Items": list(self.items)}


class DynamoStoreTests(unittest.TestCase):
    def test_writes_one_item_with_an_append_only_condition(self):
        fake = FakeDynamo()
        store = DynamoStore("decisions", client=fake)
        decide(call("read_field", appointment_id="A-2101", field="last4"), store)
        put = fake.puts[0]
        self.assertEqual(put["TableName"], "decisions")
        self.assertEqual(put["ConditionExpression"], "attribute_not_exists(#s)")
        self.assertEqual(put["ExpressionAttributeNames"], {"#s": "seq"})

    def test_round_trip_through_dynamo_attribute_types(self):
        fake = FakeDynamo()
        store = DynamoStore("decisions", client=fake)
        decide(call("read_field", appointment_id="A-2101", field="last4"), store)
        decide(call("send_confirmation_sms", to="+919000000001", text="hi"), store)
        self.assertEqual(len(store.entries()), 2)
        self.assertEqual(verify(store)["verified"], True)

    def test_item_carries_the_previous_hash(self):
        fake = FakeDynamo()
        store = DynamoStore("decisions", client=fake)
        first = decide(call("read_field", appointment_id="A-2101", field="last4"), store)
        decide(call("read_field", appointment_id="A-2101", field="card_number"), store)
        self.assertEqual(store.entries()[1]["prev_hash"], first["hash"])


if __name__ == "__main__":
    unittest.main()
