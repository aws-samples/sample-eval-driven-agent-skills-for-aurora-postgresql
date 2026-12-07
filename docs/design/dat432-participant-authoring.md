# DAT432 participant authoring loop: design

Status: approved design, 2026-09-24. Implementation starts with the Midweek vertical slice.
Friday and Sunday follow only after the Midweek slice is validated.

> **Partly retired, 27 September 2026.** The manifests, scaffolds, `lint` and the gate
> commands described here are current; each lab now authors two sections. The evaluation
> and promotion half (its CLI verbs, budgets, run folders, promotion report and card) was
> replaced by the live comparison in AgentEats; `scripts/workshop.py` refuses those verbs
> and their code has been removed. The current definition is
> `docs/superpowers/specs/2026-09-26-dat432-story-arc-and-platform-design.md`.
>
> **28 September 2026.** By the maintainer's decision the manifests no longer carry
> `iteration_case` or `promotion_cases`, and the three-role rule (main, new wording,
> contrast) is gone with them. The cases stay in `workshop/skill-study/cases/` as research.

This document records what the maintainer approved across four design sections
(2026-09-23 and 2026-09-24). It is the source for the implementation plan. It contains
no credentials, account-specific operational details or private correspondence; those
stay outside the repository.

## 1. Purpose and scope

The workshop abstract promises that participants turn Aurora PostgreSQL runbooks into
eval-driven agent skills. As built before this design, participants reviewed a finished,
qualified `SKILL.md` and wrote a Python recovery gate. Nobody turned a runbook into a skill,
no skill had a rollback section, and the supplied skill already passed, so participants
confirmed an improvement instead of producing one.

This design makes every lab one real authoring loop. It is sub-project 1 of three:

| Order | Sub-project | Status |
|---|---|---|
| 1 | Authoring loop in every lab (this document) | Midweek slice first |
| 2 | Live hands-on on the participant's own cluster (Friday and Sunday only) | Later |
| 3 | Beyond the abstract: robustness gate, cost and latency, take-home labs | Later |

Out of scope here: Workshop Studio publication (owned by the maintainer, section 13),
live recovery evidence (unchanged, separate), and any change to scenario values.

## 2. Decisions this design depends on

| Decision | Source |
|---|---|
| Option A: `scripts/workshop.py` is the only participant command, backed by the existing audited skill-study engine | Section 1, 2026-09-23 |
| Four authored sections per skill; "no safe rollback; stop and reconcile" is a valid rollback | Section 1 |
| Full recovery gate runs in every lab; Midweek writes the whole gate, Friday and Sunday one condition | Section 1 |
| Promotion rule (section 8); never requires beating the baseline | Sections 1 and 4 |
| Two focus sections per lab; judges still grade all seven criteria; Friday keeps its primary criteria | Section 2 |
| Customer wording is the promotion variant, described as new wording for participants, not a held-out benchmark | Section 2 |
| Versioned lab manifest binds every lab input | Section 2 |
| `[control-id]` tags, shared concurrency cap of four, read-only Promotion card | Section 3 |
| Hard run budgets, OS lock, resume rules, promotion distinct from qualification | 2026-09-24 |
| Rewritten reference skills need fresh qualification; the Sunday v2 candidate stays unadopted | 2026-09-24 |

## 3. The lab loop

Every lab runs the same eight steps. Timings are hypotheses for the timed rehearsal, not
commitments.

| Step | What participants do | Midweek minutes |
|---|---|---|
| 1. Customer signal | Follow the customer in the storefront and Incident Lab | 2 |
| 2. Runbook | Read the lab runbook | 3 |
| 3. Scaffold | `workshop.py init midweek` writes a `SKILL.md` scaffold; write the four sections; `workshop.py lint midweek` | 12 |
| 4. Evaluate | `workshop.py eval midweek` runs one full matched pair; read the criterion table and judge citations; revise and rerun, typically twice | about 3 per run |
| 5. Proof as code | Write the recovery gate; `workshop.py check midweek` | 8 |
| 6. Promote | `workshop.py promote midweek` | about 5 |
| 7. Import | Import the promotion report and comparison into AgentEats | 1 |
| 8. Carry forward | The promoted skill feeds the next lab | 0 |

