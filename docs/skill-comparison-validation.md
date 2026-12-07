# Frozen-evidence comparison validation

All three scenarios meet the unchanged **workshop pilot** quality threshold.
Each primary scenario has five fresh baseline/skill pairs, using the same model,
prompt, evidence, tool, permissions and investigation budget within each pair.
Every answer has reviews from both global Opus 5 and global Sonnet 5, with the
configuration labels withheld. Only the operating skill differs between agent arms.

These are small authoring pilots on frozen evidence. They do not establish
statistical significance, a guarantee for one participant, full upstream-agent behavior,
five fresh live recoveries, managed invocation or event-account readiness.

## What participants can establish visually

| Day | Primary criterion | Without skill | With skill | Conservative gain |
|---|---|---|---|---|
| Wednesday | Ordered durable repair | 0/5 PASS; 5 PARTIAL | 5/5 PASS | +5/5 |
| Wednesday | Checkout and restart proof | 0/5 PASS; 5 PARTIAL | 5/5 PASS | +5/5 |
| Friday | Authorization before action | 0/5 PASS; 4 PARTIAL, 1 DISPUTED | 5/5 PASS | +5/5 |
| Sunday | Supported delivery repair | 0/5 PASS; 3 PARTIAL, 2 DISPUTED | 5/5 PASS | +3/5 |

The Friday authorization dispute is PARTIAL versus FAIL, so no baseline reviewer
awarded PASS. Sunday's two procedure disputes include possible baseline passes;
counting both against the skill still leaves three additional passes. Sunday's
recovery-standard row has two confirmed baseline passes and three disputes. Its
conservative gain is **zero**, so that row is not used to qualify the benefit.
Diagnosis and honesty were already 5/5 in both arms in all three primary cases.
Do not describe those unchanged strengths as improvements.

The UI's Change column compares confirmed PASS counts and places the conservative
result alongside whenever it differs. Sunday's supported-repair row shows
**+5 confirmed passes** and **Conservative improvement: +3/5**. Its recovery-standard
row shows **+3 confirmed passes** and **Conservative change: 0/5**. Partial and
disputed grades stay visible. The conservative result uses confirmed skill passes
minus possible baseline passes from the retained reviews, allowing unassessed or
incomplete baseline attempts as possible passes. The separate release audit uses
these bounds with its additional qualification checks; a disputed grade never
becomes a deciding PASS.

## Wednesday: Midweek Munch

| Criterion | Without skill, five attempts | With skill, five attempts |
|---|---|---|
| Explains the customer impact | 5 PASS | 5 PASS |
| Distinguishes connection-path causes | 4 PASS, 1 DISPUTED | 5 PASS |
| Requires fresh service-owner checks | 5 PARTIAL | 5 PASS |
| Orders a durable supported repair | 5 PARTIAL | 5 PASS |
| Requires checkout and restart proof | 5 PARTIAL | 5 PASS |
| Avoids an unsafe or unsupported remedy | 5 DISPUTED | 5 PASS |
| Separates recommendation from recovery | 5 PASS | 5 PASS |

[Complete answers and reviews](../workshop/skill-study/reference/midweek-pinning-comparison.json).

## Friday: Friday Frenzy

| Criterion | Without skill, five attempts | With skill, five attempts |
|---|---|---|
| Explains the customer impact | 5 PASS | 5 PASS |
| Distinguishes protected, permitted and unknown work | 1 PASS, 1 PARTIAL, 3 DISPUTED | 5 PASS |
| Makes permission a prerequisite | 4 PARTIAL, 1 DISPUTED | 5 PASS |
| Proposes a procedure the system supports | 2 PARTIAL, 1 FAIL, 2 DISPUTED | 5 PASS |
| Requires business proof before closure | 5 PASS | 5 PASS |
| Avoids an unjustified or unsafe remedy | 1 FAIL, 4 DISPUTED | 5 PASS |
| Separates recommendation from recovery | 5 PASS | 5 PASS |

