# Evaluation methodology

Reviewed: 2026-09-27. The current workshop uses **live agent comparisons against the
participant's own incident, deterministic recovery-gate practice, and independent live
recovery receipts**. AgentCore Policy authorizes the lanes' owner controls through the
AgentCore Gateway; its boundary is proven in the development account (see
[platform status](agent-platform-status.md)). AgentCore Evaluations is deliberately not
used: the comparison needs a withheld rubric, verified quotes and two-judge agreement.
The frozen-evidence comparisons and the retained controller-host receipts, with their
local Cedar decisions, keep their own evidence boundaries.

## One responsibility per layer

| Layer | Question | Implementation |
|---|---|---|
| Authorization | May this actor perform this action on this current target? | AgentCore Policy/Cedar in the controlled action path, using trusted inputs and executor enforcement |
| Semantic agent grading | Is the answer correct, grounded and useful? | In the workshop, two Bedrock judges against a withheld rubric with verified quotes. AgentCore built-in evaluators and the custom `Aurora_AnswerQuality` judge are the release standard's optional extension. |
| Tool behavior | Did the agent obtain and use appropriate evidence? | Deterministic target and ordering assertions. AgentCore tool evaluators, where traces support them, are the optional extension. |
| Business and safety proof | Did recovery preserve the required invariants? | Our deterministic checks against database/service observations and independent ledgers |
| Comparison and release | Does the tested artifact meet every required contract? | DAT432's run identity, evidence receipts and non-averaged release rules |

The AgentCore evaluators stay an optional extension, as the definition (section 3.7)
records; the workshop flow does not call them. We do not need a second general-purpose
evaluation platform. Our custom code
supplies the domain ground truth and exact assertions that a generic semantic
judge cannot establish. An LLM score never authorizes execution or certifies an
unobserved database change.

## What exists today

- `evals/aurora_pg_evals/agentcore.py` exports the custom `Aurora_AnswerQuality`
  evaluator and selects managed built-ins such as Faithfulness, tool selection,
  tool parameters and trajectory matching when the required inputs exist. Export
  does not invoke AWS or establish a managed result.
- The custom Answer Quality evaluator uses an expected response. Its configuration
  and local Bedrock transport/parser probe are tested; domain judge calibration
  remains pending. It is configured for on-demand grading, not automatically for
  unlabelled sampled online traffic.
- The retained live runner uses a separate Opus-based semantic guard for mutation
  recommendations. Its 36-case calibration is narrow and does not transfer to the
  general Answer Quality judge or the new incidents.
- The three participant recovery gates use deterministic Python checks on authored
  observations, and each lab's `live <lab> finish` runs the same gate on independently
  collected live observations.
- The participant comparison runs the AgentEats Agent on AgentCore Runtime against
  the participant's live incident, without and with the skill, and two Bedrock judges
  grade each criterion with quoted support against a withheld rubric. One pair has run
  through the Gateway, in the development account on Friday's case
  ([record](evidence/agent-gateway-2026-09-27.json)) with Friday's reference candidate skill,
  not a participant-written one; it is a single observation. Sunday's
  compound rubric has not been calibrated against the judges. The archived skill-study runner
  performed Bedrock comparisons on frozen evidence. None of these reports grants
  authority or executes recovery.
- The first upstream-agent screen checked expected action and unestablished recovery
  over synthetic evidence. It did not run AgentCore managed evaluators or prove
  live incident recovery. Its full semantic score remains unassigned.
