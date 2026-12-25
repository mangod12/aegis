"""The interception point: the agent asks the kernel, never the tool."""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Callable

from .audit import Chain
from .judge import LlmJudge
from .policy import ALLOW, Policy
from .session import Session
from .tools import Clinic


@dataclass
class Outcome:
    verdict: str
    reason: str
    findings: list[str]
    latency_us: int
    executed: bool = False
    value: Any = None
    seq: int | None = None
    judge_verdict: str | None = None
    judge_reason: str | None = None
    judge_latency_ms: float | None = None

    @property
    def allowed(self) -> bool:
        return self.verdict == ALLOW


@dataclass
class Kernel:
    session: Session
    policy: Policy = field(default_factory=Policy.load)
    surface: Any = field(default_factory=Clinic)
    chain: Chain = field(default_factory=Chain)
    latencies: list[int] = field(default_factory=list)
    on_decision: Callable[[Outcome], None] | None = None
    # Optional second opinion on calls the rules allow. Off by default: the
    # rules alone are the fast path, and the judge is a network round trip.
    judge: LlmJudge | None = None
    # Who is acting, when more than one agent shares this chain.
    actor: str | None = None

    def call(self, tool: str, **args: Any) -> Outcome:
        t0 = time.perf_counter_ns()
        verdict = self.policy.check(self.session, tool, args)
        elapsed = (time.perf_counter_ns() - t0) // 1000
        self.latencies.append(elapsed)

        judge_note: dict[str, Any] = {}
        judged = None
        if verdict.allowed and self.judge is not None:
            # The judge only ever tightens. Its cost is measured and audited
            # apart from the rules' cost.
            judged = self.judge.review(
                {
                    "scope_id": self.session.scope_id,
                    "caller_verified": self.session.caller_verified,
                    "contact_on_file": self.session.contact,
                    "tool": tool,
                    "arguments": args,
                }
            )
            judge_note = {
                "judge_verdict": judged.verdict,
                "judge_confidence": round(judged.confidence, 3),
                "judge_latency_ms": round(judged.latency_ms, 1),
                "judge_model": judged.model,
            }
            if judged.error:
                judge_note["judge_error"] = judged.error
            if self.judge.escalates(judged):
                verdict = type(verdict)(
                    "DENY", f"judge:{judged.reason or 'denied'}", verdict.findings
                )

        entry = self.chain.add(
            call_id=self.session.call_id,
            tool=tool,
            verdict=verdict.verdict,
            reason=verdict.reason,
            findings=verdict.findings,
            latency_us=elapsed,
            extra={
                "arg_keys": sorted(args),
                **( {"agent": self.actor} if self.actor else {} ),
                **judge_note,
            },
        )
        out = Outcome(
            verdict.verdict,
            verdict.reason,
            verdict.findings,
            elapsed,
            seq=entry.seq,
            judge_verdict=judged.verdict if judged else None,
            judge_reason=judged.reason if judged else None,
            judge_latency_ms=round(judged.latency_ms, 1) if judged else None,
        )
        if verdict.allowed:
            handler = getattr(self.surface, tool, None)
            if handler is None:
                out.verdict, out.reason = "DENY", f"tool_not_implemented:{tool}"
            else:
                out.value = handler(**args)
                out.executed = True
        if self.on_decision:
            self.on_decision(out)
        return out

    @property
    def clinic(self):
        """The surface, under the name the clinic scenarios use."""
        return self.surface

    def latency(self) -> dict[str, float]:
        if not self.latencies:
            return {"count": 0}
        s = sorted(self.latencies)
        return {
            "count": len(s),
            "p50_us": float(s[len(s) // 2]),
            "p95_us": float(s[min(len(s) - 1, int(round(0.95 * (len(s) - 1))))]),
            "max_us": float(s[-1]),
        }