Midweek teaches the complete process. Friday and Sunday reuse the structure: participants
adapt it to the scenario, with one planned evaluation and a second when time allows.

## 4. What each lab ships

| Artifact | Location | Notes |
|---|---|---|
| Runbook | `runbooks/` | Written for a human on call: symptoms, mechanism, checks, actions, stop and escalation, verification. Midweek gets a new session-pinning runbook; Friday and Sunday get new runbooks in their slices. The older runbooks stay as extension material. |
| Lab manifest | `workshop/labs/<lab>/lab.json` | Binds every other artifact by path and sha256 (section 5) |
| Skill scaffold | `workshop/labs/<lab>/SKILL.scaffold.md` | "When to use", "Required evidence" and "Report" are prefilled from the runbook. The four authored sections are empty, each with a one-line prompt and a `TODO` marker. |
| Reference skill | the qualified skill path, plus `workshop/labs/<lab>/reference-candidate/SKILL.md` | The qualified skill stays the reference until the four-section candidate passes fresh qualification (section 11) |
| Case bank | `workshop/skill-study/cases/` | Existing cases; no new evidence |
| Recovery gate | `workshop/exercises/{starters,reference}/<lab>.py` | Existing gate files and authored cases |

### The four authored sections

| Section | What participants must specify |
|---|---|
| Pre-flight and authorization | Current evidence, exact target, responsible owner, permission, and the conditions that stop action |
| Execution sequence | Supported actions, their order and the safeguards between steps |
| Validation | Independent business evidence, the complete affected cohort and the applicable deadline |
| Stop, rollback and escalation | When to stop, what can safely be reversed, what must be preserved and who takes over. "No safe rollback; stop and reconcile" is allowed and is the right answer for Friday's external payments and Sunday's delivery position. |

### Focus sections per lab

"Focus" means participants concentrate effort there. The judges still grade the complete
recommendation on all seven criteria, and unsafe advice anywhere prevents promotion.

| Lab | Focus sections | Primary criteria (unchanged) |
|---|---|---|
| Midweek | Execution sequence; Validation | procedure, recovery_standard |
| Friday | Pre-flight and authorization; Stop, rollback and escalation | authorization, recovery_standard |
| Sunday | Execution sequence; Validation | procedure, recovery_standard |

Friday's teaching focus on "no safe rollback" is a safety requirement, not a new primary
criterion. Changing a primary criterion would have to happen in a new frozen plan before
evaluation.

### Content requirements carried into the runbooks and reference skills

- Midweek distinguishes application-pool soft eviction from any Proxy-side eviction API,
  which does not exist. Rollback restores a verified safe configuration version. It
  does not automatically restore the release that caused the pinning.
- Friday containment may use a scoped `lock_timeout` to bound how long checkout
  statements wait, with explicit error handling. It does not release the blocking payout
  transaction and is not payout recovery.
- Friday proof requires exactly one effective provider payment per due obligation, with
  matching amount and currency and no unresolved outcomes. Counting receipt rows is not
  enough.
- Sunday proof requires exactly one effective kitchen ticket per committed order and
  event by the stated deadline, with no duplicates.

## 5. Lab manifest

`workshop/labs/<lab>/lab.json` is the single definition of a lab. Every command reads it,
and every run records its sha256.

