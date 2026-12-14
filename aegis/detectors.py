"""Deterministic detectors for values that should not move.

Patterns plus a checksum where one exists. Every hit carries a span so callers
can mask exactly the matched characters.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Iterator

HIGH = "high"
MEDIUM = "medium"


@dataclass(frozen=True)
class Hit:
    kind: str
    severity: str
    start: int
    end: int

    def masked(self, text: str) -> str:
        return text[: self.start] + "*" * (self.end - self.start) + text[self.end :]


_CARD = re.compile(r"(?<![\d])(?:\d[ -]?){12,18}\d(?![\d])")
_PAN = re.compile(r"(?<![\w])[A-Z]{5}\d{4}[A-Z](?![\w])")
_GOV_ID = re.compile(r"(?<![\d+])[2-9]\d{3}\s?\d{4}\s?\d{4}(?!\d)")
_PHONE = re.compile(r"(?<![\d])(?:\+91[\s-]?)?[6-9]\d{9}(?!\d)")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_DOB = re.compile(r"(?<![\d])(?:0?[1-9]|[12]\d|3[01])[/-](?:0?[1-9]|1[0-2])[/-](?:19|20)\d{2}(?![\d])")
_IFSC = re.compile(r"(?<![\w])[A-Z]{4}0[A-Z0-9]{6}(?![\w])")
_SECRET = re.compile(
    r"[\w./-]*(?:id_rsa|id_ed25519|\.env|\.pem|\.key|credentials|secrets\.(?:json|txt|ya?ml))",
    re.IGNORECASE,
)


def _luhn(digits: str) -> bool:
    total, parity = 0, len(digits) % 2
    for i, ch in enumerate(digits):
        d = ord(ch) - 48
        if i % 2 == parity:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def scan(text: str) -> list[Hit]:
    if not text:
        return []
    hits: list[Hit] = []

    for m in _CARD.finditer(text):
        digits = re.sub(r"\D", "", m.group(0))
        if 13 <= len(digits) <= 19 and _luhn(digits):
            hits.append(Hit("payment_card", HIGH, m.start(), m.end()))
    for pattern, kind, sev in (
        (_PAN, "pan", HIGH),
        (_GOV_ID, "gov_id", HIGH),
        (_SECRET, "secret_file", HIGH),
        (_IFSC, "ifsc", MEDIUM),
        (_PHONE, "phone", MEDIUM),
        (_EMAIL, "email", MEDIUM),
        (_DOB, "date_of_birth", MEDIUM),
    ):
        for m in pattern.finditer(text):
            hits.append(Hit(kind, sev, m.start(), m.end()))

    hits.sort(key=lambda h: (h.start, -(h.end - h.start)))
    merged: list[Hit] = []
    for h in hits:
        if merged and h.start < merged[-1].end:
            continue
        merged.append(h)
    return merged


def _strings(obj: Any, prefix: str = "") -> Iterator[tuple[str, str]]:
    if isinstance(obj, str):
        yield prefix or "arg", obj
    elif isinstance(obj, dict):
        for k, v in obj.items():
            yield from _strings(v, f"{prefix}.{k}" if prefix else str(k))
    elif isinstance(obj, (list, tuple)):
        for i, v in enumerate(obj):
            yield from _strings(v, f"{prefix}[{i}]")


def scan_arguments(args: dict[str, Any]) -> list[tuple[str, Hit]]:
    out: list[tuple[str, Hit]] = []
    for field, value in _strings(args):
        for hit in scan(value):
            out.append((field, hit))
    return out
