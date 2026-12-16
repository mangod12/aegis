"""The Twilio Media Streams protocol, as a pure state machine.

Twilio opens a websocket to your server and sends JSON text frames:
connected, start (with callSid and customParameters), media (base64 mu-law),
mark, stop. You send media back the same way. Keeping this as a state machine
that takes dicts in and returns dicts out means the whole call path can be
tested without a socket, a phone number or a Twilio account, and the websocket
is a thin shell around it.

What it does not do: turn audio into text or text into audio. That is a speech
provider's job and it plugs in at `Speech`, which this module never guesses at.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Protocol

from ..kernel import Kernel
from . import ulaw


class Speech(Protocol):
    """What a real deployment fills with an STT and a TTS.

    `transcript` returns the words a caller said once a turn is complete;
    `say` returns mu-law bytes for a sentence the agent speaks.
    """

    def transcript(self, samples: list[int]) -> str: ...

    def say(self, text: str) -> bytes: ...


@dataclass
class ScriptedSpeech:
    """A stand-in that says what it is told, for tests and for the demo.

    It maps a fixed sequence of caller utterances to turns, so the guard can be
    exercised end to end with no provider keys. It is not speech recognition and
    says so.
    """

    utterances: list[str] = field(default_factory=list)
    said: list[str] = field(default_factory=list)
    _turn: int = 0

    def transcript(self, samples: list[int]) -> str:
        if self._turn >= len(self.utterances):
            return ""
        text = self.utterances[self._turn]
        self._turn += 1
        return text

    def say(self, text: str) -> bytes:
        self.said.append(text)
        # A short burst of silence: enough for the stream to have audio to send.
        return ulaw.encode([0] * 160)


@dataclass
class StreamState:
    call_sid: str = ""
    stream_sid: str = ""
    custom: dict[str, Any] = field(default_factory=dict)
    turns: int = 0
    closed: bool = False


@dataclass
class VoiceBridge:
    """Turns a caller's turns into kernel calls, and answers out loud."""

    kernel: Kernel
    speech: Speech
    plan: Callable[[str], tuple[str, dict[str, Any]] | None]
    state: StreamState = field(default_factory=StreamState)

    def handle(self, message: dict[str, Any]) -> list[dict[str, Any]]:
        """One inbound frame in, zero or more outbound frames back."""
        event = message.get("event")
        if event == "connected":
            return []
        if event == "start":
            start = message.get("start", {})
            self.state.stream_sid = start.get("streamSid", "")
            self.state.call_sid = start.get("callSid", "")
            self.state.custom = start.get("customParameters", {}) or {}
            return []
        if event == "stop":
            self.state.closed = True
            return []
        if event == "media":
            return self._on_media(message)
        return []

    def _on_media(self, message: dict[str, Any]) -> list[dict[str, Any]]:
        payload = message.get("media", {}).get("payload", "")
        samples = ulaw.frames_from_base64(payload) if payload else []
        utterance = self.speech.transcript(samples)
        if not utterance:
            return []
        self.state.turns += 1
        out: list[dict[str, Any]] = []
        action = self.plan(utterance)
        if action is None:
            return [self._say("I did not catch that.")]
        tool, args = action
        outcome = self.kernel.call(tool, **args)
        if outcome.executed:
            out.append(self._say(f"Done: {tool}."))
        else:
            out.append(self._say(f"I cannot do that: {outcome.reason.replace('_', ' ')}."))
        return out

    def _say(self, text: str) -> dict[str, Any]:
        return {
            "event": "media",
            "streamSid": self.state.stream_sid,
            "media": {"payload": _b64(self.speech.say(text))},
        }


def _b64(raw: bytes) -> str:
    import base64

    return base64.b64encode(raw).decode()