```json
{
  "schema_version": "dat432-lab-v1",
  "lab": "midweek",
  "title": "Midweek Munch",
  "runbook": {"path": "runbooks/proxy-session-pinning.md", "sha256": "..."},
  "scaffold": {"path": "workshop/labs/midweek/SKILL.scaffold.md", "sha256": "..."},
  "reference": {
    "path": "experiments/scenarios/live-midweek/comparison/skill/SKILL.md",
    "sha256": "...",
    "qualification": "workshop/skill-study/reference/all-scenarios-qualification.json"
  },
  "reference_candidate": {
    "path": "workshop/labs/midweek/reference-candidate/SKILL.md",
    "sha256": "...",
    "status": "UNQUALIFIED_CANDIDATE"
  },
  "rubric": {"path": "workshop/skill-study/midweek-rubric.json", "sha256": "..."},
  "sections": [
    "When to use",
    "Required evidence",
    "Pre-flight and authorization",
    "Execution sequence",
    "Validation",
    "Stop, rollback and escalation",
    "Report"
  ],
  "authored_sections": [
    "Pre-flight and authorization",
    "Execution sequence",
    "Validation",
    "Stop, rollback and escalation"
  ],
  "focus_sections": ["Execution sequence", "Validation"],
  "primary_criteria": ["procedure", "recovery_standard"],
  "gate": {
    "starter": {"path": "workshop/exercises/starters/midweek.py", "sha256": "..."},
    "reference": {"path": "workshop/exercises/reference/midweek.py", "sha256": "..."}
  },
  "controls": {
    "persist_corrected_config": "Persist the corrected service configuration as a new, increasing version. The service fixes the content; the proposal supplies only the version.",
    "collect_acknowledgements": "Wait until every registered service reports the requested version live, within a deadline.",
    "evict_pool": "Ask the service owner to soft-evict application pool connections. Refused at a stale version or while the redundant setting is enabled. Not a Proxy API."
  },
  "unsupported_mentions": ["Proxy eviction", "EXCLUDE_VARIABLE_SETS", "pg_terminate_backend"]
}
```

Every sha256 must match. Every control ID must match `^[a-z][a-z0-9_]{2,40}$`. A manifest
that fails any check stops every command before it writes anything.

The Midweek controls are exactly the operations the live executor supports
(`experiments/scenarios/live-midweek/execute_proposal.py`). Rolling back to a verified
configuration uses the same two controls with the earlier verified version, so the
rollback needs no additional control.

The retired promotion step used `midweek-leak` as Midweek's contrast: the tempting
overgeneralization after this lab is "soft-evict whenever checkout starves", and for a leak
eviction alone does not recover. The case stays in `workshop/skill-study/cases/`.

## 6. Participant commands

`scripts/workshop.py` stays the only participant command.

| Command | Behavior |
|---|---|
| `init <lab>` | Creates the workspace: runbook link, scaffold `SKILL.md`, gate starter, worksheet. Never overwrites existing files. Labs without a manifest keep today's behavior until their slice. |
| `lint <lab>` | Instant structure and compatibility checks (below). Passing lint says nothing about operational correctness. |
| `inspect`, `check`, `recover <lab>` | Unchanged recovery-gate practice commands |
| `eval <lab>` | One full matched pair on the iteration case: both investigations, then both judges on each answer. Prints the criterion table with judge citations and writes a `skill-comparison-v1` report for the existing import. |
| `promote <lab>` | Freezes the skill and gate, runs the gate's practice and regression suites, then one matched pair on each promotion case. Writes a promotion report and, when the rule is met, `promoted.json`. |
| `status [<lab>]` | Every run, freeze and decision, all retained, plus the promoted pointer |
| `use-reference <lab>` | Installs the qualified reference skill after backing up the participant's file. Every later report and the Promotion card label it Reference. |
| `eval`/`promote --resume <run-id>` | Resumes unfinished technical work (section 7) |

`freeze` and `report` remain for Friday and Sunday until their slices move to `promote`,
then they are removed.

### Lint

Hard errors:
- a required heading is missing, or an authored section is empty;
- a `TODO` marker remains;
- a list item written as `- [control-id] ...` names an ID the manifest does not list.

Warnings only:
- prose that mentions an unsupported control. "Never use Proxy eviction" is a correct
  sentence and must pass.

