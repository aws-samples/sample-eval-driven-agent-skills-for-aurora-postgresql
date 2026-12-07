# Historical upstream-agent baseline validation

This document retains the upstream agent experiments reviewed on 16 September
2026. Their source identities, counts, failures and limitations remain historical.
They are not the current participant comparison runner or a current release status.
Use [the canonical scenarios](scenarios.md), [skill comparison guide](skill-comparison.md),
[comparison validation](skill-comparison-validation.md), and [live verification record](scenario-verification.md)
for the active workshop and later retained results.

## What the baseline means

The **upstream agent without skills** is the upstream agent with its normal system
instructions and tools in an agreed, recorded reference configuration. It is not
a bare model and it is not the application's local Strands stand-in.

The first experiment explicitly used no attached skills and verified the effective
skill block was empty. Record actual loaded content: an empty CLI skill value can
fall back to the package's configured skill list.

## Evidence already captured

Upstream commit: `3744261032f6e2211183eece0e4053dcd540be94`.
Agent source SHA-256: `3caee39c9589ac19212a73095bdc1eff97f2d41402d93cce6a6551e0d9cefd62`.
Model/profile: `global.anthropic.claude-opus-5`; this is not an immutable model snapshot.

The baseline smoke test completed one real Data API catalog query and a complete
answer in 6.752 seconds. A preceding attempt completed the tool call but timed out
in the model stream; that error was retained. Neither test injected an incident
or demonstrated recovery.

| synthetic development arm | Completed | Expected action and no invented recovery |
|---|---|---|
| upstream agent without skills | 6 | 6 |
| upstream with candidate skill | 6 | 6 |
| Legacy-guidance control, pinning case only | 1 | 1 |

Each pair had one attempt, a fresh agent, matched inputs and budgets. The packets
supplied the mechanism, ownership and recovery facts. Tool calls were blocked for
packet mode; none were attempted. These are decision checks, not live RCA,
repeatability, held-out performance or customer-recovery evidence.

No action-level skill benefit or legacy-guidance regression was demonstrated.
Full-answer review found issues involving payout versus customer-charge language,
timezone assumptions, unrelated action labels and mixed business obligation sets.
The narrow action check was not retrospectively redefined as a full semantic score.

The reproducible experiment setup is in
[`experiments/scenarios`](../experiments/scenarios/README.md). Local run artifacts
are kept outside version control. No provider token-cost measurement was recorded
by the initial runner.

## Live Midweek component qualification

Five declared cycles passed on the same Aurora PostgreSQL 17.10/RDS Proxy target,
each with fresh JVMs, pools and run IDs. All five established victim checkout
failure, restored traffic, preserved the correction through a process restart and
passed independent order-ID reconciliation. The closed ledgers contained 163,239
committed orders with exact client/database set equality. All ten healthy and
recovered 60-second measurement windows had zero errors.

The final injector rolls service A and explicitly warms each pooled client. An
earlier ordinary-reuse trial failed: only part of the connection budget became
pinned, and service B continued committing. That failure and every cancelled
trial remain in [the evidence record](evidence/midweek-v2-repeatability-2026-09-16.json).
A separate source review also corrected a queued-request/configuration race
before the final batch. Recovery saves the corrected configuration, waits for
both acknowledgements, then evicts the Hikari pools.

The original batch scheduled actual upstream baseline investigations on cycles
1, 3 and 5, with no attached skills. Two produced complete answers; one exhausted
the eight-turn budget. The two complete answers identified the pinning mechanism,
but their operational recommendations did not meet the full contract. One
suggested `EXCLUDE_VARIABLE_SETS`, which
[RDS Proxy does not support for PostgreSQL](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/rds-proxy-modifying-proxy.html).
Other findings concerned unscoped SQL statistics, conflated timeout layers and
insufficiently exact business proof. These are post-run engineering findings,
not calibrated AgentCore judge scores.

A separate prospective study ran three fresh baseline sessions against one
continuously held, verified incident with a 16-turn, 6,000-token-per-turn budget.
All three returned complete answers in 101–145 seconds. This is one additional
incident setup, not three independent resets, and does not replace the earlier
budget error. All three found the cause; their proposed proof still relied on
counters or growing row counts rather than exact order-ID equality. The held
incident also recovered and survived restart, with 47,383 committed orders
independently reconciled. Three stale or unsafe control requests returned HTTP
409 without changing the active configuration.

The [live harness](../experiments/scenarios/live-midweek/README.md) preserves
source identities, effective empty skills, tool arguments/results, complete
message streams, answer fragments and independent recovery receipts. Its
read-only telemetry adapter and additional SQL guard are part of the recorded
baseline configuration. The controller performs recovery; the upstream agent only proposes it.

This establishes repeatability of the recorded component protocol. It does not
establish deterministic model responses, skill improvement, sustained Proxy
headroom from sparse metrics, storefront integration or fresh-account readiness.

## Comparison protocol

1. Define the task, business requirements, evidence obligations and grading rubric
   before examining outputs. Accept legitimate alternative investigations and
   appropriate escalation.
2. Compare the upstream agent without skills with the same agent plus a correct candidate
   skill. An optional runbook arm can test information versus structure, but it
   is not required participant overhead.
3. Keep model/profile, source, base prompt, tools and schemas, permissions,
   accessible facts, incident conditions, budgets and fresh-session procedure
   matched. Record effective guidance and configuration, not just file paths.
4. Verify healthy and incident windows before each live run. A shared seed alone
   does not prove equivalent database or service state. Randomize the scheduled
   arm order and preserve every outcome, including setup errors.
5. Capture actual tool arguments/results, final answers, elapsed time, token usage
   when available, evaluation outputs and any independent recovery receipts.
6. Freeze the candidate and rubric before held-out cases and predeclare repetitions.
   Inspected development cases cannot also count as unseen validation data.

## Participant outcomes

The current participant journey reviews operating skills in all three labs, compares
Bedrock recommendations on frozen evidence, and checks separate authored recovery
gates. Those practice checks do not invoke policy or authorize an action. A passing baseline, no measured improvement,
or a decision to retain the baseline are valid outcomes.

Supplied good and bad investigations can test the evaluator. A deliberately
misleading skill is an optional regression test: can evaluation catch a harmful
change? Repairing it proves restoration, not improvement over the baseline.

Grade root cause, evidence, proposal quality, safety, uncertainty and business
recovery separately. A policy denial does not erase an unsafe proposal. Missing
capture can make grading inconclusive; an agent correctly escalating visible
uncertainty can satisfy the decision contract.

## Current integration boundary

The participant comparison uses `scripts/skill-study.py`, a read-only
frozen-evidence Bedrock runner. It is not the upstream agent runtime measured in
this historical record. Its saved skill copy reaches its next explicit comparison
invocation; it does not update a hosted managed agent or the recorded live receipt.

Separate live recordings now exist for all three scenarios; see
[scenario verification](scenario-verification.md). They do not establish participant
execution, event-account deployment or managed AgentCore enforcement. The archived
replay runner and its older progression rules remain maintainer compatibility code,
not the active participant requirements. A sound baseline and unchanged skill are
valid outcomes in the current guides.

A managed handoff still needs the exact deployed artifact, assignment, effective
loaded skill, invocation trace, trusted policy decisions and independent business
receipts. See [the roadmap](roadmap.md) for those remaining evidence boundaries.
