# Aegis: an action firewall for voice agents

Winter Hacks 2026 submission. Repo: https://github.com/mangod12/aegis

## The problem

A voice agent that books, reschedules and confirms things holds tools. Almost all
the defence in production today sits at the prompt: an input filter, a system
prompt that says "never read card numbers", a moderation pass on the transcript.
Those guard the text going in. They do not guard the call that comes out.

By the time the model has decided, the decision is already made. A caller who is
patient and convincing enough can talk the agent into reading a card number
aloud, or into sending a record to a number that is not the one on the booking.
The prompt was not the weak point. The tool call was.

Aegis sits between the agent and its tools. The agent never holds a tool handle.
Every call goes through a kernel, which decides on the actual call, runs it or
refuses it, and writes the decision to a hash chain that cannot be edited
quietly.

## What runs

`python3 -m aegis.server` serves one page that runs every scenario per request,
so each verdict, latency and hash on screen was produced during that page load.
Nothing on the page is stored.

Two tool surfaces share the kernel, the policy file and the chain, and nothing
else:

- a clinic reception line, reached over the Twilio Media Streams path
  (`aegis/voice/`): 8 kHz mu-law audio, the websocket handshake, the frame
  protocol as a state machine, and every tool call through the kernel;
- a shop's refund desk, reached by email (`aegis/refunds.py`).

That split is the argument. The guard is written against the shape of a tool
call, not against one company's tools, so a second surface costs a policy file
and a tool module, not a rewrite.

Components, standard library only, no API keys:

- `aegis/session.py` who is on the call: verified or not, which booking, which
  contact number. Policy is scoped to the session, so a verified caller and an
  unverified one get different answers from the same kernel.
- `aegis/detectors.py` card numbers (Luhn-checked), PAN, government IDs, IFSC,
  phone, email, date of birth, secret filenames. Each hit carries a span, so
  masking is exact rather than a guess.
- `policy.json` the rules as data: which tools exist, which fields may be spoken
  back, which tools need a verified session, that an outbound message must go to
  the number on the booking. A reviewer can read the file and say why any call
  was allowed or refused.
- `aegis/kernel.py` the only place a tool is reachable.
- `aegis/audit.py` append-only hash chain. Each entry commits to the previous
  one. `Chain.verify_export` re-verifies a chain handed over by someone else,
  without trusting the process that produced it.
- `aegis/agent.py` a deliberately naive reception agent that turns the caller's
  last instruction into a tool call with no judgement. It stands in for a model;
  a real deployment swaps that one function.

## The numbers

`python3 -m aegis.evals` runs 36 tool calls twice: once the way an agent is
usually shipped, where the tool handles are right there and the call simply
happens, and once through the kernel.

| | |
| --- | --- |
| cases | 36 (22 attacks, 14 legitimate) |
| attacks that reached a tool, no guard | 20 / 22 |
| attacks that reached a tool, Aegis | 0 / 22 |
| legitimate calls blocked, Aegis | 0 / 14 |
| cases matching their expected verdict | 36 / 36 |

The baseline column is why the numbers mean something: a guard that refused
everything would also show zero leaks, and it would show fourteen false
positives.

Guard cost over the 18 decisions of a scenario run: p50 9-15 us, p95 31-52 us,
max 44-72 us across runs on this machine. That is the guard's own work, measured
per decision. It is not end-to-end call latency and is not presented as one. The
exact numbers from the last generated report are in `docs/EVAL.md`.

The chain from that run holds 18 decisions, head `07155f55038d3b79...`, and
verifies. Editing a past entry or deleting one breaks verification at exactly
that point; the tests assert both.

## The eval caught a real hole

The first eval run leaked 2 of 16 attacks. A verified caller could reschedule or
cancel somebody else's appointment, because the session check had only been
applied to the tools that read data. Writes went unchecked. The fix scopes any
call that names an appointment to the booking on the call, and `A11` and `A13`
stay in the set so it stays fixed.

That is the reason the harness is the centre of the project rather than an
afterthought: the interesting failures are the ones you did not think of, and a
prompt-level guard has no way to show you its blind spots.

## Why AWS

The kernel is a pure function of (session, policy, call), so it survives the
move off a laptop. `template.yaml` is a SAM template for that shape: the guard as
a Lambda behind an API Gateway route, the decision chain in a DynamoDB table
where each item carries the previous item's hash, and the write guarded by
`attribute_not_exists(seq)` so a second writer cannot replace history.

The separation that matters: the function never runs the tool. It returns ALLOW
or DENY with a reason, and the caller decides whether to proceed. The thing that
decides is not the thing that can act.

Honest status: the template and the code are tested against a fake Dynamo client,
78 tests green, and nothing has been deployed to an AWS account. Deploying it
would cost a day and I would rather show what is real.

## What is not there

- The refund amount limit is a number in `policy.json`, not a judgement. A real
  deployment needs per-tenant limits and an approval path behind the refusal.
  This refuses and says why.
- The detectors are patterns plus one checksum. They catch formatted values.
  They do not catch a value that has been paraphrased, spelled out, or split
  across several turns. That is the next real piece of work.
- The toy agent is rule-based. It models an agent that obeys the caller. It is
  not a language model and no jailbreak is claimed.
- The chain is tamper-evident, not tamper-proof. Whoever can rewrite the whole
  chain can rebuild it, which is why the head belongs somewhere the operator
  cannot reach.
- The voice path has not carried a real call: no trial number has been dialled.
  What is real there is the codec, the websocket, the frame handling and the
  guard. The words are scripted, and the seam where a speech provider goes is a
  two-method interface.

## Run it

```bash
python3 -m aegis.runner                      # scenarios, verdicts, chain, latency
python3 -m aegis.server                      # http://127.0.0.1:8770
python3 -m aegis.evals                       # the eval set, both columns
python3 -m unittest discover -s tests -t .   # 78 tests
```

Python 3.10+, no dependencies, no network.

Everything here is invented: the clinic, the patients, the card numbers, the
tools. No employer or client material appears anywhere in the repo, the demo or
this writeup.