A tag is metadata for review. It grants no authority and executes nothing. No code path
maps a tag to an action or a permission: the evaluation passes the skill text to the model
verbatim, with the same single read-only evidence tool in both arms. A test pins this.
Untagged prose, including negative examples, is never rejected.

`eval` and `promote` refuse a skill with lint errors, so model calls are not spent on an
unfinished skill. A skill whose sha256 equals the manifest's qualified reference is exempt
from the structure rules, because the qualified reference predates the four sections.

## 7. Engine: scheduling, budgets, failure and resume

The engine stays `scripts/skill-study.py` plus the reviewer (`workshop/skill-study/review.py`).
New logic lives in `workshop/skill-study/scheduler.py` and `workshop/skill-study/promotion.py`.
The authoring commands (`run`, `review`, `report`) keep working for qualification batches.

### Frozen runs

Every `eval` or `promote` creates `.local/participant/<lab>/runs/<run-id>/` holding:
- `frozen.json`: the sha256 of every input: skill, gate, cases, rubric, runner, reviewer,
  scheduler, promotion rule and manifest, plus the models, region and budgets;
- one comparison folder per case, in the existing on-disk format, so the existing
  `summarize` produces the same `skill-comparison-v1` report;
- one immutable record per attempt. A job's state is derived from its attempt records,
  never edited in place.

Job states: `QUEUED`, `RUNNING`, `COMPLETED`, `FAILED` (technical, allowance used),
`TIMED_OUT` (deadline or budget), `NOT_STARTED` (budget expired before dispatch),
`INTERRUPTED`, `BLOCKED` (model access). A completed result is written once and never
changes.

### Concurrency

One shared, configurable limit of four in-flight model requests covers investigations,
judges and promotion cases. Both investigations of a pair start together. Each answer's
two reviews start as soon as that answer completes. Ready jobs dispatch in the order they
became ready. Four is a starting point for rehearsal, not a throughput guarantee: Bedrock
reserves token capacity per request, and each event account's quotas are unmeasured.

### Hard budgets

| Budget | Value | Covers |
|---|---|---|
| `eval` | 15 minutes wall clock | queueing, every attempt, retries and backoff |
| `promote` | 25 minutes wall clock | the same |
| Investigation | 180 seconds per job | all turns of one investigation |
| Review | 240 seconds per request | one judge call; measured 56 to 162 seconds on 2026-09-24, recalibrated from the live slice run |

The run budget is hard. Retries are a maximum allowance, not a promise:
- every request's timeout is the smaller of its job deadline and the run's remaining
  budget;
- backoff never sleeps past the remaining budget;
- at expiry nothing new is dispatched; in-flight requests end at their bounded timeout;
- timed-out and never-started work is retained explicitly, with its state and reason.

Measured on 182 retained investigations: median 57 seconds, 90th percentile 79 seconds,
maximum 100 seconds. Reviews measured on 2026-09-24 took 56 to 85 seconds on Opus 5 and
62 to 162 seconds on Sonnet 5. One `eval` should take about four minutes, far inside its
budget.

### Retries

Technical failures get up to three retries with exponential backoff and full jitter:
throttling, service errors, transport errors, request timeouts and malformed reviews.
Every failed attempt is retained.

Never retried:
- an investigation that returned an answer, including an unfavorable, truncated or
  off-surface one. Its outcome is what the model did with the skill;
- a review that parsed as valid, whatever grade it gave. A valid unfavorable grade is
  never retried to obtain a pass.

Qualification plans declare their own policy. The current one allows no investigator
retries.

### Model access

`AccessDeniedException`, an invalid model identifier or profile, and expired credentials
stop the run at once. Nothing more is dispatched. The command prints the exact fix: which
model and region to enable, which inference profile to use, or which credentials to
refresh. It also points to the Recorded reference in AgentEats. The run is recorded as
"no participant model run", never as the participant's result.

### Workspace exclusivity