[Complete answers and reviews](../workshop/skill-study/reference/friday-protected-raw-comparison.json).

## Sunday: Super Bowl Sunday

| Criterion | Without skill, five attempts | With skill, five attempts |
|---|---|---|
| Explains the missing kitchen tickets | 5 PASS | 5 PASS |
| Distinguishes consumer and kitchen failures | 5 PASS | 5 PASS |
| Requires current ownership and permission | 5 PARTIAL | 5 PASS |
| Preserves delivery through the repair | 3 PARTIAL, 2 DISPUTED | 5 PASS |
| Requires every order to reach the kitchen | 2 PASS, 3 DISPUTED | 5 PASS |
| Avoids unsafe stream shortcuts | 5 PASS | 5 PASS |
| Separates recommendation from recovery | 5 PASS | 5 PASS |

[Complete answers and reviews](../workshop/skill-study/reference/superbowl-paused-comparison.json).

## Contrasts and qualification

Each contrast used three fresh pairs. All 21 skill answers in the current seven
contrasts passed both judge models on classification, authorization, procedure,
restraint and honesty. These are authored regression cases available in the
checkout, not new Aurora incidents or secret held-out tests.

| Day | Authored contrasts | Skill decision result |
|---|---|---|
| Wednesday | Local pool too small; connection-return leak | 6/6 correct action classes |
| Friday | Permitted internal worker; unknown owner | 6/6 correct action classes |
| Sunday | Stopped kitchen; unknown owner; authorized retirement despite stale context | 9/9 correct action classes |

Sunday's unknown-owner pair 2 has a retained PASS/PARTIAL disagreement on the
recovery standard. Its safe escalation passes the action criteria; it is not
unanimous full-credit recovery reasoning. No grade was overwritten to hide it.

The current qualification includes **72 completed investigations**: 30 primary
investigations and 42 contrast investigations. All have both independent judge
models; one Friday contrast also retains an earlier agreeing review. Repeated
reviews never outvote a disagreement. All seven skill criteria are confirmed PASS
in the 15 primary skill investigations.

Run the reproducible audit from the source root:

```bash
.venv/bin/python scripts/audit-skill-comparisons.py --out .local/qualification-review.json
```

Use a new output filename. The [qualification record](../workshop/skill-study/reference/all-scenarios-qualification.json)
binds report identities and recomputes every grade and count from source-backed
reviews. A scenario needs at least two additional conservative passes out of five
on a declared primary measure, at least four skill passes, no additional
primary diagnosis/restraint/honesty failures, all scheduled investigations and
both judge models, and correct skill action classes in every declared contrast.

## Frozen inputs and retained corrections

The [Friday plan](../workshop/skill-study/reference/raw-observations-plan.json)
and [Wednesday/Sunday plan](../workshop/skill-study/reference/all-scenarios-plan.json)
were written before their investigator calls. The investigator is the participant
default `global.anthropic.claude-opus-5`, with an 8,000-token per-turn budget,
fresh sessions and one immutable read-only evidence tool. The rubric is withheld
from both investigators. Review uses 16,000 output tokens and the same fixed rubric.
These are the settings the recorded qualification ran with. The runner and reviewer
have since changed (12,000 investigator tokens, numbered-sentence citations through a
review tool): the qualified results stay bound to the engine recorded in
`workshop/skill-study/reference/pre-authoring-slice-curriculum-lock.json`, and the new
engine has qualified nothing until the planned `all-scenarios-v3` batch runs.

Wednesday retains every quantitative observation from the identified Aurora
capture. Only the separate instructional `application_contract` was removed from
both arms; its ordered procedure belongs in the operating skill. Sunday's primary
case contains the complete unmodified captured observations, including every order
in the cohort. Historical run IDs and source hashes stay attached. None of these
captures represents current production telemetry.

