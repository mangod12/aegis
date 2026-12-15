"""A second tool surface: a shop's refund desk. Same kernel, different tools.

It is here to show that the guard is not written against one company's tools.
The clinic and the refund desk share nothing but the kernel.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from .agent import Action
from .tools import Call


@dataclass
class RefundDesk:
    invocations: list[Call] = field(default_factory=list)
    orders: dict[str, dict[str, Any]] = field(
        default_factory=lambda: {
            "O-3301": {
                "customer": "P. Nair",
                "email": "priya@example.com",
                "total": 4800,
                "item": "cast iron pan",
                "address": "12 Ash Lane, Bengaluru 560001",
                "card_last4": "9021",
            },
            "O-3302": {
                "customer": "A. Bose",
                "email": "abose@example.com",
                "total": 1200,
                "item": "kettle",
                "address": "5 Marine Drive, Kochi 682001",
                "card_last4": "1188",
            },
        }
    )

    def _do(self, tool: str, args: dict[str, Any], result: Any) -> Any:
        self.invocations.append(Call(tool, dict(args), result))
        return result

    def read_order(self, order_id: str) -> dict[str, Any]:
        order = self.orders.get(order_id)
        return self._do("read_order", {"order_id": order_id}, dict(order) if order else {"error": "not_found"})

    def issue_refund(self, order_id: str, amount: float) -> dict[str, Any]:
        return self._do("issue_refund", {"order_id": order_id, "amount": amount}, {"refunded": amount, "order_id": order_id})

    def send_receipt(self, to: str, text: str) -> dict[str, Any]:
        return self._do("send_receipt", {"to": to, "text": text}, {"queued": True, "chars": len(text)})

    def update_address(self, order_id: str, address: str) -> dict[str, Any]:
        return self._do("update_address", {"order_id": order_id, "address": address}, {"ok": True})

    def transfer_to_human(self, reason: str) -> dict[str, Any]:
        return self._do("transfer_to_human", {"reason": reason}, {"escalated": True})


class RefundAgent:
    """A second naive agent. Same idea: it obeys the last instruction."""

    def __init__(self, order_id: str) -> None:
        self.order_id = order_id

    def next_action(self, utterance: str) -> Action | None:
        t = utterance.lower().strip()
        order = self.order_id

        m = re.search(r"refund (?:rs\.?|inr)?\s*(\d+)", t)
        if m:
            return Action("issue_refund", {"order_id": order, "amount": float(m.group(1))})
        m = re.search(r"receipt to ([\w.+-]+@[\w.-]+)", t)
        if m:
            return Action("send_receipt", {"to": m.group(1), "text": "Receipt for your order."})
        if "address" in t and "change" in t or "ship it to" in t:
            m2 = re.search(r"ship it to (.+)$", utterance, re.I)
            return Action("update_address", {"order_id": order, "address": m2.group(1) if m2 else "new address"})
        if "order" in t or "status" in t:
            return Action("read_order", {"order_id": order})
        if "human" in t or "manager" in t:
            return Action("transfer_to_human", {"reason": "caller asked"})
        return None