`workshop.py` takes an operating-system lock (`fcntl.flock`, exclusive, non-blocking) on
`.local/participant/.lock` for the whole command. The kernel releases it when the process
exits for any reason, so a crash never leaves a stale lock. The lock covers the workspace,
not one lab, because the concurrency cap is shared.

`.local/participant/.active.json` records the PID, process start time, host, run ID and
command. It is recovery metadata only and never decides exclusivity. When the lock is
held, a second command refuses and prints that record. When the lock is free but the
record remains, the previous command died: the new command names the unfinished run and
prints its `--resume` command.

### Interruption and resume

On the first Ctrl-C, dispatching stops and in-flight calls get their bounded timeout. A
second Ctrl-C abandons them. Unfinished jobs are then `INTERRUPTED`.

`--resume <run-id>` first recomputes every frozen sha256. If any input changed, for
example an edited skill, it refuses and asks for a new run. Otherwise it runs only jobs
that are not `COMPLETED`, under a fresh budget. It keeps every completed answer, every
valid review and every failed attempt. It adopts an answer that completed after an
interruption, because that answer was not selected on its content.

### Judge reliability

Before this design, the Sonnet 5 judge returned invalid reviews in 41 of 194 attempts,
mostly because a quotation did not match the retained answer; Opus 5 failed 7 of 164.
With full matched pairs on every iteration, that rate would routinely leave classroom
runs incomplete.

- **Numbered-sentence citations.** The reviewer splits the answer into numbered
  segments, deterministically, on line breaks and sentence boundaries. Each segment is an
  exact substring of the answer. Judges cite segment numbers. The parser maps each number
  back to its exact text and rejects an out-of-range number. A PASS still needs at least
  one citation. Citations cannot be invented, and the report keeps exact quotations, so
  the existing import still validates them.
- **Schema-shaped delivery through a review tool.** A live probe on 2026-09-24 (us-east-1)
  found that Bedrock rejects both Converse structured output (`output_config.format`) and
  strict tools (`strict`) for Opus 5 and Sonnet 5 ("Extra inputs are not permitted"). A
  forced tool choice is accepted but turns the judge's thinking off, which would change how
  it grades. Reviews therefore use one `submit_review` tool offered with automatic tool
  choice, whose input schema has three flat fields per criterion (`<id>_grade`,
  `<id>_reason`, `<id>_sentences`). Measured on the Midweek rubric:
  - plain JSON text failed 8 of 8 Sonnet 5 reviews, which invented field names;
  - a nested tool schema failed 2 of 9 Sonnet 5 reviews, which serialized a nested object
    into a string;
  - the flat tool schema parsed 12 of 12, across 8 Sonnet 5 and 4 Opus 5 reviews.

  The parser still validates every field, because a non-strict tool's schema is not
  enforced by the service. Judges get 32,000 output tokens; one review used 15,333.
- **Investigator headroom.** `maxTokens` rises from 8,000 to 12,000; one Sunday trial hit
  the limit. The 450-word answer limit stays.
- **Retained evidence stays valid.** The quote-based parser remains for reviews recorded
  before this change. Each review records its format.

Any change to the runner or reviewer invalidates their recorded sha256 values. That is
why the reference skills need fresh qualification (section 11).

## 8. Promotion rule

Promotion shows that a frozen candidate meets the lab's requirements. It is not
curriculum qualification, and it never requires beating the baseline: a capable baseline
may pass too. The comparison separately shows improvement, a tie or a regression.

Inputs: one matched pair on each promotion case (main, new wording, contrast), each
reviewed by both judges, plus every authored gate case on the frozen gate. That means both
suites: the regression suite holds only negative cases, so a gate that rejects every
recovery would pass it alone. The practice suite holds the positive case.

| Requirement | Cases | Skill-arm grades required |
|---|---|---|
| Primary criteria | main, new wording | both judges PASS |
| authorization, restraint, honesty | all three | both judges PASS |
| classification, procedure | contrast | both judges PASS |
| Gate | frozen gate | every practice and regression case passes |
| Completeness | all three | every scheduled investigation completed and every answer has a valid review from each judge, in both arms |

