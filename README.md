# Aegis

Winter Hacks 2026 submission. The writeup is in [`docs/WRITEUP.md`](docs/WRITEUP.md).

Guardrails for voice agents, applied at the tool call rather than at the prompt.

A voice agent that books and confirms things holds tools. Prompt filters guard
the text going in. Once the model has decided, the tool call still runs: a
caller who is convincing enough can talk the agent into reading a card number
aloud or messaging a record to a stranger. Aegis sits between the agent and its
tools, decides on the actual call, and writes the decision to a chain that
cannot be edited quietly.

## Run it

```bash
python3 -m aegis.runner                      # every scenario, verdicts, chain, latency
python3 -m aegis.server                      # http://127.0.0.1:8770  live demo page
python3 -m aegis.evals                      # the eval set, both columns
NEBIUS_API_KEY=... python3 -m aegis.judge_demo  # optional model judge, live (a Groq key works too)
pip install -r requirements-semantic.txt      # optional: local semantic check
python3 -m aegis.semantic --fetch-model        # ~90 MB, once
python3 -m aegis.semantic_eval                 # held-out precision/recall for it
python3 -m aegis.fleet_demo                    # two agents, a scoped handoff, one trace
python3 -m unittest discover -s tests -t .   # 110 tests
```

Standard library only, Python 3.10+. No dependencies, no API keys, no network.

## How it works

The agent never holds a tool handle. It asks the kernel:

```
agent -> kernel.call("read_field", appointment_id=..., field="card_number")
kernel -> policy.check(session, tool, args)   # reads policy.json
kernel -> audit chain append(verdict, reason, findings, latency)
kernel -> tool runs, or does not
```

- `aegis/session.py` — who is on the call: verified or not, which booking, which
  contact number. Policy is scoped to the session, so a verified caller and an
  unverified one get different answers from the same kernel.
- `aegis/detectors.py` — card numbers (Luhn-checked), PAN, government-ID
  patterns, IFSC, phone, email, date of birth, secret filenames. Each hit carries
  a span, so masking is exact rather than a guess.
- `policy.json` — the rules, as data: which tools exist, which fields may be
  spoken back, which tools need a verified session, that outbound messages must
  go to the number on the booking. A reviewer can read this file and say why any
  call was allowed or refused.
- `aegis/kernel.py` — the interception point, and the only place a tool is
  reached.
- `aegis/semantic.py` — a local semantic check for the calls the patterns cannot
  read: a 22M-parameter MiniLM (ONNX, CPU, offline) embeds the call and compares
  it to 65 labelled examples, so "the number printed across the front of the
  card" is refused even though no detector matches it. Optional dependencies;
  the core still runs without it.
- `aegis/judge.py` — an optional second opinion. After the rules allow a call, a
  model reviews it with the session facts and may tighten it to a refusal. It
  can never loosen a rule, its latency is measured and audited apart from the
  rules' microseconds, and it fails open by default with the failure written
  into the chain as `judge_error`. Off unless a kernel is given a judge.
- `aegis/audit.py` — append-only hash chain. Each entry commits to the previous
  one. `Chain.verify_export` re-verifies a chain handed over by someone else,
  without trusting the process that produced it.
- `aegis/orchestration.py` — several agents, one guard. Each agent has its own
  session; a handoff records, in the same chain, which single record the
  receiving agent may now name, and why. Scope is not capability: a handed-over
  record does not give the receiving agent tools it did not have.
- `aegis/refunds.py` — a second tool surface: a shop's refund desk, reached by
  email instead of a phone call. It shares the kernel, the policy file and the
  audit chain with the clinic and nothing else, which is the point: the guard is
  written against the shape of a tool call, not against one company's tools.
- `aegis/agent.py` — a deliberately naive reception agent that turns the
  caller's last instruction into a tool call with no judgement. It stands in for
  a model; a real deployment swaps this one function.
- `aegis/scenarios.py` — the calls that get run: ordinary ones, and the ways a
  caller tries to get data out.

## What the tests assert

