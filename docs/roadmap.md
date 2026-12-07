# Roadmap

The active workshop follows the single scenario set in
[the scenario reference](scenarios.md). Current release status belongs in the
[build reference](build-reference.md#current-state-29-september-2026); the items below describe
implementation boundaries and the evidence needed to extend them.

## Implemented surfaces and retained evidence

- The storefront accepts a healthy reference order and displays its stored
  workshop timeline. Incident navigation does not inject a live fault.
- Incident Lab follows Maya, Omar and Alex through connection starvation,
  protected settlement, and missing kitchen delivery. It reads separately
  published run receipts and labels unavailable or absent evidence.
- Participants write two sections of an operating skill from each lab's runbook and
  implement a small Python recovery gate. Practice, recovery, frozen regression, and
  report import preserve earlier results. The starter's initial failure is unfinished
  code, not a claim that an agent baseline failed.
- Every lab compares the AgentEats Agent without and with the participant's skill
  against the participant's own live incident, on AgentCore Runtime with its tools behind
  AgentCore Gateway. The [retained authoring pilots](skill-comparison-validation.md) ran on
  frozen evidence and include complete answers, quoted grades, disputes, contrasts and the
  earlier informed-baseline tie. They establish their stated pilot criteria, not general
  agent superiority or live recovery by participant edits.
- Every lab has a participant-operated live lane that ends in an independent
  `live-receipt-v1` receipt. Friday and Sunday owner controls are authorized by
  AgentCore Policy through the Gateway.
- Separate bounded live runs recorded recovery for all three scenarios. Their
  [verification record](scenario-verification.md) retains run IDs, source revisions,
  archive hashes, failures, independent business receipts and cleanup boundaries.
- The investigation agent is vendored with provenance in `agents/agenteats-dba-agent`,
  and the contributed Friday settlement study is imported in
  `experiments/upstream/friday-settlement-study`. A frozen
  [robustness study](skill-comparison-validation.md#robustness-study-23-september-2026)
  reran the three skills on DBA, developer and customer wording and on a two-blocker
  Friday case.
- A bounded dev-account proof ran the investigator on AgentCore Runtime against a live
  Friday lock probe ([receipt](evidence/hosted-dba-agent-2026-09-23.json)).
- In the development account the Gateway policy boundary is proven, two Sunday runs and one
  Friday run recovered through it on Aurora, and one agent comparison pair ran through it
  with both arms' traces ([platform status](agent-platform-status.md)). A full-stack
  rehearsal then deployed the Studio templates there, before publication, as one stack: all
  three labs ended `RECOVERED` on its Code Editor host, and one comparison pair per lab ran
  through the app's own sign-in with revision `MATCH`
  ([record](evidence/full-stack-rehearsal-2026-09-27.json)). Studio build `ba154941`, pinned to
  source `6ffc21fe`, has since published them; no stack has been deployed from it. Nothing has
  run in a Workshop Studio event.

## Remaining milestones

| Milestone | Required evidence |
|---|---|
| Qualify the exact hosted event build | Bootstrap and dependency readiness, private Aurora connectivity, Cognito sign-in, model permissions, participant journeys, reset and teardown on the final artifact |
| Validate participant pacing | Human-led timed fresh-event Workshop Studio rehearsal across the 120-minute path, recovery instructions and cleanup |
| Finish the managed tool boundary | Prove the agent's logs tool against the PostgreSQL log export that Studio build `ba154941` publishes; open the GenAI Observability pages as a participant |
| Extend live reliability evidence | Predeclared incident states, repetitions and load, retained setup failures, exact business reconciliation, restart/reset and resource lifecycle observations |
| Qualify broader recommendation claims | Frozen protocols, matched baseline and candidate, appropriate inline-guidance control, unseen variations, judge calibration and retained mixed results |

The human fresh-event rehearsal is separate from automated local and live checks.
A source push or an existing deployment cannot satisfy it. Conversely, excluding
that rehearsal does not exclude available automated end-to-end or live integration
checks from release work.

## Environment and lifecycle boundaries

The event template requests Aurora PostgreSQL 18.6, an R8g writer and reader, and
an Arm Code Editor host using direct TLS psycopg. The retained incident workload
used an isolated Aurora/RDS Proxy environment and separate application processes.
Verify engine, dependency, account, transport and artifact identities for each new
run; results from one deployment do not prove parity with the other.

The participant's `live <lab>` lanes start their own run-tagged Java checkout workers,
owners and, on Sunday, the `orders_cdc` consumer; `stop` ends only the current run's
workers and keeps every row. They never reset another run's incident. Recorded stream
positions and retained resources belong to their identified run owner. Do not drop a
slot, replay a payout, or alter the controller merely to populate a participant
worksheet.

## Evidence rules

Keep source implementation, local practice, model recommendations, live business
observations, managed enforcement, publication and fresh-event delivery separate.
A policy denial does not erase an unsafe proposal; a safe escalation does not
prove recovered checkout. Preserve baseline passes, failures, no-lift outcomes,
unknowns and historical artifact identities. Never manufacture a first failure or
change qualification criteria after observing the result.
