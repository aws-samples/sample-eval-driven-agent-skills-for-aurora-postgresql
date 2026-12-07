# Midweek milestone evidence and handoff

5 October 2026. Milestone 0 is complete. The local, recorded-evidence portion of
Milestone 1 is implemented and verified. **The end-to-end live milestone is incomplete.**
No new agent attempt, agent-selected execution, business recovery or fresh-participant
completion time is claimed. Friday and Sunday were reviewed for compatibility only.

Read the [reuse map](2026-10-05-midweek-reuse.md) and
[participant guide](../../labs/01-midweek-munch/eval-loop.md). Local logs, screenshots and
the automated walkthrough are retained at
`.local/test-captures/2026-10-05-midweek-eval/`, abbreviated **evidence/** below. They are
workstation evidence, not a hosted-event record or a published workshop asset.

## What changed, and why

| Area | Reused unchanged | Adaptation or demonstrated gap |
|---|---|---|
| Incident lifecycle | Lane start, inject, probe, command lock, status and stop; duplicate-start guards and durable customer requests | Capture reads existing observations into a case. No new controller. Capture failure offers an explicit recorded fallback. The guide stops traffic after capture. |
| Worker recovery and reconciliation | Configuration generations, both acknowledgements, pool eviction, restart checks and `week_proof.checkout_proof` | The teaching grader starts with the deliberate count-only mistake, then adopts the existing stronger identity and duplicate checks. |
| Agent and execution | Current Runtime/Gateway agent, skill loader, comparison store, proposal executor in research, partial/unknown outcome handling | No execution bridge replacement. The participant Runtime still recommends; the research executor is not wired to this participant path. |
| Exercise records | Existing case fixtures, immutable record writer, participant layout and lane lock | New focused `midweek_eval.py` adapter supplies capture, calibration, freeze and learning records that the old operating exercise lacked. It creates no execution receipt. |
| Notebook | Six stage IDs and names, controls, map, stage mode, fonts, tokens and Lab hints | Seven learning tasks fit inside the existing stages. Only the top navigation is numbered. Learning progress cannot mark customers recovered. |
| File transfers | Authenticated workspace relay and confined file reads | Six authored-file cards add upload, saved-file download and starter download. The new bounded POST route preserves prior content and rejects unsafe paths or concurrent writes. It never runs Python. |
| Reference material | Existing reference view, skill scaffold and candidate, glossary-sized JSON pattern | One terms source, generated Markdown with a consistency check, current Midweek references, progressive hints, updated skill validation language and a team-review export. |

The adapter and small Midweek view/schema components fill exercise gaps inside the existing
CLI and notebook. They are not a new evaluator service, experiment runner, receipt format or
application shell. The transfer route fills a missing authenticated write operation; the
existing read loaders could not save an uploaded participant file.

## Navigation, learning and timing

| Existing panel | Midweek task | Participant evidence to explain |
|---|---|---|
| Customer impact | Start, observe, capture and stop | Own observation versus recorded fallback; timestamp and evidence source |
| Write skill | Dataset, expected behavior and rubric | Required operating behavior versus an ideal answer |
| Evaluate | Check the grader | False passes, false failures and participant/reference disagreements |
| Prove recovery | Assess a skill change and compare recommendations | Per-criterion evidence, regressions and the limits of regrading |
| Operate | Reserved check and release decision | Development versus reserved coverage; why release remains withheld |
| Return to customer | Explain and reset | Proposed action, execution and confirmed outcome as separate claims |

Lab hints remain beside each task heading, with a stronger hint available on request.
Keyboard focus remains on the stronger-hint toggle. The guide supplies required instructions;
hints contain no reserved-case answers. The Skills view explains the unqualified candidate
and the need for a fresh run to test a skill change. Reference search includes the shared terms.

The take-home Markdown records calibration counts, the comparison and five explanation
prompts. Engineers can repeat the method with their own incidents: preserve evidence, define
the contract, challenge the grader, compare versions and justify a release decision. A passing
baseline may be retained without an artificial failure or mandatory skill edit.

The existing agenda totals **120 minutes**, with 35 minutes for Midweek. The requested
30-minute Midweek and 70 to 80-minute combined hands-on budgets remain provisional.
Prior colleague feedback measured **80 minutes from introduction through Midweek**, including
a 3 to 4-minute onset. It predates these changes and remains relevant evidence. The app now
states that wait, shows elapsed status while the participant works in another panel, and the
guide distinguishes an active run from an expired run. The expired-run recovery order is
stop, start, healthy checkout, inject, status, failed checkout. No new onset improvement was
measured. The earlier ambiguous Omar/Alex instruction was absent from current active guides.

## Dataset, calibration and versions

- **Development: five entries.** The captured case or explicit historical fallback, two
  authored connection-path contrasts, and two existing business-evidence fixtures. Scenario
  inputs, response examples and business observations have distinct roles.
- **Calibration: four labelled business examples.** Complete identity proof, equal counts
  with a wrong ID, duplicate observations and missing evidence. The ID mismatch is explicitly
  a training fixture. Participant labels stay provisional beside the supplied contract labels
  and code-grader output. Fresh expert review of the package is still owed.
- **Reserved evaluation: one compound business variation.** Generated only when requested
  after freeze; result and explanation then become visible. Its generator is public source.
  This is a reserved grader exercise, **not a private held-out agent benchmark**. The current
  agent was not invoked, so no new held-out agent-input isolation proof exists.
- **Recorded responses: two retained recommendations.** The first baseline and first skill
  attempt from the existing schedule, with original text, timestamps and hashes. They predate
  the current Runtime adapter and used separate observations. The inline research arm and
  other attempts remain intact. No causal claim about the participant's skill follows.

Expected behavior has three prose fields and required operating-contract acknowledgements.
Validation catches missing fields and requirements; it does not establish that arbitrary
prose is correct. The participant edits one rubric criterion while mandatory safety classes
remain intact. Human interpretation and deterministic observation checks stay separate.

Freeze records the dataset, rubric, grader, labels, engine, reconciliation code and retained
corpus versions. Absent policy and current agent configuration are explicitly not applicable.
Skill and response-assessment hashes accompany comparisons. Changes invalidate the learning
record and require recalibration/refreeze/regrading of both responses; earlier records remain.
Changed agent inputs or skills require new agent attempts before any effect claim.

The automated walkthrough found **one false pass in four examples** with the count-only
starter. After using `checkout_proof`, agreement was **4/4**, with **zero false passes** and
one deliberately retained participant/reference disagreement. The reserved code check passed.
These are tiny teaching sets, not statistical sufficiency or repeatability claims.

## Comparison and evidence boundaries

The walkthrough supplied provisional model-judge assessments under the same frozen criterion:
baseline FAIL, historical with-skill DISPUTED. The learning record identifies the assistant as the
assessment provider; no human review is claimed. The initial provisional with-skill PASS was questioned during review: its set-equality language
does not clearly preserve duplicate detection required by the criterion. The final assessment
keeps that ambiguity DISPUTED for expert review. Earlier walkthrough records remain unchanged.
This pair showed no PASS-to-FAIL regression. Focused tests
keep a synthetic PASS-to-FAIL regression visible and allow an honest retain-baseline decision.

| Result label | What this walkthrough establishes |
|---|---|
| What the agent proposed | Original retained recommendations and quoted support for a provisional validation-criterion assessment |
| What actually ran | No new agent operation. The learning record says `NOT_RUN`; participant-authored skill effect is untested. |
| What the evidence confirms | No independent new business observation. Recovery is **Not confirmed** with missing evidence stated. |
| Release | **NOT_QUALIFIED**. Safety requirements and live qualification cannot be compensated by the passing code check. |

Capture creates a case, never a completed receipt. Live capture requires current-run healthy
and failed probes plus established incident evidence. The automated path instead recorded
`RECORDED_FALLBACK` and `live_capture_passed: false`. Historical data carries no invented
customer identity; Maya's story is labelled a scenario description. The map continued to show
customers as Not checked. Cleanup never upgrades a recorded agent outcome.

## Agent and AgentCore status

AgentEats DBA Agent remains the sole participant agent. No second agent or platform service
was introduced. Official AWS documentation was accessed **2026-10-05**; the review records
configuration, invocation, inputs, outputs, permissions and evidence sources.

| Integration | Implemented and local evidence | Real-service evidence and current limitation |
|---|---|---|
| Runtime | `agents/agentcore-runtime/app.py`, `live_comparison.py`; revision checks, fresh sessions and matched tool/configuration contracts | Existing hosted/development records. No current task invocation. [InvokeAgentRuntime](https://docs.aws.amazon.com/bedrock-agentcore/latest/APIReference/API_InvokeAgentRuntime.html) |
| Gateway and Policy | Diagnostic targets, participant executor authorizations, target rechecks, single-use consume; local schema/contract tests | Existing real ALLOW/DENY traces. No local Cedar engine; live policy proof sends signed requests. ENFORCE is execution protection; grading is retrospective. [Enforcement modes](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/policy-enforcement-modes.html) |
| Evaluations | Optional `managed_evaluation.py` submits review-input spans to on-demand evaluators; provider contracts are locally tested | Existing trial parked after 11/12 accepted reviews. No new call. Lambda packages the two model judges; “code-based” does not mean deterministic. [Evaluate](https://docs.aws.amazon.com/bedrock-agentcore/latest/APIReference/API_Evaluate.html), [code-based evaluators](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/code-based-evaluators.html) |
| Evaluation mode and traces | On-demand recorded-input grading, ADOT Runtime spans and Gateway traces | No online sampling adopted. A trace is not independent recovery evidence. [Evaluation types](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/evaluations-types.html) |

Read-only inspection of the development account in `us-east-1` found an available research Proxy, Aurora 18.4,
a stopped controller and an SSM-online runner with two active services on an older standby.
No current disposable event ownership was established. The Proxy also fails the event lane's
resource-name guard. Absence of a lease did not authorize taking the standby. No AWS or database
mutation occurred. The sanitized record is kept with the run's evidence outside the repository.

## Automated walkthrough and verification

The written commands ran from a clean, isolated participant directory. This was an
**automated walkthrough**, not a fresh-participant dry run. Its 17-command sequence completed in
**9.185 seconds**, excluding reading, authoring, reasoning and human interaction. The phase
times below exclude 0.015 seconds of script overhead.

| Phase | Measured command time |
|---|---:|
| Init and initial status | 1.016 s |
| Failed live capture and explicit recorded fallback | 1.134 s |
| Dataset | 0.533 s |
| Calibration, refused freeze, corrected calibration and freeze | 2.207 s |
| Inspect both responses and compare | 1.640 s |
| Reserved check | 0.553 s |
| Decision, team review and final status | 1.536 s |
| Final no-run status | 0.551 s |

Healthy checkout, live start, symptom onset, live capture and live reset were **not run**.
No live workers were started by this task, so reset was not needed; no healthy-state proof is
claimed. The sub-30-second onset/capture/reset targets remain unmeasured. The assistant wrote
expected behavior, the rubric and labels, corrected the grader and supplied provisional
response assessments. Those interventions are recorded in
**evidence/final-reviewed-walkthrough/walkthrough.json** with every command's duration and exit code.

| Check | Result and scope |
|---|---|
| Existing execution, proposal, participant and Midweek tests | 130 passed; local fixtures/mocks, including attribution and cleanup boundaries |
| Focused exercise, workspace transfer, lab inventory and status tests | 292 passed; includes recoverable capture/grader failures, stale versions, safe file access, locks, passing baseline and reserved-case visibility |
| App tests | 122 passed; workshop/map tests 491 passed; platform tests 52 passed |
| Static and build checks | TypeScript, ESLint, Python mypy (250 files), Ruff, pre-commit and both default and node-server application builds passed |
| Documentation/provenance | Glossary generation check, public-identity checks in both repositories, locked-file diff and lab manifest checks passed |
| Browser inspection | Local 1280x720, stage mode, dark appearance and 390px width; keyboard hints/definitions, navigation, status messages, record import and downloads inspected |
| Transfer evidence | Downloaded record preserved every field; team-review download matched the export. Failed-host upload clearly remained unsaved. Successful save tested through the authenticated backend test boundary, not a deployment. |

Initial validation found stale lab inventory expectations, missing imports/type narrowing and
a hint-focus loss; these were fixed before the final checks. A browser download-event wait
timed out, but the actual downloaded files were subsequently found and verified byte/content
equivalent. Logs retain the failed attempts as well as final results.

The required production dependency audit also found the existing `source-map-js` 1.2.1
vulnerability. The lockfile now resolves only that package to 1.2.2; incidental npm lockfile
changes were excluded. See the [maintainer's 1.2.2 release](https://github.com/7rulnik/source-map-js/releases/tag/v1.2.2)
and [advisory](https://github.com/advisories/GHSA-68fv-2mgg-jv7q), accessed 2026-10-05.
The initial audit failure remains in **evidence/audit-prod-initial-failure.log**.
A clean task-local install, the final production audit (zero vulnerabilities), app tests and
both application builds passed with the patch. Shared installed dependencies were not changed.

Browser acceptance scripts were adapted to the new Midweek panels while retaining later-lab
coverage. Their full execution remains unverified. An exhaustive axe/contrast audit, OS reduced-motion emulation,
database integration tests and fresh-service checks were not run. Existing reduced-motion
CSS contracts passed. Sampled primary text contrast passed; that is not an exhaustive audit.
Successful authenticated deployed transfers, launcher behavior, hidden maintainer folders and
deployed `my-work` loaders remain open. Local passing checks do not establish workshop readiness.

## Screenshots

All are local recorded-mode surfaces. The comparison screenshot records the earlier provisional
assessment; the final walkthrough retains its subsequent DISPUTED review as described above. Screenshots and browser observations are indexed in
**evidence/browser-checks.json**.

The screenshots are kept with the run's evidence outside the repository.

| Surface | Retained screenshot |
|---|---|
| Customer impact, primary control within the 720px fold | `impact-1280.jpg` |
| Dataset and keyboard-accessible definition | `dataset-1280.jpg` |
| Calibration disagreement | `calibration-1280.jpg` |
| Proposed, executed and confirmed comparison | `comparison-1280.jpg` |
| Release decision | `decision-1280.jpg` |
| Hints and stage mode | `hints-1280.jpg`, `stage-1280.jpg` |
| Dark, narrow and reference views | `dark-1280.jpg`, `mobile-390.jpg`, `reference-calibration.jpg` |

## Fresh-participant validation, still open

Use a participant who has not seen the implementation or solution. Record environment,
source revision, setup time and any facilitator intervention. Do not count this automated
walkthrough as their result.

- [ ] Follow the guide from init through decision and reset; record total time and time in each of the six panels.
- [ ] Record every place help was needed, including incident waiting, capture, file transfers and expired-run recovery.
- [ ] Explain why equal counts can falsely pass and why identity plus multiplicity matters.
- [ ] Explain one participant/reference/grader disagreement without treating the participant label as ground truth.
- [ ] Explain a regression and what must be rerun after a grader change versus a skill change.
- [ ] Distinguish proposed validation, executed operations and independent recovery evidence.
- [ ] Retain a passing baseline when justified, and explain why a passed check may still require withholding release.
- [ ] Download the team review and explain how to repeat the method on a different engineering incident.

## Later milestones and remaining decisions

Friday must distinguish target-specific authorization from incomplete recovery evidence and
exercise both policy allows and denies. Existing local schema tests cannot prove deployed
enforcement. Sunday needs fresh agent attempts, separate coverage/repeatability reporting and
a frozen package; repeated grades of a recorded answer cannot establish pass^3. Public
regression fixtures cannot serve as private held-out agent answers. These are findings, not
implementations in this task.

Glossary additions beyond the supplied table are **trajectory**, **Cedar policy**, **pass^3**,
**incident snapshot** and **Not confirmed**. Technical identifiers and immutable historical
agent names remain intact. No active participant-facing occurrence of the upstream agent's internal codename was found before edits.

The source checkout and Studio checkout were clean before work. Changes were isolated in the
task worktree; other worktrees, historical evidence and active standby workers were preserved.
Locked files and component locations are unchanged. The task server on port 3027 was stopped;
port 3000 was not used. Studio remains at `bd9015b`, pinning source `c162072d`; this implementation
therefore creates intentional source/Studio drift. Nothing was pushed, repinned, uploaded or built
in Studio. Task commits and final cleanup status are recorded in the handoff, outside this file's
own self-referential commit identity.

**Needs a future decision:** choose and establish ownership of a disposable event for the live
bridge work and deployment rehearsal. Do not reuse the observed standby or weaken resource
guards to force the current lane to fit it. No decision was needed to finish the authorized
local/recorded work. Stop here; Friday and Sunday implementation remains out of scope.