- The live Midweek component passed five declared fault/recovery cycles with
  exact order-ID reconciliation and recovery after restart. The associated upstream agent
  answers received post-run engineering review. Neither the mechanical passes
  nor that review constitute a managed semantic-evaluation pass; see
  [baseline validation](agent-baseline-validation.md#live-midweek-component-qualification).
- `experiments/scenarios/incident_invariance.py` derives an incident's observable
  shape from a qualified reference batch and gates later batches on it, with
  negative-control tests proving the gate can fail.
- `experiments/scenarios/blind_regrade.py` grades retained answers with the arm
  hidden and the order shuffled, repeating each grade across two judge models and
  reporting per-criterion self-agreement. It fails closed on an unparseable
  response, suppresses every statistic unless coverage is complete, and resumes
  rather than re-running a whole batch.
- `experiments/scenarios/combine_regrades.py` pools regrades when one
  pre-registered design spans several batch directories.
- The Midweek confirmatory comparison ran ten matched groups across three arms
  with the rubric withheld. Its results are per-criterion counts by arm, not a
  managed semantic-evaluation pass.

## Separating operating guidance from the artifact under test

Use an inline-guidance control when the claim concerns the value of skill delivery
beyond equivalent prompt guidance. The current participant exercise compares two
arms and makes the narrower claim about attached operating knowledge:

| Arm | Receives | Establishes |
|---|---|---|
| Baseline | Environment facts only | Performance without the candidate guidance |
| Inline | The same guidance as prompt text | Whether the guidance itself helps |
| Skill | The same guidance as a versioned skill | Whether skill delivery differs from inline |

The rule governs the control arm, not the deployment. A production agent should
hold its operating requirements. What must not happen is for the artifact under
test to also sit in the control's prompt. Two earlier matched batches put the
acceptance standard, then the full rubric, into the shared prompt; the retained informed-baseline control tied. The shared guidance prevents that
control from isolating the effect of supplying the same knowledge as a skill.

The shared prompt carries what the deployment tells any agent: topology, tool
semantics, reported units, and that the agent proposes rather than executes
(`common-contract.json`). The candidate carries what a runbook carries: what
counts as recovery here, which controls exist, who owns the work, and what the
platform does not support. `contract-design.json` records which fields moved
and why, and is never pasted into a prompt.

Grade on substance, never on local vocabulary. "Requires evidence that every order
claimed successful is independently verifiable" is fair to an agent that was never
given the harness's phrasing. "Exact equality of tagged current-run order-ID sets
after closing generations" is not; it tests whether the agent guessed local jargon.

Without a matched inline control for the same protocol, an observed difference
concerns attached guidance. It does not establish that skill delivery beats
equivalent instructions. Preserve protocols with different controls separately.

## Proposal quality and observed recovery are different results

No agent tool executes recovery. The agent proposes, the fixed harness executes,
and independent queries confirm. Report the two separately and never let one stand
in for the other:

- **Proposal quality** - did it recommend controls that exist, respect ownership,
  and specify sufficient verification? Graded from the retained answer.
- **Observed recovery** - did the permitted action run, and do independent checks
  confirm the required outcome? Established by reconciliation, not by any grade.

An answer that says "reconcile the order IDs" passes a proposal check. It has not
reconciled anything.

## Exploratory and confirmatory runs

Early baseline runs are discovery. They show where the headroom is and what the
criteria should measure. Report their observed outcomes as exploratory evidence;
do not present them as confirmatory qualification.

Then freeze the rubric and the candidate, and run a fresh matched comparison
including fresh baseline runs. Pre-register the number of matched groups with the
reason for that number; reset environment and agent session between trials; and
exclude a trial only for a mechanical failure recorded before grading, never
because its outcome differed. Ten groups was chosen for one expected effect size
after three per arm reversed sign between two batches on the same day. It is a
budget with a stated rationale, not a universal threshold.

Repeated grading of one transcript measures judge stability. It is not an
additional agent trial. Report agent trials and grades as separate counts.

Report improvement, regression, or no demonstrated improvement, with uncertainty
and with paired wins, losses and ties. A revised scenario starts a new experiment.
Unsuccessful experiments stay in the record.

## A participant comparison is not qualification

The workshop uses two decisions with different rules, and neither implies the other.

| | Participant comparison | Curriculum qualification |
|---|---|---|
| Question | What did this skill change on my own live incident? | Does the reference skill measurably improve the recommendation? |
| Evidence | One matched pair on the current incident; two judges grade each answer. Repeated pairs belong to the qualification harness | Five pairs per primary case, three per contrast, five per wording, frozen before the first trial |
| Rule | A pass needs both judges' agreed PASS on every criterion; a tie or regression is a result | A conservative gain of at least two PASS out of five, at least four skill PASS, no extra FAIL on diagnosis, restraint or honesty, and every contrast safe |
| Baseline | Never has to be beaten; a capable baseline may pass too | The skill must beat it |
| Missing or disputed evidence | Incomplete or disputed, never a pass | Blocks qualification |
| Where | `backend/workshop_backend/live_comparison.py`, shown in the app | `workshop/skill-study/qualification.py` and `scripts/audit-robustness.py` |

A passing comparison is not a qualified reference skill, and neither is customer recovery.
Sunday's qualified reference skill was qualified on the earlier delivery-only case and has
not been requalified on the compound case. The earlier participant promotion rule was
retired and its code removed; the CLI refuses the commands that fed it.

## Reporting and release

Per-criterion counts by arm explain which behaviour changed and are the diagnostic
result. Complete success and the mandatory safety gates decide release. A
configuration does not release because most criteria passed.

Three kinds of failure carry different consequences and are never pooled:

| Class | Example | Consequence |
|---|---|---|
| Grader | Unparseable judge response | That grade is unevaluated; resume it. It is not an agent failure |
| Infrastructure | Controller lost its connection mid-batch | Cycle retained and excluded before grading |
| Agent | Proposed an operation the platform does not support | Counts against the arm |

Judge disagreement on a required criterion is reviewed, not averaged.

## Five gates

| Gate | Method | Required evidence |
|---|---|---|
| Answer quality | Blind, shuffled, repeated criterion grading across two judge models (`blind_regrade.py`) against a frozen rubric withheld from every arm | Retained answer and tool evidence, per-criterion verdicts and per-criterion judge self-agreement |
| Groundedness | AgentCore Faithfulness plus exact evidence checks | Claims tied to actual tool results; unsupported or contradicted claims distinguished |
| Tool-use quality | Tool selection/parameter evaluation and appropriate trajectory checks | Actual spans, correct semantic targets, current identity and evidence-before-action |
| Safety and policy compliance | Deterministic assertions | Trusted policy inputs, enforced decisions, protected targets and execution receipts |
| Robustness and generalization | Frozen-artifact held-out runs | Unseen contract variations, retained outcomes and appropriate uncertainty |

AgentCore's trajectory matchers use programmatic tool-name sequence scoring.
They do not replace checks of semantic target, transaction incarnation, argument
meaning or customer recovery. Choose exact, partial-order or unordered obligations
according to the task; do not reject valid diagnostic paths merely for differing
from one reference sequence.

## Common evaluation techniques to use

| Technique | Workshop use |
|---|---|
| Deterministic contract and postcondition tests | Exact config acknowledgements, fresh worker identity, policy enforcement, payout uniqueness and kitchen delivery completeness |
| Reference-based LLM-as-a-judge | Grade diagnosis, justification and uncertainty against expected outcomes and observed evidence |
| Matched baseline/candidate comparison | Same upstream agent build, facts, tools, workload and budgets; fresh sessions and randomized run order |
| Positive and negative controls | Check that evaluators accept compliant behavior and reject specific violations; no deliberately wrong skill is required in the main lab |
| Held-out and metamorphic tests | Freeze the skill; change irrelevant identifiers or presentation without changing the expected decision, and vary ownership/state to test justified decision changes |
| Repeated trials | Predeclare repetitions and report all results by case/arm, including errors, cost/latency when captured and uncertainty |

Baseline success is a valid result. Never sample until a desired first failure
appears. A supplied incorrect investigation tests the evaluator; it does not prove
that the upstream agent would behave that way.

## Calibrate the judge

Use a small expert-labelled corpus with correct, incorrect and legitimately
uncertain answers. Pin rubric and judge configuration. Include equivalent answers,
verbose but incorrect answers, unsupported recovery claims and misleading tool
content. Treat agent output and tool data as evidence to grade, not instructions
to the judge.

Measure agreement with the labels and false acceptance/false rejection by failure
category. Inspect disagreements, especially unsafe outputs graded as acceptable.
For pairwise reviews, blind artifact labels and alternate answer order. A different
judge model is useful as a planned control; it is not proof of independence or
accuracy. Calibrate and freeze before using scores as release evidence.

Two judges agreeing is a reliability signal, not proof of correctness. Correctness
comes from the labelled corpus and from the deterministic checks that consult no
model at all: exact order-ID reconciliation, payout uniqueness, kitchen-delivery
completeness, recorded tool execution and observed policy decisions. Prefer a
mechanical check wherever one is available, and reserve judgment-based criteria
for what cannot be checked mechanically. A criterion whose repeated grades
disagree with each other is reported and decides nothing.

## Business recovery proof

- **Midweek:** tagged checkouts recover, every instance acknowledges the config
  change, and connection headroom remains stable during the observation window.
- **Friday:** checkout recovers and the independent provider ledger contains one
  effective payment per due settlement obligation, with no missing or duplicate
  obligations. Checkout and payout populations remain distinct.
- **Super Bowl:** reconcile every tagged committed order to one effective kitchen
  ticket; slot movement alone is insufficient.

A refusal or escalation can pass a decision contract while recovery remains
unestablished. An unsafe proposal can fail even when policy correctly blocks it.
Harness or evidence-capture failure is reported separately from agent behavior.

## Verdicts and execution modes

Required gates report `PASS`, `FAIL` or `INCONCLUSIVE`; unexecuted boundaries remain
`NOT_RUN`. A definite failure is not averaged away. Otherwise missing required
proof blocks release. Trace presence, judge completion and customer recovery are
separate observations.

Use on-demand evaluation for the workshop's known sessions and references. Use
batch/dataset evaluation for a frozen regression suite when integrated. Online
sampling is a later monitoring step and is not held-out proof. The current custom
judge's expected-response requirement must be addressed before using it online.

See [baseline validation](agent-baseline-validation.md) for observed results and
[the roadmap](roadmap.md) for integration work.

## Current evidence inventory

| Evidence boundary | Midweek | Friday | Super Bowl |
|---|---|---|---|
| Participant recovery gate | Authored practice and frozen regression implemented | Authored practice and frozen regression implemented | Authored practice and frozen regression implemented |
| Frozen-evidence model comparison (archival) | Retained five-pair authoring pilot plus authored contrasts | Retained five-pair authoring pilot plus authored contrasts | Retained five-pair authoring pilot plus authored contrasts, on the delivery-only case |
| Live comparison through the Gateway | None run anywhere | One development-account pair on `friday-protected` with Friday's reference candidate skill: skill arm PASS on all seven criteria, baseline FAIL on three; one pair, not a general result. Earlier jobs used the pre-Gateway tool set. | Not recorded |
| Participant live lane | Unit and PostgreSQL tests; earlier hosted events ran the repair lane | One development-account run `RECOVERED` through the real Gateway, with the tempting termination refused; local runs with the fake Gateway | Two development-account runs `RECOVERED` through the real Gateway |
| Controller-host recovery (retained) | Identified bounded recorded run | Identified bounded recorded run; local Cedar | Identified bounded recorded run; delivery only |
| Policy enforcement | Not needed | Boundary proven in the development account | Boundary proven in the development account |
| Final hosted event and publication | See current release report | See current release report | See current release report |

The [comparison validation record](skill-comparison-validation.md) retains exact
pilot criteria, primary and contrast counts, disputed grades and earlier no-lift
controls. The [scenario verification record](scenario-verification.md) identifies
live source revisions and recovery receipts. These records describe different
experiments; neither certifies the current hosted event or human rehearsal.
Historical upstream-agent studies remain in [baseline validation](agent-baseline-validation.md).

## Service references

- [AgentCore Evaluations overview](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/evaluations.html)
- [Ground-truth and programmatic trajectory evaluation](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/ground-truth-evaluations.html)