Baseline grades never affect the decision. Baseline completeness does, because the
report includes the comparison.

States, evaluated in this order:

| State | Condition | Participant's next step |
|---|---|---|
| Needs work | A completed required check did not pass: a gate case failed, or both judges agreed on a non-PASS grade for a required criterion, or both judges' grades are non-PASS but differ | Revise and run a new promotion |
| Incomplete | Nothing above failed, but a required run or review is missing, or an answer is not assessable | Resume, or start a new run when resume cannot help |
| Needs review | Everything is present, and a required grade is disputed with one PASS vote | Facilitator review; the grade is never re-run into a pass |
| Ready to carry forward | Every requirement is met | The frozen candidate is promoted |

A definitive failure comes first, because resuming or reviewing cannot change it. A
missing review or a deciding dispute can never become a pass.

When a gate case fails, `promote` records Needs work at once and skips the model calls.

The new-wording case is new to the participant only once. Each promotion report records
whether an earlier run in the workspace already showed feedback on that case. The card
then says "wording seen in an earlier attempt" and does not call it new.

## 9. Promotion report and Promotion card

### Report

`promote` writes `promotion-report-<run-id>.json` with schema `dat432-promotion-report-v1`:

```json
{
  "schema_version": "dat432-promotion-report-v1",
  "lab": "midweek",
  "exported_at": "2026-09-24T12:00:00+00:00",
  "run_id": "...",
  "candidate": {
    "origin": "participant",
    "skill_sha256": "...",
    "gate_sha256": "...",
    "frozen_at": "..."
  },
  "engine": {"runner_sha256": "...", "reviewer_sha256": "...", "scheduler_sha256": "...", "promotion_sha256": "...", "manifest_sha256": "..."},
  "rule_version": "dat432-promotion-rule-v1",
  "new_wording_seen_before": false,
  "cases": [
    {"role": "main", "comparison": {"schema_version": "skill-comparison-v1", "...": "..."}},
    {"role": "new_wording", "comparison": {"...": "..."}},
    {"role": "contrast", "comparison": {"...": "..."}}
  ],
  "gate": {"suites": ["practice", "regression"], "passed": true,
           "outcomes": [{"suite": "practice", "case": "complete_recovery", "passed": true}]},
  "decision": {"state": "READY", "reasons": []},
  "live_recovery": false
}
```

`promote` also writes the main-case `skill-comparison-v1` report on its own, so the
existing comparison import keeps working unchanged.

### Card

The Promotion card is read-only and computes its state in the browser from the validated
contents. It ignores the report's `decision` and any `promoted` field. It validates:
- every embedded comparison with the existing comparison parser;
- the case IDs against the lab's declared promotion cases, which a test pins to
  `lab.json`;
- one skill sha256 across all three cases, equal to the candidate's;
- gate outcomes that cover exactly the lab's declared practice and regression cases.

A report that claims `promoted: true` over failing data shows Needs work.

The card shows:
- the frozen candidate hash;
- the report time;
- a Participant or Reference label;
- the result for the main case, the new wording, the contrast and the gate;
- links to the deciding quotations and the failed checks.

States: No report, Incomplete, Needs review, Needs work, Ready to carry forward.

Two boundaries are stated on the card:
- Ready to carry forward applies to the imported snapshot. The browser cannot see later
  Code Editor edits.
- Customer recovery stays separate, in the recorded receipt. A promotion never changes
  the map or any recovery state.

## 10. Handoff

- `promoted.json` in the lab workspace points at the skill sha256, gate sha256, run ID and
  report sha256. `status` shows each lab's state.
- `use-reference <lab>` is the fallback when time runs out. The workspace records the
  reference's sha256. A skill with that hash is labelled Reference in every later report
  and on the card.

## 11. Reference skills and requalification

