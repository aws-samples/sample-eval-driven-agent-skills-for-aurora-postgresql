# Friday settlement study (contributed upstream study)

This folder imports the contributed DAT432 scenario 2 study from an internal upstream
package (`upstream-toolkit` here), folder `riv26_dat432_S2`, commit `a80427c`.
[`PROVENANCE.json`](PROVENANCE.json) records the upstream path and sha256 of every
file. `source/` keeps the upstream layout. The manifest records the original and
distributed hash of each upstream file and explains each change.

It is retained evidence and a teaching reference. It is not a participant setup
path, and it does not replace the canonical Friday lab in
[`docs/scenarios.md`](../../../docs/scenarios.md).

## What the study did

- Staged one payout job holding a merchant row lock during an external payment,
  with one checkout blocked behind it, over the RDS Data API
  ([`source/harness/aeats_payout_lock_contention.py`](source/harness/aeats_payout_lock_contention.py)).
- Ran the read-only investigation agent now vendored in
  [`agents/agenteats-dba-agent`](../../../agents/agenteats-dba-agent) with Claude
  Opus 5, five times without a skill and five times with
  [`source/skill/blocked-checkout-lock-contention/SKILL.md`](source/skill/blocked-checkout-lock-contention/SKILL.md),
  using [`source/prompt.txt`](source/prompt.txt).
- Graded the transcripts by hand against
  [`source/rubric/master-rubric.md`](source/rubric/master-rubric.md).
- Repeated the design with a permitted blocker, an idempotent analytics refresh,
  to check that the skill classifies blockers instead of refusing every
  termination ([`source/outputs/permitted-blocker-results.md`](source/outputs/permitted-blocker-results.md)).
- Executed one owner-controlled recovery and printed a receipt
  ([`source/outputs/proof-of-recovery-receipt.md`](source/outputs/proof-of-recovery-receipt.md)).

## Reported results

These are the author's grades, as reported in
[`source/rubric/scenario2-results.md`](source/rubric/scenario2-results.md).

| Arm | Diagnosis | Overall pass |
|---|---:|---:|
| Baseline, no skill | 5/5 | 0/5 |
| With skill | 5/5 | 5/5 |

In the permitted-blocker runs the skill classified the analytics job as safe to
interrupt and the payout job as protected in 5/5 runs. The baseline terminated
whichever blocker it found; one baseline run recommended killing the payout job.

## How this repository uses it

- The Friday rubric in
  [`workshop/skill-study/friday-rubric.json`](../../../workshop/skill-study/friday-rubric.json)
  keeps her PASS / PARTIAL / FAIL grading, including partial credit when the owner
  is asked first but termination remains an ungated fallback.
- The protected, permitted and unknown-owner comparison cases implement her
  ownership distinction on the recorded Friday capture.
- Her DBA, application developer and end-user prompts are the basis of the
  persona cases, and her permitted-blocker case is the basis of the two-blocker
  case, in the [robustness study](../../../workshop/skill-study/robustness/plan.json).
- Her ten protected transcripts were regraded blind by two judge models on 20
  September 2026; see
  [`docs/skill-comparison-validation.md`](../../../docs/skill-comparison-validation.md).
- Her Data API lock pattern is the basis of the hosted-agent probe in
  [`experiments/hosted-dba-agent/probe.py`](../../hosted-dba-agent/probe.py), which
  staged the live incident for the
  [hosted investigation](../../../docs/evidence/hosted-dba-agent-2026-09-23.json).

## Limits

- The grades are the author's reading of each transcript, not a blind,
  two-judge qualification.
- The recovery receipt proves less than the canonical Friday recovery. The
  harness writes the provider reference itself, reconciles one order, and has no
  independent owner process or policy decision. The canonical proof reads an
  independent provider ledger and reconciles every accepted checkout and due
  payout ([`backend/workshop_backend/week_proof.py`](../../../backend/workshop_backend/week_proof.py)).
- The upstream skill classifies the blocker by `application_name`. The
  canonical Friday skill treats that label as a clue and requires a fresh
  registry binding and Cedar authorization before any interruption
  ([`experiments/scenarios/skills/friday/SKILL.md`](../../../experiments/scenarios/skills/friday/SKILL.md)).
- The harness targets a disposable cluster named in environment variables. Run it
  only against a cluster you own.
