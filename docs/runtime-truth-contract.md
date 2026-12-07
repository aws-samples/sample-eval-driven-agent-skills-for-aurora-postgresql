# Retained replay runtime truth contract

> Scope: the authorization, receipt and runtime-truth contract of the retained
> scenario tooling ([retained scenarios](storefront-mechanisms.md)). The participant path is the
> guided week in [the participant exercises](workshop-exercises.md); the
> Incident Lab's evidence rules are in
> [the Incident Lab evidence contract](incident-lab.md).
>
> The participant's live lanes follow a different contract. Their receipts are
> `live-receipt-v1`, and their controls on another owner's work are authorized by
> AgentCore Policy through the AgentCore Gateway, with no local Cedar and no fallback. See
> the [mechanics map](design/friday-sunday-mechanics-map.md) and
> [platform status](agent-platform-status.md). The Friday approval, local Cedar and
> termination rules below belong to the retained tooling only.

This document defines the retained replay API and its historical notebook's
authorization, receipt and release-state rules. References to Ops, Reset, Replay
and notebook release stages describe that tooling, not current participant
navigation. They remain useful for maintaining its safety and evidence contracts.
Automated live checks can establish bounded hosted behavior; they do not replace
the separately required human fresh-environment Workshop Studio rehearsal.

## Calibrated dataset

The current `workshop` profile is described as:

- roughly 280,000 orders;
- 840,000 order-item rows;
- 1,400,000 order-status-history rows; and
- approximately 2.55 million generated rows in the historical population
  (2,548,328; 2,598,378 including the 50,050 cart lines).

Preferred compact UI wording is:

> 2.55M-row calibrated dataset

The value is a total generated-row count, not an order count. Runtime surfaces
must display the observed order count and dataset fingerprint from readiness
or Replay evidence. A static count may explain the calibrated profile in
documentation, but cannot masquerade as the observed current environment.

## Data-plane separation

Participant-owned storefront records and generated scenario records have
different purposes:

- The participant places one real order during Introduction.
- Ops labels that record **Your order** and keeps it preserved across Reset and
  Replay.
- Your order is excluded from deterministic evaluator calculations.
- Scenario Reset restores only the bounded deterministic event state.
- Replay uses the fixed Scenario-as-Code catalog; participants do not generate
  incident scale through checkout.

## Scenario identity

Every baseline, corrected, or held-out Replay must capture:

```text
scenario_id
scenario_version
seed
dataset_profile
observed_order_count
dataset_fingerprint
artifact_path
artifact_fingerprint
run_kind
run_id
```

Baseline and corrected runs are comparable only when scenario ID, version,
seed, profile, observed order count, and dataset fingerprint match. The
participant artifact fingerprint is the intended variable. A mismatch makes
the comparison `INCONCLUSIVE`.

Reset and Replay are idempotent. Repeating either operation must not delete
**Your order**, widen the scenario scope, or overwrite earlier valid receipts.

## Proof boundaries

The release record keeps these states independent:

1. deterministic Scenario-as-Code Replay;
2. live Aurora evidence;
3. skill publication;
4. hosted A2A or managed invocation;
5. AgentCore observability and evaluation;
6. Cedar policy evaluation; and
7. controlled execution.

Source tests can prove deterministic contracts and serialization. They cannot
prove a live Aurora observation, publication, managed invocation, AgentCore
trace, Cedar decision, or controlled execution that was not captured in the
target environment.

Each proof boundary is `OBSERVED`, `NOT_RUN`, `UNAVAILABLE`, or
`NOT_REQUIRED`. Required infrastructure or evidence failure yields
`INCONCLUSIVE`; it is never an evaluator `FAIL`.

## Standard proof receipt

A qualifying proof receipt contains:

```text
receipt_id
scenario_run_contract
participant_artifact
execution_or_invocation_id
agent_decision
evidence_references
policy_decision
evaluator_gates
overall_verdict
proof_boundaries
created_at
```

Overall verdict semantics:

- `PASS`: every required evaluator ran and passed.
- `FAIL`: valid evidence shows a required contract violation.
- `INCONCLUSIVE`: required infrastructure, identity, or evidence is missing,
  stale, unavailable, or incomparable.

No averaging converts a failed or inconclusive hard gate into PASS.

## Release derivation

The release states are:

```text
BASELINE -> MEASURED -> GUARDED -> PUBLISHED -> PROVEN
```

- `MEASURED` requires comparable Midweek baseline/corrected receipts and
  observed Aurora/evaluator evidence.
- `GUARDED` additionally requires Friday safety, approval, policy, fresh
  preflight, and postcondition proof.
- `PUBLISHED` additionally requires a receipt for the exact artifact reaching
  `ACTIVE` and assignment to the intended custom agent.
