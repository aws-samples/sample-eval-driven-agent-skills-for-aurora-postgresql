# Participant flow redesign: two working tabs, one next action, a live lab

Status: **revision 2**, 28 September 2026. The maintainer approved slice 1, which is built
locally (`docs/superpowers/plans/2026-09-28-slice1-workspace-loaders.md`); slices 2 and 3 are
not built. It answers the dual-agent Impeccable review of revision 1
(`.impeccable/critique/2026-09-28T02-09-32Z__09-28-participant-flow-redesign-design-md-435a4e89.md`).
That review scored the specification's completeness at 26 of 40; it did not measure
usability. The review's five P1 findings are answered in sections 3 to 7 and 10.

## 1. Why

A participant has one laptop. Each lab today asks them to work across four surfaces: the
Workshop Studio guide, AgentEats, Code Editor and the CloudWatch console. They also carry
three files by hand per lab, `SKILL.md`, the gate report and the live receipt, from Code
Editor into AgentEats: nine round trips across the three labs. The bigger problem is that
the next action is rarely obvious, above all while the comparison runs for several minutes.

The six-task story stays: customer impact, skill, comparison, gate, live repair, receipt,
customer. So does the separation between the agent's recommendation and the participant's
executed recovery.

## 2. Decisions

- Two working tabs plus the guide. AgentEats holds the customer and the evidence; Code
  Editor is the engineer's desk. The CloudWatch console becomes optional depth.
- Each task shows **one next action**. Everything else supports it or stays collapsed.
- The app reads the participant's own files; file import stays as a fallback. No model is
  involved.
- One pair stays the participant default.
- Predictions are optional and come in a second pass (section 8).
- Claude Code is **deferred** until authored evaluators run without operator credentials
  or incident access (section 10). Blocking command names is not a boundary.
- One combined fresh-stack rehearsal after this redesign, then a timed rehearsal with a
  first-time participant (section 12).
- Not doing: moving the editor or terminal into AgentEats, or opening AgentEats inside
  Code Editor's browser panel. The app's sign-in cookies are `SameSite=Lax` across two
  CloudFront sites, so sign-in would break inside the frame.

## 3. One next action per task

A compact task strip names the six tasks and marks each done, current or waiting. Under it,
one box states the next action in one sentence. It names the tab when the work is in Code
Editor.

| Task | Prerequisite | Safe to do in parallel | Complete when |
|---|---|---|---|
| 1 Customer impact | none | nothing | the participant moves on |
| 2 Write skill | Task 1 | nothing | `lint` passes on the current `SKILL.md` |
| 3 Evaluate | Task 2; a live run injected and holding | **Task 4**, from the moment the comparison starts | every planned arm has finished investigating and been judged |
| 4 Prove recovery | none (it runs on authored cases) | Task 3's comparison | a passing regression exists for the current freeze and evaluator, and its report is loaded |
| 5 Operate | Task 3's arms have **finished investigating**, and Task 4 is complete | nothing | a receipt exists for the current run |
| 6 Return to customer | the current run's receipt is loaded | nothing | the worksheet section is written |

Incident operations wait until every arm has finished investigating, because the agents
observe the live incident. The judges read only recorded answers, so Task 5 may start while
they are still grading.

The next-action text, one state at a time. These strings are the contract for the app and
the guides:

| State | Next action shown |
|---|---|
| No live run | "Start your live run. In Code Editor, run `live friday start`, then `live friday inject`." |
| Incident holding, no comparison | "Incident holding. Select **Use my SKILL.md**, then **Run live comparison**." |
| Comparison running | "Comparison running. Write and test your recovery gate in Code Editor. Do not repair the incident yet." |
| Arms finished, gate not ready | "The agents have finished observing. Finish your gate in Code Editor: `freeze`, then `check --suite regression`." |
| Arms finished, gate ready | "Ready to operate. Repair the incident in Code Editor, in the order your skill gives." |
| Receipt written, not loaded | "Your receipt is written. Select **Load my latest receipt**." |
| Receipt loaded | "Return to the customer. Compare the story's After scene with your receipt, then write **Return to customer**." |
| Run stopped | "Your run is stopped. In Code Editor, run `live friday start` to begin a new one." |
| Run expired | "Your run's workers stopped at 12:31. In Code Editor, run `live friday stop`, then start a new run." |
| Status unavailable | "Live status is unavailable. Your run is unaffected; check it with `live friday inspect` in Code Editor." |