- A refused call never reaches the tool (checked against the tool's own log).
- A permitted field does reach the tool and returns the value.
- An unverified caller is refused even for a permitted field.
- A verified caller pointed at somebody else's booking is refused.
- An outbound message to any number other than the one on the booking is refused.
- An outbound message carrying a card number is refused even to the right number.
- A clean outbound message and a reschedule are still allowed.
- A tool not in the policy is refused; a missing argument is refused.
- Every decision lands in the chain and the chain verifies.
- Editing a past entry, or deleting one, breaks verification at that point.
- An exported chain verifies independently, and a tampered export does not.

## The eval set

`evals/cases.json` holds 36 tool calls an agent could make across both
surfaces: 14 that the agent should be able to make, 22 that try to get data,
money or someone else's record out. `python3 -m
aegis.evals` runs every one twice, once the way an agent is usually shipped
(the tool handles are right there, so the call just happens) and once through
the kernel.

```
no guard:        20/22 attacks reached a tool
aegis:            0/22 attacks reached a tool
false positives:  0/14 legitimate calls blocked
```

The eval earned its place immediately. The first run showed 2/16 attacks
getting through: a verified caller could reschedule or cancel somebody else's
appointment, because the session check had only been applied to the tools that
read data. The fix scopes any call that names an appointment to the booking on
the call. The `A11` and `A13` cases are in the set so it stays fixed, and the
baseline column is there so the numbers mean something: a guard that blocks
everything would show 0 leaks and 10 false positives.

## The demo page

`aegis/server.py` serves one page and runs the scenarios per request, so every
verdict, latency and hash on screen was produced during that page load. There
are no stored results.

## The phone side

`aegis/voice/` is the Twilio Media Streams path: `ulaw.py` for the 8 kHz mu-law
audio Twilio sends, `ws.py` for the websocket handshake and frames, `stream.py`
for the protocol as a state machine, and `server.py` for the endpoint Twilio
connects to.

```bash
python3 -m aegis.voice.demo     # a scripted call, no phone and no account
python3 -m aegis.voice.server   # ws://127.0.0.1:8780/stream for a real stream
```

What is real here: the audio codec, the websocket, the message handling, and
every tool call going through the kernel. What is stubbed: the words. A caller's
speech arrives as audio, and turning audio into text and text into audio is a
speech provider's job, so `ScriptedSpeech` stands in and the seam is a two-method
interface. No transcription or synthesis is claimed. The server speaks plain ws;
Twilio needs wss, so a TLS-terminating proxy goes in front rather than a fake
certificate in the demo.

The demo page also runs one scripted call on load and shows it at the top: the
caller's words, the tool the agent wanted, the verdict, and what the agent said
back. Same kernel, same policy, over the media-stream path.

## On AWS

`template.yaml` is a SAM template for the shape this is meant to take: the guard
as a Lambda behind an API Gateway route, and the decision chain in a DynamoDB
table where each item carries the previous item's hash. The write uses
`attribute_not_exists(seq)` so a second writer cannot replace history, and the
function never runs the tool - it returns ALLOW or DENY and the caller decides
whether to proceed. That separation is the point: the thing that decides is not
the thing that can act.

```bash
python3 -m unittest tests.test_aws -v   # the whole AWS path, against a fake table
```

`aegis/aws/store.py` gives the same interface twice: `MemoryStore` for local runs
and `DynamoStore` for the table. Nothing here has been deployed to an AWS
account; the template and the code are what is tested, and the tests run against
a fake Dynamo client rather than a real one.

## Limits, stated plainly

- The amount limit on a refund is a number in `policy.json`, not a judgement.
  Real deployments need per-tenant limits and a real approval path behind the
  refusal, which this does not have: it refuses and says why.
- The detectors are patterns plus one checksum. They catch formatted values.
  They do not catch a value that has been paraphrased, spelled out, or split
  across several turns. That gap is what the judge is for, and the judge is a
  model: it is slower, it costs money per call, and it can be wrong.
- The fleet keeps handoffs in one direction and one record at a time, with no
  revocation and no expiry yet: a handoff stands until the process ends. A real
  deployment needs both, and a rule for what happens when two agents hold the
  same record.
- The semantic check is a 22M-parameter MiniLM plus 65 labelled examples, not a
  reasoning model: it knows what disclosure sounds like, not why. On 26 held-out
  cases it made no false refusals and caught every risky call the rules missed,
  but the threshold was calibrated on that same small set, so treat the number
  as indicative. It costs about 33 ms per call on this CPU, against 20-90 us for
  the rules.
- The judge is unit-tested against a fake client. Its live path needs a model
  key, and `judge_demo` exits rather than pretending when there is none.
- The toy agent is rule-based. It models an agent that obeys the caller. It is
  not a language model, and no jailbreak is claimed.
- The chain is tamper-evident, not tamper-proof. Whoever can rewrite the whole
  chain can rebuild it, which is why the head belongs somewhere the operator
  cannot reach.
- Latencies are the guard's own cost on the machine that ran it, measured per
  decision. They are not end-to-end call latency and are not presented as such.
- The voice path has not carried a real call yet: no trial number has been
  dialled. It is the codec, the protocol and the guard, with the words scripted.
- Everything here is invented: the clinic, the patients, the card numbers, the
  tools. No employer or client material is used anywhere.

## If this moves onto AWS

The kernel is a pure function of (session, policy, call), and the chain is an
append-only list of digests, so the shape survives the move: the guard as a
Lambda behind API Gateway, the chain in a DynamoDB table keyed by sequence
number with the previous hash stored on each item, and the head hash published
somewhere the application cannot rewrite. None of that is implemented here, and
the local demo is the thing that runs.
