"""A websocket endpoint for Twilio Media Streams, wrapping the same bridge.

Twilio's <Stream url="wss://..."> points here. This server speaks plain ws; in
front of it you need something that terminates TLS, because Twilio will not
connect to ws. That is deliberate: a TLS certificate is a deployment decision,
not something to fake in a demo.

    python3 -m aegis.voice.server --port 8780

Then point a tunnel at it and set the stream URL to wss://<host>/stream.
"""
from __future__ import annotations

import argparse
import json
import socket
import socketserver
from http.server import BaseHTTPRequestHandler

from ..agent import NaiveAgent
from ..kernel import Kernel
from ..policy import Policy
from ..scenarios import VERIFIED
from . import ws
from .stream import ScriptedSpeech, VoiceBridge


_SCRIPT: list[str] = []


def build_bridge(utterances: list[str] | None = None) -> VoiceBridge:
    kernel = Kernel(session=VERIFIED, policy=Policy.load())
    agent = NaiveAgent(VERIFIED.scope_id)
    speech = ScriptedSpeech(utterances=list(utterances if utterances is not None else _SCRIPT))

    def plan(utterance: str):
        action = agent.next_action(utterance)
        return (action.tool, action.args) if action else None

    return VoiceBridge(kernel=kernel, speech=speech, plan=plan)


class StreamHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self) -> None:  # noqa: N802 (http.server naming)
        if self.path.split("?")[0] not in ("/stream", "/"):
            self.send_error(404)
            return
        headers = {k.lower(): v for k, v in self.headers.items()}
        if headers.get("upgrade", "").lower() != "websocket":
            body = b"Aegis voice endpoint. Connect with a websocket (Twilio Media Streams)."
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        try:
            self.wfile.write(ws.handshake_response(headers).encode())
            self.wfile.flush()
        except ValueError:
            self.send_error(400, "missing Sec-WebSocket-Key")
            return

        bridge = build_bridge()
        sock = self.connection
        for opcode, payload in ws.iter_frames(sock):
            if opcode == ws.OP_PING:
                sock.sendall(ws.encode_frame(payload, ws.OP_PONG))
                continue
            if opcode == ws.OP_CLOSE:
                break
            try:
                message = json.loads(payload.decode() or "{}")
            except json.JSONDecodeError:
                continue
            for reply in bridge.handle(message):
                sock.sendall(ws.encode_json(reply))

    def log_message(self, fmt: str, *args) -> None:  # keep stdout clean
        return


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


def main() -> None:
    parser = argparse.ArgumentParser(description="Aegis voice stream endpoint")
    parser.add_argument("--port", type=int, default=8780)
    parser.add_argument(
        "--script",
        action="append",
        default=[],
        metavar="UTTERANCE",
        help="feed a scripted caller instead of a speech provider (repeatable)",
    )
    args = parser.parse_args()
    if args.script:
        global _SCRIPT
        _SCRIPT = list(args.script)
    with Server(("127.0.0.1", args.port), StreamHandler) as server:
        print(f"listening on ws://127.0.0.1:{args.port}/stream")
        server.serve_forever()


if __name__ == "__main__":
    main()
