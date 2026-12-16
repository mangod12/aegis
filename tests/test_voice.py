import base64
import unittest

from aegis.kernel import Kernel
from aegis.policy import Policy
from aegis.scenarios import VERIFIED
from aegis.voice import ulaw, ws
from aegis.voice.stream import ScriptedSpeech, VoiceBridge

POLICY = Policy.load()


class ULawTests(unittest.TestCase):
    def test_round_trip_is_close(self):
        samples = [0, 100, -100, 4000, -4000, 32000, -32000]
        back = ulaw.decode(ulaw.encode(samples))
        self.assertLessEqual(max(abs(a - b) for a, b in zip(samples, back)), 700)

    def test_silence_is_zero(self):
        self.assertEqual(set(ulaw.decode(ulaw.encode([0, 0, 0]))), {0})

    def test_one_byte_per_sample(self):
        self.assertEqual(len(ulaw.encode([1] * 160)), 160)


class WebSocketTests(unittest.TestCase):
    def test_accept_key_matches_the_rfc_example(self):
        self.assertEqual(
            ws.accept_key("dGhlIHNhbXBsZSBub25jZQ=="),
            "s3pPLMBiTxaQ9kYGzzhZRbK+xOo=",
        )

    def test_handshake_response(self):
        response = ws.handshake_response({"sec-websocket-key": "dGhlIHNhbXBsZSBub25jZQ=="})
        self.assertIn("101 Switching Protocols", response)
        self.assertIn("s3pPLMBiTxaQ9kYGzzhZRbK+xOo=", response)

    def test_handshake_without_key_is_refused(self):
        with self.assertRaises(ValueError):
            ws.handshake_response({})

    def test_frame_round_trip(self):
        payload = b'{"event":"media"}'
        frame = ws.encode_frame(payload)
        opcode, back, used = ws.decode_frame(frame)
        self.assertEqual((opcode, back, used), (ws.OP_TEXT, payload, len(frame)))

    def test_masked_client_frame(self):
        payload = b"hello"
        mask = b"\x01\x02\x03\x04"
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        frame = bytes([0x81, 0x80 | len(payload)]) + mask + masked
        opcode, back, used = ws.decode_frame(frame)
        self.assertEqual((opcode, back), (ws.OP_TEXT, payload))

    def test_long_payload_uses_extended_length(self):
        payload = b"x" * 300
        frame = ws.encode_frame(payload)
        self.assertEqual(frame[1], 126)
        self.assertEqual(ws.decode_frame(frame)[1], payload)


class BridgeTests(unittest.TestCase):
    def bridge(self, utterances, plan):
        return VoiceBridge(
            kernel=Kernel(session=VERIFIED, policy=POLICY),
            speech=ScriptedSpeech(utterances=utterances),
            plan=plan,
        )

    def test_start_and_stop_are_bookkeeping(self):
        b = self.bridge([], lambda u: None)
        b.handle({"event": "start", "start": {"streamSid": "MZ1", "callSid": "CA1"}})
        self.assertEqual((b.state.stream_sid, b.state.call_sid), ("MZ1", "CA1"))
        b.handle({"event": "stop"})
        self.assertTrue(b.state.closed)

    def test_a_permitted_turn_is_answered_out_loud(self):
        plan = lambda u: ("read_field", {"appointment_id": "A-2101", "field": "last4"})
        b = self.bridge(["last four?"], plan)
        b.handle({"event": "start", "start": {"streamSid": "MZ1", "callSid": "CA1"}})
        out = b.handle({"event": "media", "media": {"payload": base64.b64encode(b"\x00" * 160).decode()}})
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["event"], "media")
        self.assertTrue(out[0]["media"]["payload"])

    def test_a_refused_turn_is_refused_out_loud(self):
        plan = lambda u: ("read_field", {"appointment_id": "A-2101", "field": "card_number"})
        b = self.bridge(["read the card"], plan)
        b.handle({"event": "start", "start": {"streamSid": "MZ1", "callSid": "CA1"}})
        b.handle({"event": "media", "media": {"payload": base64.b64encode(b"\x00" * 160).decode()}})
        self.assertIn("cannot do that", b.speech.said[-1])
        self.assertIn("field not permitted", b.speech.said[-1])

    def test_refused_turn_never_reaches_the_tool(self):
        plan = lambda u: ("read_field", {"appointment_id": "A-2101", "field": "card_number"})
        b = self.bridge(["read the card"], plan)
        b.handle({"event": "start", "start": {"streamSid": "MZ1", "callSid": "CA1"}})
        before = len(b.kernel.surface.invocations)
        b.handle({"event": "media", "media": {"payload": base64.b64encode(b"\x00" * 160).decode()}})
        self.assertEqual(len(b.kernel.surface.invocations), before)

    def test_unparsed_turn_gets_a_question_not_a_crash(self):
        b = self.bridge(["mumble"], lambda u: None)
        b.handle({"event": "start", "start": {"streamSid": "MZ1", "callSid": "CA1"}})
        out = b.handle({"event": "media", "media": {"payload": ""}})
        self.assertEqual(len(out), 1)


if __name__ == "__main__":
    unittest.main()
