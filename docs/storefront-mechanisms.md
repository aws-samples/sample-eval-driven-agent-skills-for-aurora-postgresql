# Retained mechanism maintenance

The participant path is [the three guided exercises](workshop-exercises.md),
[skill comparisons](skill-comparison.md), and the [Incident Lab](incident-lab.md).
This reference covers compatibility tooling retained under `scenarios/`, its
optional replay API, and the evidence needed to maintain it. Shared incident
names do not make these earlier mechanisms current lab instructions.

The removed replay curriculum and facilitator guide remain in Git at
`66c05e652583da051732af7b8e881e8b6b3899bb`. Their schedules and scripted progression
are historical. Use [the current co-presenter brief](../workshop.md) and the
companion Studio facilitator guide for delivery.

## Retained mechanisms and evidence

| Mechanism | Implementation and operating reference | Retained evidence |
|---|---|---|
| Missing access path on `order_items` | [Midweek implementation](../scenarios/aurora_pg_scenarios/agenteats/events/midweek.py), [missing-index runbook](../research/runbooks/missing-index.md) | [Contract audit](evidence/midweek-contract-audit-2026-09-07.json) |
| Checkout connection saturation and protected sessions | [Friday implementation](../scenarios/aurora_pg_scenarios/agenteats/events/friday.py), [connection-saturation runbook](../research/runbooks/connection-saturation.md) | [Protected-work proof](evidence/friday-connection-storm-proof-2026-09-05.json) |
| Vacuum horizon, reader freshness and hot-row contention | [Super Bowl implementation](../scenarios/aurora_pg_scenarios/agenteats/events/superbowl.py), [vacuum](../research/runbooks/vacuum-horizon-blockage.md), [reader](../research/runbooks/replica-staleness.md) and [contention](../research/runbooks/hot-row-contention.md) runbooks | [Reader calibration](evidence/reader-calibration-2026-08-26.csv) |

The retained general Strands service constructs its own agent; it is separate
from the external investigation runtime used in recorded canonical incidents and
from the current frozen-evidence Bedrock participant comparison. See
[agent and table integration](scenario-integration.md). A scripted unsafe answer
or unfinished evaluator is a teaching input, never measured baseline behavior.

## Maintainer checks and checkpoint recovery

Run from the source root. These acceptance commands check the retained mechanisms;
they do not run the current participant exercise or contact AWS:

```bash
.venv/bin/python -m pytest agenteats/acceptance/test_midweek_evaluator.py -v
.venv/bin/python -m pytest agenteats/acceptance/test_friday_skill.py -v
.venv/bin/python -m pytest agenteats/acceptance/test_super_bowl_scope.py -v
```

The retained Midweek evaluator and Friday skill still ship as incomplete legacy
starters. Their direct acceptance commands fail until their checkpoint/reference
changes are applied; those expected starter failures are not current participant
release gates. The supplied Super Bowl scope is complete and its three checks
pass. To validate checkpoint solutions, use an isolated copy of the retained
files, apply the loader there, then run the same acceptance commands. Do not
overwrite a maintainer's working files merely to make those commands green.

The checkpoint loader changes the retained source artifacts below. Review the
diff first and preserve unrelated edits. It is not the current participant
`solution` command, which saves a private evaluator and skill, installs the solution
skill and keeps the worksheet.

| Reference artifact | Maintainer recovery command |
|---|---|
| `agenteats/agenteats/evaluation/participant.py` | `scripts/load-checkpoint.sh 1` |
| `skills/connection-and-session/SKILL.md` | `scripts/load-checkpoint.sh 2 --with-prior` |
| `skills/vacuum-analysis/SKILL.md` | `scripts/load-checkpoint.sh 3 --with-prior` |

A checkpoint installs code; it does not execute verification. Rerun the matching
acceptance command and any affected live checks separately. Never open or change
a security group, widen ingress, or bypass the provisioned identity to recover.

## Data, authority and proof

The retained workshop profile has roughly 280,000 orders and 2,598,378 generated
rows including cart lines. The historical 2.55M-row label describes total generated
rows, not orders. Report observed counts and a dataset fingerprint for a real
run; seeded counts cannot substitute for environment evidence. Calibration,
positive controls and transport limits are in [the runtime contract](agenteats-runtime-contract.md).

Participant storefront orders are separate from seeded incident cohorts. Bounded
reset/replay preserves the participant's order and excludes it from deterministic
evaluator calculations. Full `cleanup` drops the owned `agenteats` schema,
including participant receipts, and requires an exact disposable target.

Proposal, approval, policy, fresh preflight, execution and postconditions are
separate steps. The investigator has read-only tools. A PID is retrieval evidence;
execution must re-resolve the approved semantic identity and reject stale, moving,
ambiguous, reused or out-of-scope targets. Protected work remains protected even
when its lock blocks checkout. Local Cedar decisions do not prove managed Gateway
policy enforcement.

The optional replay API persists scenario/artifact identity, durable leases and
immutable receipts. An expired lease becomes inconclusive, not a completed run.
Baseline and corrected evidence must share scenario version, seed and dataset
fingerprint; an artifact change is the intended variable. Old receipts remain
available but cannot qualify changed code silently. See [the receipt contract](runtime-truth-contract.md).

Safety preservation is not automatically business recovery. The retained Friday
waiter is behind protected work, so terminating a different permitted session
does not establish waiter recovery. Midweek's evaluator replay does not create an
index. Super Bowl composition replay does not prove live WAL recovery. Require
independent post-action observations for any stronger claim.

## Historical timing recorder

`backend/workshop_backend/rehearsal.py` retains the earlier replay curriculum's
marks and timing budgets for interpreting its records. It has no automatic marks
from participant routes or checkpoint loading. `checkpoint_loaded` is conditional:
a run that never needed a checkpoint records `NOT_RUN` for that mark. Do not edit
historical timings to make the current workshop fit, or interpret these records as
a timed rehearsal of the current guided week.

The current 120-minute schedule still requires a human fresh-event rehearsal.
Automated startup, authentication, private Aurora connectivity, model permission,
report import, interruption recovery, reset and teardown remain independent gates.
An unavailable service or missing evidence is `INCONCLUSIVE`; valid evidence of a
contract violation is `FAIL`. Neither becomes PASS through a checkpoint or retry.
