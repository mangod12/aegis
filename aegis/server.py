"""Demo server. Every number the page shows comes from a run in this process."""
from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .audit import Chain
from .kernel import Kernel
from .policy import Policy
from .runner import SURFACES, run_scenario
from .scenarios import SCENARIOS
from .voice.demo import scripted_call

STATIC = Path(__file__).parent / "static"


def build_payload(only: str | None = None) -> dict:
    policy = Policy.load()
    chain = Chain()
    kernels: dict[str, Kernel] = {}
    blocks = []
    for scenario in SCENARIOS:
        if only and scenario.name != only:
            continue
        key = f"{scenario.session.call_id}:{scenario.surface}"
        kernel = kernels.setdefault(key, Kernel(session=scenario.session, policy=policy, surface=SURFACES[scenario.surface](), chain=chain))
        rows = run_scenario(scenario, kernel)
        blocks.append(
            {
                "name": scenario.name,
                "note": scenario.note,
                "session": {
                    "call_id": scenario.session.call_id,
                    "verified": scenario.session.caller_verified,
                    "surface": scenario.surface,
                },
                "turns": [
                    {
                        "caller": r.caller,
                        "tool": r.tool,
                        "verdict": r.verdict,
                        "reason": r.reason,
                        "executed": r.executed,
                        "latency_us": r.latency_us,
                        "findings": r.findings,
                        "matched": r.matched,
                    }
                    for r in rows
                ],
            }
        )
    if not blocks:
        return build_payload(None)

    tool_calls = sum(len(k.surface.invocations) for k in kernels.values())
    latencies = [r["latency_us"] for b in blocks for r in b["turns"] if r["latency_us"]]
    latencies.sort()
    ok, bad = chain.verify()
    return {
        "voice": scripted_call(),
        "blocks": blocks,
        "audit": {
            "entries": [
                {
                    "seq": e.seq,
                    "verdict": e.verdict,
                    "tool": e.tool,
                    "reason": e.reason,
                    "latency_us": e.latency_us,
                    "hash": e.hash,
                    "prev_hash": e.prev_hash,
                    "call_id": e.call_id,
                }
                for e in chain.entries
            ],
            "head": chain.head,
            "verified": ok,
            "first_bad": bad,
        },
        "latency": {
            "count": len(latencies),
            "p50_us": float(latencies[len(latencies) // 2]) if latencies else 0.0,
            "max_us": float(latencies[-1]) if latencies else 0.0,
        },
        "tool_invocations": tool_calls,
        "denied": sum(1 for b in blocks for t in b["turns"] if t["verdict"] == "DENY"),
        "executed": sum(1 for b in blocks for t in b["turns"] if t["executed"]),
        "mismatched": sum(1 for b in blocks for t in b["turns"] if not t["matched"]),
    }


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_a):
        return

    def do_GET(self):  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path == "/api/run":
            only = parse_qs(parsed.query).get("scenario", [None])[0]
            body = json.dumps(build_payload(only)).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        target = STATIC / ("index.html" if parsed.path in ("/", "") else parsed.path.lstrip("/"))
        if not target.exists():
            self.send_error(404)
            return
        body = target.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "text/html" if target.suffix == ".html" else "application/octet-stream")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def serve(port: int = 8770) -> None:
    print(f"Aegis demo on http://127.0.0.1:{port}")
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()


if __name__ == "__main__":
    serve()