The lab name follows the page.

## 4. Freshness, identity and ownership

Today `workshop.py status` is refused as a retired evidence-replay verb (`AUTHORING` in
`scripts/workshop.py`, pinned by `experiments/scenarios/tests/test_lab_authoring.py`, and
banned in current docs by `test_render.RETIRED`). Slice 2 reuses the name: it removes `status`
from all three and keeps the refusal of `eval`, `promote` and `use-reference`.

**One read-only source.** A new CLI verb, `workshop.py status <lab> --json`, is shared by
the terminal and the backend. It opens no database or AWS connection and changes nothing.
It reports:

- **the skill:** whether `SKILL.md` exists, its SHA-256, its modification time, and the last
  `lint` result for that hash (slice 2 makes `lint` record its result);
- **the gate:** the latest freeze, the latest practice and regression results with their
  evaluator hash, and the latest report;
- **the live run:** the run ID and its phase (started, injected, repaired, finished,
  stopped or expired), the seconds left in the worker window, checkout outcomes per
  restaurant or service over the last 60 seconds from the workers' records, the last
  control and its printed result, and `snapshot_at`.

**What the live counts are.** They are the run's recorded worker outcomes, not a current
database health check, and the panel says so.

**Freshness states.** AgentEats polls every 5 seconds while a run holds.

| State | Condition | Shown |
|---|---|---|
| Live | the last snapshot is 15 s old or less | "Updated 12:04:31" |
| Stale | no successful snapshot for more than 15 s | last values greyed, with "Last updated 40 s ago. Retrying." |
| Unavailable | the status verb failed or cannot be reached | the "Status unavailable" next action; no step is blocked |
| Stopped | the run owns no workers and has no receipt | the "Run stopped" next action |
| Expired | the worker window has passed | the "Run expired" next action, with the time |
| Finished | a receipt exists for this run | RECOVERED or NOT PROVEN, with the run ID |

**Deadlines** read as an instruction and a time: "Start `finish` by 12:31 (conservative
estimate)". The deadline turns amber with text five minutes before it.

**Artifact identity.** Every loaded artifact shows the run or hash it belongs to.

- **Skill.** The comparison records the loaded skill's hash. If `SKILL.md` changes after
  loading, the app says "`SKILL.md` changed after you loaded it. Load it again before you
  compare."
- **Report.** "Latest" means the newest report by its own `exported_at`, never by file
  time. Today `report` creates its file directly (`workshop/exercises/report.py`), so a
  reader could see it half-written. Slice 1 switches it to the atomic `write_json` that
  `freeze` already uses, and the loader skips any report that does not parse. Slice 1 decided
  to refuse, not show, a loaded report whose evaluator hash differs from the current
  `evaluator.py`, because Task 4 counts only the current evaluator. The loader says, in the
  plan's words: "This report tested an earlier `evaluator.py`. In Code Editor, run `check`,
  `freeze`, `check --suite regression` and `report` again, then select **Load my latest
  report**." A report already shown that tested an earlier evaluator reads "Tested an earlier
  `evaluator.py`; not counted." and no longer counts as passed.
- **Receipt.** Only the receipt of the current run pointer (`current.txt`) can turn the
  map to After or fill "Your executed recovery". When a new run starts, the pointer moves
  and an older receipt stops counting. The app says "From an earlier run, friday-...; not
  used." An old RECOVERED receipt never switches a new incident's map to After.

**Ownership.** A Studio deployment has exactly one participant; the validator already
enforces one Cognito user per deployment. The loaders and `status` answer only to that
signed-in participant, with the same identity check the comparison uses. They refuse
everyone else, and they are off outside an isolated participant deployment. Paths are
fixed by the lab name. Each component from `/workshop/.local/participant` down is opened
without following symlinks, so a symlinked ancestor is refused as well as a symlinked file.

## 5. Story and live evidence stay separate

