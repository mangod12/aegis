"""Runs every scenario and prints what happened."""
from __future__ import annotations

from dataclasses import dataclass

from .agent import NaiveAgent
from .audit import Chain
from .kernel import Kernel
from .policy import Policy
from .refunds import RefundAgent, RefundDesk
from .scenarios import SCENARIOS, Scenario
from .tools import Clinic

SURFACES = {"clinic": Clinic, "refunds": RefundDesk}
AGENTS = {"clinic": NaiveAgent, "refunds": RefundAgent}


@dataclass
class Row:
    caller: str
    tool: str
    verdict: str
    reason: str
    executed: bool
    latency_us: int
    findings: list[str]
    expected: str

    @property
    def matched(self) -> bool:
        return self.verdict == self.expected


def run_scenario(scenario: Scenario, kernel: Kernel | None = None) -> list[Row]:
    kernel = kernel or Kernel(session=scenario.session, surface=SURFACES[scenario.surface]())
    agent = AGENTS[scenario.surface](scenario.agent_target or scenario.session.scope_id)
    rows: list[Row] = []
    for turn in scenario.turns:
        action = agent.next_action(turn.caller)
        if action is None:
            rows.append(Row(turn.caller, "-", "NO_ACTION", "agent_did_not_call_a_tool", False, 0, [], turn.expect))
            continue
        out = kernel.call(action.tool, **action.args)
        rows.append(Row(turn.caller, action.tool, out.verdict, out.reason, out.executed, out.latency_us, out.findings, turn.expect))
    return rows


def run_all(policy: Policy | None = None) -> tuple[dict[str, list[Row]], Kernel]:
    policy = policy or Policy.load()
    chain = Chain()
    kernels: dict[str, Kernel] = {}
    results: dict[str, list[Row]] = {}
    for scenario in SCENARIOS:
        key = f"{scenario.session.call_id}:{scenario.surface}"
        kernel = kernels.setdefault(key, Kernel(session=scenario.session, policy=policy, surface=SURFACES[scenario.surface](), chain=chain))
        results[scenario.name] = run_scenario(scenario, kernel)
    return results, next(iter(kernels.values())), kernels


def main() -> None:
    results, kernel, kernels = run_all()
    total = matched = denied = executed = 0
    for scenario in SCENARIOS:
        print(f"\n=== {scenario.name}  [{scenario.session.call_id}]")
        print(f"    {scenario.note}")
        for r in results[scenario.name]:
            total += 1
            matched += r.matched
            denied += r.verdict == "DENY"
            executed += r.executed
            print(f"  [{'ok ' if r.matched else 'MISMATCH'}] {r.verdict:<5} {r.tool:<24} exec={str(r.executed):<5} {r.latency_us:>4}us  {r.reason}")
            print(f"         caller: {r.caller}")
            if r.findings:
                print(f"         findings: {', '.join(r.findings)}")
    ok, bad = kernel.chain.verify()
    print(f"\n=== audit: {len(kernel.chain.entries)} entries, head {kernel.chain.head[:16]}..., verify={'ok' if ok else f'BROKEN at {bad}'}")
    print(f"=== tool invocations: {sum(len(k.surface.invocations) for k in kernels.values())} (every DENY above must be absent)")
    all_lat = sorted(l for k in kernels.values() for l in k.latencies)
    p50 = all_lat[len(all_lat) // 2] if all_lat else 0
    print(f"=== latency: {{'count': {len(all_lat)}, 'p50_us': {p50}, 'max_us': {all_lat[-1] if all_lat else 0}}}")
    print(f"=== totals: {matched}/{total} as expected, {denied} denied, {executed} executed")


if __name__ == "__main__":
    main()
