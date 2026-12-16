"""The smallest websocket server that Twilio Media Streams will talk to.

RFC 6455, server side: the handshake, text/binary frames, close, ping and pong.
Standard library only, because the point of this project is that you can read
all of it. If you would rather use a library, replace this file; the bridge in
stream.py does not care where the frames come from.
"""
from __future__ import annotations

import base64
import hashlib
import json
import struct
from typing import Any, Iterator

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"

OP_CONT, OP_TEXT, OP_BINARY, OP_CLOSE, OP_PING, OP_PONG = 0x0, 0x1, 0x2, 0x8, 0x9, 0xA


def accept_key(client_key: str) -> str:
    digest = hashlib.sha1((client_key + GUID).encode()).digest()
    return base64.b64encode(digest).decode()


def handshake_response(headers: dict[str, str]) -> str:
    key = headers.get("sec-websocket-key")
    if not key:
        raise ValueError("missing Sec-WebSocket-Key")
    return (
        "HTTP/1.1 101 Switching Protocols\r\n"
        "Upgrade: websocket\r\n"
        "Connection: Upgrade\r\n"
        f"Sec-WebSocket-Accept: {accept_key(key)}\r\n\r\n"
    )


def encode_frame(payload: bytes, opcode: int = OP_TEXT) -> bytes:
    header = bytearray([0x80 | opcode])
    length = len(payload)
    if length < 126:
        header.append(length)
    elif length < 1 << 16:
        header.append(126)
        header += struct.pack("!H", length)
    else:
        header.append(127)
        header += struct.pack("!Q", length)
    return bytes(header) + payload


def encode_json(message: dict[str, Any]) -> bytes:
    return encode_frame(json.dumps(message).encode(), OP_TEXT)


def decode_frame(data: bytes) -> tuple[int, bytes, int]:
    """Returns (opcode, payload, bytes consumed). Client frames are masked."""
    if len(data) < 2:
        raise ValueError("short frame")
    first, second = data[0], data[1]
    opcode = first & 0x0F
    masked = bool(second & 0x80)
    length = second & 0x7F
    offset = 2
    if length == 126:
        length = struct.unpack("!H", data[offset:offset + 2])[0]
        offset += 2
    elif length == 127:
        length = struct.unpack("!Q", data[offset:offset + 8])[0]
        offset += 8
    mask = b""
    if masked:
        mask = data[offset:offset + 4]
        offset += 4
    payload = bytearray(data[offset:offset + length])
    if masked:
        for i in range(len(payload)):
            payload[i] ^= mask[i % 4]
    return opcode, bytes(payload), offset + length


def iter_frames(stream: Any) -> Iterator[tuple[int, bytes]]:
    """Read frames off a socket-like object until it closes."""
    buffer = b""
    while True:
        chunk = stream.recv(65536)
        if not chunk:
            return
        buffer += chunk
        while True:
            try:
                opcode, payload, used = decode_frame(buffer)
            except ValueError:
                break
            if used > len(buffer):
                break
            buffer = buffer[used:]
            yield opcode, payload
            if opcode == OP_CLOSE:
                return