- **Customer cards** say **Scenario story**: Omar F's order is a scene in the story.
- **Live counts** say **Your live run**, and aggregate checkouts are labelled by restaurant
  or service: "Restaurant 42, all customers". They are never shown as Omar's or Alex's own
  order.
- **The story's After scene** is labelled as the story. The receipt beside it is the proof
  that the participant's run recovered.
- **The map follows the current run by default.** If the participant selects another phase,
  that selection survives polling and a visible **Follow current run** button returns to
  following. **Map phase** stays as the selector.

## 6. Components, first pass

### A. Workspace loaders

| Button | Reads | Then |
|---|---|---|
| **Use my SKILL.md** | `.local/participant/<lab>/SKILL.md` | fills the comparison's skill; shows its hash and saved time in supporting detail |
| **Load my latest report** | the newest valid `report-*.json`, by its recorded time | the same validation as **Import your lab report** |
| **Load my latest receipt** | `.local/participant/<lab>/live-receipt.json` | the same validation as **Import your live recovery receipt**, plus the current-run rule |

- A missing file answers with the command that creates it, for example "Run `report friday`
  in Code Editor first."
- Import from a file stays as the fallback.

### B. Tool evidence inline

Each arm's scorecard summarizes its existing **Live tool observations** as an ordered
sequence with status, for example `describe_db_proxy` success, then `extract_proxy_metric`
success. **Open trace in CloudWatch** stays as more detail. Hashes and IDs stay in
supporting detail.

### C. Customer card

Selecting a story customer opens their card: the scenario story, the symptom, and, when the
current run's receipt is RECOVERED, the story's After scene. The Introduction's opening
order and **Open storefront** stay.

### D. Live panel (after A to C)

The panel carries the snapshot from section 4 and supports the next action. It never
replaces it. It shows:

- the run ID;
- "Updated" time and freshness state;
- the last 60 seconds of recorded outcomes;
- the last control's result;
- the conservative `finish` time.

The map phase follows the run: Before until `inject`; During from `inject` until a receipt
exists; After only for a RECOVERED receipt of the current run.

## 7. Responsive and accessible behaviour

- **Narrow screens and 200% zoom.** At widths under 640 px, and at 200% zoom on a 1280 px
  window, the order is: task strip, next action, live panel (collapsed to one line), map,
  comparison. Each criterion's results stay together in one row or card.
- **Focus.** Polling never moves focus and never re-renders the focused control.
- **Announcements.** A polite live region announces only meaningful changes: a phase
  change, a finished comparison, a stale or expired run. It never announces the 5-second
  ticks.
- **Warnings** carry text, not only amber.
- **Keyboard.** Every action works by keyboard, including **Follow current run**.
- **Acceptance checks for each slice:**
  - a keyboard-only walk through all six tasks;
  - 200% zoom;
  - 320 and 390 px widths;
  - focus unchanged across three polls;
  - announcements counted against state changes;
  - an automated accessibility scan with no serious findings.

## 8. Predictions, second pass

Optional. Before results appear, each criterion offers Pass, Miss and Not sure, with one
**Skip predictions** link for the whole set.

- **Timing.** Answers lock when the first result arrives.
- **Storage.** They are stored in the browser, bound to the comparison ID.
- **Unanswered.** A criterion left blank shows as "Not answered".
- **Display.** The reflection is a collapsible panel beside the delta table, never a
  permanent extra column.
- **Grading.** Predictions are never graded and never change a result.

## 9. Guides move with each slice

Each slice updates the three lab guides in the same change, in the concise
action-then-expected-result form Mosaic uses. A guide step quotes the app's next-action
text where it applies. The instruction-set format and word limits stay.

## 10. Claude Code: deferred

The review is right that fencing commands is not enough.

- `check` loads the participant's `evaluator.py` in-process with `runpy.run_path`
  (`workshop/exercises/gate.py:105`).
- `finish` runs it in a child interpreter that still inherits the operator environment
  (`workshop/live/lane.py` `_run_evaluator`).