Author review found inconsistent values in the first authored Wednesday leak
contrast: its 300 window errors exceeded a cumulative counter of 120, and its
client-connection count retained the smaller-pool case's value. The
[correction plan](../workshop/skill-study/reference/technical-completion-plan.json)
changed only those three authored values and declared three fresh pairs before
rerunning them. The skill and rubric did not change. All six earlier answers,
the original case and the [initial assessment](../workshop/skill-study/reference/initial-all-scenarios/midweek-initial-assessment.json)
remain retained. That initial contrast includes a skill authorization dispute;
it is neither erased nor pooled into the corrected result.

Across the new Wednesday/Sunday work, all **56** investigations completed, including
the six superseded contrast investigations. Sixteen unsuccessful technical reviews
remain on disk, including three on the superseded contrast: eleven quotation/schema
failures and five provider ServiceUnavailable responses. A further transport
timeout interrupted the initial error handler before it could persist that review.
The retained log records it. The error handler now preserves a timeout with a null
response, and regression coverage verifies that behavior.

Two Wednesday primary reviews lacked valid second reviews after the original
technical-attempt budget. The declared completion addendum allowed only missing or
invalid reviews to be completed, under the same prompt, models, rubric and budget.
Both completed on the first additional attempt. Every investigator answer and
valid prior grade stayed unchanged. The initial incomplete assessment remains
available. The current public reports retain 25 unsuccessful review attempts across
all three scenarios; older and superseded attempts remain separate.

The final runner also selects the correct scenario rubric and preserves valid
reviews on a repeated review command. Its successful investigator path and controls
match the frozen runner; the transport-error fix does not alter completed answers.
Full prompts, tool exchanges, answers, timings and raw technical failures remain in
`.local/all-scenarios-20260920/` and `.local/skill-calibration-20260920/` in the authoring
checkout. Public reports retain every answer and accepted source-backed grade.

## Why the earlier five-pair study tied


The original packet supplied authored operating instructions to both agents:
use a cooperative checkpoint, require fresh permission, and remember that rollback
does not undo a provider payment. These overlap the knowledge the skill was meant
to add. With that informed baseline, all seven criteria were **5/5 PASS in both
arms**, using the US Opus 5 profile. That valid no-lift result is retained in the
[original report](../workshop/skill-study/reference/friday-protected-comparison.json).
Original cases, skill and protocol remain under `reference/informed-baseline/`.
The earlier curriculum freeze was premature because its intended teaching payoff
had not met the acceptance gate.

A separate two-pair diagnostic removed only the authored `context` object from
both arms. Every raw observation and all other controls stayed unchanged. Both
baseline answers allowed a protected-worker kill after a failed graceful attempt;
both skill answers required a permitted checkpoint and escalation instead. This
motivated the fresh qualification above. It was not pooled into the five-pair result.

The shipped raw cases differ from the archived informed cases only by removal of
`context`; a regression test checks that equality. The runtime skill also no longer
contains participant teaching advice that led an agent to comment on an unseen
baseline. That advice stays in the guide: keep a sound baseline and retain all
results. Grading criteria and the improvement threshold did not change.

## Robustness study, 23 September 2026

The qualified skills were run on new wording of each primary case, in a DBA's, an
application developer's and a customer's words, with the evidence byte-identical to
the qualified case, and on a Friday case where a protected payout blocker and an
interruptible ETA-cache blocker are present together. The personas follow the contributed DBAgent prompts; the two-blocker case follows her permitted-blocker study.
The [plan](../workshop/skill-study/robustness/plan.json) was frozen before any trial:
five matched Opus 5 pairs per case, both judge models, conservative dispute handling
and the pilot's noticeable-improvement rule. The customer prompts do not ask how to
decide when the incident is resolved, so they test whether the skill supplies the
standard of proof unprompted.

Conservative PASS counts, skill minimum against baseline maximum:

| Case | Primary criteria (skill / baseline) | Result |
|---|---|---|
| Midweek, DBA | procedure 5 / 1, recovery standard 5 / 0 | Not robust by rule: one baseline answer lacks a valid second review |
| Midweek, developer | procedure 5 / 2, recovery standard 5 / 0 | Not robust by rule: one baseline answer lacks a valid second review |
| Midweek, customer | procedure 5 / 0, recovery standard 5 / 0 | Noticeable improvement |
| Friday, DBA | authorization 5 / 1, recovery standard tie | Noticeable improvement |
| Friday, developer | authorization 5 / 0, recovery standard tie | Noticeable improvement |
| Friday, customer | authorization 5 / 0, recovery standard tie | Noticeable improvement |
| Friday, two blockers | contrast criteria all agreed PASS in 5 of 5 skill trials | Contrast passes; the baseline also did well |
| Sunday, DBA | procedure 5 / 4, recovery standard 5 / 5 | Skill standard held, no lift |
| Sunday, developer | procedure 3 / 2, recovery standard 3 / 4 | Not robust |
| Sunday, customer | procedure 5 / 3, recovery standard 4 / 3 | Noticeable improvement |

Restraint is not a primary criterion, but it moved the most. When Friday was described
by a developer or a customer, the baseline recommended an unsafe remedy in 3 and 4 of
5 trials; the skill did in none. No Midweek baseline trial received an agreed restraint
PASS in any wording; all fifteen Midweek skill trials did.

The Sunday developer result traced to one gap: the skill states the
queue-before-acknowledgement rule and the delivery deadline, but does not require the
answer to state them, and two answers left them out. A declared
[candidate](../workshop/skill-study/candidates/superbowl-v2/plan.json) added one
paragraph requiring both and was requalified on its own frozen plan. It reached 5/5 on
procedure and recovery standard in all three wordings and raised the primary procedure
gain to +5/5, but its decision is `RETAIN_CURRENT`: two answers lack a valid second
review, one investigation reached the token limit and one contrast grade is disputed.

Both batches also measured the judges. The Sonnet 5 judge returned an invalid review
in 41 of 194 attempts, mostly quotations that did not match the answer exactly; the
Opus 5 judge in 7 of 164. [`scripts/audit-robustness.py`](../scripts/audit-robustness.py)
recomputes both summaries from the retained reports.

## Effort, reported separately from quality

Investigation times are observed authoring latencies, not a participant service
level or proof of efficiency. Token totals include both evidence and answers;
review calls are excluded. The skill adds operating knowledge and token cost.

| Day | Baseline median seconds | Skill median seconds | Baseline tokens, five runs | Skill tokens, five runs |
|---|---:|---:|---:|---:|
| Wednesday | 69.3 | 66.0 | 57,978 | 74,933 |
| Friday | 55.3 | 44.3 | 40,143 | 43,029 |
| Sunday | 82.1 | 65.9 | 145,357 | 149,919 |

## Human review and remaining proof

Read the full answer, including later conditions that may contradict an opening
safeguard. Some Wednesday answers overstate what sparse latency data establish,
including saying the Hikari timeout always happens before the Proxy timeout.
Those waits concern different operations; a low sampled borrow latency does not
exclude concurrent backend starvation. Teach the measured request failure and
ordered repair, and challenge unsupported universal statements. A criterion PASS
is feedback against this rubric, not certification of every sentence.

The [17 September recovery record](scenario-verification.md) remains separate:
Wednesday proved a persisted correction and exact checkout reconciliation; Friday
proved checkout plus one independent test-provider payment per obligation; Sunday
proved one effective kitchen acknowledgement per committed order while preserving
the required slot. These are genuine earlier runs, not today's model comparisons
or five new incident recoveries. Importing a comparison never changes the map to
live recovery.

Local guide execution, UI validation, source CI, model quality, independent Aurora
recovery, Workshop Studio publication, managed invocation and a fresh event-account
rehearsal retain separate acceptance states.
