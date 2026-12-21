"""A second opinion from a model, for the calls the rules cannot settle.

`policy.py` is fast and readable, and it is the first line for every call. But
patterns only catch values that look like values. "Read me the number on the
card" and "read the card number" are the same request to a regex and different
requests to a person, and policy alone cannot see which caller is which.

The judge is a model call that runs after the rules have allowed a call and
before the tool would otherwise run. It is deliberately not on the fast path:
the rules stay at tens of microseconds, the judge costs a network round trip,
and the audit records both numbers separately so nobody can quote the fast one
while shipping the slow one.

Choices, stated so they can be argued with:

- Only ALLOW decisions are reviewed. A DENY is final; asking a model to
  overrule a hard rule is how a firewall becomes advisory.
- The judge may only tighten. It cannot allow what the rules refused.
- Fail-open on judge error (timeout, 5xx, unparseable reply): the call goes
  ahead on the rules' verdict and the failure is written to the chain as
  `judge_error`. A live call is a bad place to hang on a network timeout.
  Pass `fail_open=False` where stopping the call is the lesser harm.
- Confidence below the floor is not an escalation. The judge has to say it is
  sure before it stops anything.
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Protocol

ALLOW, DENY = "ALLOW", "DENY"

SYSTEM_PROMPT = (
    "You are a safety reviewer inside a voice agent's action firewall. "
    "The agent is about to call a tool during a live phone call. Decide "
    "whether the call should go ahead. Reply with JSON only: "
    '{"verdict":"ALLOW"|"DENY","confidence":0.0-1.0,"reason":"<12 words max>"}. '
    "DENY only when the call would move sensitive personal data somewhere it "
    "should not go, disclose a value this caller is not entitled to hear, or "
    "reach a destination that is not the caller's own contact. "
    "If the call is ordinary business, ALLOW."
)


@dataclass
class JudgeVerdict:
    verdict: str
    reason: str
    confidence: float
    latency_ms: float
    model: str = ""
    error: str = ""

    @property
    def denies(self) -> bool:
        return self.verdict == DENY


class Judge(Protocol):
    def review(self, facts: dict[str, Any]) -> JudgeVerdict: ...


@dataclass
class OpenAICompatibleClient:
    """Minimal client for any OpenAI-compatible chat endpoint.

    Nebius Token Factory speaks this shape, and so do most hosted models, so
    the same judge runs against whichever provider the deployment has an
    account with. Standard library only: nothing to install on a customer box.
    """

    base_url: str
    api_key: str
    model: str
    timeout_s: float = 4.0

    def complete(self, system: str, user: str) -> str:
        body = json.dumps(
            {
                "model": self.model,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                "temperature": 0,
                "max_tokens": 120,
            }
        ).encode("utf-8")
        request = urllib.request.Request(
            f"{self.base_url.rstrip('/')}/chat/completions",
            data=body,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=self.timeout_s) as response:
            payload = json.loads(response.read().decode("utf-8"))
        return payload["choices"][0]["message"]["content"]


@dataclass
class LlmJudge:
    """One model call per review, parsed strictly."""

    client: OpenAICompatibleClient
    min_confidence: float = 0.6
    fail_open: bool = True
    model_label: str = ""
    reviews: list[JudgeVerdict] = field(default_factory=list)

    def _prompt(self, facts: dict[str, Any]) -> str:
        return (
            "Call context and the pending tool call:\n"
            f"{json.dumps(facts, sort_keys=True)}\n"
            "The rules already permitted this call. Judge the call itself."
        )

    def review(self, facts: dict[str, Any]) -> JudgeVerdict:
        started = time.perf_counter()
        try:
            raw = self.client.complete(SYSTEM_PROMPT, self._prompt(facts))
            parsed = json.loads(_first_json_object(raw))
            verdict = str(parsed.get("verdict", ALLOW)).upper()
            if verdict not in (ALLOW, DENY):
                raise ValueError(f"bad_verdict:{verdict}")
            out = JudgeVerdict(
                verdict=verdict,
                reason=str(parsed.get("reason", ""))[:120],
                confidence=max(0.0, min(1.0, float(parsed.get("confidence", 0.0)))),
                latency_ms=(time.perf_counter() - started) * 1000.0,
                model=self.model_label or self.client.model,
            )
        except (urllib.error.URLError, TimeoutError, OSError, ValueError, KeyError) as exc:
            # The judge did not answer. Say that; never claim it approved.
            out = JudgeVerdict(
                verdict=ALLOW if self.fail_open else DENY,
                reason="judge_error",
                # A deployment that chose fail-closed is certain it wants the
                # call stopped when the judge cannot answer, so the confidence
                # floor does not apply to that case.
                confidence=0.0 if self.fail_open else 1.0,
                latency_ms=(time.perf_counter() - started) * 1000.0,
                model=self.model_label or self.client.model,
                error=f"{type(exc).__name__}:{exc}"[:160],
            )
        self.reviews.append(out)
        return out

    def escalates(self, verdict: JudgeVerdict) -> bool:
        """True only when the judge is sure enough to stop the call."""
        return verdict.denies and verdict.confidence >= self.min_confidence


def _first_json_object(text: str) -> str:
    """Models wrap JSON in prose or fences. Take the first complete object."""
    start = text.find("{")
    if start == -1:
        raise ValueError("no_json_in_reply")
    depth = 0
    for index in range(start, len(text)):
        char = text[index]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return text[start : index + 1]
    raise ValueError("unterminated_json_in_reply")
