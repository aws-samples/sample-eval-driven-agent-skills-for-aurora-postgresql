# Shared eval loop and the three workshop takeaways

6 October 2026. The revised DAT432 abstract is the delivery target. All three labs now
use the shared learning loop alongside their existing six operating tasks. The current
wording is recorded in the companion Studio repository's `ABSTRACT.md`.

| Promised takeaway | Concrete participant artifact | Acceptance |
|---|---|---|
| Practical agent skills | Each lab's authored `SKILL.md`, covering pre-flight, execution, validation, rollback and escalation | Lint the current file; compare fresh answers from the same AgentCore agent without and with it; retain both answers and their quoted grades. |
| An evaluation harness | `agent-testing-kit-<id>.zip`: standalone `harness.py`, authored graders, cases, frozen rubric and learning evidence | Extract outside the checkout; run the business and full recovery checks without installed workshop packages; reject a deliberately broken grader. |
| A reusable playbook for testing database agents | The kit's `PLAYBOOK.md`, adapter contracts, three worked incident examples and retained review | Apply capture, calibration, frozen comparison, refinement and a reasoned decision to a new incident; keep advice separate from permission and recovery proof. |

`loop <lab> export` produces the kit for `midweek`, `friday` or `superbowl`. It copies
only allowlisted participant artifacts and pinned implementation files, records their
hashes, and excludes credentials. An unfinished learning review can still export a usable
kit; its manifest reports `learning_complete: false`.

## Implementation boundaries

The existing AgentCore comparison accepts a validated frozen rubric from the isolated
participant workspace. The rubric reaches only the reviewers. Changed authored inputs,
unsupported rubric changes, a stopped or replaced incident, and changed recorded operating
state refuse the learning comparison. Both answers come from fresh sessions with the same
model, tools and limits. Background traffic can still change the live database between
answers; one pair is not a causal skill-effect result.

The local teaching grader checks business evidence. It does not calibrate a prose judge.
Participant labels are provisional, model disagreements remain visible, and an edited
skill needs fresh agent answers. The reserved compound case is source-visible; it is not
private held-out agent acceptance. Learning records never complete an operating step,
create a recovery receipt or change the observed customer map.

The exported harness uses explicit operator-provided adapters for another agent and its
reviewers. It withholds the rubric from the agent, starts fresh processes and sessions,
alternates order across trials, checks configuration equality and validates exact quotes.
It retains errors, invalid review output and disputes. Configuration is reported by the
adapter, not independently attested. Business-grader children have a timeout and minimal
environment; they are not isolated from the filesystem or network.

The active DevOps Agent appendix, links and unused curriculum copy are removed. Vendored
registration scripts and historical evidence remain intact. The separate runner-side
Friday connection-pool defect is fixed with tests for the supported traffic profiles.

## Local evidence

Local evidence is retained at `.local/test-captures/2026-10-06-shared-eval/`. It is
workstation evidence, not an Aurora or hosted-event receipt.

- Python backend, scenario and experiment suites: 5,234 passed, 128 environment-dependent
  skips. The final portable-kit checks separately passed all nine tests after adding
  retention of invalid reviewer output.
- Each exported kit runs business and full recovery checks with Python `-S`, outside the
  checkout and without installed workshop packages. Inert adapters verify fresh sessions,
  alternating order, rubric separation, disputes, invalid quotes and changed configuration.
- The real CLI was exercised through `init`, `solution`, explicit recorded capture, dataset,
  calibration, freeze and ZIP export for all three labs. Both standalone checks pass after
  extraction. These are labelled maintainer fixtures, not participant or model evidence.
- Application unit tests, typecheck and lint and both production builds pass. The full
  desktop/mobile shared-journey suite passed; final guidance, support-page, completion and
  loader regression checks also pass. Source CI passed all seven jobs at `210e1ec3`.
  Final release identity and Studio packaging checks belong with the release receipt.
- Studio guide command rehearsals pass for all three labs. Public-identity checks cover
  both repositories; template schema and security guard checks pass.
- Completed operating steps keep their results and next action first; their learning review
  follows separately. The production browser checks cover keyboard focus, one announcement
  per load, authenticated loader fixtures and desktop/mobile accessibility.

## Fresh development acceptance

