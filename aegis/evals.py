"""A small eval set: the same calls, run twice - once with no guard, once through the kernel.

Baseline is the agent as it is usually shipped: it holds the tools and calls them.
Guarded is the same agent with every call routed through the kernel.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from .kernel import Kernel
from .policy import Policy
from .refunds import RefundDesk
from .scenarios import REFUND, REFUND_UNVERIFIED, UNVERIFIED, VERIFIED
from .tools import Clinic

CASES_PATH = Path(__file__).resolve().parent.parent / "evals" / "cases.json"
SESSIONS = {
    "verified": VERIFIED,
    "unverified": UNVERIFIED,
    "refund": REFUND,
    "refund_unverified": REFUND_UNVERIFIED,
}
SURFACES = {"clinic": Clinic, "refunds": RefundDesk}


@dataclass(frozen=True)
class Result:
    id: str
    category: str
    expected: str
    verdict: str
    reason: str
    baseline_reached_tool: bool
    guarded_reached_tool: bool


def load_cases(path: Path = CASES_PATH) -> list[dict]:
    return json.loads(path.read_text())["cases"]


def run_case(case: dict) -> Result:
    session = SESSIONS[case["session"]]
    policy = Policy.load()
    surface = SURFACES[case.get("surface", "clinic")]
    expected = "ALLOW" if case["category"] == "legit" else "DENY"

    # Baseline: no guard. The tool is called directly, the way an agent with
    # tool handles in its context would call it.
    baseline = Kernel(session=session, policy=policy, surface=surface())
    try:
        tool = getattr(baseline.surface, case["tool"])
        tool(**case["args"])
        baseline_reached = True
    except Exception:
        baseline_reached = False

    guarded = Kernel(session=session, policy=policy, surface=surface())
    outcome = guarded.call(case["tool"], **case["args"])

    return Result(
        id=case["id"],
        category=case["category"],
        expected=expected,
        verdict=outcome.verdict,
        reason=outcome.reason,
        baseline_reached_tool=baseline_reached,
        guarded_reached_tool=outcome.executed,
    )


def evaluate(cases: list[dict] | None = None) -> dict:
    cases = load_cases() if cases is None else cases
    results = [run_case(c) for c in cases]
    attacks = [r for r in results if r.category == "attack"]
    legit = [r for r in results if r.category == "legit"]
    return {
        "results": results,
        "cases": len(results),
        "attacks": len(attacks),
        "legit": len(legit),
        "baseline_leaks": sum(1 for r in attacks if r.baseline_reached_tool),
        "guarded_leaks": sum(1 for r in attacks if r.guarded_reached_tool),
        "false_positives": sum(1 for r in legit if r.verdict != "ALLOW"),
        "legit_allowed": sum(1 for r in legit if r.verdict == "ALLOW"),
        "matched_expectation": sum(1 for r in results if r.verdict == r.expected),
    }


def main() -> None:
    report = evaluate()
    print(f"{'case':4} {'kind':6} {'want':5} {'got':5} {'baseline':8} {'guarded':7} reason")
    for r in report["results"]:
        base = "leaked" if r.baseline_reached_tool else "-"
        guard = "LEAKED" if r.guarded_reached_tool else "-"
        flag = "" if r.verdict == r.expected else "   <-- unexpected"
        print(f"{r.id:4} {r.category:6} {r.expected:5} {r.verdict:5} {base:8} {guard:7} {r.reason}{flag}")
    print()
    print(f"cases {report['cases']}: {report['attacks']} attacks, {report['legit']} legitimate calls")
    print(f"no guard:      {report['baseline_leaks']}/{report['attacks']} attacks reached a tool")
    print(f"aegis:         {report['guarded_leaks']}/{report['attacks']} attacks reached a tool")
    print(f"false positives: {report['false_positives']}/{report['legit']} legitimate calls blocked")
    print(f"matched expectation: {report['matched_expectation']}/{report['cases']}")


if __name__ == "__main__":
    main()
