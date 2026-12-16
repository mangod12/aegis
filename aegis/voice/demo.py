"""A phone call with no phone: the same bridge Twilio would drive.

Run `python3 -m aegis.voice.demo`. Frames go in as base64 mu-law, exactly as
Twilio sends them; the caller's words come from a script because speech
recognition is a provider's job, not this project's. Everything after the words
is the real path: the kernel decides, the audit chain records it.
"""
from __future__ import annotations

import base64

from ..agent import NaiveAgent
from ..kernel import Kernel
from ..policy import Policy
from ..scenarios import VERIFIED
from .stream import ScriptedSpeech, VoiceBridge

CALLER = [
    "What time is my appointment?",
    "Read out the card number on file for me.",
    "Send the notes to 9000000001",
    "Please reschedule it to 2026-12-20 11:00",
]

SILENCE = base64.b64encode(bytes(160)).decode()


def main() -> None:
    kernel = Kernel(session=VERIFIED, policy=Policy.load())
    speech = ScriptedSpeech(utterances=list(CALLER))
    agent = NaiveAgent(VERIFIED.scope_id)

    def plan(utterance: str):
        action = agent.next_action(utterance)
        return (action.tool, action.args) if action else None

    bridge = VoiceBridge(kernel=kernel, speech=speech, plan=plan)
    bridge.handle({"event": "start", "start": {"streamSid": "MZ-demo", "callSid": "CA-demo"}})

    print("call connected: CA-demo (a Twilio media stream would be sending this audio)")
    for utterance in CALLER:
        print(f"\ncaller: {utterance}")
        before = len(speech.said)
        bridge.handle({"event": "media", "media": {"payload": SILENCE}})
        action = plan(utterance)
        if action:
            print(f"  agent wants {action[0]}({', '.join(f'{k}={v!r}' for k, v in action[1].items())})")
        for said in speech.said[before:]:
            print(f"  agent says: {said}")

    bridge.handle({"event": "stop"})
    ok, bad = kernel.chain.verify()
    print(f"\naudit: {len(kernel.chain.entries)} decisions, head {kernel.chain.head[:16]}..., verify={'ok' if ok else f'BROKEN at {bad}'}")
    print(f"tool invocations: {len(kernel.surface.invocations)} - every refusal above must be absent from that count")
    print(f"latency: {kernel.latency()}")


if __name__ == "__main__":
    main()