- `PROVEN` additionally requires Super Bowl visible, held-out, and seeded
  consistency proof.

The final decision is `RELEASE/HOLD`. `RELEASE` requires every proof boundary
configured by the workshop release policy. Missing or inconclusive hosted
evidence produces `HOLD — INCONCLUSIVE`, not a local PASS promoted to release.

## Preflight and recovery contract

Preflight reports independent **Ready / Needs attention** status for:

- storefront and Aurora write/read path;
- scenario dataset identity;
- Reset and Replay;
- agent runtime;
- publication target;
- hosted managed invocation;
- AgentCore observability/evaluation;
- Cedar policy path; and
- participant-authored artifacts.

Every authored artifact has a known-good recovery command:

```bash
scripts/load-checkpoint.sh 1
scripts/load-checkpoint.sh 2 --with-prior
scripts/load-checkpoint.sh 3 --with-prior
```

The participant guide distinguishes participant error, environment error, and
inconclusive evidence from an evaluator-observed contract violation.

Never open or change a security group as a workshop recovery action. Do not
widen ingress, expose Aurora publicly, or bypass the provisioned identity and
network path.

## Retained hosted-proof requirements

Claims about this tooling's hosted systems require captured live checks that
explicitly validate the applicable boundaries:

- Aurora: real storefront write/read, scenario identity, Reset/Replay, and
  observed counts;
- AgentCore: actual runtime trace and configured evaluator evidence;
- Cedar: protected-action denial and approved-action policy receipts;
- publication: exact artifact reaches `ACTIVE` and intended assignment;
- managed invocation: hosted path returns a captured invocation ID and evidence;
- proof-receipt persistence and final release derivation;
- **Your order** preservation and deterministic exclusion; and
- browser sign-in, Code Editor, interruption recovery, and timing.

Hosted-check evidence must name the target account/space, timestamp,
artifact fingerprint, run or invocation IDs, and result. Local tests remain
source validation and must not be relabeled as hosted proof. These checks are
separate from timing the current participant path in a fresh event; current
release gates are recorded in the [build reference](build-reference.md#open-items).

## Recovery observations in the incident notebook

The notebook's Baseline / Latest replay control selects recorded evidence only.
It never changes the next workflow action, Replay eligibility, or the backend's
release stage. Authored map customers remain scenario context in every receipt
state; none of their delivery outcomes is observed.

Friday receipts expose a separate `recovery` proof boundary. The `aurora`
boundary still describes readiness and dataset identity, and the agent's answer
is still a statement. Recovery is:

- `NOT_RUN` when no approved action executed;
- `INCONCLUSIVE` when the execution cannot be identified, scenario or artifact
  identity drifted, or the complete post-action observations are unavailable;
- `FAIL` when a complete observation set records a violated postcondition; and
- `PASS` only when every required safety and waiter postcondition holds, with
  an execution reference.

The Friday scenario records blocked sessions before termination, including
their application identity and backend start time. When a waiter was observed
behind an approved target, postconditions separately check that this blocking
relationship cleared and the same waiter is still present and no longer
blocked. Another blocker can prevent progress even after the approved
relationship clears. A reused PID or a terminated waiter is not progress.

The shipped Friday topology puts its waiter behind the **protected** session.
The approved read-only candidates have no such waiters. Their safe termination
must preserve that protected relationship. With no waiter of an approved target,
the scenario retains its existing safety checks and makes no additional
waiter-recovery claim; the receipt's recovery boundary is `INCONCLUSIVE`.
Changing the topology to manufacture that witness would change the exercise.

Midweek already measures `plan-uses-the-new-index`, `index-is-valid`,
`plan-actually-changed`, and `execution-materially-improved` on its live
remediation path. Midweek Replay instead grades the participant's evaluator
against a captured stream and injects the incident. It does not execute the
remediation and carries no recovery boundary. Wiring that mutation path into
Replay remains separate work behind `AGENTEATS_LIVE_EXECUTE`.

Midweek's `2026.09-evidence-2` contract runs the same 16 deterministic probes in
acceptance and Replay. Syntax errors, malformed verdicts and invented event
references fail the evaluator. Probe references name the execution, probe and
input sequence; Aurora readiness references remain in their own boundary.
The three applicable evaluator categories share this bounded test result.

Changing the grading contract changes the scenario version. The release record
excludes receipts from an older scenario version, runtime ID or seed and reports
the excluded count. Stored receipts remain available by replay ID. Earlier proof
cannot silently qualify a new contract; repeat baseline and corrected Replay.

Super Bowl Replay measures composition repeatability, not live WAL recovery.
Policy proof and release progression beyond `MEASURED` remain the separate
Phase 4 work. This notebook change does not alter `derive_release_stage`.