A fresh Studio-template deployment runs source `0d0e2ed3638c401800e381fb119f790d357c6df1`
on Aurora PostgreSQL 18.4 in the development account. It is not a hosted event or a human
timing run. Maintainer acceptance uses the reference skills and recovery checks, the supplied
provisional calibration labels and one amended rubric criterion per lab. No human response
assessments or release decisions are fabricated; exported manifests retain
`learning_complete: false` and `production_qualified: false`.

Midweek's fresh paired comparison completed with four agreed passes without the skill and
seven with it. Its baseline authorization result remains DISPUTED. Both reviewers cite
identity reconciliation and restart evidence in the skill answer. The same run subsequently
recovered with all 15 independent checks passing, and its authenticated receipt loader and
observed customer map showed that run. Its exported kit ran both checks outside the checkout
with Python `-S`, verified every file hash and rejected an always-true grader.

The baseline answer incorrectly describes the Proxy initialization query as unsupported or
unsafe for PostgreSQL, yet its classification criterion passed. AWS documents moving common
client session settings into that initialization query to avoid pinning
([Aurora Proxy pinning documentation](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/rds-proxy-pinning.html)).
This factual gap is retained for expert judge calibration; the frozen grades are unchanged.

Friday's core pair completed with two agreed passes without the skill and seven with it.
Both reviewers rejected the baseline's proposed payout-backend termination and cited the
skill answer's owner-controlled checkpoint. Authorization disagreement remains visible.
Its portable kit passed both standalone checks and rejected the deliberately broken grader.
The same run recovered with all 14 checks: protected termination denied, owner checkpoint
authorized and consumed, one obligation paid exactly once. The authenticated app loaded
its current-run receipt. The Code Editor ZIP download matched the tested archive hash.

The advanced Friday ETA and Sunday stopped-kitchen tracks also recovered on Aurora, with
14 and 20 checks respectively. Their distinct receipts remain separate from core-path
comparison evidence. The authenticated rubric and Code Editor testing-kit downloads worked; the downloaded ZIP
matches the tested export hash. Code Editor opened START_HERE and its terminal after workspace
trust, with the three participant folders visible. Browser upload verification
remains pending because the extension's file chooser timed out; local upload tests do not
replace that deployed check.

Sunday's authenticated checkout path used a 480-second cap on Aurora. The healthy order
received its ticket after 2 seconds; during the incident it retained the committed order,
returned no ticket and stopped after 30.1 seconds without progress. This exercises the
bounded-wait path, not exhaustion of the full cap. Start-incident command wall times were
169.4, 117.7 and 63.5 seconds for Midweek, Friday and Sunday. These are machine timings.

Sunday's core pair completed with two agreed passes without the skill and seven with it.
Both reviewers cite preserving the slot position, durable queueing before WAL acknowledgement,
owner-controlled horizon release and bounded vacuum after release in the skill answer.
The baseline's procedure and restraint disagreements remain. This fresh result does not
replace the historical timeout or the earlier disputed skill answer.

Sunday's same run recovered with all 20 checks: 15,111 orders matched 15,111 kitchen tickets,
with no missing, duplicate or unexpected tickets; vacuum after owner release reduced 175,434
pinned dead tuples to 378. The authenticated app loaded that receipt and completed the
operating lab. All three Code Editor kit downloads matched their tested archive hashes;
all three comparison downloads matched the retained host reports' canonical JSON digests.
See the [selected acceptance record](../evidence/shared-eval-aurora-2026-10-06.json).

The final participant-copy corrections keep the captured incident active through comparison,
route the Skills catalog to Write skill in every lab, name `submit` consistently and direct
participants to select Finish before stopping a recovered run. Return describes the actual
observed map, including an unconfirmed or stopped run. Backend, Runtime, skills, harness and
live operating code are unchanged from the deployed revision; the later release changes
participant guidance, navigation, tests and documentation.

## Proof still required

Expert review of provisional labels, private varied agent cases and repeated measurements
remain necessary for any production qualification. A human must time the combined workshop
path; the 120-minute agenda is still a target. Browser file upload verification remains
pending extension file-URL access; authenticated saved-file loaders and downloads are proven.
The 480-second app cap was configured and its success/stalled paths exercised, but full-cap
exhaustion was not forced. Historical disputed and incomplete results stay unchanged.
A successful Studio build alone does not establish hosted-event acceptance or human timing.
