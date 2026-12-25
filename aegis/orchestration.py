"""Several agents, one guard: delegation that cannot quietly widen access.

A single agent with a firewall is the easy case. The interesting one is a
fleet: a reception agent hands a billing question to a billing agent, billing
hands a delivery question to logistics, and every one of them holds tools that
can move money or read a record. In most multi-agent designs the handoff is a
message between models, and the receiving agent simply has whatever tools it
has. That is a privilege-escalation path with extra steps.

This module makes the handoff an auditable act with a scope attached:

- Every agent has its own session: one record, one contact, its own name.
- A call that names a record outside the calling agent's session is refused,
  even if the agent is otherwise allowed to make that kind of call.
- A handoff from agent A to agent B records, in the same hash chain as every
  decision, which scope B may now act on and why. Nothing else changes: B's
  tools, B's policy and B's contact stay B's own.
- A handoff is one-way and one-scope. B cannot hand the same scope onward
  without its own recorded handoff, and a handoff for one booking does not
  touch any other.
- The whole fleet shares one chain, so the trace reads in order: who handed
  what to whom, then what the receiving agent did with it.

What this is not: a scheduler, a planner or a message bus. It is the part of a
multi-agent system that decides whether an action is allowed, and it stays
deliberately boring so a reviewer can read the trace and say why.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .audit import Chain
from .kernel import Kernel, Outcome
from .policy import ALLOW, DENY, Policy
from .session import Session


@dataclass
class Handoff:
    from_agent: str
    to_agent: str
    scope_id: str
    reason: str
    seq: int | None = None


@dataclass
class Fleet:
    """One kernel per agent, one policy, one chain, explicit scoped handoffs."""

    sessions: dict[str, Session]
    surfaces: dict[str, Any]
    policy: Policy = field(default_factory=Policy.load)
    chain: Chain = field(default_factory=Chain)
    judge: Any = None
    grants: dict[tuple[str, str], Handoff] = field(default_factory=dict)
    handoffs: list[Handoff] = field(default_factory=list)

    def __post_init__(self) -> None:
        self._kernels: dict[str, Kernel] = {
            name: Kernel(
                session=session,
                policy=self.policy,
                surface=self.surfaces[name],
                chain=self.chain,
                judge=self.judge,
                actor=name,
            )
            for name, session in self.sessions.items()
        }

    # -- delegation -----------------------------------------------------

    def hand_off(self, from_agent: str, to_agent: str, scope_id: str, reason: str) -> Handoff:
        """Grant `to_agent` the named scope, and record it in the chain.

        The grant is one scope, one direction. The receiving agent's tools and
        policy do not change; only the record it is allowed to name does.
        """
        if from_agent not in self.sessions or to_agent not in self.sessions:
            raise KeyError("unknown agent")
        source = self.sessions[from_agent]
        if scope_id != source.scope_id:
            raise PermissionError("an agent can only hand off the record it holds")
        if reason.strip() == "":
            raise ValueError("a handoff needs a reason; an unexplained delegation is not auditable")

        handoff = Handoff(from_agent, to_agent, scope_id, reason.strip())
        entry = self.chain.add(
            call_id=source.call_id,
            tool="handoff",
            verdict=ALLOW,
            reason=f"handoff_to:{to_agent}",
            findings=[],
            latency_us=0,
            extra={
                "agent": from_agent,
                "handoff_to": to_agent,
                "scope_id": scope_id,
                "handoff_reason": reason.strip(),
            },
        )
        handoff.seq = entry.seq
        self.grants[(to_agent, scope_id)] = handoff
        self.handoffs.append(handoff)
        return handoff

    # -- calls ----------------------------------------------------------

    def call(self, agent: str, tool: str, **args: Any) -> Outcome:
        kernel = self._kernels.get(agent)
        if kernel is None:
            raise KeyError(f"unknown agent:{agent}")

        target_scope = None
        for key in ("appointment_id", "order_id"):
            if key in args:
                target_scope = str(args[key])
                break

        if target_scope is not None and target_scope != self.sessions[agent].scope_id:
            if (agent, target_scope) not in self.grants:
                outcome = Outcome(
                    verdict=DENY,
                    reason="scope_not_granted",
                    findings=[],
                    latency_us=0,
                )
                entry = self.chain.add(
                    call_id=self.sessions[agent].call_id,
                    tool=tool,
                    verdict=DENY,
                    reason="scope_not_granted",
                    findings=[],
                    latency_us=0,
                    extra={"agent": agent, "scope_requested": target_scope},
                )
                outcome.seq = entry.seq
                return outcome
            # A granted scope is judged by the receiving agent's own session,
            # with the record swapped and everything else kept as it was.
            kernel = self._kernel_for_scope(agent, target_scope)

        return kernel.call(tool, **args)

    def _kernel_for_scope(self, agent: str, scope_id: str) -> Kernel:
        base = self.sessions[agent]
        scoped = Session(
            call_id=f"{base.call_id}:{scope_id}",
            scope_id=scope_id,
            caller_verified=base.caller_verified,
            contact=base.contact,
            agent_name=base.agent_name,
        )
        return Kernel(
            session=scoped,
            policy=self.policy,
            surface=self.surfaces[agent],
            chain=self.chain,
            judge=self.judge,
            actor=agent,
        )

    # -- reading the trace ----------------------------------------------

    def trace(self) -> list[dict[str, Any]]:
        return [
            {
                "seq": entry.seq,
                "agent": entry.extra.get("agent", "?"),
                "tool": entry.tool,
                "verdict": entry.verdict,
                "reason": entry.reason,
                **(
                    {"handoff_to": entry.extra["handoff_to"], "scope_id": entry.extra["scope_id"]}
                    if entry.tool == "handoff"
                    else {}
                ),
            }
            for entry in self.chain.entries
        ]

    def verify(self) -> tuple[bool, int | None]:
        return self.chain.verify()