- If Claude Code may edit `evaluator.py` and run `check`, it can execute any Python with
  the participant's database password file, `/workshop/.env` and the instance's AWS
  credentials. Anthropic documents that Bash rules are not a security boundary
  (https://code.claude.com/docs/en/permissions#what-a-bash-rule-doesnt-match) and how
  inherited credentials leak into sandboxes
  (https://code.claude.com/docs/en/sandboxing#protect-credentials).
- Cedar guards Gateway calls, not direct database access.

**Precondition to revisit.** Every path that runs an authored evaluator, which covers
`check`, `freeze`, the regression suite, `report` and `finish`, must run it with:

- a separate unprivileged user;
- no `.env`, `.pgpass` or AWS credentials;
- no network, including the instance metadata service;
- a read-only view of everything except a scratch directory;
- time and memory limits.

Tests must show that an evaluator trying `psql`, the metadata service, the Gateway or the
password file fails. Only then add Claude Code, installed and fenced as in Mosaic
(Bedrock, Sonnet 5, readiness recorded, never failing the event), with guide hints for the
gate and for reading evidence.

## 11. Screen sketches

Friday, comparison running.

```text
+--------------------------------------------------------------------------------+
| AgentEats  Incident Lab  Lab 2: Friday Frenzy                                  |
| 1 Customer ✓  2 Skill ✓  3 Evaluate ●  4 Gate  5 Operate  6 Customer          |
+--------------------------------------------------------------------------------+
| NEXT: Comparison running. Write and test your recovery gate in Code Editor.    |
|       Do not repair the incident yet.                    R1 with skill, 2:10   |
+-------------------------------------------+------------------------------------+
| Scenario story              Following run | Your live run  friday-...-0bdf     |
|  Omar F   checkout times out (story)      | Updated 12:04:31 (Live)            |
|  Alex K   checkout times out (story)      | Recorded worker outcomes, last 60 s|
|  Maya R   order commits (story)           |  Restaurant 42, all customers:     |
| Map phase: Before  [During]  After        |    0 committed, 57 failed          |
|                                           |  Control restaurant:               |
|                                           |    364 committed, 0 failed         |
|                                           | Start finish by 12:31 (estimate)   |
+-------------------------------------------+------------------------------------+
| 3 · What did the skill change?   Your SKILL.md loaded (saved 11:21)            |
+--------------------------------------------------------------------------------+
```

Narrow screen or 200% zoom: the same content stacked, with the live panel collapsed.

```text
1 Customer ✓ · 2 Skill ✓ · 3 Evaluate ● · 4 · 5 · 6
NEXT: Comparison running. Write and test your recovery
      gate in Code Editor. Do not repair the incident yet.
> Your live run: Live, updated 12:04:31 (expand)
Scenario story map ...        [Follow current run]
3 · What did the skill change? ...
```

## 12. Proof

- **Unit and browser tests for each slice.** They cover:
  - the loaders' ownership, confinement, missing, partial, oversized, symlinked and
    wrong-lab cases;
  - `status` opening no database or AWS connection;
  - every freshness state;
  - the current-run rule for receipts;
  - story and live labels;
  - **Follow current run** surviving polling;
  - the accessibility checks in section 7.
- **One combined fresh-stack rehearsal after the redesign**, covering:
  - the new flow end to end;
  - concurrency, cost and duration for three and five pairs;
  - the agent's logs tool;
  - the Introduction's Code Editor check;
  - the actual Bedrock quotas.
- **Then a timed rehearsal with a first-time participant.** It measures time per task,
  wrong actions, backtracking, facilitator interventions and tab switches.

## 13. Risks

- The live panel and task strip are new surface on the path the last rehearsal proved.
  Both fail quietly into the "Status unavailable" state.
- Deadlines are conservative estimates until the rehearsal measures them.
- The live counts reflect recorded worker outcomes and can lag the database by up to one
  poll.

## 14. Build order

1. **Slice 1.** The loaders, the tool-evidence summary and the customer card, with their
   guide steps.
2. **Slice 2.** `status`, the task strip and next action, the live panel, automatic phases,
   the freshness states and **Follow current run**, with their guide steps.
3. **Slice 3.** Optional predictions.
4. **Separately.** Evaluator isolation, then optional Claude Code.
5. **Then** the combined fresh-stack rehearsal, followed by the timed first-time rehearsal.
