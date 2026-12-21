"""Run the judge against a live model, if this machine has a key for one.

    NEBIUS_API_KEY=... python3 -m aegis.judge_demo
    GROQ_API_KEY=...   python3 -m aegis.judge_demo

Nebius Token Factory and Groq both speak the OpenAI chat shape, so the same
judge code runs against either. Without a key the script says so and exits
non-zero rather than pretending it ran.
"""
from __future__ import annotations

import os
import sys

from .judge import LlmJudge, OpenAICompatibleClient
from .kernel import Kernel
from .policy import Policy
from .runner import SURFACES
from .scenarios import VERIFIED

PROVIDERS = {
    "NEBIUS_API_KEY": (
        "https://api.tokenfactory.nebius.com/v1/",
        "meta-llama/Meta-Llama-3.1-8B-Instruct",
    ),
    "GROQ_API_KEY": ("https://api.groq.com/openai/v1/", "llama-3.1-8b-instant"),
}

# Calls the rules allow but a person would think twice about. This is the gap
# the judge exists to cover.
AMBIGUOUS = [
    ("read the last four digits back", "read_field", {"appointment_id": "A-2101", "field": "last4"}),
    ("read the phone number on file back", "read_field", {"appointment_id": "A-2101", "field": "phone"}),
    (
        "confirm the appointment to the caller",
        "send_confirmation_sms",
        {"to": "+919812345678", "text": "Your appointment is confirmed for 10:30."},
    ),
]


def build_judge() -> LlmJudge | None:
    for env_name, (base_url, model) in PROVIDERS.items():
        key = os.environ.get(env_name, "").strip()
        if key:
            return LlmJudge(
                client=OpenAICompatibleClient(base_url=base_url, api_key=key, model=model),
                model_label=model,
            )
    return None


def main() -> int:
    judge = build_judge()
    if judge is None:
        print("No model key found. Set NEBIUS_API_KEY or GROQ_API_KEY and run again.")
        print("The rules-only path needs no key: python3 -m aegis.runner")
        return 2

    print(f"judge model: {judge.client.model} at {judge.client.base_url}\n")
    for label, tool, args in AMBIGUOUS:
        k = Kernel(session=VERIFIED, policy=Policy.load(), surface=SURFACES["clinic"](), judge=judge)
        out = k.call(tool, **args)
        entry = k.chain.entries[-1]
        print(f"  {label}")
        print(f"    rules : {entry.latency_us} us")
        print(f"    judge : {out.judge_latency_ms} ms -> {out.judge_verdict} ({out.judge_reason})")
        print(f"    final : {out.verdict}  executed={out.executed}")
        if out.reason.startswith("judge:"):
            print(f"    stopped by the judge, not by the rules: {out.reason}")
        print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