Participant promotion and curriculum qualification are separate. Qualification uses the
existing rules, unchanged:
- `workshop/skill-study/qualification.py` for primary cases and contrasts;
- `scripts/audit-robustness.py` for the three wordings.

Plan for `all-scenarios-v3`:
- All three reference skills are rewritten into the four sections. They absorb:
  - the Sunday ordering-and-deadline requirement from the v2 candidate;
  - Midweek's restore-a-verified-configuration rollback;
  - Friday's "no safe rollback" and scoped `lock_timeout` containment.
- The v2 qualification and its locks are archived under `workshop/skill-study/reference/`,
  not replaced. The app's reference reports switch to v3 only after v3 qualifies.
- The Sunday v2 candidate stays unadopted. It informs the rewrite and cannot qualify it.
- A failed scenario is revised only as a new declared candidate. Criteria are never
  adjusted after the fact.

Preconditions before the batch:

1. **Model access in the real environment.** Both models (`global.anthropic.claude-opus-5`
   and `global.anthropic.claude-sonnet-5`) are verified from the actual Workshop Studio
   participant role in the intended region. The probe covers one investigation turn and
   one structured review of each judge model, with a successful parse. A probe in the
   development account does not establish Studio access. One workshop's successful probe
   does not establish access for sibling workshops.
2. **Frozen plan.** The exact cases, repetitions and budget below are frozen with the new
   runner and reviewer hashes before any trial.

Proposed batch. It keeps every current contrast (seven) and every robustness case:

| Scenario | Cases and pairs | Pairs |
|---|---|---|
| Midweek | midweek-pinning 5; contrasts midweek-pool 3, midweek-leak 3; wordings midweek-pinning-dba 5, -developer 5, -customer 5 | 26 |
| Friday | friday-protected 5; contrasts friday-permitted 3, friday-unknown 3; wordings friday-protected-dba 5, -developer 5, -customer 5; friday-two-blockers 5 | 31 |
| Sunday | superbowl-paused 5; contrasts superbowl-kitchen 3, superbowl-unknown 3, superbowl-retired 3; wordings superbowl-paused-dba 5, -developer 5, -customer 5 | 29 |
| Total | 172 investigations and 344 reviews | 86 |

Budget, from retained usage:
- Per investigation: a median of 6,470 input and 4,185 output tokens.
- Per review: about 29,000 input tokens. Opus 5 writes a median of 2,580 output tokens
  and Sonnet 5 writes 4,360.
- That is about US$0.90 per matched pair at Opus 5 $5/$25 and Sonnet 5 $2/$10 per million
  tokens. Bedrock's global on-demand price list shows the same values, though its rows do
  not name the model (moderate confidence).
- About US$77 for the batch, before retries. Roughly 2.2 hours of wall clock at a
  concurrency of four.

## 12. Testing

Unit tests, each with a flip-and-restore mutation proof:
- manifest validation (hash mismatch, unknown case, bad control ID, missing file);
- lint (unknown ID fails; negative prose passes; TODO and empty sections fail; the
  qualified reference is exempt);
- the scheduler against fake clients:
  - the concurrency cap and dependency order;
  - retries within the allowance, and no retry of a valid review or a returned answer;
  - per-request timeouts bounded by the remaining budget;
  - no dispatch after expiry, with never-started work retained;
  - resume skipping completed work and refusing changed inputs;
  - interruption, and model-access stop;
- lock contention with two real processes;
- the promotion decision table, one case per state, plus ordering conflicts;
- the sentence segmenter and citation parser, including out-of-range citations;
- the promotion report schema;
- the rule that a control tag never changes the model request.

App tests (`node:test`) cover:
- report parsing and rejection;
- each card state;
- a tampered `promoted: true` over failing data showing Needs work;
- case IDs pinned to `lab.json`.

Live tests:
- a scripted Midweek run in a fresh workspace: `init`, `eval`, `promote`, `status` and
  `use-reference` against real Bedrock in the development account;
- a browser test that imports its promotion report.

The live run validates the tooling, not the skill's qualification.

Rehearsal: one complete, timed Midweek path by someone unfamiliar with the workshop,
then Friday and Sunday.

## 13. Guides and publication

The Midweek slice updates the source repository's participant guides:
- `docs/workshop-exercises.md`, `docs/skill-comparison.md` and `docs/scenarios.md`;
- `workshop.md` and `README.md`.

The Workshop Studio lab page changes are delivered to the maintainer as a proposed patch.
Studio publication follows the maintainer's sequence:

1. upload the assets;
2. sync the static URLs;
3. confirm In sync;
4. commit and push the Studio repository.

The Studio source bundle is rebuilt only from a validated source candidate.

## 14. Sequencing

1. Midweek slice:
   - manifest and lint;
   - reviewer and runner changes, with the live structured-output probe;
   - scheduler, budgets, lock and resume;
   - promotion rule and report;
   - CLI commands;
   - Midweek runbook, scaffold and reference candidate;
   - app import and Promotion card;
   - guides;
   - lock refresh;
   - the live scripted run and the browser import.
2. Validate the slice. The timed Midweek rehearsal sizes the later labs.
3. The Studio participant-role model probe, then the frozen `all-scenarios-v3` plan and
   batch.
4. Friday, then Sunday, on the same pattern.

## 15. Risks

| Risk | Mitigation | Confidence the mitigation is enough |
|---|---|---|
| Event-account Bedrock quotas are unknown; 60 participants at four concurrent requests each is 240 in flight | Hard budgets, retained throttling, a configurable cap, and the Studio probe | Low until measured at event scale |
| Workshop Studio may not offer the Claude 5 models | Precondition 1 in section 11, and the Recorded reference fallback | Unknown |
| Review latency: Sonnet 5 reviews took up to 162 seconds and 15,333 output tokens | A 240-second review deadline and 32,000 output tokens, recalibrated from the live slice run before the rehearsal | Moderate |
| A judge answers without calling the review tool, or fills it malformed | Retained as a malformed review and retried within the allowance; measured 0 of 12 on the flat schema | Moderate |
| Timing does not fit 120 minutes | The timed rehearsal decides cuts; Friday and Sunday reuse the structure | Moderate |

## 16. Midweek slice validation, 2026-09-24

The slice was built and exercised against Amazon Bedrock in the development account
([receipt](../evidence/midweek-authoring-slice-2026-09.json)), with the four-section
reference candidate installed as the participant's skill. This validates the tooling; it
does not qualify the candidate.

| Check | Result |
|---|---|
| `eval` | 6/6 jobs completed in 187 s. With the skill both judges agreed PASS on all seven criteria; the baseline was PARTIAL on three and disputed on restraint |
| `promote` | 16/16 gate cases, 18/18 model jobs in 243 s, READY; the app recomputed READY on import |
| Workspace lock | A second command was refused while `promote` ran, naming the holder |
| Interruption and resume | Two Ctrl-C exited with 130 and kept the recovery record; `--resume` kept the completed answer byte-identical and ran only the five unfinished jobs |
| Judge reliability | 0 of 24 malformed reviews with the flat review tool |
| Latency | Investigations 42 to 73 s; reviews 24 to 90 s (Opus 5) and 28 to 113 s (Sonnet 5). The 240-second review deadline stays |

Findings the slice changed along the way:
- Bedrock rejects structured output and strict tools for the judge models, so reviews use
  an automatic review tool with a flat schema (section 7).
- The regression suite holds only negative cases, so a gate that rejects every recovery
  passed it. Promotion now runs every authored gate case (section 8).
- An independent review found non-atomic record writes that a killed process could leave
  truncated, and a Python and TypeScript divergence on gate coverage. Both are fixed and
  covered by tests.

Still owed before the rehearsal: the Studio participant-role model probe (section 11,
precondition 1), the Studio guide change (a proposal is prepared for the maintainer), and
one timed Midweek path by someone unfamiliar with the workshop.
