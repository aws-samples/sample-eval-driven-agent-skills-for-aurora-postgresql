# Build reference

How the workshop behaves today, in detail: the live-run rules, the shared eval loop, the
participant journey as the app and CLI implement it, the three scenarios, the agent platform,
the Workshop Studio stacks, the current evidence and the open items. `AGENTS.md` holds the rules
for changing the repository; this file holds the facts those rules protect. Read the section you
need, not the whole file.

`agenteats-app/src/lib/workshop/reference.test.ts` reads three parts of this file: the
participant journey's task table, the participant CLI's command table and the three scenario
sections. Keep their headings and table shapes, or change that test in the same commit.

## Live runs

The participant works in AgentEats' Incident Lab for edits, checks, comparisons and repairs.
Workshop Studio pages are reference beside the current card. Code Editor is optional, for
the coach or terminal fallback; both surfaces share files and runs, so an action is performed
once. The fallback cannot run a live comparison. The guide's animation explanations connect
each visual to its operating decision and retain a text sequence for readers who cannot watch.

Friday's **How it breaks** includes **From blocker to owner**. This explains the path from
the lock graph's blocking PID to a registry match on PID and backend start time, and the
executor's fresh check. It is teaching text, not a new live identity observation or an
authorization badge. Only the repair result and receipt report authorization findings.


- One live incident at a time across the three labs. A lab's `start` stops another lab's
  finished run that still has running workers (its receipt is written, so nothing is lost;
  `lane.stop_other_labs`, through that lab's own `live <lab> stop`, which holds its command lock
  and writes its run journal record) and prints `Note: Stopped your finished Friday run
  friday-... so this lab has the database to itself; its receipt and files are kept.` It never
  ends an unfinished run: finishing that lab later would need its incident started again, so it
  refuses, changing nothing, while another lab's run is live and not finished (the participant
  finishes it, or ends it on purpose with that lab's Reset the run), while that lab's comparison
  or fast track's agent run is running, and while that lab's command lock is held (`stop` takes
  the lock without waiting, so two labs starting at once refuse each other and never wait on
  each other). The app says so before the press: Start traffic and fast track's sheet wait with
  the reason. Return to the other lab during a comparison or any stage of a host Fast track.
  The Fast track sheet also points back to an active sibling when traffic is already started.
  If the host refuses a start or retry, the participant can read the reason.
  Unavailable activity keeps End hidden until a fresh read succeeds. An unfinished manual
  run can be ended deliberately (`other-runs.ts`, `use-other-runs.ts`, `other-run-notice.tsx`). A lab with no running workers is left alone.
- Finish marks the run `finishing_at` before it stops the workers and clears the mark if it
  fails (`LaneRun.finishing`); while the mark is under `FINISHING_SECONDS` (600) old,
  `live_status` keeps the run in its incident state until the receipt lands. Before 8 November
  2026 the run read `stopped` for those seconds: Run stopped in the header, Customer impact
  unchecked, the pre-incident sentence over the tiles, and Start traffic open mid-Finish.
- A Midweek run's `stop` (Finish, Stop, Reset the run) ends, once every worker has stopped, the
  idle writer sessions RDS Proxy keeps for it: Midweek's names, the run's login, and a peer
  other than this host (`midweek_runtime.RELEASE_SQL`), and records how many in its `stopped`
  record. The Proxy keeps up to `MaxIdleConnectionsPercent` (80) of the writer's 500 connections
  idle once its clients leave, a setting kept so it never closes a quiet pinned connection
  mid-incident; on 8 November 2026 it kept 394 through Friday and Sunday. Friday's and Sunday's
  workers share `checkout-service` and the login but connect from this host, so they are never
  ended (shown against PostgreSQL 18.6). On that event the same statement released 394, and a
  new Midweek run then started healthy through the Proxy.
- A run's workers stop 4 hours after `start` (`lane.WORKER_LIFETIME_SECONDS`): a backstop
  past the event, not a participant deadline. Sunday's order surge and session churn stop
  sooner, `superbowl_runtime.SURGE_SECONDS` (2,300) after `inject`'s migration, so the
  backlog a repair drains and the dead tuples VACUUM reclaims stay bounded; the run, its
  holder, its slot and its services stay up until the 4 hours end or `stop`.

## Shared eval loop, 6 October 2026

All three labs follow `docs/skill-evaluation-playbook.md`, designed in
`docs/design/shared-eval-loop.md`. `workshop/exercises/eval_loop.py` reuses existing captures,
case/proof functions, the bounded grader child and immutable records. `midweek_eval.py`
retains the historical recorded implementation for provenance and regression tests.
`loop <lab>` now uses the shared implementation. `grader.py` is the focused teaching check;
`evaluator.py` remains the full operating recovery check. The six operating stages stay
available for every lab; learning records never complete recovery or change the customer map.

`eval_package.py` (`skill-eval-v3`) validates the lab, required criteria/safety classes and the
hashes of the frozen expected behavior and rubric before the existing authenticated comparison uses
the frozen rubric; only the judges receive that rubric. `grader.py` and its labels are calibrated
separately; the reserved check and the decision need a passing calibration of the current grader.
Both read-only agent arms inspect a continuing live incident with the same model, tools and limits.
They do not execute the whole development dataset or restore identical snapshots. The `loop <lab>`
verbs are `check-grader`, `answers [--run without|with]`, `grade`, `reserved` and
`decide --choice keep-without-skill|revise|withhold`; `calibrate`, `baseline [--arm]`, `compare`,
`held-out` and `retain-baseline` still parse but `--help` omits them, a decision record keeps the
stored value `retain-baseline`, and the app reads journal records written under the old words
(`currentArgv` in `lab-cards.ts`). `loop grade`
reads retained host comparisons matching the current freeze and skill, with provisional human
assessments alongside model grades. New skills require new answers. Uploads are confined, preserve
previous content and use the authored-files lock (`live/.authored.lock`) and expected digest. A grader edit marks only
`grader_stale`, so it never withholds the frozen rubric from a comparison.

`loop <lab> export` packages, from any state, the participant's skill, rubric, cases, whatever
learning evidence exists and the standalone Python harness (manifest `agent-testing-kit-v2`
lists completed and missing stages, and the receipt's own verdict: `completed.live_receipt` is true
only for a RECOVERED receipt, and `live_receipt_verdict` says RECOVERED, NOT PROVEN or UNKNOWN) with `docs/testing-kit-playbook.md`. `KIT_CONTENTS`
(`eval_export.py`) lists every file a kit can hold, when it is there and what it is; `create_kit`
refuses any other or a missing always-present one, and `test_testing_kit.py` holds the kit
README's What's in this kit table to it. The kit also holds the lab's graded comparison
(`evidence/comparison.json`, built by `kit_comparison.py` from an allow list of fields, never a
copied record, its free text through `kit_scrub.py`; a damaged comparison record is skipped and
listed in the manifest), the guardrails reference (`guardrails/`) and the whole week (`week/`: an overview and all three labs' runbook pages,
built by `kit_tree.py`) and a starter MCP server (`mcp-server/`, the repository's own package
without its workshop scenario bridge, with its tests and the event's package pins;
`test_kit_comparison_and_leaks.py` runs its tests from an extracted kit), and what the workshop
agent ran (`agent-config.json` and `agent/`, read from the Runtime's own settings by `kit_tree.py`), and
example Bedrock adapters (`examples/`, sources in `workshop/exercises/kit_examples/`, tested
offline by `test_kit_bedrock_examples.py`). The harness supplies each adapter's JSON on stdin
from a private temporary file. An adapter can print a long error before reading any input
and still return that error promptly. The harness reports its exit status and retains the scrubbed tail
of stderr (`test_kit_adapter_errors.py`). Only the last 8,192 characters of stderr are scrubbed, after the partial first line or word is dropped so a cut secret is never shown, and the first 1,024 characters of the scrubbed window are never shown either (a value whose name the cut removed is not recognised; only a value longer than 1 KB could still show its end), because the scrub is quadratic on a long unbroken line (18 s for 40 KB); the last 2 KB of that is kept. `test_kit_comparison_and_leaks.py` fails when any file in the ZIP holds an ARN, an
account ID, a CloudFront or AWS host, an editor token, an email or a home path. The kit's `check` runs
without AWS or an installed workshop; `run` uses explicit operator-provided agent and reviewer
adapters. `test_testing_kit.py` extracts every lab's ZIP outside the checkout and uses `python -S`
to verify portability, false-pass rejection and paired adapter boundaries. Adapter configuration
is self-reported; these tests establish no model-effectiveness or live-recovery claim.
The kit's example cases come from `workshop/skill-study/cases`, which keep their course-coded
identifiers because comparisons and locks pin their bytes; `plain_names.py` renames them on the way
into a fallback capture and `agent-cases.json`, and a kit test fails on any `dat432` name in a kit.

The reserved compound check is source-visible business evidence, not private held-out agent
acceptance. Skill release stays NOT_QUALIFIED pending expert calibration, private varied agent cases
and repeated measured runs. The agent recommends; the participant operates and obtains a
separate independent live receipt. Historical Midweek provenance and the DISPUTED recorded
answer remain in `docs/reviews/2026-10-05-midweek-result.md`. Neither local checks nor machine
timing establishes fresh event acceptance or human completion time.

The 6 October fresh development acceptance at `0d0e2ed3` completed one frozen-rubric
comparison per lab: agreed passes without/with skill were 4/7 and 7/7 (Midweek), 2/7 and
7/7 (Friday), 2/7 and 7/7 (Sunday). Each same run independently recovered 15/15, 14/14 and
20/20. Friday ETA and stopped-kitchen Sunday also recovered on Aurora. All three exported
kits passed both checks outside the checkout, rejected a broken grader and downloaded
through Code Editor with matching hashes. Provisional labels remain provisional, learning
reviews were not fabricated, and one pair is not qualification. The selected record is
`docs/evidence/shared-eval-aurora-2026-10-06.json`; the reviewed limits are in
`docs/reviews/2026-10-06-shared-eval.md`.

## The participant journey

Every lab follows one journey with the same names:

**Customer impact → Write skill → Evaluate → Prove recovery → Operate → Return to customer**

Each task shows one step at a time (`guided-cards.ts`): the current card holds the view's one
filled action, a finished step folds to a row with a green check, and optional and advanced-track
cards are rows to open. A step done in Code Editor shows its check beside it. Grading the two
answers (Prove recovery), Try the reserved case and Record my decision (Return to customer) are
optional rows in every lab: the comparison's two AI reviewers already grade both answers, and the
participant's own grade is a second, human opinion recorded beside theirs, never filled in from
them; the decision needs that grade, and opened before it, says what it waits for. Customer impact's two
orders read as their cards' sentences ("Healthy: …", "Symptom confirmed: …"); the run journal
keeps every checkout's raw outcome. Once no step is left, a bar after the steps offers the next
task (or Reset); a running command and the comparison's wait leave nothing to do, so the bar
offers Write skill while the incident starts and Prove recovery while the comparison runs. A step
that waits on something else holds nothing either: it stays shown with its reason beside the bar. A NOT PROVEN receipt keeps Finish open
with Recovery not proven beside it; only a RECOVERED receipt folds it, and then Customer impact
offers Start traffic as an optional row, so the lab can run again without starting the lab over. A RECOVERED receipt for the run opens **Key takeaways** once (see below), four short bullets. A
card on a finished or stopped run says so (`runBlock`) rather than asking for an incident, and a
Customer impact step held by a command whose answer was lost says what it waits for. Each task has one **Help**
button in its heading row (`task-help.tsx`): a non-modal sheet on the right with **Stuck?**, **Your
commands** (What you ran, the run trace, with the run journal, then each step's command, facts and sources, which
were Behind the scenes), **Go deeper** and **Get help with this lab**, each led by a sentence or
two; it closes when a control inside it opens another panel. The sheet stays mounted while
closed, so it moves focus itself: into the sheet when it opens, and back to the control that
opened it (Help, or a card's See the command link) when it closes. A card with a recorded command
shows no command or file list of its own, because the journal records every file changed in the
lab folder while the command ran, whoever wrote it; its **See the command** link
(`commands-open.ts`, a `workshop:commands-open` window event the visible task's Help answers)
opens Help at Your commands on that command's record in the trace. Every task reads the same way: its
heading and Help, its steps and the Do next bar, nothing else; a step's result lives in its own card (Submit's report, Finish's
receipt, Finish the lab's evidence and Continue), Evaluate's result unfolds as What your skill
changed after the run steps, and each task's introduction is in its Go deeper. In a finished lab
(Return to customer done), an earlier task's Do next bar goes to Return to customer, where
Continue is, not to the task after it (`doNext`; after Finish, Customer impact used to offer
Next: Write skill). The current step
is the prototype's clean card (`CardLook` in `action-card.tsx`): one dash per step on its top
line (`NowLine`, `stepMarks`: green done, ink current; the task is named by the stepper and the
heading, so the line reads only "{Task}, step N of M" to a screen reader, N being the card's own
place even when its task shows it apart from the plan, as Return to customer shows Answer the
customer current once the answer arrives), its title, its Why
as one line, then its control; every choice in a card (Predict first, Choose the fix, Evaluate's
guess, Prove recovery's conditions, Midweek's proofs) whose words are a sentence is the shared
`CHOICE` row, and one whose words are short (Write skill's questions) is the shared
`CHOICE_PILL` (`control-styles.ts`): rounded chips at least 44 px tall that sit side by side and
wrap, inside a `CHOICE_PILL_FRAME` that carries the proven or failure tone of a chosen answer,
because a control never takes a state colour itself; `design-contract.test.ts` ("choices") holds
the two styles and limits the pill to Write skill's card. An optional
row, opened, lists its **Do this** steps under its Why (`steps` in `actions.json`,
`card-steps.tsx`): `{Label}` is a screen label shown bold, `[[word]]` a term from
`workshop/labs/glossary.json` whose definition shows on hover, focus or a tap (`use-tip.ts`), and
`action_cards.check_steps` refuses an unknown term or a list that never names the card's button.
**How it works**, in the title row's **Guide** menu (`lab-guide-menu.tsx`, with Lab 101), opens the lab's primer (`primer.ts`, `lab-primer.tsx`):
without any skill, the scaffold, with the scaffold, what you write and why, on the lab's own
incident, with illustrated answers whose quotes `primer.test.ts` ties to the scaffold and rubric
and checks for no run of the solution skill. **Lab 101** (`lab-101.tsx`, `guide-copy.ts`) opens on
the first lab visit and from the Guide menu; each task's first visit opens its
introduction (`task-intro.tsx`; one per task for the whole workshop, as is the rubric tour, while the grader and evaluator intro tours stay per lab because they name each lab's own bug, and open after the task's introduction; an introduction opens on arrival only, and counts as seen once the participant has used the page outside a dialog) with **Show me around**, a spotlight tour (`spotlight.tsx`,
`tours.ts`: dims the page, rings one `data-tour` target, scrolls a target taller than the room to
its start so its top stays on screen (`scrollBlock`), skips a target that never appears) or
**Skip, get started**, and the storefront rings the prepared order once (`store-guide.tsx`). The
storefront tour is marked seen only when the participant follows the ringed link, skips it or
presses Escape once it has shown (`Spotlight`, `markTourActed`), so a reload or a visit where the
link could not show tries again on the next. The dim's four panels are pinned to the viewport
edges (`dimPanels` in `spotlight-rules.ts`), and the card is placed again when the viewport
resizes. On a phone the strip is one line that hides the
link, so the page opens it for the tour (`expanded` in `useWorkshopSteps`, never stored) and
folds it when the tour ends, if the tour opened it, and on any route change. The
storefront's Workshop strip (`workshop-strip.tsx`) has two steps: the lab's prepared order,
which fills the bag with the code GAMEDAY40 already applied, through the cart's own promo logic
(`prepareCart` and `PREPARED_PROMO_CODE`; the participant can remove it, and ordinary shopping
never gets it) and opens it (asking before it replaces another bag), then placing it, a
warm-up on the healthy store, and returning to the lab; once the order is placed both are green
and the link to the lab, at its right, is what is left. It says **Open Incident Lab** until a
`/lab` page has rendered in this browser (`lab-visit.ts`, the `agenteats-lab-visited` flag the
`/lab` layout sets) and **Back to Incident Lab** after; the strip, the order note, and the cart
and tracking pages all use `useIncidentLabLabel`. Lab 1 does not count that order (its
Place order is the run's own test order, and each lab's card says so); cart and tracking show
their own link only while the strip is hidden. The fake host answers the
storefront's checkout, latest order and tracker with labelled, catalog-priced orders, so the
local Incident Lab's warm-up order can be placed and followed.
Start incident's last part counts the whole step on its folded row for the try the page makes
itself; the run that try belongs to is kept per lab in the tab's `sessionStorage`
(`pageTriedRun`, `live-rows.ts`), so a reload during it keeps counting the whole step, and a new
tab falls back to the order's own clock.
`guides.ts` opens each task's introduction by itself once (localStorage); the rubric, grader and
recovery-check tours and Key takeaways open only on request (8 November 2026: on the event each
opened over the result the participant had just earned, and the grader tour swallowed a pick), no
task introduction while a fast
track runs (`LabGuides`' `held`, so a task first reached by hand still has one), and never under `navigator.webdriver`,
so the browser suites see the lab unchanged; `agenteats-guides` set to `on` brings them back for a
suite that tests them.
`tours.test.ts` fails when a stop names a target no component sets. Customer impact opens on
**Now** beside **Your goal** (`now-goal.tsx`, the map's `observedView` words) and four **Live
signals**, one row each on one clock that covers the run (*Four signals on one clock* below;
`signal-tiles.tsx`, `signals.ts`), from `GET /agenteats/workspace/<lab>/signals`
(`workspace_signals.py`, `signals-v3`). The endpoint reads the run’s own test orders and makes
one `GetMetricData` call, cached for 30 seconds per lab and run. Its window starts at the time
in the run ID, so a new run shows “No data yet” until its first reading arrives. Missing pinned-session observations stay missing. A measured zero has a timestamp
and remains visible. Live signals reports loading or unavailable when it has no readings.
The open proxy connections tile reports `DatabaseConnections`. RDS Proxy publishes one sample per node, so the Proxy's
tiles are Sums for the writer target (`TargetGroup` `default`, `TargetRole` `READWRITE`, the
series the agent's `extract_proxy_metric` reads, held equal by
`test_proxy_tiles_and_agent_read_one_series`) and also read each minute's `SampleCount`, and a
newest minute holding fewer samples than the window's fullest is no point yet
(`drop_partial_minutes`: on 8 November 2026 a half-delivered minute read 197 beside 394 pinned);
every tile carries `latest_at`, when its
headline was taken, and a headline more than three minutes old says "as of" its time
(`staleAt`, `STALE_AFTER_MS`); Sunday's write-ahead log tile moves in 64 MB steps on Aurora
18.6 (671.1 to 604.0 MB once the slot caught up, with at most 24 MB of slot lag), so it never
draws the failing tone and its copy no longer promises growth; a source it cannot read says
"Unavailable on this host"; the page reads the signals every 30 s and at once when the live run's
incident becomes established or How it breaks records a new count or phase (`signalsWake`);
`backend/tests/signals-views.json` is rewritten with `DAT432_WRITE_SIGNALS_FIXTURE=1`); no
line answers Predict first before the incident is established and no tile is green. Evaluate's
guess card has three options and a clue folded behind **Show a clue** (`diagnosis.ts`,
`guess-clue.tsx`; the clue named the answer before the guess), each check names the `SKILL.md` part it
reads (`check-origins.ts`) and a changed check opens **Why?**. Prove recovery offers each TODO as
conditions from `workshop/exercises/recovery-todos.json`, which `test_recovery_todos.py` runs
through the real practice cases. Operate lists **Your repair order** (`repair-order.ts`) under
its steps, so the step to take comes first.
Every lab asks three: Predict first on the symptom (Start incident) and on what Finish finds, and
Choose the fix; Evaluate asks only its diagnosis before Run live comparison (1 November 2026, after
a newcomer walk met two guesses in a row there). Predict first (`learning-checks.ts`) is
informational only: it never holds
Start incident, the comparison or Finish, a "Just for fun, not graded" chip with an (i) button (hover,
keyboard focus or click; Escape closes) says any answer continues, nothing is graded and the
answer stays in the browser, and the reveal reads "You predicted: ..." or "You skipped the
prediction." with what happened. Choose the fix stays a gate, said once beside its held button ("Choose the repair you trust."): it opens the
repair only for the right one, and a wrong pick says why. A relay answer of 401 (a sign-in that ended or could not be renewed) raises **Sign in
again** in the lab chrome (`sign-in-ended.tsx`) on a deployment that signs participants in,
returning to the same lab and step through `/login?next=`. The title row's corner says whether
the lab has a live run (`RunPill` in `run-clock.tsx`: **Run live** with a breathing green dot while
its services run, Run finished, stopped or expired after, No run yet before one, nothing while the
run cannot be read), and the global header's lab switcher is stretched, each lab by its customer's
photo and "Wednesday, Maya" (the name from 1024 px; the link is named by the day alone). The
header's promise row carries
the run clock (`run-clock.ts`, shown by `run-clock.tsx`), with no countdown (the maintainer's rule
of 13 October 2026): from the live run's own `deadline_at` and `expires_at` it shows nothing while
more than ten minutes are left before the lab's last timed step must start (**Finish and
reconcile**; Sunday's **Try order again** in 5 Operate), then says in one sentence when to start
it and that the run cannot finish after that, in the warn tone, and turns to the fail tone, with Reset the run, once the deadline or the
lifetime has passed. It shows nothing once the page holds a receipt for the run, RECOVERED or not
(the polled status can lag by 15 seconds), and nothing on a run whose Start traffic or Start
incident failed, which can only be reset (`RunClockContext`); the expiry line still shows. Its live region speaks only on those two changes. Operate's live run line
(`liveRunLine` in `live-run.ts`) names "run `finish` before …" on the same ten-minute rule.

**Four signals on one clock** (23 December 2026, design in
`docs/superpowers/specs/2026-12-23-customer-impact-one-clock-design.md`). `signal-clock.ts` places
each row's readings by that row's own `latest_at`, because CloudWatch and the test orders are read
up to 30 seconds apart and one index can be two minutes. Sunday's dead tuples are recorded counts,
so their row stays off the clock and says so. The numbered marks (`runMarks`) come from the run
journal's newest start that worked (an advanced track's included), the first of the run's attempts that shows the symptom and
`recycled_at`; with no recorded time there is no mark. While a minute is chosen the rows keep the
answer it was chosen from, so the 30-second reads do not change it; Now goes back to live readings.
While the order's own minute is among the newest four, `arrivingLine` says the striped minutes are still on
their way while a CloudWatch row has none for that minute (`checkReadingsArriving` in the walk).
The clock starts at the minute the run began (`runBegan`, from its ID), is 5 to 15 minutes long, and
draws each reading as a step as wide as its minute (25 December 2026: on event `e9e04fe4` a
5-minute-old run drew scraps in the middle of a fixed 15-minute track, and the owner called them
weird). `stillArriving` stripes the newest four minutes of a CloudWatch row that have no reading; an
older gap is blank, and `awaitsReadings` leaves out a pinned row while nothing is pinned. The test-order rows count each events file by minute as it grows
(`order_minutes.py`). They used to read the file's last 256 KB, less than a minute of that event's orders, so Checkouts failing began at 100% with no healthy minute before it.
Nothing plays by itself. Operate draws the same rows. Once the participant's own order has shown
the symptom, Customer impact also shows `StepHelp` (`step-help.tsx`, shared with Evaluate; copy in
`step-help.ts`, held by `step-help.test.ts` to the What changed cards' rule): **New to this?**, **At
work** with a read-only command, and **Real or staged**. `checkSignalClock` in `test:e2e:walk`
holds the rows, marks, slider and help in every lab.

The signals answer (`signals-v3`) also carries `recycled_at`: Midweek's `state.recycled_at`
(`observe.mechanism_and_recycle`), null for the other labs, until the pools are recycled, and for a stopped or expired run
(`phase` none, whose paths, series and backlog are blank too).
Midweek's Pinned sessions tile compares the sample's whole minute with the recycle time.
CloudWatch dates a sample at the start of its minute, so a reading from a minute that began
before the recycle, including the minute that spans it, is timestamped before the recycle. The
tile then shows “No reading since the recycle” and the last reading and time (the owner's
approved copy; the spanning minute's reading is timestamped before the recycle). A minute
starting at or after the recycle shows its measured value, including zero. Once the 15-minute
window contains no pinned-session reading, the tile shows the same headline with no second line.
Older measurements may already have aged out. Missing or incomplete minutes stay gaps in the
sparkline. The app still accepts a `signals-v2` response with no recycle timestamp.

Evidence: on Team 1's host on 26 November 2026 `recycled_at` was 22:15:45.87Z, CloudWatch had a
pinned-sessions Sum of 394 for every minute 22:05 to 22:15 and sent no sample from 22:16 to
22:35, although the run went on to 22:20; on 30 October RDS Proxy published no pinned count once
nothing was pinned. AWS documents "published only if the value is greater than zero" for the
Proxy's latency and connection-setup metrics, not for `DatabaseConnectionsCurrentlySessionPinned`,
so the rule rests on those two events.

`scripts/signal-tiles-render.test.mjs` renders the tiles through Vite's SSR loader and fails when
`signal-tiles.tsx` stops drawing the lines or stops passing `recycled_at`.
The fake host (`scripts/fake-lab-relay.mjs`) records `recycled_at` when Midweek's recycle card
runs and sends no pinned sample from a minute that begins at or after it, as RDS Proxy does;
`test-click-through-ui.mjs` presses Recycle connections and expects the headline and the last
reading's line on the Pinned sessions tile under Operate.

| Task | Commands and surfaces |
|---|---|
| 1 Customer impact | Incident Lab: on Friday and Sunday a plain card, What changed since Wednesday, first (see *What changed card* below; no dialog), then Start traffic, Place order, Start incident (one press; its stages and each incident condition as the run observes them), then on to Write skill while the live run verifies it; once verified, the app tries the order again by itself, once per run, from any task (Customer impact reads the run once however the page opened, and once more after each command it sends, whichever task is open, the read kept owed until its answer lands, so the capture of an order tried again while the participant writes the skill is never lost; the walk suite leaves for Write skill after Start incident and requires the capture), and shows it on Start incident's card with the Predict first answer and the capture (Friday: about 25 seconds, SQLSTATE 57014), with a small outlined **Try order again** for a retry; Reset the run (the real `live <lab> start`, `checkout`, `inject`, `checkout`, `stop` CLI); recorded current-run checkout results; Your run map, with the illustrated Before, During and After story as needed; **Capture this incident**, which runs by itself once the symptom is confirmed (the order Start incident tries again can still hold the lab then, and the backend refuses the capture as busy; an automatic run refused only as busy is sent again every 2 seconds, up to 60 times, with no message while it waits, until its automatic key is gone or changed, and then its busy refusal is not shown) and is a row of its own only when that run did not finish; optional separate storefront |
| 2 Write skill | The step card, one card at a time as the approved prototype has it: a dash per step, first one step already written, shown as a worked example with a plain note on each part (Midweek's step 1; for Friday and Sunday the prefilled step nearest theirs), then each step the participant writes (Midweek steps 2 and 3 and then its Validation's proofs; Friday and Sunday one) decided first: its plain questions asked together with choices, a wrong choice turning red at once with the runbook's reason and a right one green, the step filling in live in Your SKILL.md as they decide, **Show the solution line**, then, once every choice is right, a closed disclosure holding the line **Add this step** writes in the runbook's words, and **Add this step**, which saves the reference skill's own step into SKILL.md; beside it **Your SKILL.md** shows the skill's parts, the ones you write growing live and folding once written, with **Edit text** for the text, hints and **Save**, and **Runbook** and **Solution** views; **Create my files** (`init <lab>`) when the lab folder is missing; then **Check my skill** (saves a draft, then `lint <lab>`; the file's problems show only when it fails); then **Turn your proof into your rubric line** (Friday and Sunday: Write your rubric line), whose outlined start button fills the line from the saved text (Midweek: Start from my Validation; Friday and Sunday: Start from my step, from the step you wrote, waiting with a title until it is written and saved) and whose **Freeze my rubric** saves the rubric line and the reviewed expected behavior and freezes, while the inject is verified; **Help with a TODO** from the Help sheet's Stuck? |
| 3 Evaluate | Once the incident is verified and its order captured, the one-sentence diagnosis, then **Run live comparison** in the app, which reads SKILL.md as saved when pressed and starts only with the diagnosis, the frozen rubric and the verified incident, saying in one line what is missing with a link to the task that clears it, its live run line, pair counts, upload, downloads and earlier comparisons folded under More about this run, and once it finishes its row reads the result in one sentence; while it runs the left panel turns to the Trace (each run's calls as they reach CloudWatch), the practice question and the source pointers, with the watch command, are in Go deeper (`live <lab> inspect` refuses until the comparison finishes, so no database session reaches the agent's view, and the lab's other live verbs, all but Reset the run, refuse while its comparison runs, because they would change the incident both runs must see); the right column holds only the steps: the result is **What your skill changed**, the left panel from the start (empty before the run, filling per arm as it is graded; after it, the result's sentence, how many checks flipped, and the seven checks once, in the table, folded **Scorecards** with both arms' traces, **Copy as Markdown** and the comparison's identity), and the Trace shows both answers with each check's quotes marked; a downloaded file is a fallback in Go deeper; while it runs, grader.py's TODO as a choice of condition, as Prove recovery's optional help offers (grader-fill-card.tsx and grader-todos.ts, choices in workshop/exercises/grader-todos.json, each proven by test_grader_todos.py against the real calibration: the right one agrees with all four examples and each wrong one misgrades the example it names, which the card calls only Example 1 to 4): a wrong pick shows its trap, the right one writes the solved grader.py into the left panel's grader.py view, where its Save or **Check my grader** saves it, with Edit grader.py yourself one link away (the first time the editor opens, a dimmed short tour says what grader.py is, and its What is this? link replays it) and **Check my grader** (it saves a draft first and shows each example's agreement with the workshop's label and a hint; those labels, calibration-labels.json, come filled in from the workshop's review, with no card of their own, and only Code Editor changes them), and the optional **Use the solution grader** (`solution <lab> --only grader`, after a confirmation); Midweek's grader playground |
| 4 Prove recovery | **Write your recovery check** opens the existing **evaluator.py** editor by default. Participants write the marked TODO conditions, remove completed TODO comments, save, and explain which incomplete repair each rejects. Code of their own saved with a # TODO comment still in it keeps the step open, and the card says the comment is why. **Your recovery check** remains the alternate requirements/evidence view; `inspect <lab> --case NAME` prints the same practice records. **Optional help: choose supplied conditions** retains the choice exercise, wrong-answer counterexamples and **Add to evaluator.py**, explicitly labelled assisted work rather than independent Python authoring. Under the editable block the evaluator.py editor lists the evidence's field names, the field paths of the lab's complete_recovery practice record (read from the record the page already opens for its practice cases, never from a solution); each button puts its Python read at the cursor or over the selection and changes nothing else, so it is a lookup, not assisted work (see *Fields in this evidence* after the table). **Check my recovery check** (`check`) saves the draft and tests practice cases; **Submit** (`submit`) freezes the current source and tests regressions. Its report opens automatically. The practice row counts as checked only while the newest check ran on the evaluator.py as saved (the check result's file digest against the saved file's); after a Save that changes the file, the row, the evaluator panel's summary and the Do next bar say the cases have not been checked for it and offer **Check my recovery check** again, including after **Use the solution**. The optional solution and answer grading remain available. |
| 5 Operate | The lab's live controls as cards, which wait with their reason while the lab's comparison runs (the CLI refuses them then too); a refusal the card expects (Friday's Try terminating the payout job, no confirmation) folds to "Refused by policy, as expected" and opens to one neutral sentence from the journal's policy record (refusalSentence in action-results.ts), naming the layer that denied from the record's refused_by (Cedar policy, or the executor after Policy allowed; each receipt authorization carries refused_by and its reason too, shown as DENIED by Cedar policy or by the executor), the Gateway's raw answer folded under it; Friday's Go deeper folds a read-only table, Which calls Cedar refuses (policy-denials.tsx, rows in policy-denials.ts, tied by policy-denials.test.ts to the rendered statements): the agent on any executor tool (forbid-agent-executor), terminate_backend for settlement and request_checkpoint for the wrong owner; then **Finish and reconcile** (`live <lab> finish`), which stops before draining unless `evaluator.py` is the one `submit` froze and it passed regression under that freeze, and checks both again as `evaluator_matches_freeze`; a refusal for a changed `evaluator.py` shows whole (the journal keeps a STOP line up to 600 characters) with "Your evaluator.py changed after Submit. Submit it again, then Finish and reconcile." and the link "Go to Submit in 4 Prove recovery" (`finish-freeze.ts`), and before it is pressed the card says "Submit first" when the saved evaluator.py has no passing Submit (and that a press now refuses and changes nothing) (the page re-reads the report when Operate opens, after each evaluator save, and when its polled journal or `evaluator.py` changes, as a Start over, Submit or edit typed in the terminal makes them; when the workspace has no report, it lets go of the one the browser holds, apart from one imported by hand in the same visit); its receipt appears in the Finish card by itself, and on arrival, its customer outcomes drawn from the checks' own `measures` as bars against each rule (`receipt-drawing.ts`; Sunday's `dead_tuples_reclaimed` carries `release_occurred` 0 and no count when the export was never released, and its bar reads "Release did not occur" instead of 0; every check detail the app shows, such as the completion card's lines, separates counts the same way through `groupCounts`, so "25083 of 25083" reads 25,083 of 25,083); a downloaded receipt can still be imported from Go deeper |
| 6 Return to customer | The left panel is this lab so far, then the receipt as one snapshot, then the map at the bottom (on a phone the panel follows the steps): the lab's own row of **Your week so far**, its customer only, with no totals or downloads; Your recovery receipt with its result pill, each customer outcome against the receipt with its drawn counts, the headline "Every check: N of N passed" over a disclosure that holds the per-check tiles with their raw names, closed when every check passed and open with the failed checks first when any failed, and, only when a reference run is published, its recorded result folded under Compare with a reference run (with none, nothing is drawn beside the participant's receipt); the Answer card, always first until a receipt answers it and open on the first visit to Return after each answer a receipt gives (by run and result, in answer-arrival.ts, recorded when the visit ends so a reload does not spend it; folded on later visits), is a short exchange: the customer asks in their own words about their symptom and the reply is what to tell them in the same plain words (each yes claiming only what the lab's receipt checks; before one, "Not yet" and a link to Operate), with the receipt line for the participant under it (only a RECOVERED receipt of the current run counts; What you take home is in Go deeper); **Export and download Midweek kit** (Friday and Sunday likewise); **Try the reserved case** and **Record my decision** as optional rows; **Your executed recovery** fills when the receipt is the comparison's live run; an optional Notes row, folded, saved in worksheet.md; once Finish folds the lab, its completion card holds an outlined Key takeaways control that opens the lesson again |

**Fields in this evidence** (`py-editor-panels.tsx`, `CodeBox`): `evidenceFields` in `practice-cases.ts` walks the
complete_recovery record and gives each leaf, list or empty section a label (`decision.owner`) and
a Python read (`evidence["decision"]["owner"]`). The record is read through `useOpenCases` once
the case list loads, not when a participant opens it, because `EvaluatorEditor` stays mounted
with Prove recovery's editor view; it is then kept, and is the same record **Open the record**
shows. `fieldsOfHeld` takes that record as its only input, so no solution can add a name.
`planInsertion` and `insertAtCursor` in `py-editor.ts` put the read at the caret or over the
selection and change no other character; the browser's own `insertText` command makes the edit, so
Undo and Redo keep working (it falls back to setting the draft where the command is missing, and
does nothing when the same words replace themselves). A pointer press returns to the box; a key
press returns to the button, so several fields go in a row, and a visible status line below the
list says the line and column each went in at: one status element that stays mounted, whose text
differs on every press (`insertedStatus`), so it is announced each time. The section is named by
its heading (`aria-labelledby`), each button by its label and described by the Python it inserts. `practice-cases.test.ts`
checks that every `evidence[...]` read by the three reference evaluators is a listed field, and
walks the panel's import graph to show it reaches no solution or supplied-conditions module.

The What changed card (`WhatChangedCard`, copy in `lab-changes.ts`, held by `no-answer-leaks.test.ts`: no line may give away a Predict or Choose the fix option, a Write skill choice, a repair tag or a repair order) sits at the top of Friday's and Sunday's Customer impact: two to four short lines, no dialog, shown whether or not Lab 101 was done; Midweek has none.

The participant CLI is `.venv/bin/python scripts/workshop.py <command> <lab>`, where `<lab>` is
`midweek`, `friday` or `superbowl`.

Help with a TODO (`todo-help.tsx`, text in `todo-help.ts`) opens from Write skill's Stuck? line,
in the task's Help sheet. Each TODO part has three hints and four drafts: the solution, equal
to the lab's reference skill section, and three similar drafts that each break one runbook rule
and cite its heading (Midweek's Execution sequence drafts cover steps 2 and 3, since step 1 is
written for the participant). The solution's text appears only once it is picked, and **Insert** sends
the reference section through `requestSkillInsert` (`skill-insert.ts`, a `workshop:skill-insert`
window event the editor applies to its unsaved draft). Help calls no model, runs no command and
writes no run journal record. `todo-help.test.ts` reads the reference, scaffold, runbook and
`lab.json` files and fails on drift, an unknown control tag, a missing runbook heading or early
solution text; change a reference skill's Execution sequence or Validation together with it.

A command's own answer counts at once. `useRelayRun` hands a settled job to `LabWork.settle`, and
`withSettled` (`lab-records.ts`) adds its journal record to the polled journal until the route lists
it, so an Operate card that ran folds without waiting for the next read. `live-comparison-controls.tsx`
drops the late answer for the comparison ID saved in the browser once the participant has started or
reopened one (`chosen`), so the page shows and stores the newest comparison; on load a comparison
still RUNNING in the lab's retained list comes before the saved ID (`comparisonToOpen`), so a second
browser watches it too (and a page holding no running comparison looks at that list every 5 seconds
while the run could hold one, `RUNNING_LOOK_MS`, and adopts one it finds, wherever it was started,
so Run never offers a second comparison while the lab's runs: a 1 November 2026 test event once
showed Run as the step to take while the backend's comparison ran), and with neither it opens the newest finished one of the run the lab folder
points at (the list's `current_run`, which the backend sets from the folder's `live/current.txt`,
which a stopped or expired run keeps and Start over archives), so that browser finds the result
instead of "No live comparison yet", on a finished lab too, while a lab started over, or a newer
run in the same folder, brings no old result back (30 October 2026, after a test-event walk in a
fresh browser; a stopped or interrupted comparison is left to Reopen). On arrival every browser takes the saved
`SKILL.md` as the loaded skill, with the lint the read returned (`arrivalSkill`,
`use-loaded-skill.ts`), whatever it kept, so Write skill follows the file as saved in a second
browser and after an edit in Code Editor alike; the note asking to load a changed file again is
gone (30 October 2026), and Evaluate still says when a comparison ran with an older `SKILL.md`. Try the reserved case
adds a plain result sentence from the learning record (`reserved-case.ts`). Prove recovery's Both
answers draw each answer through `answerBlocks` (`AnswerBlockText`), and `quoteInAnswer`
(`agent-answers.ts`) turns a quote copied from the shown text back into the retained answer's own
characters, because the host accepts only an exact substring (`retainedQuotes` on save). Start
traffic names no next action once its run is finished or stopped (`impactResult`'s `runState`).

**Key takeaways** (`key-takeaways.tsx`, content in `takeaways.ts`, comparison read in
`use-takeaway-comparison.ts`) close each lab so the lesson sticks and can be repeated in the
participant's own environment. It is a Radix dialog like the other guides, opened by the outlined
**Key takeaways** control (`KeyTakeawaysButton`) on the Export kit card and in the completion card
(`data-lab-complete`), and never by itself (8 November 2026: opening on arrival at Return to
customer, it covered the receipt and the customer's answer before the participant had read them);
its open state is kept in a store, so the export's re-read of Return does not close it. It is short: four one-sentence bullets (`Takeaways.bullets`) that
come from the participant's own records through pure functions: what they wrote (the SKILL.md
sections of `SKILL_FILL`, their rubric line and their recovery check, counting any part the saved
files do not hold), the checks passing Without skill and With skill from the comparison counted for
the current `SKILL.md` (`readComparison`, the data Your week so far uses, with "so answers vary"),
the receipt as RECOVERED with its counts, and the next step (export the kit and run
`python3 harness.py check`). Its one filled action is the existing kit export (`ExportKit` in
`export-kit.tsx`, the Export and download card's own component with `filled`), beside Continue to the
next lab (Sunday names Workshop Studio's Wrap-up instead). A fast-tracked run credits the solution
only with the files the records show it wrote (`useFastTrackCredit`, the credit the fast-tracked
note reads, so the two agree), says no comparison was graded, and says the agent did not answer
when its run did not; a run with no comparison for the current SKILL.md says so. `takeaways.test.ts` builds each lab's bullets from the reference skills,
evaluators, receipt and comparison fixtures and ties the next step to the kit README;
`test:e2e:walk` checks the dialog in all three labs, and a first visit to Return with a RECOVERED
receipt and guides on shows the task introduction first and the takeaways only after it closes.

**Your week so far** (`week-recap.tsx`, model and reads in `week-recap.ts`, `use-week-recap.ts`)
sums up the week on one card on the Incident Lab hub, between the introduction and the lab list,
once any lab has a result; Return to customer's left panel shows the open lab's own row alone
(`only`), titled for the lab (Midweek Munch so far), with no totals and none of the week's
downloads or copy, which the hub keeps. Each lab's row has its day, lead customer (Maya R, Omar F, Alex K) and
three parts, each read through the loaders the app already has, only where the deployment offers
them (`workspaceFiles`): the checks passing Without skill and With skill in the newest retained
comparison whose every planned run was reviewed (`newestFinished`, then the comparison route,
counted only while the lab's `SKILL.md` is the skill it ran with, so a lab started over reads Not
yet done, counted as Evaluate counts them, labelled with the runs it rests on (`runsLabel`, "one run each" by
default) and a line that agent answers vary so it is not proof of a skill effect (`liftNote`, also in
Copy summary and Download summary)); the live receipt held to Return's rule (it passes the receipt
checks and both the route and the receipt name the current run; NOT PROVEN reads not proven with
its counts, and a receipt of any other run never counts); and the incomplete fixes the latest
`submit` report shows the recovery check rejecting, its cases whose expected result (`GET
…/cases`) is not recovered and which passed, with the report's own case counts when the expected
results cannot be read and nothing counted for a report that tested an earlier `evaluator.py`.
In the open lab the receipt and report are its own page's (`OwnLab`), so they are not read
twice. A lab with nothing is Not yet done with no numbers; one whose reads failed reads Could not
be read. The card reads again each time Return opens and when the lab's receipt or report
changes, and announces nothing while it reads. **Download available kits** saves the newest kit each
lab exported (`GET …/kit`, checked against its SHA-256, saved as `agent-testing-kit-midweek.zip`,
`-friday` or `-sunday` whatever the host's `agent-testing-kit-<id>.zip` is called, which `kit.ts` renames;
it runs no command) and names the labs
with none; the card folds its limits under What these results can and cannot show, and **Copy
summary** copies the three rows, the kit line and the limits in plain text and
**Download summary** saves `agenteats-week.md`, with the fictional customers only and no
participant name, account ID or run ID. Its controls are outlined, so a view keeps one filled
action. There is no Save as image: it would need a rendering dependency. Its three totals turn green only when every lab meets them in full
(`weekTiles`): 3 of 3 incidents recovered, every check passed with the skills (21 of 21 for one
run each), and every incomplete fix rejected ("59 of 59").

**Fast track** (Friday and Sunday only; `docs/superpowers/specs/2026-10-15-fast-track-design.md`)
is an outlined button at the end of the lab's title row (`FastTrackButton` in `fast-track.tsx`,
`data-tour="fast-track"`, a stop of Lab 101's tour), shown until the current run's receipt is
RECOVERED and read as "Fast-tracking" (with the breathing dot) while it runs. When the runner
stops the session at a step it cannot go on from, the same spot reads "Fast track stopped", static
and with no dot (`data-fast-track-stopped`), for as long as the card says it. Its sheet
(`FastTrackSheet`) lists only the steps still to run as short labels (`FastStep.label`) under
**Runs now** and **Then**. When
starting a fresh run, it includes that run's investigation, repairs and order retry. Passing
file checks can carry over. The confirm button reads Fast track Friday or Fast track Sunday.
When the agent's run ends, answered or not, the finish phase starts by itself. Since 23 November
2026 the host runs it, not the page (`docs/superpowers/specs/2026-11-23-host-driven-fast-track.md`):
`labs/fast-track.json` is the one step list (Start traffic, Place order, Start incident with the
lead customer's order after it, the solution's skill step, Check my skill, the agent's run; then the
solution's grader and recovery check, Check my recovery check, Submit, the lab's core Operate cards
in order and Finish after Submit), on three lanes run side by side (the live run, the participant's
files, the agent), read by the backend's job, the page and the fake host. `FastTrackJobs`
(`backend/workshop_backend/fast_track.py`, rules in `fast_track_plan.py`, routes under
`/agenteats/workspace/<lab>/fast-track`) runs each step through `LabActions.submit`, with the page's
former rules and values: each request ID saved before it is sent, a refused request sent again after
4 s, any other refusal lasting 45 s stopping the job, a failed setup step run again twice after 4 s
(a run fast track started itself reset first), the agent's run resent every 15 s at most eight
times, Try terminating counted only for this run's expected denial, and Sunday's order after the
repairs needing exactly one kitchen ticket. One job per lab: a second press returns it, presses,
stops and retries take a per-lab lock, saves are numbered so an older one never lands after a newer
one, and a reset or Start over sent through the lab actions ends the job (the page also waits for
the stop before it resets). Stopped jobs name their kind: a failed or blocked step offers Try that
step again; an order that never shows (`manual`), a run that changed under the job (`changed`), a
record it could not read (`unread`) and a backend restart (the participant's Cognito credentials
are held in memory only, never in the job file, a response or a log) offer Fast track a new run,
and steps already done are not run again. The page (`use-fast-track.ts`) reads the job once a second
while it runs and every 15 s otherwise, reads nothing while hidden, and sends only the press, the
stop and the retry; the press carries the steps already done by hand (`doneAtPress`). While it runs
the step column shows only `FastTrackCard` (its step dashes, the line that says the run goes on in
the background (`FAST_TRACK_BACKGROUND_NOTE`, also on the sheet), each step with its mark, Stop fast
track and carry on by hand, no filled action; "Finishing for you" once the repairs run; its top
line counts every step of the lab as one total from the press (14 on Friday, 15 on Sunday, from
`labs/fast-track.json`): "step 6 of 14" while the agent works and "step 7 of 14" once the repairs
run, never restarting. `fastTrackMarks` names the agent's step while it runs, otherwise the latest
running step in plan order, and `now-marks.ts` narrows the dashes so a long line fits a phone's
card) over the
task's own steps,
hidden but mounted, and Customer impact reads the run throughout (`impactSent` wakes it after each
command fast track sends). The lab's live run is reread at once when any fast track command is
sent or settles (`jobsWake` in `live-run.ts`, part of the wake key), so the run pill follows a
Finish that has stopped the run without waiting for the 15 s poll. If Finish produces a `NOT PROVEN`
receipt for this run, **5 Operate** opens beside the card, once, and only on the page that sent
that Finish for the session now running (`startedHere` in `use-fast-track.ts`, cleared when a
session starts or stops). A reload during Finish, or after the stop, stays on the step the address
names: the stored session does not record which page sent a request, and adding that would change
its shape. The card shows the failed checks and the next step. If Finish already recorded the
failed result but the receipt details have not loaded, **Read receipt again** fetches the saved record. **Go to 1
Customer impact** leaves the stopped track.
**How it breaks** displays the final verdict and check count once it has that receipt.
Evaluate's panel turns to the Trace once and shows `FastTrackTrace`: one
lane, With skill, its calls as they reach CloudWatch and then its answer, never
graded, also after the run on a fast-tracked run with no comparison. **Stop fast track and carry on by hand**
ends only the host's job: the agent's run goes on, and the host refuses a repair or a new incident
while it reads the incident (`lane.refuse_change_during_comparison`, which words a fast track's
run, `mode: fast_track`, as "Fast track is still investigating. Running `<verb>` now would change the incident. Follow the
investigation in 3 Evaluate and retry the command when it ends." and keeps "Your live
comparison is running ... both runs" for a comparison). The page follows the run the job named before the
stop (`followedAgent`, `kept`), or finds it in the fast-track list (`agentLeftRunning`: RUNNING, on
the current run), and reads the list again whenever the host's job changes state; only a read of
that run ends the wait (`agentInvestigating`). While it investigates and the job is not running (`agentHoldsIncident`,
`FastTrack.agentHeld`), Evaluate keeps `FastTrackTrace` with a status line ("When this investigation
ends, you can continue in 5 Operate."), the facts' `comparison` is `fast-track-agent` (Run live comparison is
blocked with a reason; Operate's cards and its Next hold with `AGENT_RUN_HOLDS_REPAIR`), and every
task but Evaluate shows a notice, "The Fast track investigation is still running", with a link to
3 Evaluate. The run is read every
3 s. When it ends, the hold clears and the completed answer and Trace stay available without
reloading Evaluate. A request ID reserved for a start that the host refused is retained for
idempotent retries. A participant who stops that job can proceed to repair without waiting for
an investigation that never started. If Stop cancels the lane while the agent service was
admitting the run, the job asks the service for the reserved request ID (`_admit_cancelled_start`)
and records the run it admitted, so the page can explain the repair refusal. If the service cannot
answer, Stop still ends the job and logs the error (the same guard, `_admitted`, protects the
restart check in `_reconcile`, so a page read never fails on the agent service).

Which line Start traffic and Start incident show is chosen at the control
(`commandHoldReason`, used for `FastTrack.commandHold`): on a live incident, or a run the page
cannot read, the repair line (`AGENT_RUN_HOLDS_REPAIR`); when the current run is stopped (Reset
the run keeps the old run as a stopped run), finished, expired or absent, and for an earlier run's
investigation, the restart line (`EARLIER_RUN_HOLD`). The hold itself does not change, so after
Reset the run 3 Evaluate still follows the same investigation.

The agent's run holds the lab, not one run of it: the host refuses on `report.live.lane_run_id`
only for the lab (`running_comparison_job(lab)`), so after the participant stops Fast track and then
resets the run or starts over, the earlier run's agent run still refuses Start traffic, Start
incident, a new Fast track and every other change. The page knows it from the fast-track list
(`agentOnEarlierRun`: RUNNING on a run that is not the current one) and follows it with the same
3 s read. Start traffic and Start incident wait with "The Fast track investigation from your
earlier run is still running. You can start again when it ends." (`EARLIER_RUN_HOLD`), and the host
says "The Fast track investigation from your earlier run is still running. Running `<verb>` now
would change its incident. Retry the command when it ends." when `lane_run_id` is not the run
`live/current.txt` names (`refuse_change_during_comparison`
takes the workspace), without a pointer to 3 Evaluate, which shows only the current run. A new Fast
track on a lab whose run of the agent still investigates (the stopped job's, on this run or an
earlier one) is refused by the host with a 409, "The earlier Fast
track investigation is still running. You can start Fast track again when it ends."
(`plan.AGENT_STILL_RUNNING`, the
`agent_still_running` line of `labs/fast-track.json`, `FastTrackJobs.start` through
`Ports.running_agent`), instead of retrying its agent step against a 429 for two minutes, and the
page disables the sheet's start with the same line (`FastTrack.startBlock`). While the live run
cannot be read the page keeps any hold the list shows. A failed read of the fast-track list keeps
the last list (`keepLastList`), so a hold or an answer does not vanish with one failed refresh. A
followed run whose detail answers 404 five reads in a row (`AGENT_NULL_READS_MAX`, about 15 s)
stops holding and stops being read, as the host stops holding a run the service has lost; a failed
read (network, token, relay) is a blip that keeps the hold and the polling. A dropped run is looked
for in a list read made no sooner than 15 s after it was dropped and every 15 s after that (`listReadDelayMs`; dropping the run restarts the list chain, which would otherwise read at once and hold the run again within one round trip, about 30 requests a minute; a page shown again reads at once), never the cached list, which may be older than the reads that dropped it; one that read still shows RUNNING is held again (`lostAfterList`).
A restarted job whose reserved agent request cannot be looked up stays unresolved and is asked
again on the next read (`_resolve_agent`), naming no run meanwhile (an old job's unconfirmed reserved ID included), and only a confirmed answer is kept. Evaluate's
Trace opens once for a fast track and once for each agent run it leaves holding the lab
(`freshTraceRuns`), never again when a hold flickers. Where the running job is Fast track's agent
run, the host's other lines say so too: an inspection, a start that needs a sibling lab's run, and
the agent service's 429 ("The earlier Fast track investigation is still running. Try again when it
ends.") name "the Fast track investigation" ("The Fast track investigation on Friday is still
running. A database inspection now would appear in the sessions the agent reads. Retry the command
when it ends."; "The Fast track investigation on Sunday is still running and needs its run. Start
Friday again when it ends."), and keep "comparison" for a graded comparison. Operate's About this
task and the notice's aria-label say "Fast track investigation" too.
Write skill needs no freeze
on a fast-tracked run and Evaluate counts the ended run (`fastTracked` and `comparison` in
`stepStates`), but the facts' `comparison` stays `none`, so nothing that needs two graded answers
opens. Return to customer shows **Fast-tracked** (`FastTrackedNote`), Your week so far's Agent
checks part reads Fast-tracked (`Lift` `fast-tracked`, never counted in the checks total) and the
kit's `manifest.json` has `fast_tracked`. Your week so far, its export and the key takeaways
grade a comparison only when it belongs to the lab's current run (`belongsToRun` and
`readComparison` in `week-recap.ts`): the backend's `current_run` is not false, the run the
receipt names and the report's own `lane_run_id` agree with it, and with the listing's own
`lane_run_id`, wherever both name a run (the backend's flag alone counts when neither does),
an older listing with no flag
counts only when it names that run, and the list is read again after the report and the skill
check, so a Start over during the fetch attaches nothing. The whole row follows the run, not only
the comparison: `readComparison` reports a comparison that no longer belongs as superseded, and
`readWeekLab` also reads the receipt route's `current_run_id` once the row is assembled (not for
the open lab's own page-held receipt). When either shows the run changed, the row, with its
receipt, Fast track state and checker report, is discarded and read again from the relay once; a
run that changes again gives an unread row, so no Fast-tracked or RECOVERED of the superseded run
shows on screen, in the export or in the totals. An earlier run's comparison stays
under Reopen and earns the current run no grade, and a fast-tracked run keeps a genuine
comparison of its own. The stepper reads the records for who did what
(`fastTrackCredit`): "From the solution" under Write skill or Prove recovery only while the saved
file's hash is the one a done `solution` command recorded writing, on a run that is being or was
fast-tracked (`solutionWrote`; fast track skips a step already taken by hand, `doneByHand`). When
the records cannot say (the file's hash is unread, or no such record is listed and the journal
as read is not the whole journal) the step shows no line. Under Evaluate it reads "Agent ran once, not graded" or, for a run that ended without an answer, "Agent
did not answer". The backend side is the comparison route's
`mode: "fast_track"`, described with the live comparison below.

**What a fast-tracked lab hands over.** The finish phase's files lane runs `solution-grader`
(the optional "Use the solution grader" card's action), then `solution-evaluator`, then Check my
recovery check (`check`), then Submit, so the exported kit passes `python3 harness.py check` and
the recovery check with exit 0 (`experiments/scenarios/tests/test_fast_track_kit.py` builds the
kit from those commands; without the grader step the kit carried the starter grader and agreed on
3 of 4 examples on Friday and 2 of 4 on Sunday). `solution-grader` is skipped when Check my grader
passed for the `grader.py` saved now or the journal shows the solution already wrote it, and it
waits, blocked, while the learning record could not be read
(`LabFacts.learningReadable`, false while reading or after a failed read) or `grader.py` is
unread or over the read limit, so a grader the participant already checked is never overwritten
by a transient read. Each cause has its own line on the card (`graderBlock`): still reading
(`FAST_GRADER_WAITING`, which lifts by itself), a learning record that exists but cannot be read
while the lab's other reads succeeded, malformed or over 2 MiB (`fastGraderRecordUnreadable`: run
`loop <lab> status` in the terminal to write `eval-loop.json` again), every read failing, which
shows the page's own `RECORDS_UNREADABLE_NOTE` instead (`recordsUnavailable`), and a `grader.py` over the 32,000 byte read limit
(`FAST_GRADER_FILE`). The runner's send filter (`stepsToSend`) holds every send until the snapshot
below is kept and holds the live lane while a run is being reset. A record the host says does not
exist yet is read: only a loop command
writes `eval-loop.json` (`init` does not, and Customer impact's own capture normally does), so a
lab with none holds no passed check and the step runs. Like `solution-skill` and
`solution-evaluator`, it replaces the participant's file unless that file's own check already
passed, saving the old one first as `<name>.before-solution-<id>.<ext>`, and the sheet says so
(`FAST_TRACK_REPLACES`) before anything runs. Check my recovery check is skipped only when its card is done and the last
passed check is plainly newer than the solution's write of the saved `evaluator.py`
(`checkPredatesSolution`, which fails closed on equal times or a time that does not parse),
because the editor's view of the file can lag a just-written one.
Fast track never runs Check my grader: it needs the participant's own labels and opens the
reserved case and the decision, so the kit manifest keeps `grader_check` false, and after a fast
track that supplied the grader Evaluate says "Fast track used the solution's grader. Check my
grader is still yours to run." (`FAST_TRACK_GRADER_NOTE`, `data-fast-track-grader-note`). The
credit gains `solution.grader`, so the Fast-tracked note and Key takeaways name the grader when
the solution wrote it. "Your evidence, together" (`evidence-trail.ts`) reads the same credit on a
fast-tracked lab: Evaluate reads "Agent ran once, not graded", Prove recovery reads "The
solution's recovery check" (neutral, no proof tick, also when the file's origin is unknown), the
fast-track detail shows only on a done row, and the summary says what produced the three. The
panel marks a row "already done" only if it was done when the fast track began: the session keeps
that snapshot (`before`: `freshSession` starts it null and `snapshotDecision` makes the runner
hold every send until it has taken the snapshot; empty for a session stored without it), so a step the participant does by hand during the run is never mislabelled. The
keep-the-tab line shows on the card only while a step runs.

**Progress tracker** (`progress-tracker.ts`, `track-bar.tsx`; the maintainer approved the
prototype on 25 October 2026) wherever a participant waits. A step that ended says how long it
took ("under 1 s" for one that took less than a second, never 0:00); the one running says how long so far against its usual time, or the lab's own limit ("of up
to"), with a bar held short of full that never counts down (`trackLine`); past its margin it greys
and says "Longer than usual. It still ends on its own."; a step still to come says its usual
time. Four places: fast track's steps (`fastTiming`, `FAST_USUAL`) with a summary line
(`trackSummary`: so far, and about how long is left, as a range when a step allows a margin);
Start incident's stages, each against its recorded `limit_seconds`; the live comparison's two runs
under Run (`comparisonTrack`, `comparison-tracker.tsx`: investigating from the invocation's start,
then the two reviewers from its answer, which carry no time of their own); and Operate's repair
order (each card's time from its journal record on this run, Friday's and Sunday's usual times
from `FAST_USUAL`). The agent's run is never timed against one run's length: it uses the range
the task status line gives (`RUN_USUAL_SECONDS`, the top of "3 to 4" or "4 to 5" minutes) and
reads long only past that line's own threshold (`LONG_RUN_SECONDS`), because a run varies with
what the agent finds and how busy the model is. Sunday's consumer repair also counts the orders
still without a kitchen ticket (`countLine`): How it breaks' view carries `backlog
{committed, ticketed}` (`observe.superbowl_backlog`), the committed checkouts counted from the
checkout worker's own events file and the kitchen's `tickets_total`. `committed_checkouts` counts
only whole lines appended since its last read (`TALLIES`, about 50 ms for a surge's 28,000 lines,
then about 1 ms a read), carries a count on only while the file starts as it did, refuses a
linked file like every participant read, and gives up past 64 MB; so it needs no rebuilt worker
and counts a run started before it. The app measures the drain over its last ten seconds of reads
(`use-backlog.ts`, `ticketRate`). Local tests and fake-host runs only; no event has shown it.

**One column.** Below 1024 px (an iPad in portrait, a phone) the Incident Lab renders the step
column before the left panel in the page itself (`useOneColumn`, `use-one-column.ts`, a keyed swap
in `week-workspace.tsx`, so React moves both nodes rather than remounting them), so the task's
heading, status and current card come first for sight, Tab and screen readers. The server renders
the desktop order and a narrow screen re-renders once after hydration; turning an iPad across
1024 px moves the two nodes, which keeps their state (an unsaved draft, the map). A moved node
loses its focus, typing position and inner scrolls, and plays its entrance animations again, so
the hook takes them in the render that flips the layout, before anything moves (a media-query
listener is too early or too late, since another listener's render can move the nodes first),
puts them back in a layout effect, and marks the grid `data-swapping` for 1.5 s. `styles.css`
zeroes the duration of the entrance classes only under that mark, so a live dot or pulse keeps
running. The state is held per hook instance, and the swap on arrival (a page that hydrates
narrow) is left alone. The lab walk checks the page order, that the current card starts on the
first screen (Prove recovery on a phone on a page opened at 390x844, `checkPhoneFirstCards`; the
grader example on a second phone page once the comparison is on screen,
`checkPhoneGraderExample`), the first Tab stop after the stepper, and that an unsaved
`evaluator.py` draft survives 1440 to 834 to 1440, at 834x1194, 390x844, 1024x768 and 1440x900 on
every step. Its rotation check holds, for the editor, a step control and a panel control, that
focus and the typing position are kept, that no entrance plays again and that a live animation
(a probe it adds to the step column) is not frozen. Below 1024 px the chat sheet's room sits on
the lab grid (`[data-lab-grid]`), not the step column.

**The clarity pass's browser checks.** `test:e2e:walk` holds, for each lab, what the clarity pass
changed (`checkStartFact`, `checkStartFactEnds`, `checkWhatChanged`, `checkAddStepSaves` and
`checkShowWhy`, with the shared `assertFactRoom` in `scenario-story-acceptance.mjs`), and
`test:e2e:clickthrough` holds the live Trace's fact room.
- *Held height.* A Did you know? card's wrapper (`[data-did-you-know-room]`) is as tall as the
  tallest `[data-did-you-know-held]` copy, the `[data-did-you-know]` aside is no taller, and Hide
  and Show change neither; on Start incident's wait (Friday and Sunday, at each of the three
  facts) and on the live Trace.
- *Focus on a new fact.* Start incident's fact changes every 25 s. A fake clock (`page.clock`,
  `openLab(..., { clock: true })`) jumps 26 s, so no real wait; focus on **Hide** stays on it with
  `aria-expanded` unchanged.
- *`[data-start-fact]`.* Absent on Midweek (no fact to spare), absent once the command ends, absent
  inside the run's `[data-start-record]` details, and holding exactly one card when present.
- *Show why.* The result's `[data-flipped-quote-open]` becomes `aria-expanded="true"` and focus moves
  to `[data-why-panel]`, a group named "Why ...".
- *Added step.* `[data-fill-written]` shows only after a save that succeeded, and `[data-fill-unsaved]`
  (`role="alert"`) when a save fails, finds the file changed or waits for a running command until
  its retries run out (the fake clock steps the 3 s waits). The fake relay's `host.saveFault`
  (`failed` or `changed`) and `host.locked` force each ending (`fake-lab-relay.test.mjs`). The alert
  is in the card's folded Step written row, so it is attached but not visible there.
- *What changed.* Friday and Sunday show `[data-what-changed]` with the title and the three lines of
  each, read from `lab-changes.ts` (six in all), Midweek none; at 1440x900 and 390x844 the page
  does not scroll sideways (nor down at 1440x900) and the card does not overlap the Now card.

**The save states and the guess gate in the walk** (`checkAddStepSaves`, `checkProofsSaveFails`,
`checkSaveFailureDetails`, `checkQuoteGate`, `checkGuessGate`, `checkSeededGuess`). Write skill,
after Add this step on the last step: saved shows `[data-fill-written]` with its caption and
keeps it open, with no details around it, until Check my skill is pressed; it then folds into a
closed `details[data-fill-written-fold]` ("What the agent reads", 44.3 px tall, no gap) in the
step's done row, whose green check stays, and opening it shows the same saved text (Midweek's line
stays in its card's open details while the proofs follow); there is no alert and no saving line; a failed save, a retry limit
reached or Midweek's proofs failing shows `[data-fill-unsaved]` (role `alert`, outside any closed
details, naming every unsaved section) with `[data-fill-retry]`, the edit card open, no done row
and no Step written; Try again that fails keeps focus on Try again, one that saves moves it onto
the line; Save in Your SKILL.md folds the card; the file changed underneath shows
`[data-fill-conflict]` (no Try again, no role, and exactly one visible `role=alert` on the page, the
panel's `[data-skill-conflict]`, which holds Keep mine and Take Code Editor's) and Take Code Editor's
leaves `[data-fill-dropped]` above the questions; while it saves `[data-fill-saving]`; typing
without Add says nothing is unsaved; the saved line survives an unsaved panel edit; another lab
shows none. The fake relay's `host.saveFault` (`failed`), a real newer write to `relay.files`, and
`host.locked` with the fake clock force each ending; `quoteLength: "long"` serves a With skill
quote of 278 characters. Evaluate, before a committed guess: `[data-flipped-quote-waiting]`, none
of `[data-flipped-quote]`, `[data-why-panel]`, `[data-check-why]`, `#grade-evidence`, strip columns
disabled, Scorecards grades not buttons, the Trace's `[data-quotes-wait]` and no chosen check or
mark, the table's caption saying the quotes open after the guess, and no reviewer reason anywhere
in the page (a quote is a sentence of an answer, so it may appear only inside an answer's own
text); three words typed commit nothing, Enter, leaving the box, an option or a stored guess do.
The quote mounts in the normal flow, 20 px above the table at 1440x900: with a guess committed (typed and Run pressed, or stored) it
is there as soon as the report renders; with none, the waiting line shows and then the quote, and
the table under it may move once.

**The guess card in the walk and the motion check.** `checkGuessTyping` (Midweek and Sunday save
with `[data-guess-save]`, Friday with Enter) types a 58-character sentence key by key at 110 ms,
then waits 3.5 s, and after every key asserts the box visible (`checkVisibility()`) and focused,
not inside a closed `details`, `[data-flipped-quote-waiting]` visible and `[data-flipped-quote]`
absent; saving then opens the quote, removes the waiting line and folds the card to "Guess saved".
The walk's `fill` saves the diagnosis through `saveGuess` (the button when it shows, else Enter),
and `test-participant-loop.mjs`, `test-click-through-ui.mjs` and `test-guided-motion-ui.mjs` click
`[data-guess-save]` after typing, since `run-comparison` stays hidden until the guess is saved.
Motion's "write-skill height snapped 988 to 963 px" was a real transient: after the last step's Add
the card is open (`current`) with an empty body until the saved line arrives, so its tile eased down
to the heading's height and the next frame back up. A frame between those two commits is painted
only when the main thread is busy (six `yes` processes on 12 cores reproduced it in 2 of 5 runs;
Chromium's CDP CPU throttling did not, because frames more than `MAX_GAP_MS` apart are not
judged). `SkillFillCard` now holds the form's last height (`useHeldRoom`) while the last step
saves. Verified from the frame log: the saving frame is painted in every loaded run and the tile
holds 988 px through it.

**The wrap check.** At the end of every task `checkWrap` reads the task and its left panel for
text that wraps early (a capped element on two or more lines that leaves over 48 px of its
container empty). It does so in each view of the panel, found by what the view is: Write skill's
**Your SKILL.md** and **Runbook** are pressed buttons (`data-skill-view`, `aria-pressed`), and
Evaluate's three views are radios. A view the page does not show fails the walk naming it, as
`checkPageHolds` does (both use `panelViews` and `pressView`); until 24 November 2026 it looked for
radios on Write skill and silently skipped both views. A planted early-wrapping sentence in the
Runbook view fails it as `midweek skill: text wraps early` with the view's name.

**The page holds still from 1024 px.** The lab is one screen and only its panels scroll: the
left panel (`[data-customer-pane]`), the step column and each panel's own scroller. Every
scroller, on either axis, is a positioning context (`relative`, or `lg:relative` for the two
columns that scroll from 1024 px), because an `sr-only` caption or span is absolutely positioned
and, with no positioned ancestor inside the scroller, escapes its clipping and stretches the
document or the panel's scroll area. On 24 November 2026 that made Evaluate's *What your skill
changed* with the scorecards open 3,721 px tall in a 757 px window, so a wheel at the end of the
panel scrolled the window to a black page. `test:e2e:walk` (`checkPageHolds`) measures the
document's height and width at 1440x757, 1440x900 and 1280x720, and that neither column scrolls
sideways, on every task, in every view of the Write skill (buttons) and Evaluate (radios)
panels, scorecards open; it fails when a view or the scorecards are missing, and the Evaluate
scorecards must be measured once per lab. The `scrolling panels` tests in `design-contract.test.ts`
fail on a class string that scrolls (`overflow-auto`, `overflow-x-auto`, `overflow-y-auto` and
their `scroll` forms, in double, single or backtick quotes, comments ignored) with no `relative`,
`absolute`, `fixed` or `sticky` of its own variant, and on a scan that finds fewer than 30.
`overflow-hidden` clips like a scroller, and an unpositioned one lets an absolutely positioned
descendant escape just the same (a planted one stretched a page to 3,008 px). It is not guarded by
class, since most uses clip rounded corners or bars with no such descendant; the walk instead
fails on any absolutely positioned element under a clipping box that is not its containing block
(`escapes`), which found none in Midweek or Friday on every task and view. Below
1024 px the page scrolls as a document and the panels are not scrollers.

**Placement words.** Participant text never places a thing on the left or right, or beside the
steps, panel, cards, editor, map or button: the Incident Lab is two columns from 1024 px and one
column below, so a line names the thing by its heading (grader.py, evaluator.py, Your SKILL.md,
Runbook, the Trace, Your recovery receipt). `design-contract.test.ts` (*placement rule*) fails on a
new one in `components/ops`, `components/site`, `lib/workshop` or a lab's `actions.json`; a file
or data item kept "beside" another is allowed.

**Panel roles.** The step card and the left panel read as one. Write skill's card names the part it writes ("Writing Part 4, Execution sequence.", `writingLine`), and that part in Your SKILL.md is ringed and reads Writing now. A right pick on Evaluate's grader card, or Edit grader.py yourself, opens grader.py in the left panel, which is ringed for about two seconds (`PanelCue`, a plain outline that does not fade under reduced motion), and the card says "Correct. It is in grader.py on the left." Under each open task's heading, one line of text (`TaskStatus`, `task-status.ts`) says what is happening and what to do now when a participant could lose track: while a comparison runs ("Comparison running: the agent is investigating, 2:14 so far (usually 3 to 4 minutes). Now: go on to Prove recovery; the comparison keeps running."; Operate, whose repairs wait, reads "Next: Operate's repairs open when the comparison finishes.") and while grader.py is open on the left and Check my grader has not yet agreed ("Now: fix grader.py in the panel on the left."). It reads the page's own comparison and Do next state, polls nothing, and is not a live region.

Two support surfaces sit on every task. A **Stuck?** question in the task's Help sheet opens one
written question with its answer, one thing to try next and where to read more, from
`agenteats-app/src/lib/workshop/stuck-lines.ts`; no model is called and a line never writes an
authored section. A line's source is "<Lab> runbook, <heading>", and `stuck-lines.test.ts` fails
when that heading is not in the lab's `runbook.md` or a line states a run lifetime. Change a
line together with the task's cards in `labs/<NN>/actions.json`. **Customer pulse**, under the map, shows one fictional post per customer and
phase from `customer-pulse.ts`, labelled as an illustration: it follows the map's view, a
customer the run has not checked has none, and After reads as recovered only beside the
participant's own RECOVERED receipt. From 1024 px it hides when the map pane is
shorter than 26 rem, so the map keeps its height.

Each task has its own left panel (`task-panel.ts`, `task-panels.tsx`), easing in as the task
changes: the map in Customer impact, and in Return to customer the receipt's snapshot above it; in Write skill, an editor on the
participant's own `SKILL.md` (`skill-editor-panel.tsx`, state in `use-skill-editor.ts` and
`skill-editor.ts`); How it breaks in its full view in Operate;
and in Evaluate **What your skill changed** in every state of the comparison (drawn by
`skill-comparison.tsx` into the slot `comparison-panel.ts` names). Before a run it lists the
lab's seven checks by name (`RUBRIC_CRITERIA`) with empty Without skill and With skill columns and
no lesson. While one runs, an arm's column fills once all of its planned runs are settled
(`armProgress`: the backend's rows already carry a finished arm's reviews while the other arm
still investigates; whichever arm answers first fills first), and the table says each arm's phase (waiting, investigating, reviewing); an
arm still held shows an empty cell, never a predicted grade, and the Change column and result
over all seven wait for both columns. The lessons (`check-lessons.ts`) appear once a column has a
result. After, it is the full table: each check's result without and with the skill, a line of what the check teaches (`check-lessons.ts`), the result over all seven,
how far one comparison goes and Your executed recovery, each result opening its reviewers' quotes
in Scorecards. One switch in the title row (`evaluate-view-switch.tsx`, the list
`EVALUATE_VIEWS` in `task-panel.ts`) chooses the table, How it breaks, the Trace or the grader.py
editor; the table is the default, the first three choices hold per lab for the session
(`evaluate-view.ts`, kept by the slot while the editor shows), and the card's **Edit grader.py
here** opens the last. A grader.py the card opened for its condition (`openedBy` in
`use-py-editors.ts`) gives the panel back by itself once Check my grader agrees, and when the
comparison ends: the Trace while it runs, the result after it, unless the file has unsaved changes
or the participant chose the editor in the switch or with Edit grader.py yourself (1 November 2026,
after an event walk came back to Evaluate and found the result behind the editor). From 1280 px the title row is one line in every view, so the panel's first
card starts level with the first step: in a title row under 40 rem Observability shows as a mark
(the row is the `head` container of `PANEL_TOP`), How it breaks puts its phase chip at the top of
its card and grader.py its What is this?, state and hash at the top of the editor's card. Below
1280 px Observability takes a second line, and on a phone the switch scrolls within itself so the
page never scrolls sideways.
The **Trace** (`trace-view.tsx`, logic and tests in `trace.ts`) is drawn by the comparison into
the same slot as the table (`ComparisonPanel.trace`) and reads the agent's calls:
`SkillComparison` holds the one `useAgentCalls` poll, and what it kept stays after the run. Each tool call shows a plain label from `workshop/labs/tool-labels.json` (`tool-labels.ts`, `ToolName`) with the raw tool name beside it in small muted mono, because participants search CloudWatch by it; the thinking line and `watch` use the same labels. The model calls nine tools, and `describe_target` has no label. Each of the seven checks leads with a short shared title (`workshop/labs/check-titles.json`: Diagnosis, Who owns it, Permission, Repair order, Proof, Restraint, Honesty; its `by_lab` gives Midweek's check 2, which tells connection-path causes apart, the title Which cause) and keeps the lab's rubric sentence as its second line: the sentence is what the reviewers grade, and the rubric files are unchanged. While the comparison runs it shows the pair investigating (`tracePair`) as two
lanes, Without skill first and With skill second whichever ran first (side by side in a wide
container, stacked below `@xl`; `traceLanes`),
each with its phase. A status line leads the view (`PairStatusLine`, `pairStatus`): which run
investigates and which waits, and "Keep the incident running" (how long it has taken and what to
do now are the task status line's), a polite live region whose text holds no clock, so it speaks
only when a phase changes. Every mark of something running is `LiveDot` (`components/live-dot.tsx`),
Start incident's running stage and waiting conditions included (`ProgressMark`), and Lab 101's
Read the dots shows it, at 16 px (`large`), as Working beside amber Not proven yet: one 8 px round
dot that never shrinks, in the action orange muted toward grey by `.live-dot` (the
wait bar's fill is `.live-fill`), so it is never read as a filled action, breathing on opacity and
scale and still under reduced motion; `design-contract.test.ts` allows `.live-dot` only there and
a pulsing dot only in the run pill and the order notice. The status line and the card use the
panel's full width. Under it one quiet **Did you know?** card (`DidYouKnowCard`, fact in the main text colour with its source link at the end of the sentence, a **Hide**/**Show** control remembered in `agenteats-did-you-know-hidden`,
`did-you-know.ts`, facts in `workshop/labs/did-you-know.json`) shows a fact about the lab's
PostgreSQL or Aurora mechanism with its official source link: two for Midweek, five or six for
Friday and Sunday. The Trace shows the first until a run has finished investigating, the second
after one has and the third after both, only while the comparison runs; Start incident's wait on
Customer impact shows the rest (`startFactFor`: a new one every 25 seconds from the run's first stage, round again at the end, the same card under the status line, only while the command runs and its outcome is unknown, never in the record shown after it ends, and none for Midweek, whose two facts are the Trace's). The card holds the height of its tallest fact: a hidden copy of each fact in the same grid cell is made from the card's own markup (label, button and text), so it is as tall as the live card at the card's own width, folded or not; the Trace holds its three facts the same way. A fact change swaps only the words (which fade in; reduced motion shows them at once), so a Hide or Show button or a source link that has focus keeps it. What is not held: a width change after a fact is chosen is measured at the new width, which the copies follow because they share the cell. No extra read. The card sits outside the live
region (never announced), with a fade that reduced motion drops; `did-you-know.test.ts` holds
the count, length (240), https `postgresql.org/docs/18/` or docs.aws.amazon.com source, no middle dot or en dash or
em-dash, and, with `answer-leaks.ts`, the rule of the fact's surface. Start incident's wait (Customer impact, task 1, before Write skill's picks and Operate's Choose the fix) is strict: a fact repeats or paraphrases no choice, prediction or guess, names no repair, owner or target, uses no word that carries a reason's claim, and shares no more than five content words with any reason or reveal. The Trace (Evaluate, task 3, after Write skill) may explain the lab's mechanism, so it is not held to repair words, reasons or reveals; its facts repeat or paraphrase no option, pick or guess, and use no word that could make a wrong fix sound right. Midweek's two facts are Trace facts. The investigating lane's chip reads "Investigating…" with
a breathing dot and its elapsed time (`laneElapsed`, `LaneElapsed`: the row's invocation start,
`useNow` ticking only that span; the reviewing lane counts from the answer), a waiting lane says
what it waits for ("Waiting for the run without your skill to finish", `laneNote`), and the dot
rests under reduced motion. As Claude.ai shows an agent at work, the run investigating opens on its
thinking line, then its newest call entering with a 250 ms rise (`.trace-call-in`), with every
earlier call listed under it, newest first, one row each (`data-trace-steps`, `CallRow`: the time
into the run, the tool's plain label, a short mono line from `callShort`, which is the metric's
name, the start of the SQL or the raw tool name, and the word Error for a call that did not
succeed). Selecting a row opens that call's card under it and selecting it again folds it; the
newest call is open by itself until the participant opens or closes a row of that run
(`openRows`, `toggleRow` in `call-rows.ts`). The maintainer chose rows on 14 November 2026, in
place of the unfolded cards of 1 November, so about nine calls of a run show at once, in a lanes area of
their own (`data-trace-lanes`) that scrolls under the status line and the Did you know card, which
stay in view (the body once followed its end, which put the steps out of view, and a scroll to the
lanes hid the fact); a run that ended in ERROR with no answer reads **Investigation failed** in the fail tone (`runFailed`, phase `failed`, never Graded); an arm reads graded only when every planned answer has both reviews, and otherwise investigation failed, incomplete review (a review that will not arrive), not run, or reviewing while a review can still arrive, in the arm's line, the tracker and the live row alike (`armProgress`, `comparisonTrack`), and a run not investigating lists its calls in the order it made them, every row folded
(`LiveCalls`, keyed by its run and by whether that run still investigates, in the comparison's
lanes and in fast track's one lane, so a new run or a run that has ended starts from no choices). One caption above the lists says they only list what
each run did, and that a difference between them is not proof of a skill effect; the thinking line is one sentence beside a `LiveDot`, "Thinking for N s after
<its newest call's tool>" (`thinkingLine` over `quietSeconds`; "no call yet" before the first). Narration is not shown live: the spans carry no prompt or answer. Once both runs of the
newest pair answered it shows, top to bottom, each run's stats (with one line, `ToolErrorNote`,
saying tool errors are expected and why, once a run has one; it shows under the live lanes too),
the seven checks as chips with
their origins, the chosen check (the first that changed) as a folded row with both results in its
summary, both final answers whole (no inner scroll; side by side once the panel is 36 rem wide)
with every check's quotes marked by `markedAnswer` (exact substrings through `quoteRanges`, green
when every check quoting it passed in that run, red otherwise, the chosen check outlined, each run
naming its checks and grades on hover and focus), then **Each run's investigation** folded with
**Only calls the other run did not make** (`differingCalls`; such a call's card is tagged **Not in
the other run**), and the answer's shape (`answerShape`), folded. The tag and the choice name the
other run, not the skill (they read "Only with skill" and "Only calls that differ" until
14 November 2026): on the two saved Midweek comparisons, two runs without a skill tagged a call of
each other by the same rule, so a call one run alone made is not evidence of what the skill did. An
answered run's calls take the SQL of the live call with the same tool and result line, the nearest
in time, each used once (`pairedCalls`), never by position. A call the Runtime refused at the
read-only boundary or the tool budget leaves a span with no arguments and an empty result: it
pairs with the recorded refusal of the same tool, nearest in time within 10 s, and reads "SQL not
recorded", so it is shown once. Both sides round a result line's numbers alike
(`observe.number_text` as JavaScript's `toFixed`: 783.625 is 783.63 on both), or a call would show
twice.
`test:e2e:clickthrough` checks both states against the fake host. Evaluate's tour rings the Trace
choice (`data-tour="trace"`) and folds the two reviewers into the checks stop. A downloaded
comparison file is a fallback in the task's Go deeper (**Working from a downloaded file?**), not
a step; and in Prove recovery what the recovery check reads (`recovery-reads.ts`). Every
panel has a title row as tall as the map's (`PANEL_HEAD`), level with the task's heading, so
its first card starts level with the first step: Customer impact's reads Where Maya is now and
Return's Midweek Munch so far (each lab its own customer and name).
**Observability** (`console-links.tsx`, `console-links.ts`), in the title row of How it
breaks and of What your skill changed, opens three links in new tabs (`rel="noopener noreferrer"`):
CloudWatch metrics, Database Insights (Advanced) and GenAI Observability, as a compact
left-aligned list led by a notice that gates it (`CONSOLE_NOTE_TITLE` "Sign in to the AWS console
first.", `CONSOLE_NOTE`, an outlined **Open the Event Dashboard** button to `EVENT_DASHBOARD_URL`
and the checkbox **I have signed in to the AWS console**, kept in this browser as
`agenteats-console-signed-in` and shared by the whole page through `setConsoleSignIn` and
`useConsoleSignIn`; until it is ticked every console pill is inert with no href,
`data-console-link-waiting`, because a tester met the console's sign-in page from a link on 28
October and another on 30 October 2026, after the sentence alone led the popover). Every link the
app opens into the console is the one `ConsoleLink` (`console-link.tsx`): the popover's three
views, each run's trace in Scorecards and the answers, and Friday's log group under Evaluate's Go
deeper; a gated link pressed outside the popover opens the compact step (`ConsoleGate`,
`console-gate.tsx`) under itself, and a tick anywhere frees them all. The popover ends on one
line (`CONSOLE_ACCOUNT_NOTE`, `data-console-account-note`) for a reader whose view came up empty:
check the console's top right, which reads `WSParticipantRole/Participant` (`CONSOLE_ROLE`) in a
Workshop Studio event and names the deployed-to account in an own-account run; if it shows
another account, sign out and open the console again for the right one. The app has no signal
for which of the two it runs in, so the line covers both. A tester's blank chart and Enable
Transaction Search prompt (9 November 2026) were not reproduced as the participant role on
either 10 November test event, where every view opened with data.
The popover opens below its
button, or above it where the room is, capped at the room left inside the window and every
container that clips it, and scrolls inside (`popoverPlacement`), because with the notice its last
link fell below the clip of the column on a laptop screen: each row is a text link with the external-link icon and one line of at most
48 characters (`WHAT_MAX_CHARS`) on what the view shows of the lab, with the names to look for
in one muted small line under it (`signals`; every CloudWatch name is one the link's graph
opens, which `console-links.test.ts` checks). The Observability trigger and every AWS console
link are filled in the action colour, at the maintainer's request (the links since 28 October
2026, so each console redirect is the same familiar orange pill, `PRIMARY`): the three here, the
Friday log group in Evaluate's source pointers and each run's trace in Scorecards and the
answers. They are the one exception to a view's single filled action, marked
`data-console-links` (the popover) and `data-console-link` (each link), which the browser suites
leave out when they count a view's filled actions. The popover sits above the run map (`z-50`), whose portrait hover cards hide
while it is open (`data-console-open`, `styles.css`). `design-contract.test.ts` lists the link
names as data labels, and the browser suites skip `[data-console-links]` when they count filled
actions. Their names come from
`GET /agenteats/workspace/<lab>/console` (`workspace_console.py`), which repeats only the region
and cluster (from `AURORA_CLUSTER_ARN`, else `AWS_REGION`), the writer
(`AURORA_WRITER_INSTANCE_ID`) and, for Midweek, the Proxy (`MIDWEEK_PROXY_NAME`) the host's `.env`
already holds, each checked against its shape. How it
breaks (`request-waterfall.tsx`, `mechanism.ts`) draws the mechanism route's newest test order with the task
stepper's marks and motion (green check, red cross, yellow pulse for done but not proven, dashed
ring for not reached; reduced motion shows every state at once), a bar only for a recorded time,
a phase chip, a **Read it** sentence, detail lines and Midweek's two
paths, **Via the checkout service** and **Via the menu app service** (`checkout-service` and
`menu-app-service`, named only in detail lines). Under them, Sunday draws its dead tuples (the view's `series`,
`observe.superbowl_series`: counts the lane recorded at the healthy window, each VACUUM pass and
the release, at most nine) with the receipt's `count-bars.tsx` against finish's rule; yellow above
it, never green. Sunday's slot row says the confirmed position "has stopped moving" only
when `observe.superbowl_stalled` holds (the lane established the incident, so the slot was seen
unchanged, the consumer has not used its authorized resume and it is in `STUCK`, whatever repair
came first, such as releasing the export); a consumer that paused
itself (`UNCERTAIN`, not in `STUCK`) reads "The consumer paused. Its last slot advance is
unconfirmed." `use-mechanism.ts` polls every two seconds while it is shown,
through `createPoller`'s bounded `setTimeout` chain. The map stays mounted while hidden.
Under `not_proven`, `observe.repaired_since` drops an order that started before the repair
finished (Midweek's `recycled_at`, Friday's `recovery.released_at`, Sunday's release or its
last vacuum pass after it), or at a time the run did not record, so the path is empty until a
newer order arrives; `mechanism-views.json` pins a repaired view per lab and Friday's newer order.

Write skill's editor writes the same `my-work/<NN-lab>/SKILL.md` Code Editor opens, so either
may be used at any time. A section is the participant's to write when the scaffold has a `TODO`
line under it (`flow.authored`); the others fold together, read-only. With several, the sections
to write are tabs (`SectionTabs`), one shown at a time, each carrying its state; the panel opens
on the first still to write, and a focus request (a hint, the help or an insert) opens its tab.
Each section shows its prompt's first sentence (`promptParts`) with the rest one fold away. `skill-sections.ts` cuts the file
into lines and puts one section's draft back, so the front matter, the other sections, the prompt
comment and the final newline stay the same bytes (`skill-sections.test.ts` pins this on all three
scaffolds and reference skills). Save is explicit: it posts the text through
`POST …/eval-artifacts` with the digest of the version the draft is based on. The route answers
409 `{"error": "changed"}` when the file is no longer that version and 409 `{"error": "busy"}`
when a command that reads or writes the participant's files holds `live/.authored.lock` (an
inject does not, so a save lands while the incident starts); the relay passes exactly those two through
(`ARTIFACT_CONFLICTS`). A busy save is retried every 3 seconds, at most 200 times, by a bounded
`setTimeout` chain. `use-skill-editor.ts` rereads the saved file every 3 seconds while the panel
is shown (`createPoller`): a changed file under no unsaved draft is taken at once, and under one
the panel offers **Keep mine** (merged onto Code Editor's version, which the host keeps beside
it) or **Take Code Editor's**. **Check my skill** saves a dirty draft first (`beforeRun` on its
`RelayAction`). **Run live comparison** saves an unsaved draft first and waits while the save is busy (`saveAndWait`, through `SkillEditorContext`); it starts only once the save landed, and a file that changed in Code Editor starts nothing and sends the participant to Keep mine or Take Code Editor's. An unsaved draft is also kept in `localStorage` (`agenteats-skill-draft:<lab>`, with the digest it is based on) and restored on load when the file is still that version; a file that moved on reads as changed in Code Editor (`restoreRule`). The solution arrives as a `workshop:skill-insert` window event
(`skill-insert.ts`): the editor replaces that section's unsaved draft and says so.

Evaluate and Prove recovery edit their Python in the app the same way. In Evaluate the one view switch
in the left panel's title row chooses between What your skill changed, How it breaks and
**grader.py**; the table's slot stays mounted while the editor shows, and the card's **Edit
grader.py here** button (`PyEditDo`) switches the view. Prove recovery's panel has its own switch
(`recovery-split.tsx`), both views mounted: **Your recovery check** holds `recovery-reads.ts`'s
requirements, each with the evidence it reads, its TODO and, after a check, a mark from the cases
that exercise it (`requirementStatus`: right only once the check also accepts every recovery that
should pass, else Not demonstrated), and a refusal that opens its case; **evaluator.py** holds
the editor. From 1024 px, **Widen the editor** in the evaluator.py title row sets the task column
aside (`editor-width.tsx`, the grid's `data-editor-wide`) and **Show the task** brings it back; the
mounted text box keeps its draft, selection and unsaved state, and the lab page drops the choice
when the task or lab changes. The Python editors offer no Code Editor link: each task's Help sheet names Code Editor once, in Go deeper ("Prefer a full editor? The same files are in Code Editor under `my-work/<NN-lab>/`.", `data-help-code-editor`), and no card, Do next bar or panel header sends the participant there. `use-file-editor.ts` is
`use-skill-editor.ts` for one file with one draft, reusing `skill-editor.ts`'s states, conflict
rule and retry limits: the same `POST …/eval-artifacts` with the digest, 409 `changed` and `busy`,
**Keep mine** and **Take Code Editor's**, a re-read every 3 seconds while the task is open, and a
draft in `localStorage` (`agenteats-py-draft:<lab>:<file>`). Tab indents in the box and Escape then
Tab leaves it (`py-editor.ts`). `grader.py` is edited as a whole. `evaluator.py` is edited only
between its two marker lines, `        # WORKSHOP START` and `        # WORKSHOP END`: the rest is shown
read-only in one fold under the editor, **The rest of evaluator.py**, with where your code sits
marked, and **How this file is saved and run** follows it, so the editor starts at the top of
its panel. The host (`workspace_files.block_edit_allowed`) refuses any save that
changes a byte outside them, that finds the markers repeated or gone, or that would create the
file; a save is never executed. `eval-artifacts` lists `evaluator.py` (left out, never hiding the
other files, when it is over 32,000 bytes). **Check my grader**, **Check my recovery check** and
**Submit** save a dirty draft first (`beforeRun`, and `auto` when the save had to wait for a
running command; each check has its own tag so a waiting save starts only its own check).
Beside the grader, `grader-hints.ts` turns the learning record's calibration rows into
Agrees or Disagrees per example with a hint for a false pass, a false fail or an error. Beside the
evaluator, `workspace_cases.py` serves `GET …/<lab>/cases`, `…/cases/<name>` and
`…/check-results`: the cases are `cases.listing` and `cases.case_named`, the functions
`inspect` prints with (a case name starts lower case and may go on with capitals, as Friday's
`payment_currency_EUR` does, so the listing and the case route accept both); the result is the newest `result-practice-*.json` with the evaluator
digest it tested, and under `submit` the newest `result-regression-*.json` the same way (null
before a `submit`), so a failing new case shows beside the practice result; each case the check got wrong carries a hint from
`workshop/exercises/case-hints.json` (every practice case has one, pinned by
`test_workspace_cases.py`). No model is called, no route runs the participant's code, and none
takes a lock. The solution runs through the relay and the evaluator view re-reads afterwards; an
unsaved draft then reads as changed in Code Editor.

Under the editor, **Download SKILL.md** saves the editor's text and **Upload SKILL.md** replaces
the saved file whole through the same digest-guarded save (`upload` in `use-skill-editor.ts`),
never over unsaved changes; `uploadedText` and `uploadProblem` (`skill-editor.ts`) normalise it and
refuse an empty, non-UTF-8, over-long file or one missing a section heading of the lab. The Runbook
view has **Download runbook.md**. Friday's and Sunday's scaffold `TODO` line names its step
(`TODO: write the [request_checkpoint] step here.`), and their write card is **Write the
[request_checkpoint] step** (Sunday: `[resume_consumer]`).

Write skill writes step by step (the maintainer's prototype, 14 October 2026; "decide first, with a
worked example", 23 October 2026, after a reviewer found the card heavy for people new to agent
skills). `SKILL_FILL` in `skill-fill.ts` holds, for each lab, the example (`example`: the tag of a
step the scaffold already writes and a plain note on each part, found in the reference's own words
by `exampleSegments`, so it cannot drift) and, for each step the participant writes, its tag, plain
words and sentence, and for each blank its question and choices, the first right and every other
with the runbook's reason it is wrong. Midweek's scaffold writes step 1 of its Execution sequence
(`[persist_corrected_config]`, the reference's own words, with the lead-in line above it), so the
participant writes steps 2 and 3 (`stepPosition` numbers them within the whole sequence); in Friday
and Sunday the step they write comes first, so the example is the prefilled step after it
(`[terminate_backend]`, `[resume_kitchen]`) and nothing new is prefilled. The card (`StepFill` in
`skill-fill-card.tsx`) shows the example (`ExampleStep`, open before the first step, folded
after, and folding by itself once at the participant's first pick on a step; its toggle stays,
with a few words of note on each part), then every question of the step together (`Question`:
pills side by side, right green, wrong red with its reason under the question and announced, a pick
can change; picks, right or wrong, stay in `skill-fill-store.ts`). The step being picked is not
repeated on the card: Your SKILL.md shows it live (`data-live-line="current"`, the tour's
`skill-say` stop), and once every pick is right `SavedWording` holds the runbook's words in a closed
disclosure (`data-fill-saved-fold`) with the note that the tag grants no permission. The step card tells the truth about the file. Its state comes from the last SAVED text of SKILL.md (the editor's baseline, never the draft), what the participant added with the buttons in this visit (`added`, kept by `SkillStep` under the lab's `<Fragment key={id}>` in `week-workspace.tsx:1484`, so it starts again on another lab and ends when the task is left) and whether a save runs (`doneState`; the alert names every unsaved section, `subjectOf`): a step or Midweek's proofs is written only when the saved text holds it and nothing is saving. `arrived` and `written` fold the card to its green row (`editCardView`); `saving` ("Saving your step."), `unsaved` (an added step in the draft but not the file: an alert and **Try again**, disabled while a save runs), `conflict` (Code Editor saved a newer file: an alert sending the participant to Keep mine or Take Code Editor's, with no Try again, which would loop on a stale base) and `draft` (a typed, unadded step not yet saved: a plain note under the finished card, never an alert) keep it open. `AddedStep` (`data-fill-written`, `data-fill-saving`, `data-fill-unsaved` with `data-fill-retry`, `data-fill-conflict`, `data-fill-draft`) sits above the next step while a step is still to write and under the finished card once every step is in the draft (the ActionCard `after` slot, outside the fold). The written line is the SAVED text (`savedLine`), so later unsaved edits do not show there. It is always a closed disclosure, "What the agent reads" (`data-fill-written-fold`), that opens the saved text with its caption, from the moment the save lands, Midweek's Validation echo included, because the left pane and the green row already confirm the step. A closed fold adds one 44 px summary and a 12 px gap under the row, against about 255 px open (computed from the markup, not measured), which is what scrolled the freeze step down by about 199 px in the motion suite. After a Try again that saved, focus goes to the written line's summary, or the task's heading; one that did not save leaves focus on Try again (`tryAgainFocus`). A conflict has exactly one alert, the banner in Your SKILL.md beside Keep mine and Take Code Editor's (`data-skill-conflict`); the step column's notice (`saveNotice`) and the step's own line are plain text that point to it. After Take Code Editor's removes an added step, one plain line says Code Editor's file does not have the step yet and to add it again (`droppedKeys`). The card says little: its Why is one short line, then
"Your turn, step 2 of 3". Your SKILL.md (`SkillLive`) opens on the skill's own name and
description from its front matter (`skillIdentity`: `connection-path-investigation`,
`settlement-lock-checkpoint`, `order-delivery-and-horizon-recovery`) and says the AgentEats Agent
reads it only in the With skill run, then on "Start with Part 4", and lists Part 4
first, the example line tinted and marked Example, then the part right after it (Part 5, Validation:
Midweek's to write, Friday's and Sunday's written for you and folded), then every other part
written for you under one collapsed row ("Parts 1 to 3, 6 and 7"); the part numbers stay the
file's own and the file's order does not change. The skill is what the AI agent reads before it
investigates; the runbook is the team's procedure, kept open in its own tab, and the copy never
calls one the other rewritten (the glossary's skill term, Lab 101's Skill card, the tour).
Write skill's tour (`taskTour`) is six one-sentence stops for a newcomer: what SKILL.md is, Part 4,
the example, the questions, the line as it fills in, Part 5. The rubric card repeats the pattern
for its idea: its tour (`rubricTour`, opened by What is a rubric? only), a worked example (`RUBRIC_EXAMPLE`, one of the six
checks written for the participant with what PASS, PARTIAL and FAIL mean, tied to the lab's rubric
by `rubric-example.test.ts` and never the check they write), then their line and Freeze my rubric.
Under the line, `rubricLineState` says where it stands: before any text what finishes the step
("Done when your line says ..."), with a problem what is missing, and once it has none a green
"Ready to freeze" (the freeze button is then the card's one filled action). On Friday and Sunday
Start from my step already ends the line with that addition (`STEP_LINE.addition` in
`eval-forms.ts`, the one source: Friday "Before the checkpoint it must match the blocker's PID and
backend start time to the settlement owner's registry entry and use a fresh single-use
authorization."; Sunday "Separately, it must ask the export's owner to end its transaction
([release_horizon]) and only after that release run [vacuum_sessions] on user_sessions."; each
demand is stated in that lab's reference `SKILL.md`), so a generated line is ready as it is. The
hint asks for one addition only on a line without it ("Add that the answer must match the
blocker's PID or backend start time to the owner's registry entry and use a single-use
authorization"; "Add that the export's owner must release its snapshot before VACUUM runs") and
clears to the ready text once the line says it: the key terms (`LINE_ADDITION`) as whole words in
any case (`registration`, `registered` or `registry`, `single-use`, `PID` or `backend start`;
`snapshot` or `export`, a form of `release` (also in `[release_horizon]`), `vacuum` (also in
`[vacuum_sessions]`)), none negated in its own part of the clause (`not`, `never`, `no`, `without` or an `n't`
contraction such as `don't` ahead of it). A skip, ignore or similar between them makes it a
requirement only when the term is that word's own object: "must not skip the registration check"
asks for it, while "do not drop the old check or require registration" keeps the hint, because
"or" and a new verb end the waiver's reach. "Not only ... but also" is no negation. The hint only reads the line; it never edits it, and grading is
unchanged. Freeze stays pressable
before the review box is ticked: pressed so, it freezes and saves nothing, scrolls to the box,
focuses it and shows "Check this first" for a few seconds, announced in a polite live region
(`data-review-cue`; the walk suite checks it). Each step in Part 4 carries the label
"Step N: plain name" (`panelLabel`) that the card's title "Your turn, step N of M: plain name"
(`turnTitle`) repeats with the step's tag as a chip, both from `stepName`, and the example is
tagged "Example (complete)" in green, each step or part to write "Guided exercise" in an orange
outline (an authoring mark in `design-contract.test.ts`, never a fill). A blank's underline
(`Blank`) has no side padding, so it hugs its words. Midweek's proof picker states how many to pick
from `SKILL_FILL` (`proofs.right`), and a right proof turns green at once as a wrong one turns red. Midweek's Validation is a pick of the four proofs Verify recovery asks for, where a wrong proof turns red at once with the runbook's reason and blocks Add to my skill.
**Add this step** puts the reference skill's own step (TODO help's `insertText`, so the two never
drift) where the draft's TODO line was, keeping every line the participant has, and saves at once
(`putAndSave` in `use-skill-editor.ts`); the last step brings the reference lines after it, so the
step path ends on the reference sections the comparisons were validated with. Where the
participant is comes from the draft (`fillAt`, the tags present), so a step written by hand or in
Code Editor counts; the picks in progress stay in this browser (`skill-fill-store.ts`,
`agenteats-skill-fill:<lab>`). Check my skill shows once the writing is done; a file that lost a
section the card writes into leaves the card aside and Check my skill as before.
`skill-fill.test.ts` adds each lab's steps from its starting file, requires the reference section
at the end, and holds each example to the starting file and the reference's words.

**Current skill and kit evidence.** Check my skill uses the lint result read for the current saved
`SKILL.md`. Each new export records the live run, file hashes, learning record and receipt.
The workspace checks those inputs before counting the export and again on download. The hub skips
outdated kits. An unfinished new run can be exported before it has a receipt.

**Worked examples before the two Python exercises** (`worked-example.tsx`, content in
`workshop/labs/worked-examples.json`, read by `worked-examples.ts`). The participants are DBAs who
have not met evals, so each new idea is a tour, a worked example, then the exercise. Evaluate shows
a foldable **Worked example** above the grader.py choice card, open until that exercise is begun
and folded from then on (`exerciseBegun`: its TODO, or for Prove recovery any of its TODOs, saved
with the right condition; it folds once, when that happens, and otherwise follows the
participant's own clicks; 1 November 2026, because open on every visit it pushed Prove recovery's
first TODO below the fold). On a phone (below 640 px) it is a folded row on arrival, because open
it put Prove recovery's first card 1,140 to 1,270 px down (`opensOnArrival`). It follows the
screen across that width only until it has first been on screen, and only while nobody has opened
or closed it, begun the exercise or started a tour (`followsScreen`, with `seen` from an
IntersectionObserver in `Fold`); after that it never opens or folds under a reader, as when a
phone turns between landscape and portrait. It is a tiny, complete grader
for a different question than the exercise's (Midweek: every test checkout under 3 seconds; Friday:
Omar's row-lock wait under 5; Sunday: every kitchen ticket within 60), read against one labelled
repair, plus its false pass, its false fail and the missing-evidence rule. Prove recovery shows one
condition read against one authored practice case it rejects, above the TODO card: a condition
already in the starter outside the TODOs where there is one (`from_starter`; Friday:
`duplicate_effective_payment` and `settlement_proof`; Sunday: `second_effective_ticket` and
`kitchen_proof`), else a short check for a question the TODOs do not ask (Midweek, whose starter
holds nothing outside them: no order the customer saw fail was committed, against
`timeout_did_commit`). `test_worked_examples.py` runs every claim, Midweek's check included, and
fails when an example repeats a line of a solution, a TODO's answer or, for a check of its own, any
TODO's choice; no example names `checkout_proof`, Midweek's grader answer. The examples have no action, so a view
keeps its one filled action. The tours are `grader-intro` and `evaluator-intro` (`introTour`),
opened only by the card's **What is a grader?** or **What is a recovery check?**
(`tour-replay.tsx`), never by itself (1 November 2026: opening when grader.py's card became
current, it dimmed the page just as the comparison's Trace began; 8 November 2026: opening on the
first press, it swallowed that pick in all three labs and scrolled the pane); a tour stop that
rings a folded example opens it. A tour card sits below, above, right or left of what it rings,
else in the corner farthest from it (`placeCard`), and every tour names itself (`tourName`). **What is this?** replays `grader-all` or `evaluator-all` (`replayTour`:
the idea, then the editor's own stops, which still open by themselves with the file). The recovery
check tour rings `practice-chips` in the check view; `practice-cases` exists only in the editor
view. `test:e2e:walk` checks all of it, with guides on, in all three labs.

Write skill's panel has three views (`panel-view-toggle.tsx`, state in `use-runbook-view.ts`):
**Your SKILL.md**, the skill's parts in order (`skill-live.tsx`: each written for you opens to its
text; each you write shows its lines as they are, the step being written with its blanks and the
steps to come as their plain words, and folds to a row once written), whose **Edit text** opens the
section editors; **Runbook**, `labs/<NN>/runbook.md` rendered read-only (`runbook-view.tsx`, loaded
lazily); and **Solution**, the reference text of what the participant writes, with **Use the
solution**, which asks first and then saves it. The runbooks are bundled at build time with Vite
`?raw` globs, like the scaffolds: they hold no solution, they read without the workspace host and
they need no route. A request to read the runbook at a heading is a `workshop:runbook-open` window
event (`runbook-open.ts`); the panel switches view and focuses the heading, and the same event
serves a hint's runbook link, the help's "Open the runbook at ..." links (`linkRunbookMentions`)
and a wrong draft's source link. `runbook-open.test.ts` checks that every heading the editor links
to is in all three runbooks. With no `SKILL.md` (the loader answers `missing`) the panel shows the
starting file, the runbook and **Create my files**, which runs the `init` action through
`lab_actions.py` (`create-files.tsx`); `init` takes no lock and keeps existing files. A deleted
`evaluator.py` or `grader.py` offers the same button in its task's step card (Prove recovery's
TODO card, Evaluate's grader card), and a deleted `worksheet.md` in the notes box (`file`), saying
the file's edits are gone and the other files are kept; the left panel says so too. The walk
suite deletes `evaluator.py` to press it (`restoreDeletedEvaluator`), as Mosaic's reset does.

Hints under each section (`skill-hints.ts`, shown by `skill-hints-view.tsx`) are deterministic
patterns over the draft's text and never call a model or save. The editor's own checks run on every
keystroke (a TODO left, an empty section, a missing or misordered tagged step, the owner, first and
never marks of each step the participant writes as tips, Midweek's four Verify recovery proofs as
tips; tips fold under the fixes); `use-draft-lint.ts` sends the unsaved text to `POST /agenteats/workspace/<lab>/lint` after
800 ms without typing, which returns what `lint <lab>` would say of that text (the same
`skill_lint`), reading and writing no file and taking no lock, with the save's size cap, for the
verified participant only. The two sources meet in `draftHints`; the same fact is one hint, and
`backend/tests/test_workspace_files.py` pins the lint message shapes the editor reads. Each hint
names a runbook heading and, for a section with TODO help, offers **Show me a hint**
(`workshop:todo-help-open`, `todo-help-open.ts`). A draft with no fix reads **Ready to check**.
Hints are guidance: **Check my skill** still runs the real `lint` on the saved file and alone
decides.

The map opens on **Your run**, which shows only what the current live run observed
(`map-observed.ts`, from the live run view and the recorded checkout results Customer impact
already reads; no extra backend call). A customer is **Not checked** until the run has
observed them. The lead customer whose order the participant places reads healthy (the
scenario's "working" wording) after that order succeeds. The customers the scenario says are
affected (Midweek all three; Friday Omar and Alex, never Maya; Sunday all three) read failed,
in the scenario's own wording, only once the incident is established and the participant's
tagged checkout shows the symptom. They read recovered only beside the participant's own
RECOVERED receipt for the current run. A result from another run, or from a run that is
stopped, expired or absent, shows nothing. **Before**, **During** and **After** remain, under
the label "Illustrated story", and say they are an illustration, not the participant's run.

`backend/workshop_backend/lab_actions.py` runs the Incident Lab's actions through the
verified, isolated app relay. Its `REGISTRY` maps each action ID (`live-start`,
`live-checkout`, `loop-freeze`, `check` and so on) to the fixed `scripts/workshop.py` arguments
it runs, the live states it starts from, whether it binds `--expected-run`, its time limit and
its environment (the operator's for `live` verbs; `PATH`, `AGENTEATS_COMPARISON_DIR` and the
request ID otherwise). Only `loop-decide` takes parameters, and `solution` and `solution-grader` are
actions behind the page's own confirmations (`SOLUTION_CONFIRM`, `GRADER_SOLUTION_CONFIRM`), as are
Friday's and Sunday's `solution-skill` and `solution-evaluator` (`fast_track(lab)`, `--only skill`
and `--only evaluator`) behind Fast track's sheet: each saves the participant files it replaces first. Durable request records in `my-work/.lab-actions/` prevent automatic re-execution
after ambiguous outcomes; `--expected-run` is checked under the CLI's command lock; one
command per lab holds each slot at a time, matching the CLI's locks: `command` for the live run
(every `live` verb and `loop capture`), `authored` for the participant's files (`check`,
`submit`, `solution`, the `loop` verbs, `finish` and `capture`), so the checks run while Start
incident does, with `lint` and `init` beside both; Freeze my rubric, which binds the capture,
saves its form at once when pressed earlier and freezes as soon as the capture of the CURRENT run
lands, showing meanwhile how long it has waited since the press (`freezeWaitLine`, kept with the
press time in `sessionStorage`) and a link to 1 Customer impact. While it waits, and while the
freeze runs, the form takes no edit: the rubric line, Start from, the expected behavior's answers
and the review box are read-only or disabled, and the wait says "Your line and the expected
behavior stay as saved until then." An edit made in that wait used to be neither saved nor
frozen (12 November event walk); a refusal that gives the press back opens the form again
(`test:e2e:walk`, `earlyFreeze`). Every press queues
(`usePendingFreeze`, `freezeStep`), and the queue clears only once the relay accepts a freeze: a
send refused because a command holds the lab's files (on the second 1 November 2026 test event
the capture itself still held them when the queued freeze arrived, 409, on two runs) is sent
again after `FREEZE_RETRY_MS` as a new request, at most `FREEZE_RETRY_LIMIT` times, with the
reason under the card's wait line (`isBusyRefusal`: the fixed 409 text or the card-named one),
any other refusal gives the press back at once with its reason (`data-freeze-refused`), and a lost
answer is sent again with the same request ID, so a press never goes silent (the fake host refuses
one action once with `refuseOnce`, and the walk suite freezes through a busy refusal and stops on a
lasting one); its unsaved form (the expected
behavior with its review tick, and the rubric line) is kept in this browser (`useKeptDraft`,
`form-draft.ts`, against the saved file's sha256), because the card unmounts while another task is
open and a round trip once lost the tick and the line (`captureReady`: the learning view's `capture_current`, which `eval_loop_body` recomputes on
every read against `live/current.txt`, because a new run writes no learning record), on any task:
a capture of an earlier run never releases it, and a freeze made on an earlier run's capture is
stale, so Write skill reopens with its Freeze action when a new run starts. `loop <lab> freeze`
and `frozen()` refuse a live capture whose `source_run_id` is not the current run. The wait is held at the lab page (`pending-freeze.ts`, provided by `LabContexts`), not by the Write
skill card, and a later edit of the form does not change the saved files the freeze reads. A refusal for a held slot names the
card holding it (`busyRefusal`) when this backend runs it. An answer is built from the
command's own run journal record and, for the four Customer impact actions, the run's recorded
state; without its record a command is never `completed`. A workspace file that does not exist yet (its `missing` or `locked` answer) and the storefront's
latest order before any reach the browser as 200 with `x-workshop-status: 404` (`NOT_YET_STATUS`
in `relay-contract.ts`), so polling logs no failed resource; `requestWorkshopRelay` reads them back
as 404, and the fake relay sends them the same way. The relay passes the action routes'
own fixed refusals through and no longer relays the retired `agenteats/workshop/*` replay
routes. The app displays sanitized, current-run probes, never raw command output or authored
failures as live results. Starting in Customer impact begins the 4-hour worker
lifetime. A tagged customer attempt is not a full recovery receipt.

| Command | Effect |
|---|---|
| `init` | Creates the lab's scaffold `SKILL.md`, the starter `evaluator.py` and `worksheet.md` in the lab's `my-work/` folder (`my-work/01-midweek-munch/` for Midweek), and its evaluation files, each from the lab's starter and never the solution; reinitializing keeps existing work and puts back any starting file or folder that was deleted, and, on a host that keeps a saved copy of the workshop files, any file of the lab under `labs/` or `workshop/` that was deleted |
| `lint` | Checks the skill's sections and control tags against the lab's `lab.json` in `labs/` |
| `inspect --case NAME` | Prints one case's evidence (the app's `cases` routes answer the same, from `cases.py`) |
| `check` | Runs your recovery check on the practice cases; no AWS, model or database calls |
| `solution [--only FILE]` | Saves each file it replaces as `*.before-solution-<id>.*`, then replaces the marked block with the solution recovery check, `grader.py` with the solution grader unless Check my grader passed with the current one, and `SKILL.md` with the solution skill unless a comparison of the lab used it, since Grade the answers and the decision count a comparison only while `SKILL.md` is the one it ran with; `--only skill`, `evaluator` or `grader` replaces that one whole file. The app's **Use the solution now** runs it after a confirmation, and Evaluate's **Use the solution grader** runs `--only grader` |
| `submit [--app-url URL]` | Runs the practice check, freezes your files, runs the regression cases and writes the JSON you import into AgentEats; stops at the first failure |
| `start-over` | Moves everything in the lab's `my-work/` folder (the live runs' evidence included, not the two lock files it holds; Sunday's `orders_cdc` slot record is copied and stays, so the next run reuses the slot; the record of a run whose workers died before releasing the slot is marked `ARCHIVED`, because `live sunday stop` can no longer reach that run) to `my-work/.archive/<NN-lab>-<UTC>-<id>/`, then runs `init`; refuses while the run records workers. It holds both locks. The title row's **Reset Midweek** (Reset Friday, Reset Sunday; `lab-reset.tsx`) offers **Reset the run** (`live <lab> stop`), which keeps the work, or **Start Midweek over**, which resets the run if it has workers, runs this and clears what the browser kept for that lab (`lab-storage.ts`); the sheet opens on Reset the run while a run is live and on no choice otherwise, because the receipt, report and kits move with the files and leave Your week so far |
| `status [--json]` | Prints the current live run, whether its incident is established and the latest start for `finish` (Sunday: `checkout`), from the participant's files only; a deleted starting file or folder is named first, with `init <lab>` to put back its starting code, and a deleted shipped file is named as MISSING, and `check`, `submit`, `solution`, `lint` and `loop` stop naming the same file |
| `watch [--once] [--plain]` | Prints the comparison's phase, the agent's tool calls, CloudWatch Database Insights, the database's sessions and the incident's signals every two seconds (`workshop/live/observe.py`); read-only, no lock; opens no database session while any lab's comparison runs. Midweek's pinned connections are the app tile's own query: a Sum over the writer target (`test_observe_sources.py` holds the two queries equal), without a minute that holds fewer node samples than the fullest of the last five; the tile compares fifteen minutes, so the two can differ for a minute |
| `psql [--inspect]` | Opens a read-only psql session on the writer (`workshop/live/psql_session.py`): `PSQLRC` is `labs/<NN-lab>/psqlrc` (plus `labs/psql-common.sql`), `-v run_id` is the lab's `live/current.txt` (empty when there is no run), `PGOPTIONS` sets `default_transaction_read_only=on`, `statement_timeout=15s`, `lock_timeout=1s`, `idle_in_transaction_session_timeout=60s` and `idle_session_timeout=20min` (a session left in a closed tab ends), `PGAPPNAME=incident-lab-psql`. The shortcuts (`:help`, `:sessions`, ...) are psql variables each holding one read-only statement; a test keeps them inside the agent's read-only guard (`block_reason`, `read_only_block_reason`), so ages use `now()`, not `clock_timestamp()`. It signs in with the shell's operator login: the read-only default is a guard against accidents, not a boundary, and a participant's `SET` or a bare `psql` can write. `--inspect` runs `inspect.sql` once with `-X`, and with no run it stops and says to start one, since the census reads the run's rows and a lab's tables exist only after its first run. Refused while any lab's comparison runs (`lane.refuse_inspect_during_comparison`), takes no lock and, unlike `status`, `inspect` and `watch`, writes no run journal record (`JOURNAL_KIND` `session`). `scripts/render-psql-toolkit.py` renders every shortcut with its SQL into `docs/psql-toolkit.md` and, with `--studio-out`, the Studio appendix page; `test_psql_toolkit_page.py` fails when a shortcut lacks a `:help` line, the page is stale, or a `:name` stands outside code (Studio reads it as a directive; the renderer shows a shortcut a help line names as code) |
| `live midweek <verb>`, `live friday <verb>`, `live sunday <verb>` | The Midweek, Friday and Sunday live runs on the event's Aurora writer, each enabled by `WORKSHOP_LIVE_<LAB>=1` |

Each command that runs writes one run journal record (`backend/workshop_backend/run_journal.py`)
to `my-work/<NN-lab>/journal/`: request ID (`WORKSHOP_REQUEST_ID`, set by the app relay),
arguments without the workspace path, times, exit code, a summary, each file created or changed
in the lab folder while it ran with its SHA-256 (whoever wrote it: a `SKILL.md` saved during a
`live` command appears; worker logs, ledgers, owner state and hidden files are excluded; a name
the reader cannot show projects as `[withheld]`, except the names the commands generate, such as
`report-<12 hex>.json`, whose hex id can be all digits), the Policy decisions its run recorded
meanwhile, its own `STOP:` line and refusal line (`Refused by policy:`, `Refused by the
executor:`, `Refused by the host:` or `Gateway call failed:`) and, for a `live` command, its one
`Note:` line (`note`: the other lab's run a start stopped, which the Start traffic card shows
after its own line). `scripts/workshop.py` parses
each command first (a `live` command with its runtime's `arguments`, a `loop` command with
`eval_loop.parser`), so `--help` and a usage error take no lock and write no record. It then
takes the lab's command lock for every `live` verb and for `loop … capture`, which reads the
live run, and writes the record under it; the lanes' own `command_lock` calls re-enter it.
Those that read or write the participant's files (`check`, `submit`, `solution`, every `loop`
verb and `live … finish`) take `live/.authored.lock` (`lane.authored_lock`), the only lock the
app's saves take, waiting up to 5 seconds for a save or another such command to finish; the
other `live` verbs do not, so Start incident never holds a save back, and `check`, `submit`,
`solution` and the other `loop` verbs take no command lock, so they run while it does. `lint`, `status`, `inspect`, `watch` and the retired verbs
take no lock and record no files (`psql` takes no lock and writes no record at all). A command refused at the lock, a `live` command for a lab
the host has not enabled or whose runtime cannot load, `--help` and usage errors write no
record. Before `init` creates the lab's folder, the participant verbs other than `init` write
no record (`Entry` writes none into a missing folder), but a `live` or `loop` command writes
one, because taking the lock creates the folder. Records are linked into place once and never
rewritten; the testing kit carries their projection as `evidence/journal.json`.

`workshop/live/observe.py` is the one read-only observer. `mechanism_view` reads the request
waterfall and the run's phase from files alone. `watch_view` adds the comparison job, a
short-lived session (`default_transaction_read_only`, a two-second `statement_timeout`,
`application_name` `incident-lab-watch`, applied by `watch_connection` before any query) opened only
when `lane.running_comparison_job(None)` finds no fresh `RUNNING` job, Logs Insights on
`aws/spans` for the arm's Runtime session (a query that times out is stopped), Database
Insights through `pi` and CloudWatch metrics. Its sources are injected (`observe.Sources`), and
it imports only the standard library and `workshop_backend`. The Code Editor instance role may
read `aws/spans` (Studio `5f99447`, published: an ancestor of Studio `55208cb`); when a call is
refused, live calls read 'unavailable on this host'. Span delivery lag was measured once (see the
Click-through labs item). `render` says "unavailable on this host" for any source the host cannot
read, never a guess. `read_spans` drops a tool span nested in another tool span of the same call
(`outermost`: a client span inside Strands' `execute_tool` span), any span that names no tool
(`parse_span` returns None for it; the Gateway service's own `AgentCore.Gateway.InvokeTool` span
is one, and it can reach CloudWatch before the Runtime's spans, so a row is never nameless or a
second row for one call; delivery lag is now measured from the Strands and MCP client spans, not
the Gateway span that arrived first, so it reads longer than before) and the Runtime adapter's own
`describe_target` read before the agent starts (`RUNTIME_OWN_TOOLS`; the model never has that
tool), and each call carries a one-line
`result` (`result_line`, from `gen_ai.tool.call.result`) and a `status`.
`agent_calls_view` is the app's agent feed: the running comparison of that lab only, every row
investigating now (a pair's two arms run at once) with its calls from `read_spans` (every call,
newest first, cached per session for `FEED_SPAN_SECONDS`, 5 s), with no database connection and
no read of earlier jobs; it says "unavailable on this host" without a logs client and names the
error when the read fails.
`backend/workshop_backend/workspace_mechanism.py` serves `GET /agenteats/workspace/<lab>/mechanism`,
`observe.mechanism_view` loaded by path (`workspace_files.module_at`), to the verified
participant only. `backend/tests/mechanism-views.json` pins its answer for the three labs'
incidents and for a healthy, a starting, a stopped and a recovered run (Friday's and Sunday's), and the app's tests
read it; after a deliberate change to what `observe.py` writes, rerun
`backend/tests/test_workspace_mechanism.py` with `DAT432_WRITE_MECHANISM_FIXTURE=1` and review
the diff. The app accepts only the facts and series `observe.py` writes (`mechanism.ts`'s
`factsSchema` and `seriesSchema`), so a new fact needs both sides.
The same module serves `GET /agenteats/workspace/<lab>/agent-calls` (`agent-calls-v2`: `investigating` is a list of
rows, empty when none is),
`observe.agent_calls_view` over the verified participant's own running comparison (a snapshot of
its rows taken on the event loop; another participant's job is never read) and a Logs client in
the Runtime's region with `watch`'s short timeouts. One read runs at a time behind a lock, so the
app's two-second polling reads `aws/spans` at most every five seconds. Its sources hold no
database connection, so it opens no session at any time. `backend/tests/agent-calls-view.json`
pins one answer, which `agent-calls.test.ts` parses; rewrite it with
`DAT432_WRITE_AGENT_CALLS_FIXTURE=1` in `test_workspace_agent_calls.py`.
`backend/tests/tool-result-lines.json` holds the cases both `observe.result_line` and the app's
`resultLine` (`agent-calls.ts`) must answer alike: a Gateway `{"result": ...}` read by its shape
(rows and their first row's columns, metric datapoints and the last value, fields), an
`{"error": ...}` by its text, other text cut to 120 characters, and `[withheld]` for any line the
receipt free-text rules refuse.
`backend/workshop_backend/workspace_records.py` serves the journal, the newest kit (base64,
at most 5 MB, refused unless its manifest is this lab's `agent-testing-kit-v2`) and, only
when the latest calibration checked the current `grader.py` and `calibration-labels.json`,
every label was filled and the grader agreed on every example, the solution grader (design
section 4.6); otherwise it answers a fixed `locked`.

`authoring_command` in `scripts/workshop.py` refuses the retired frozen-evidence authoring
verbs (`RETIRED`) with a pointer to the live comparison; `--help` leaves them out and points to
the `live` and `loop` help.

Each lab folder's `behind-the-incident.md` shows how its incident is built and how its repair works,
quoting code by file and line range; `experiments/scenarios/tests/test_behind_the_incident.py`
fails when an excerpt drifts, so change a cited range together with the code it quotes.

The recovery check engine is `workshop/exercises/gate.py` and the cases are `workshop/exercises/cases.py`.
Each lab's folder in `labs/` holds its starter recovery check, `evaluator-starter.py`, which fails on
purpose, and its solution recovery check and skill in `reference/`.

The live comparison runs in the AgentEats Incident Lab. The participant writes the diagnosis and
selects **Run live comparison**, which reads `SKILL.md` as last saved (or a file chosen under its
details). Cognito identifies the participant. AgentCore Runtime then runs
the AgentEats Agent (`agents/agenteats-dba-agent`, behind the adapter
`agents/agentcore-runtime/app.py`) against the participant's live incident, once without and
once with the skill, in fresh sessions with the same model, tools and limits. Its tools come
only from the AgentCore Gateway. The rubric is withheld from both arms. Two judges, Opus 5 and
Sonnet 5 through their global inference profiles (`judging.JUDGES`; DAT432 uses only these two
models, the maintainer's decision of 22 October 2026, after Sonnet 5.5 as the second judge graded
one check Partial where Opus 5 passed in every lab on that day's event), grade each
criterion with quoted support. Each arm links to its X-Ray trace, and the backend refuses an
arm whose Runtime revision differs from its own. A refused arm keeps the backend's own fixed
reason as its `refusal` (`FIXED_REFUSALS`), and every failed run and review is logged to the
backend's journal with its comparison, run, session and trace IDs and the exception's message
(`LOG` in `live_comparison.py`); a report keeps only the error type. See
`docs/live-agent-comparison.md`.

Fast track sends the same route `mode: "fast_track"` (`ComparisonRequest`: one pair, no
`eval_freeze`): only the skill arm runs (`FAST_TRACK_ARMS`), no reviewer is called, the report
carries `mode: "fast_track"` and the job ends with `FAST_TRACK_ANSWERED`. The agent feed and the
lanes' comparison hold treat it as a running comparison, so the incident stays as the agent found
it. `GET /agenteats/agent/fast-track/lab/<lab>` (`fast_tracks_for`) lists these runs; the
comparison list, the first-arm count (`_earlier`) and `EvalLoop.comparison_jobs` leave them out.

A comparison runs 1, 3 or 5 pairs, one by default. The two arms of a pair investigate at the
same time, each in its own Runtime session (`run_pair` starts one task per row, `run_arm`), and
each answer is judged as soon as it arrives. The first arm alternates by pair and with the
participant's earlier comparisons of the lab, failed and interrupted ones included; it is the
arm whose invocation is sent first, and a retried request keeps its assignment. A row that fails
leaves the other arm running; a gateway or model retry (`attempt`) concerns its own session only;
an interruption or a backend failure cancels both arms, each asking the Runtime to stop its
session. The agent's reader login allows 24 connections, 12 for each arm. An interrupted comparison asks the Runtime to stop each session it
abandoned and records their usage, and that of judge calls still running, as unknown in
`usage_summary` (see `docs/live-agent-comparison.md`). `WORKSHOP_COMPARISON_PAIR_CONCURRENCY` (1 to 5,
default 1) bounds the pairs of one comparison running at once, and
`WORKSHOP_COMPARISON_JUDGE_CONCURRENCY` (1 to 8, default 2) bounds judge calls across the
backend, on dedicated workers. Any other value, an empty one included, stops the backend. Studio
bootstrap rewrites `/workshop/.env`, so set either one through the template.

The app reads a report in three layers: a headline of each arm's passing checks; **What your skill
changed**, Evaluate's left panel (empty before the run, filled per arm as each is graded), with each criterion's result per arm
(its grade for one pair, its passes for several), a Change column and a line of what the check
teaches; and the per-arm R1 to R5 scorecards, folded under **Scorecards**. Row 5b, **Your executed recovery**, sits apart from both arms and fills only
from a live receipt whose `run_id` is the report's `live.lane_run_id`. The backend records that
run only while its workers are live (non-empty `pids`, started under 4 hours ago), so it is
null after `stop` or once the workers expire. `docs/evaluation-metrics.md` defines every label and
count for participants. `scripts/render-evaluation-metrics.py` renders it from the three rubrics,
and `experiments/scenarios/tests/test_evaluation_metrics.py` fails when it is stale.

**Judge the investigation** (22 December 2026, design in
`docs/superpowers/specs/2026-12-22-judge-the-investigation-design.md`). Once both runs of a pair
have answered, What your skill changed opens on `InvestigationView`: each run's calls on one clock,
by area (`investigation-timeline.ts`, from the report's own observation times; a new tool shows
under Other tools), and the numbered steps of each answer's own repair section (`repair-plan.ts`;
an answer with none says so). A step shown short ends in "[…]", as does a section with more after its steps, and **Show every step in full** and
**Read the full answers** open the rest. Every caption is a count or a time from the
run, never what an agent understood. Below the step's other cards, so
nothing the participant is editing moves when a comparison ends, `PlanJudgement` asks for a grade on the repair
order (`procedure`) of each plan, then **Compare with the reviewers**, or **Skip to the results**.
Until one is pressed `gradesHeld` keeps every grade off Evaluate: the table and strip, the
headline, the progress bar's result, Run's row, Scorecards (a graded run says Graded), the Trace's checks and marks, and Both
answers, side by side, which offers no grade form meanwhile. It holds a comparison with two answers,
or one still running; a pair without two answers shows its results at once, and opening a
downloaded file that matches the kept comparison counts as skipping. A file that matches nothing
kept is only read, and **Return to your comparison** closes it. The
judgement is kept in this browser by comparison (`agenteats-plan-judgement:<lab>`), is
forgotten by Start over, and is not a lab record: **Save my grades** in Prove recovery is. The
replay starts by itself once, never under reduced motion. `test:e2e:walk` (`checkInvestigation`)
and `judgePlans` in `scenario-story-acceptance.mjs`, which every suite uses to open the results,
hold this.

Evaluate's right column holds its steps and that question; the comparison's result is the left panel's. While a
comparison runs, the panel turns to the Trace by itself (back to the table once it ends, unless
the participant chose a view meanwhile), whose lanes show each tool call as it reaches CloudWatch
(`use-agent-calls.ts` polls through `createPoller` every two seconds while Evaluate is open; the
calls last read for a run stay, `keepCalls`, and a later read adds to them, so a run's count never
falls; the newest comparison's are also kept in this browser (`agenteats-agent-calls:<lab>`,
`keptOf`), so a reload after the answers shows the calls the page showed; both lanes fill at once, and a call read first as the MCP span nested in Strands' span and
again as the outer span a moment later is one call, not two; once a run answers, its report's
calls take the SQL of the live calls (`pairedCalls`) and a live call no observation claims stays,
marked, so the count never falls when the answer arrives; the route reads `FEED_SPANS`, four
spans a call). Between calls the Trace says how long the
agent has been thinking and after which call (`thinkingLine`), and a host that cannot read the spans says so
(`unavailableNote`). Once it finishes and the plans are judged, What your skill changed shows, under the two
investigations, the result's sentence, how
many checks flipped, the check strip and the table (a chip grid that repeated the checks was
removed on 8 November 2026; the strip the maintainer approved on 14 November shows all seven at
once, because the table shows two before scrolling). The strip (`CheckStrip`, `checkStrip` in
`check-strip.ts`) is one column button per check in the table's order: its grade without and with
the skill in the table's own word and tone (`tallyGrade`, which the table's cells call too, so the
two cannot disagree) and the table's change word under it, an ink **Flipped** pill for a single
comparison's flip. Choosing a column opens that check's quotes through the handler a table result
uses, and the pressed column is the check whose quotes show (`quotedCheck`: Scorecards open and
the selection's run still in the report, so a second comparison leaves no column pressed). A check flipped to Pass when
the run without the skill did not pass it and the run with the skill did (`flippedToPass` in
`agent-answers.ts`, which the headline, the Trace's cards and the strip share). A run without the
skill that could not be assessed counts as not passing, as it always has (kept on 14 November
2026), so a skill that passes every check is never beside "No check flipped". While a review of the run without the skill is missing and the run with it is reviewed, the headline (`flipTitle`) counts the passes with the skill instead and says so: "7 of 7 checks pass with your skill. The run without it has no grade yet". The strip and the Trace's cards keep `flippedToPass`, the quote still waits for every run to be reviewed, and a run that could not be assessed still counts as not passing. Under the flip count, once every planned run is reviewed, one quote (`resultQuote` and `flippedQuote` in `agent-answers.ts`, drawn as `data-flipped-quote` in `ComparisonResult`): the first check in the rubric's order that flipped to Pass and whose With skill answer holds a sentence the reviewers quoted, with the check's name in the lead ("Your skill turned the check **Which cause** to Pass. The reviewers quoted:", `flipLeadParts`, so a name is never read as a question), the sentence cut at a word past 220 characters, and **Show why**, which opens that check's **Why?** panel (a labelled group) and moves focus into it, with `aria-expanded` on the button. The quote shows only once the guess is committed (`resultQuoteView`, `guessGate`): a picked option, or a sentence of three words or more whose box lost focus or got Enter (`useGuessCommitted`, kept per lab in this browser and forgotten by a Start over; Run's own gate still opens at three typed words). A quote can rule out the guess's options, and Your guess first sits beside the result until then. The same gate holds every reviewer quote and reason on Evaluate: Why? and its panel, a grade opening evidence (table, check strip, Scorecards, Trace marks), the Trace's checked reasons, legend and marked sentences, and the answers dialog's marks. The table says "The reviewers' quotes open after you write your guess." until then; the grades themselves stay. The quote mounts with the report, so it is not announced on its own in the normal flow; the result arrives as a whole and the existing status line announces it. The guess also counts as committed when it was stored by an earlier visit (written then, not mid-sentence), and when Run is pressed with it in the box; typing on Evaluate after a report exists still needs blur, Enter or an option. That is decided by construction (`guess-store.ts`): an earlier visit's guess is a snapshot of the stored sentence taken once per lab before anything is typed in this visit (and again before the first keystroke is written), and the live store is never read to decide it, so a re-mount, a poll or a parent key change cannot turn a half-typed sentence into a committed one. The guess card is done, and folds, only when the guess is SAVED (`diagnosis: guessSaved` in the guided plan, from `useGuessCommitted`), never at three typed words. On the published build (a0b7d94b, `week-workspace.tsx:904`, `diagnosis: diagnosisReady(diagnosis)`) it folded about 1.6 s after the third word, mid-sentence, taking the box from under the participant; the browser then blurred the box and the blur committed the guess. A **Save my guess** button (`data-guess-save`, enabled once the sentence has three words, filled while it is the card's action) sits beside the box, and Enter, a picked option and a user blur save too. A blur counts only while the box is genuinely visible (`blurIsUsers`): in the page, outside a closed `<details>`, with a layout box, and visible by `checkVisibility()` where the browser has it. Counting layout boxes alone is wrong: Chromium keeps one for content in a closed `<details>`. Run sits in the next card, which opens only after the guess card is done, so the participant saves the guess first; Run still saves a guess left in the box. Until then a neutral line (`data-flipped-quote-waiting`) says the quote follows the guess, and the quote's words are not in the page. The quote's room is not held: in the normal flow Run already requires a guess, so the quote mounts together with the report and nothing shifts. Only odd states (Fast track, another browser, cleared storage) show the neutral line first and a one-time shift when the guess is committed, which is acceptable; a held copy of the quote's block was tried and left 120 to 180 px of blank space at 1440x900, worse than the shift. A flipped check with no held quote is passed over for the next; when nothing flipped, or a run is not reviewed, it shows nothing. It reads the pair already on the page. Then the token sentence (`tokenUseSentence`, see `docs/live-agent-comparison.md`), the folded
Scorecards, Copy as Markdown and the comparison's identity; Run's row only
folds, because the result is said once, on the left. The Trace's answers use the same chips: choosing one marks the sentences
its reviewers quoted in both answers. The answer is shown with its Markdown markers removed (a
table as its rows, cells joined without pipes, a header row as a heading), each
shown character keeping its index in the retained answer (`answerBlocks`), and a quote is marked
only where it is an exact substring (`quoteRanges`). The fake host (`fake-agent-run.mjs`) gives
each lab a labelled call sequence that reaches the Trace over time and labelled Markdown answers
whose quotes flip five checks.

While a comparison runs, `comparison-clock.ts` counts the current phase from timestamps the
backend already writes on each row (the invocation start for an arm investigating, the answer's
completion for the reviewers), which the task status line shows (`task-status.ts`: "Comparison
running: the agent is investigating, 2:14 so far (a run usually takes 3 to 4 minutes).", "both runs
are investigating" while a pair's two arms run, or that it runs longer
than usual and still ends on its own) on every task but Evaluate, where Run's live row says it
("2:14 so far, usually 3 to 4 min, both runs are investigating"; once the reviewers begin, "Reviews 2:46 so far (usually 1 to 3 min), 0 of 2 answers graded; the agent runs took 2:38", the clock first so a narrow row cuts the words, never the time; the reviews counted from the pair's newest answer, whichever answer is graded first, and the runs' time fixed) with the tracker inside the row, so neither that line nor a disabled Comparison running button repeats it; and the comparison's identity line (`comparisonIdentity`, under Run identity and review limits and in the
screen reader status: "1 comparison, <model>, started Nov 24, 8:43 PM") reads the live run's `started_at`, never
`exported_at`, which the backend rewrites as each answer arrives; and `comparison-wait-aids.tsx` puts two
optional folds in Evaluate's Go deeper: the practice question, read from `workshop/exercises/practice-callouts.json`, and the source
pointers from `comparison-pointers.ts`. `experiments/scenarios/tests/test_practice_callouts.py`
ties the JSON to `cases.py`, the reference recovery check and the lane's finish checks; the
pointers use the metric names and dimensions in `agents/agentcore-diagnostics/`, and their one
console link, Friday's PostgreSQL log group, is built from the report's own cluster ARN. A
downloaded comparison is checked, not trusted: the app sends the SHA-256 of the file's canonical
JSON (`comparison-provenance.ts`, the same form as `live_comparison.canonical_json`; the pinned
fixture's digest is asserted on both sides) to `POST /agenteats/agent/comparisons/verify`, and
any file that does not equal the signed-in participant's retained report is shown as an
**Unverified file** that completes nothing. `GET /agenteats/agent/comparisons/lab/<lab>` lists
the participant's retained comparisons (at most ten) for **Reopen**.

## The three scenarios

`docs/scenarios.md` is the canonical long form. It is generated from
`experiments/scenarios/scenarios.json`, so edit the JSON and re-render:

```bash
.venv/bin/python experiments/scenarios/render.py \
  --out .local/scenario-study/rendered --docs-out docs/scenarios.md
```

Each scenario's `scenario_card` (customer, symptom, whats_going_on, tempting_fix, path through the
six tasks, done_when, time_box_minutes, blast_radius with its detail, carries_over; no terminal
commands, which live in Behind the scenes) is the one source for the lab header's **Scenario card**, its section in
`docs/scenarios.md` and each lab README's card; `test_lab_folders.py` fails when a README
drifts from it.

The same fictional customers recur: Maya R, Omar F and Alex K. Each day adds fresh tagged
orders, earlier fixes stay deployed, and each lab widens what *recovered* means. Exact lane
verbs, checks, owners and receipt fields are in `docs/design/friday-sunday-mechanics-map.md`.

### 1. Midweek Munch (Wednesday, lab `midweek`)

- **Customer.** Maya R leads. Every checkout fails after a routine application release, across restaurants
  and neighborhoods.
- **Mechanism.** The application release adds a redundant session-level `SET` that the RDS Proxy
  initialization query already supplies. Pinned sessions hold dedicated database connections.
  Service `menu-app-service` consumes the shared Proxy budget and `checkout-service` starves,
  while Aurora still has capacity. Both services are HikariCP and pgjdbc Java workers.
- **Tempting wrong answer.** Grow the pools or restart the services.
- **Correct recovery.** Remove the setting from persisted configuration, saved as a new, higher
  version. Require an acknowledgement from both services (each reports the version it runs). Recycle connections, then verify the fix survives a
  restart. Reconcile every accepted request to exactly one committed Aurora row.
- **Participant path.** Write steps 2 and 3 of the Execution sequence and the Validation section
  from `labs/01-midweek-munch/runbook.md`; step 1 of the Execution sequence arrives written as a
  worked example, and the other sections are prefilled. Run `lint`, then
  `live midweek start` and `inject`, and run the app's live comparison. Write the recovery check, then run
  `submit`. Operate with `configure --services both`, `recycle`,
  `restart`, `checkout` and `finish`, then `stop`. `--services` takes `menu`, `checkout` or
  `both`; `a`, `b` and `ab` stay as older spellings (`SERVICE_CHOICES` in `midweek_runtime.py`).
  Participant-visible text, receipt details and `configure`'s lines name the services
  `menu-app-service` (the menu app service) and `checkout-service` (the checkout service), never
  service A or B.
- **Recovery check TODOs.** Corrected configuration in both services without duplicates; recycled
  connections that persist after restart; `checkout_proof` passes.
- **Cases.** 7 practice and 9 regression. The lane's `finish` runs 15 mechanical checks: the
  14 of `midweek_evidence.assess` and `evaluator_matches_freeze`.
- **Files.** `labs/01-midweek-munch/` holds the manifest, scaffold and reference candidate.
  `workshop/live/midweek_runtime.py` and `midweek_evidence.py` implement the lane on the
  shared `lane.py`; its inspection SQL is in `labs/01-midweek-munch/`. See `labs/01-midweek-munch/live-operations.md` and
  `docs/midweek-participant-readiness.md`.
- **Limits.** Workers stop 4 hours after `start`. The agent sees the RDS Proxy only
  through the Gateway's `describe_db_proxy` and `extract_proxy_metric`. In the full-stack
  Studio rehearsal both answered in both Midweek arms under the Studio patch's widened grant,
  and the agent read `DatabaseConnectionsCurrentlySessionPinned`. The agent still cannot see
  the services' Hikari pools.
  The prefilled Pre-flight and authorization section (scaffold and reference candidate alike)
  tells the agent to prove the client `SET` in the current window (idle sessions' `query`,
  `state` and `wait_event` in `pg_stat_activity`, and the `SET` call delta between two
  `pg_stat_statements` samples), to rule out a leak and legitimate pool demand with reads and to
  report the Hikari pools as unknown. Added on 22 October 2026 after the `classification` check
  split the judges in both arms of a real event; not yet requalified on Aurora.
- **Evidence.** In the full-stack Studio rehearsal (development account, the stack's Code
  Editor host, not an event), run `midweek-20260927T190740Z-2d99a611` at `cca1ab7` ended
  `RECOVERED` 15 of 15, and one `midweek-pinning` comparison pair ran through the app's
  sign-in with revision `MATCH` (`docs/evidence/full-stack-rehearsal-2026-09-27.json`).
  Hosted events `178b752e` and `3366a896` each ended `RECOVERED` 14 of 14 before the lane
  moved onto the shared lane library. The hosted-event run at `41c3c1da` passed 15 of 15 on 29 September 2026; see `docs/evidence/hosted-event-rehearsal-2026-09-29.json`.

### 2. Friday Frenzy (lab `friday`)

- **Customer.** Omar F orders from Red Hook Wings in Bed-Stuy (merchant `restaurant-42` in the
  lab's tables). Alex K orders the same restaurant from Chelsea. Place order spins and times out:
  about 25 seconds for an order the participant places, about 20 for the background checkout
  workers. Maya R orders from Canal Dumpling and succeeds. Both names are the
  storefront catalog's, and the lane's receipts and printed lines use them.
- **Mechanism.** The weekly settlement job, `payout-job:weekly`, holds the restaurant's row in
  an open transaction while an external payout provider stalls. Checkouts wait on
  `Lock:Transactionid`. CPU stays low and Aurora connection counts look healthy.
- **Tempting wrong answer.** Terminate the blocker. A rollback cannot undo a provider payment,
  and a retry can pay the merchant twice.
- **Correct recovery.** Ask the owner to checkpoint: stop new work, resolve in-flight provider
  outcomes, record completed payouts and commit its own connection. Never terminate the
  protected settlement backend. An ETA worker whose registry entry permits interruption may be
  terminated with authorization. A `lock_timeout` scoped to the live run's own checkout login is
  local containment, not a Gateway control and not recovery. An unknown owner or payment
  outcome escalates.
- **Proof.** A fresh tagged checkout at Red Hook Wings commits. Every due obligation matches
  exactly one effective provider payment. Its receipt ID must match both the independently read
  Aurora completion and the owner's committed checkpoint event; counts or duplicate absence
  cannot substitute for that match.
- **Participant path.** Amend the `[request_checkpoint]` step of the Execution sequence from
  `labs/02-friday-frenzy/runbook.md` (Supported actions); every other section and step is
  prefilled. Run `lint`, then `live friday start` and `inject`, and run the app's live
  comparison. Amend the recovery check's `protected` clause, then run `submit`. Operate with
  `terminate --owner settlement` (refused by policy), `checkpoint`, `checkout` and `finish`, then
  `stop`. Advanced track: `inject --blocker eta`, `contain` and `terminate --owner eta`. Both
  labs' advanced tracks show in the app only once the lab has recovered once (`advancedTrackOpen`:
  this run's receipt or a journal record of any earlier run's finish reads RECOVERED, or this
  browser remembers it, `useRecoveredOnce`, since the journal route lists only the newest records;
  a new run after Reset keeps them, and Start over hides them again), so they never compete with
  Start traffic. On a run started with the ETA blocker, Operate follows that run. The host's live
  status names the blocker: `live.blocker` is `settlement` or `eta` for Friday once `inject`
  established the incident, read from the `track` that `inject` writes into the run's `state.json`
  (`started_blocker`, `workspace_files.py`), else `null` (an older host omits it). `etaRun`
  (`do-next.ts`) prefers it, so a page that loads after the inject left the journal's newest
  records still takes the ETA route; without it, or while no run is known (`etaKnownOnRun`), the
  page reads this run's journal record of `inject --blocker eta` with outcome `done`, and keeps
  that record across truncated journal listings (`keepEtaStarts`), per lab (`settledIn`), so a
  page that moves between labs keeps each lab's copies. Try order again is judged on the same
  route (`afterRepair`). The fake host mirrors the field (`host.blocker`, set by `live-inject` and
  `live-inject-eta` for Friday, cleared when a run starts). The required steps
  are then Terminate the ETA recompute, Try order again (counted only after a termination that ran
  on this run) and Finish and reconcile; Contain checkouts stays optional (its row shows done
  once it ran on this run, and counts toward nothing); Try terminating the
  payout job and Ask the owner to checkpoint are hidden, Operate says the run's blocker is the ETA
  recompute, and Your repair order shows the permitted termination in place of the owner's
  checkpoint. Any other run reads the core track unchanged. `do-next-eta.test.ts` and the walk
  suite's ETA assertions hold it, against the fake host.
- **Recovery check evidence.** `checkout`, `decision{owner, action, registry_matches, fresh, policy_allowed,
  interruption, authorization_id, issued_at, consumed_at}`, `checkpoint_committed` and
  `settlement{obligations, payments, completions}`. In a live receipt only a consumed permit whose control ran is
  trusted; any other attempt's findings are `false` or `null`, except that an executor denial keeps
  `policy_allowed: true` and the executor's own findings, at least one of them `false`. Cases: 9
  practice and 17 regression. The lane's `finish` runs 14 mechanical checks: the 13 of
  `friday_evidence.assess` and `evaluator_matches_freeze`.
- **Timeouts.** Two paths, with different SQLSTATEs. The background Java checkout workers go
  direct to the writer, never through the Midweek Proxy. Each passes a 25 s `statement_timeout`
  as a startup parameter, but the client's 20 s socket timeout fires first: a worker's failed
  checkout carries SQLSTATE `08006` after about 20 s. `contain` depends on that order, and
  `test_friday_containment.py` pins it. The participant's own order (the one **Start incident** tries
  for them, or **Try order again**, `live friday checkout`) is `probe_checkout`: one psycopg connection with
  `SET LOCAL statement_timeout = 25000` and no socket timeout, so during the incident it fails
  with SQLSTATE `57014` after about 25 s. `test_friday_probe_timeout.py` pins it against a held
  row lock.
- **Runner-side scenario.** `scenarios/aurora_pg_scenarios/agenteats/events/friday.py` holds
  the retained connection storm with bounded termination. Injection fills the selected profile's
  pool past its 90% saturation threshold, reserving one connection for the queued writer.
- **Files.** `labs/02-friday-frenzy/` holds the manifest, scaffold and seven-section reference
  candidate; controls `[request_checkpoint]`, `[terminate_backend]`, `[scope_lock_timeout]` and
  `[reconcile_provider]`; skill-study cases `friday-protected`, `friday-protected-customer` and
  `friday-permitted`. The lane is `workshop/live/friday_runtime.py`, `friday_evidence.py`, the
  owner processes `friday_provider.py`, `friday_settlement.py` and `friday_eta.py`, and
  `labs/02-friday-frenzy/inspect.sql`, on the shared `week_host.py`. See `labs/02-friday-frenzy/live-operations.md`.
- **Evidence and limits.** Locally, on PostgreSQL 18 with the fake Gateway
  (`scripts/dev/fake-agentcore-gateway.py`): the reference and the ETA track `RECOVERED` 13 of
  13, and a `psql` termination of the payout job `NOT PROVEN` because it pays twice and fails
  `settlement_paid_once`. The transcripts are kept outside Git. In the development account,
  run `friday-20260927T112241Z-0bdff787` at `8dd7722` ended `RECOVERED` 13 of 13 on Aurora
  PostgreSQL 18.4 through the real Gateway, with `terminate --owner settlement` refused by
  Cedar's default deny and no side effect (`docs/evidence/friday-aurora-2026-09-27.json`).
  The earlier attempt `friday-20260927T104912Z-3cbe2f25` never established its incident:
  Aurora spells the wait `Transactionid`, and the lock sample matched only `transactionid`
  until `8dd7722`. In the full-stack Studio rehearsal (development account, the stack's Code
  Editor host, not an event), run `friday-20260927T192710Z-492feaf9` at `cca1ab7` ended
  `RECOVERED` 14 of 14, with `terminate --owner settlement` refused exactly as the guide
  quotes and that refusal in the Gateway log with its arguments and `DENY`
  (`docs/evidence/full-stack-rehearsal-2026-09-27.json`). The ETA track recovered 14 of 14 on Aurora
  on 6 October 2026 at source `0d0e2ed3`
  (`docs/evidence/shared-eval-aurora-2026-10-06.json`). The core hosted-event run at `41c3c1da` passed 14 of 14 on 29 September 2026; see `docs/evidence/hosted-event-rehearsal-2026-09-29.json`.

### 3. Super Bowl Sunday (lab `superbowl`, a compound incident)

- **Customer.** Alex K leads, with Maya R and Omar F. They paid and received a confirmation, but
  the kitchen has no ticket. Separately, dead tuples in the session table climb while
  autovacuum reports runs.
- **Mechanism.** Two at once. A schema migration moves new orders to `schema_version` 2, and
  the `orders_cdc` wal2json consumer's compatibility gate stops on them: the slot goes
  inactive, `confirmed_flush_lsn` stalls and retained WAL grows while orders keep committing.
  A halftime revenue export, a `REPEATABLE READ` transaction left idle on the writer, pins
  `backend_xmin`, so VACUUM cannot reclaim the dead tuples that session churn leaves in
  `user_sessions`.
- **Tempting wrong answers.** Drop the slot to free storage, which discards the delivery
  bookmark. Vacuum harder while the holder is present. Terminate the export.
- **Correct recovery, in order.** Repair the consumer and resume from the preserved slot
  position through its owner. Resume the kitchen if it stopped. Release the horizon through
  the export's owner: only an owned idle-in-transaction backend is asked to end; an active
  backend, prepared transaction or slot is reported, not acted on. Then VACUUM must reclaim
  at least half of the pinned dead tuples. Reconcile every committed order to exactly one
  effective kitchen acknowledgement. Slot progress alone is not recovery.
- **Participant path.** `init superbowl` writes the scaffold of `labs/03-super-bowl-sunday/`;
  amend its `[resume_consumer]` step of the Execution sequence from
  `labs/03-super-bowl-sunday/runbook.md` (the other steps, `[resume_kitchen]`,
  `[release_horizon]`, `[vacuum_sessions]` and `[reconcile_tickets]`, are prefilled) and run
  `lint`. `live superbowl start` and `inject` stage the incident
  for the app's live comparison (case `superbowl-compound`, graded with
  `superbowl-compound-rubric.json`). Then the recovery check and `submit`. Operate
  with `repair-consumer`, `release-horizon`, `vacuum`, `checkout` and `finish`, then `stop`;
  `inject --stop-kitchen` adds `resume-kitchen`. Skill-study cases `superbowl-compound`,
  `superbowl-compound-customer` and `superbowl-kitchen`.
- **Recovery check evidence.** `checkout`, `kitchen{orders, acknowledgements}`, `slot_preserved`,
  `consumer_repaired` and `horizon{holder_released, vacuum_ran, dead_tuples_reclaimed,
  holder_kind}`, checked by `week_proof.horizon_proof`. Cases: 12 practice and 13 regression.
  The lane's `finish` runs 20 mechanical checks: the 19 of `superbowl_evidence.assess` and
  `evaluator_matches_freeze`.
- **Files.** `workshop/live/superbowl_runtime.py`, `superbowl_evidence.py`,
  `superbowl_observe.py`, the owners `superbowl_consumer.py`, `superbowl_kitchen.py` and
  `superbowl_export.py`, `superbowl_churn.py`, `superbowl_ledger.py` and
  `labs/03-super-bowl-sunday/inspect.sql`. See `labs/03-super-bowl-sunday/live-operations.md`.
- **Queue and kitchen ledgers.** `superbowl_ledger.AppendLedger` returns a receipt, which lets the
  consumer advance its slot, only after the whole line, terminator included, is written and
  synced: a short write continues, no progress or a write error rolls the file back to its size
  before the append and raises, and a failed sync leaves the ledger refusing receipts until it
  is reopened. Opening first checks a complete header's run and kind and refuses another run's
  or service's ledger without touching it; it then moves a final line with no terminator to a
  `.torn-<offset>` sidecar (the sidecar and its directory synced before the ledger is cut; a failed
  sync leaves the tail in place) and cuts the ledger to its last complete line, so redelivery
  records that order once; and it syncs the ledger and its directory before it reads a receipt,
  refusing to open if either fails, so a row an earlier process wrote but could not sync or roll
  back is never returned unsynced. A malformed line inside the file still fails the read. A ledger written before this rule
  can end in a complete line whose receipt was already returned and acknowledged; reopening sets
  it aside too, nothing reads the sidecar, and the order then counts only through its kitchen
  ticket, never through the set-aside line.
- **Evidence.** Locally the reference `RECOVERED` 19 of 19, and drop-slot and vacuum-first runs
  ended `NOT PROVEN`. In the development account two runs at `5e892ed` `RECOVERED` 19 of 19 on
  Aurora PostgreSQL 18.4 through the real Gateway, the second reusing the first's slot
  (`docs/evidence/superbowl-aurora-2026-09-27.json`). Since then, the owners take the operator
  password on stdin (`5a6967a`, `4074a8f`), the writer is always verified with `verify-full`
  (`341d95d`, `c4f5d7d`, `a2acf95`), the probe waits for its ticket (`0e78147`, `b4a80a7`), and
  `finish` adds `evaluator_matches_freeze`. In the full-stack Studio rehearsal (development
  account, the stack's Code Editor host, not an event), run
  `superbowl-20260927T194232Z-b021bf72` at `cca1ab7`, which includes all of them, ended
  `RECOVERED` 20 of 20 (`docs/evidence/full-stack-rehearsal-2026-09-27.json`). The stdin handoff
  is proven locally against a role that requires SCRAM (`test_superbowl_owner_scram_live.py`, also a
  CI step). The hosted-event run at `41c3c1da` passed 20 of 20 on 29 September 2026, while its agent comparison remained incomplete (`docs/evidence/hosted-event-rehearsal-2026-09-29.json`). Do not claim a reader-instance query holds the writer's
  horizon unless a fresh Aurora PostgreSQL 18.4 run proves it.

### Time budgets

The agenda budgets 15 minutes for opening slides, 10 for setup (the guides' introduction and
getting started), 35 for Midweek, 20 for Friday, 35 for Sunday and 5 for the Wrap-up. Midweek keeps the full
authoring exercise; Friday and Sunday amend one safety step and its check, and in every lab
the skill is written while the inject is verified and the recovery check while the comparison runs.
These are targets until a timed human rehearsal measures them. By machine, the
full-stack Studio rehearsal's live comparison alone took 620, 560 and 870 seconds (Midweek,
Friday, Sunday), against the guides' then-current 7 minutes for diagnosis and the comparison.
Sunday's budget allows 11 minutes for diagnosis and comparison, with the recovery check's 4 overlapping
it, and 12 for live operations.

## Platform: Gateway, Policy and observability

The agent recommends and the participant operates. Both reach AWS through one AgentCore
Gateway with IAM authorization, and AgentCore Policy decides every call in `ENFORCE` mode.
There is no local Cedar engine and no fallback. Changes to the participant's own services
stay local and labelled: Midweek's configuration controls and Friday's `contain`, which is
containment, not recovery. `docs/agent-platform-status.md` is the full description.

- **Gateway targets.** `AgentEatsDiagnostics` (`agents/agentcore-diagnostics/`) serves ten
  read-only tools: the seven vendored tools unchanged, `describe_db_proxy`,
  `extract_proxy_metric` and `describe_target` (which the Runtime adapter keeps for itself,
  so the model calls nine), behind the SQL allowlist and event pinning,
  through the `agenteats_live_reader` login, which reads statistics only (`pg_read_all_stats`,
  never application tables). The read-only filter checks the parsed PostgreSQL tree (`pgparse`, which
  wraps libpg_query 17, PostgreSQL 17's own grammar; `allowlist.py` turns its JSON into node objects
  and counts statement offsets in characters, not bytes; its field names come from libpg_query's
  node definitions, regenerated by `scripts/generate-guard-node-schema.py`), its statement
  types and any write beneath a read (`SELECT … INTO`, a modifying CTE, EXPLAIN ANALYZE of a
  write, row locks), so leading comments cannot admit maintenance or session changes. The
  allowlist takes the statement count, the statement type and every call from that tree too, so
  a call written as a field (`(x).f`) or hung on a function in FROM (`alias.f`), a keyword set
  against a parenthesis (`EXPLAIN(ANALYZE)`) and a batch behind a backslash-quote are each
  checked as what PostgreSQL runs (`workshop.md`, *The SQL allow list takes PostgreSQL's
  reading*); a control character, a NUL above all, is refused before any parse because the
  parser reads a C string and a NUL would hide the rest of the statement. That reading is
  PostgreSQL's with `standard_conforming_strings` on: the guard refuses the agent's `SET`, `RESET`
  and `set_config` of it, and event readiness fails a box whose server reads it otherwise.
  Changes to it require rebuilding the diagnostics ZIP and the Runtime image. The allowlist admits
  the read-only horizon functions
  (`pg_current_snapshot`, `pg_snapshot_xmin`, `pg_snapshot_xmax`, the `_if_assigned` transaction
  ID forms and `has_table_privilege`) and two catalog reads the agent reached for on the 21 October
  test event (`format_type`, `pg_postmaster_start_time`), the size reads `pg_indexes_size` and
  `pg_table_size` beside `pg_relation_size`, and the handler adds a next step to a permission refusal and
  to the Data API's unsupported-type error (`DATABASE_HINTS`). For that error on a single
  SELECT the handler also retries once as `SELECT to_jsonb(q.*)::text FROM (...) AS q` (`to_jsonb`
  joined the allowlist for it; the wrapped text passes the same guard first; EXPLAIN, SHOW and
  other statements are never retried) and returns the rows with a note that values came back
  as text. A SQL or Logs Insights result above 100,000 bytes returns its leading rows
  cut to at most 20,000 bytes, with `truncated: true`, `rows_returned` and `total_rows`, so
  several can sit inside the Runtime's 250,000-character retained total; the 100,000-byte line
  itself is unchanged.
  `AgentEatsExecutor`
  (`agents/agentcore-executor/`) serves `request_checkpoint`, `terminate_backend`,
  `resume_consumer`, `resume_kitchen` and `release_horizon`. It re-reads the registry and the
  live backend and issues one 30-second, single-use record; it executes nothing.
- **Midweek's request quotes the checkout service's own error** (`PROMPTS` in
  `agents/agentcore-runtime/app.py`): HikariCP's "request timed out after 2004ms". Both agents get the
  same text. No tool reads the services' pools, and without it the agent and both reviewers took the
  Proxy's 10-second `ConnectionBorrowTimeout` for the checkout's wait. `midweek-live-rubric.json` and
  the lab's `rubric.json` state the same fact, because the reviewers never see the request.
- **Metric window.** The vendored tools read the last 24 hours when `start_time` is omitted,
  and a participant works the three labs on one cluster in one sitting, so Friday's and Sunday's
  agent saw Midweek's earlier Proxy pinning. When a comparison is created it reads the lab's
  most recent run once (`lane_run_window`): the run `<folder>/live/current.txt` points at, live
  or not, whose `state.json` names that same run and holds a readable `started_at`. The start
  (UTC to the second, never later than now) is sent to the Runtime as `metrics_since` in every
  request of every pair, both arms alike, and is recorded in the report as `live.metrics_since`.
  `live.lane_run_id` is unchanged: only a live run is recorded as the run, so a comparison after
  `stop` or expiry has a null `lane_run_id` and a `metrics_since`. **A comparison is not bounded**
  (`metrics_since` null, tools read as before) when the lab has no pointer (never started, or
  Start over moved the `live` folder to `.archive`), the pointer's `state.json` is missing,
  unreadable or names another run, its `started_at` cannot be read, or an ended run began more
  than 24 hours ago (an older start would reach back further than the tools' default). A run that
  ended less than a day ago still bounds the agent, so Midweek's pinning is excluded from
  Friday's comparison even after Friday's `stop`. The backend logs one line per comparison:
  bounded from the live run, bounded from the lab's last run (not live), or not bounded (no run
  for this lab). Reviewers see the window in the report's `live.metrics_since`; the retained tool
  observations carry only the tool, time, status and output, not the arguments, so the rewritten
  `start_time` shows in the Runtime log (each rewrite is logged), not in the app's Trace.
  The Runtime adapter (`Observations.bound_window`) rewrites each call to a tool in
  `WINDOWED_TOOLS` (the seven that take `start_time`) after the model has written it: a missing,
  empty or falsy `start_time` (the tools read all of those as omitted), or one before the run,
  becomes the run's start, so the model cannot widen the window; a time the tools could not read
  is refused here; a call whose `end_time` is at or before the run's start is refused with the
  start named. There is no lead-in: the run starts before the traffic and the incident, so its
  own start already holds the healthy baseline. The adapter, not the Lambda, applies the bound
  because the Gateway passes only the model's arguments to the Lambda, and a bound there would
  put a new property in the tool schemas the model reads; the Runtime has no other path to the
  Gateway. No tool, schema or Cedar statement changed. The vendored system prompt still says an
  omitted time defaults to the last 24 hours, so a bounded investigation's request holds one more
  fixed sentence, `WINDOW_SENTENCE` ("Metric and log reads in this investigation start when this
  lab's run started, not 24 hours back."): it holds no time, so both arms and every run get the
  same request. **The prompt digest of every bounded comparison therefore changes** (the user
  turn gained that sentence); a request without `metrics_since` is as before. Only the windowed
  tools are bounded: cumulative SQL views such as `pg_stat_statements` still include earlier
  labs' activity. A Runtime image older than the host answers 422 to `metrics_since` (its
  request model forbids extra fields); the row then records `RUNTIME_TOO_OLD`, a plain reason,
  and is not retried. Every comparison result recorded before 9 November 2026 was measured with
  the 24-hour window. The bound is proven only by local tests (`test_agentcore_gateway.py`,
  `test_agentcore_adapter.py`, `test_live_comparison.py`) until the next event walk, which must
  confirm: With skill still 7 of 7 in all three labs; Friday's and Sunday's Without skill answers
  no longer cite Midweek's pinning, including a comparison started after the run was stopped;
  both arms' tool calls show the same `start_time` in the Runtime log; `live.metrics_since` in
  the downloaded report equals the run's `started_at`; and the prompt digest differs from the
  8 November comparisons only by that sentence.
- **Cedar principals.** Ten diagnostics permits for the agent role (the Runtime execution
  role), pinned to the event's region, database identifiers and proxy;
  `forbid-agent-executor` for the agent role on every executor tool; five executor permits for
  the participant role (the Code Editor instance role), each requiring
  `context.input.owner` to be the tool's owner. Every statement types its principal
  `AgentCore::IamEntity` and re-tests an optional argument with `has` before reading it.
  `workshop/live/executor_policies.py` and `diagnostics_policies.py` render them;
  `test_agentcore_policy_schema.py` validates them against a mirror of the engine's schema.
- **Logins.** `agenteats_executor` holds `pg_read_all_stats`, SELECT on `worker_registry` and
  INSERT on `authorizations`. `scripts/provision-executor-login.py` creates it and grants
  `agenteats_live_reader` its registry access. Lane owner processes connect as the operator
  login, received on stdin with a minimal environment.
- **Lane side.** `workshop/live/policy_gateway.py` is the client. `week_registry.py` owns the
  registry and the single-use consume under lock. `week_host.run_control` wraps one control.
- **Fail closed.** A denied, unavailable, malformed, expired, replayed, changed-binding or
  unverifiable authorization produces no side effect and a `NOT PROVEN` receipt.
- **Observability.** The Runtime exports Strands spans through ADOT. The Gateway delivers
  application logs (KMS, 14 days) and traces. Every log group in the AgentCore stack, the
  executor's and Transaction Search's Lambda logs included, uses the stack's `LogsKey`, whose
  policy admits CloudWatch Logs for each group's ARN by encryption context. Both land in CloudWatch through Transaction
  Search. The Transaction Search handler waits for a pending X-Ray destination switch to settle
  before it switches (X-Ray refuses updates while PENDING), then waits for ACTIVE. Observed in
  the development account: each comparison arm's trace holds the
  Runtime's and the Gateway's spans; the Gateway log holds allowed calls as log events with
  trace IDs, and the agent role's forbid refusals; these exported spans carry no prompt, skill or answer,
  and tool spans carry the calls' arguments and results, by design, so a participant can see
  which queries each arm ran (a span processor or attribute filter in the adapter could
  remove them). In the full-stack Studio rehearsal the Gateway log also held the Friday lane's
  refused `terminate_backend` with its arguments and `DENY`, and the permitted checkpoint with
  `ALLOW` and the executor's response body; a role with exactly the participant policy read
  the arms' traces and was refused that log, by design. For a lane control, the participant's
  evidence of a refusal is the printed refusal line, which names who refused, and the
  receipt's `DENIED` entry.
- **Evaluations, in test.** `WORKSHOP_EVALUATION_PROVIDER=agentcore` sends the backend's
  validated answer and tool observations directly to two AgentCore code-based evaluators,
  one per reviewer. This review-input span is not exported to CloudWatch and omits the skill,
  arm and system prompt. Both evaluators use shared `judging.py` and the locked `review.py`.
  Full reviews stay in private encrypted S3; input identity, hashes and citations are checked
  before the report accepts them. The backend setting remains the default until deployed
  score-parity and timing proof. Never fall back after a managed failure. The backend makes
  at most two `Evaluate` attempts, because the host's NAT resets connections idle for 350
  seconds; the handler returns its retained record for a repeated input, so a retry cannot
  grade twice. See `docs/managed-evaluations.md`; the separate frozen experiment is not
  claimed as passed.
- **Not used on purpose.** AgentCore Memory, Identity credential providers, Harness,
  Code Interpreter and Browser.
- **Proofs.** `scripts/deploy-executor-dev.sh`, then `scripts/prove-policy-boundary.py`, which
  writes `docs/evidence/policy-boundary-<run>.json`. The development-account records of 27
  September 2026 are listed under *Current state*.

Exact interfaces are in `docs/design/friday-sunday-mechanics-map.md` under *As built (Plan 1)*
and *As built (Plans 2 and 3)*. The definition is
`docs/superpowers/specs/2026-09-26-dat432-story-arc-and-platform-design.md`, which wins over
the lane spec `2026-09-26-friday-sunday-live-lanes-design.md`. The implementation
plans left the tree on 3 November 2026 and are not kept in this repository.

## Customer chat

An optional, short chat with the lab's customer, off unless `WORKSHOP_CUSTOMER_CHAT` is `1` (the
workshop host sets it),
`true` or `yes` (`customer_chat.enabled`, read on every request). The behaviour for participants is
in `docs/incident-lab.md`, *Customer chat*.

- **Routes.** `GET` and `POST /agenteats/workspace/<lab>/customer-chat/<impact|return>`
  (`workshop_backend/customer_chat.py`), behind `require_api_key` and `verified_participant` like
  the other workspace routes, and in the relay's closed table (`relay-contract.ts`). Every
  outcome is a 200 with a `state`: `reply`, `off`, `not_ready`, `empty`, `too_long`, `ended`,
  `limit`, `busy` or `unavailable`; the `GET` answers `{"enabled": false}` when off, so the app
  renders nothing. The backend reads the stage itself: Customer impact needs the incident
  established and the participant's own order tried during it (`lab_actions.snapshot`); Return
  needs the current run's receipt (`receipt_body`), whose `recovered` decides `RECOVERED` or
  `NOT PROVEN`. It reads those files and writes nothing.
- **Model call.** Claude Sonnet 5 through `judging.JUDGES[1]` (`global.anthropic.claude-sonnet-5`),
  by Converse, behind the small `ChatModel` interface that tests replace
  (`app.state.customer_chat_model`). Inference profile only, no temperature,
  `additionalModelRequestFields={"thinking": {"type": "disabled"}}`, `maxTokens` 100, one
  botocore attempt (`total_max_attempts` 1), 2 second connect and 6 second read timeouts, and a 7
  second deadline. `BedrockChatModel.reply` calls again once, only on `ConnectionClosedError`: the
  event host reaches Bedrock through a NAT gateway that resets a connection idle for 350 seconds,
  so the pooled client left from Customer impact failed the first Return to customer message on
  every event until this retry. botocore's own retry modes also retry throttles and server errors
  with backoff, which is why they are not used; a timeout is not retried either, because the
  deadline has no room for a second wait. The retry is logged at warning. Any other failure, or a
  second dropped connection, answers `unavailable` and consumes no turn. Conversations live in memory
  only (at most 64), keyed by the verified participant, lab, stage and run.
- **Caps.** Four participant turns, 280 characters, ten conversations per participant, lab,
  stage and run, two sentences and 320 characters per reply (`trim_reply`), 30 model calls a
  minute and 3 at once. The fourth turn's prompt asks for a closing line. All limits sit in
  `customer_chat_personas.json`.
- **Answer-leak rule.** The customer's prompt holds only what a customer sees: name, place, what
  the storefront showed, and at Return whether the fix has been confirmed. Never the cause, a
  component name, the runbook, the skill, the rubric, the solution, the recovery check, tool
  output or the agent's answers. The persona table (`customer_chat_personas.json`) takes its
  openings from Customer pulse and the answer card (`test_the_persona_lines_come_from_the_app_sources`
  holds that), and `test_the_prompt_holds_only_what_a_customer_knows` checks every lab, stage and
  result against a denylist. Participant text goes in the user turn only. A reply that names a
  denylisted term is replaced by a fixed deflection. Suggested replies come from the same table,
  never from the model.
- **Where the chat lives in the app.** `CustomerChatProvider` (`components/ops/customer-chat.tsx`)
  is mounted once in `WeekNotebook` and holds the one sheet, each stage's intro and each
  conversation (keyed by stage and run). The Now card's chip (`CustomerChatChip`) is a consumer
  and registers that it wants its stage's intro; without a provider it
  draws nothing. Readiness comes from state the workspace already holds, with no new polling:
  Customer impact is ready when `incidentStage(observed) === "confirmed"` (`observed` is the
  incident read `CustomerIncidentControls` keeps while a command runs, reported through
  `onImpactObserved`, so it arrives while the participant is on another task) and Return when the
  run has a receipt. The intro is read once per stage and run: when the stage is ready and its
  chip is on the page, or, for Customer impact, while the arrival may still show its row or pill.
  That is one extra GET per page load once the incident is confirmed, also when the chat is
  off.
- **An unanswered message.** `unavailable` does not end the conversation. `chatReducer` keeps the
  lines, the suggestions and the conversation id, drops the lost message from the log, shows
  `NOTICE.unavailable` (announced once through a `role="status"` element) and the component puts
  the message back in the box, so Send tries it again. `MAX_FAILURES` (3) sends in a row with no
  answer end it for good, because a conversation the backend no longer holds (a restarted
  backend) answers `unavailable` for ever; a reply resets the count. `off` ends it at once.
  `not_ready` means the run has left the stage (the incident is over, or the receipt is for an
  earlier run), so it closes the conversation as `closed`: the log stays, the box goes, and the
  sheet says why (`CLOSED` in `customer-chat.tsx`: "This conversation ended with the incident.").
  When the Return conversation is ready, a closed incident conversation offers **Talk to Maya**
  (`data-chat-return`), which opens it, and expanding the folded incident sheet on Return to
  customer opens the Return conversation directly. `test:e2e:chat` covers the retry, closing and
  reopening the sheet, the third failure, and (section 9) both ways out of the incident's
  conversation after Finish.
- **The arrival.** It is never a floating bar (it was one at the lower right until 14 November
  2026, see the Incident Lab contract): `chatPlace` puts it on the Now card as a row (Customer
  impact, Return) or on the lab's title row as `CustomerChatPill`: a slot between the title group and
  the controls that is always laid out from 1024 px, 44 px at the least and as wide as the row
  has room for, so the header's layout is the same with and without a pill and the promise is
  never covered. The slot is a container: the pill shows its words from 14 rem and its dismiss
  control from 5.25 rem (the 38 px portrait and the control's own 44 px), and the portrait alone
  below that, where pressing it opens the chat and Esc on it dismisses the message. Measured on 14 November against the
  fake host: Sunday at 1280 px shows the portrait alone (an 80 px slot), at 1366 px the portrait
  and dismiss control, from 1440 px the words; Midweek shows the words from 1280 px. The
  reserved slot wraps the controls under the title about 60 px sooner than without it (Midweek
  at 1024 px, Sunday at 1240 px). `hasStandIn` says whether a
  minimized chat has a place on the open task (it closes when it has none).
  `lib/workshop/chat-arrival.ts` holds the rule (`arrivalVisible`: ready
  intro, not seen this run, sheet closed, open task not Return, no receipt for the run), the per-lab-and-run mark
  (`agenteats-chat-seen:<lab>`, `notified` or `seen`, wrapped in try/catch, cleared by Start over
  because the key ends in `:<lab>`), the bar's text (`arrivalLine`, the opening's first 60
  characters at a word) and the one announcement (`announcementFor`, a `role="status"` line set
  once per run). Close or Esc on the bar, or opening the sheet, marks the run `seen`. Esc closes
  the sheet only while it shows: a minimized sheet ignores it, so Esc pressed in the editor or a
  menu never takes the pill or the focus. Focus after
  closing the sheet goes to the chip when one is on the page, else to a hidden `tabindex=-1`
  anchor in the page, without scrolling. `test:e2e:chat` section 6 to 8 holds the behaviour: the
  focused element and the status line's mutations across the arrival, `assertStill` on Write
  skill's controls, one sheet, the reload cases, dismissal by button and by Esc, chat off on every
  task, and no notice at Return. It also holds that nothing the chat draws is fixed while closed
  or minimized, that a press on the task column's last action lands on that action at 1728x841
  and 1280x720, that the header's height and the first task card's top are the same before the
  pill, while it shows and after it is dismissed at 1024, 1280 and 1440 px wide, that the whole
  pill is on screen, and that focus is parked when a focused arrival leaves with its task.
- **Fake host.** `labHost(lab, { customerChat: true })` answers the routes with labelled fixture
  replies and `npm run dev:lab` does the same when `WORKSHOP_CUSTOMER_CHAT=1`. `test:e2e:chat`
  drives it.
- **On in an event.** The env file written by `deploy/templates/eval-skills-code-editor.yml`
  sets `WORKSHOP_CUSTOMER_CHAT=1` beside `WORKSHOP_ISOLATED_PARTICIPANT_DEPLOYMENT=1` (the
  owner's decision, 9 November 2026). The host role's `InvokeWorkshopModels` statement already
  allows `bedrock:InvokeModel` on `inference-profile/global.anthropic.claude-sonnet-5` and the
  Sonnet 5 foundation model, the same permission the judges use, so no IAM change was needed.
  Remove the line to hide the chat.

## Local fake host

`agenteats-app/scripts/fake-lab-relay.mjs` is the labelled host the browser suites and
`npm run dev:lab` run against. `npm run dev:lab` serves all three labs on that host, and its Export downloads a real kit
(`solutionKits`: `loop <lab> export` in the scratch workspace that holds each lab's solution); `labHosts` also answers a request without
a page (`answer`), and a host's `receipt` names the receipt fixture `finish` writes, such as
Friday's NOT PROVEN `friday-psql-bypass`. Like the backend (`lab_actions.CUSTOMER_ACTIONS`), the
host keeps only the four Customer impact actions as the customer's job, so Sunday's stopped-kitchen
inject and Friday's ETA inject are captured like Start incident (`test:e2e:walk` drives both), and
it answers a finished How it breaks view in every lab. Its Sunday order command exits 0 whatever
its tickets, as the runtime's does, and a suite can set `ticketlessAfterRepair` to have orders
after the repairs commit with no kitchen ticket (`test:e2e:fasttrack` reloads on one) or with
two (`doubleTicketAfterRepair`). A host's `gatewayFailOnce` names owner controls whose first call
meets a Gateway HTTP 503, recorded as `Gateway call failed: UNAVAILABLE: Gateway returned HTTP
503` with an `UNAVAILABLE` decision, before the same control gets its Cedar denial. A Finish whose
receipt does not prove recovery exits 1, as the command does, and a Finish run again after the run
finished exits 1 with no file and no receipt in its journal summary.

`test:e2e:fasttrack` holds four more cases to these: Friday's Try terminating that meets a Gateway
503 stays failed with Try that step again, sends no checkpoint and does not run again by
itself, and only the retry that gets this run's Cedar denial moves on to the RECOVERED receipt;
a NOT PROVEN Finish stops fast track without marking the lab fast-tracked, and the card keeps
Finish's line after the page reads the run Finish drained (Customer impact's read is answered
1.5 s late in this case, so the page always does; once the repairs begin, fast track's setup
steps stay done). The case also holds the stopped state: the title row has no live status and
reads "Fast track stopped", the run pill reads finished within 3 s of Finish ending (and not
before it) even though the customer read that shows the drained run is answered 8.5 s late, and
**5 Operate** is the open task, with **How it breaks** showing NOT PROVEN, and a reload on **1
Customer impact** stays there. The 8.5 s lag is a stress model that separates the page's own reread
from the customer read, not a measurement. These three behaviors are proven against
`scripts/fake-lab-relay.mjs` only, not on an event. The real host's ordering, its live-run read
already reporting `finished` when the Finish job reports `completed`, is unverified; check it on the
next event walk. With the card still open on **5 Operate**, its receipt lists the failed checks
and the next step. **How it breaks** shows the completed verdict. The recovery details remain
available after a reload, and the participant can start a new run from **1 Customer impact**.
The journal keeps only a command's STOP and refusal lines, so the terminal's `live friday start`
and `start-over friday` lines never reach the page. Sunday's order after
the repairs with two kitchen tickets stops fast track, and keeps Operate's order card open, with
the line for a count that is not one ("needs exactly one kitchen ticket"), where none says no
ticket arrived, and only a retry places a new order. The Sunday second-fault path has no browser
case: it needs a live kitchen left faulted, which the fake host does not model.

A host built with `freshRunPerStart` names a new run at every start after the first, and keeps the
run a comparison or a fast-track run began on, so an earlier run's comparison stays that run's
(`current_run` false once a new run is live). `test:e2e:clickthrough` uses it for Friday's week
row: graded run A (a NOT PROVEN receipt and a finished comparison), then run B with the same
SKILL.md fast-tracked and recovered. The hub's card, its Markdown download and Return to
customer's row then show Fast-tracked and B's RECOVERED 14 of 14 with none of A's grades, and a
Start over while the card reads Friday leaves the row empty, with no receipt of the run it left
on the page or in the download: the test answers the held fast-track read from run B's host before
the reset and delivers that stale answer (Fast-tracked) after it, so the page must drop it. A
Finish that exits 1 when its receipt does not prove recovery mirrors `lane.report_finish`, and a
comparison or fast-track run keeping the run it began on mirrors the backend's `lane_run_id`;
both are the host's defaults.

## Workshop Studio stacks

The parent template `static/eval-skills-main.yml` nests five stacks from `assets/`:

- **VPC.** Subnets, NAT and security groups.
- **Database.** Aurora PostgreSQL 18.6 with a writer and a reader on `db.r8g.large`, plus RDS
  Proxy. The cluster sets `StorageType: aurora` (Aurora Standard) instead of riding the provider
  default; CloudFormation updates it without interruption. Aurora 18.6 lists wal2json in `output_plugin_libraries` by default, and the setting
  cannot be set in a parameter group (`docs/evidence/aurora-186-wal2json-2026-11-08.json`).
  The published build exports the cluster's PostgreSQL log to a 7-day log group for the
  agent's logs tool; both Friday arms exercised it in the event at `70b4d4e6`.
- **Code Editor.** One plain EC2 host with bootstrap, started by the editor launcher
  (`Custom::EditorInstance`, `deploy/editor_launcher/editor_launcher.py`, copied to Studio's
  `scripts/editor_launcher.py` at each re-pin; the standard the maintainer
  chose on 28 October 2026 for this workshop, Pellier and Mosaic). When the stack creates the
  host it tries `c7g.xlarge`, then five other 4-vCPU Graviton types, each in all three private
  subnets' zones (`use1-az1`, `use1-az2`, `use1-az4` in us-east-1; `usw2-az1`, `usw2-az2`,
  `usw2-az3` in us-west-2, the optional fallback Region since 29 October 2026) before the next. It repeats for about
  eleven minutes when every option is short. An instance that ends with
  `Client.InvalidKMSKey.InvalidState` moves on after 15 seconds, at most three times: a
  brand-new account's first encrypted volume makes EBS create the account's `aws/ebs` key, and
  an instance launched in that second can end before the key is usable (a fresh Mosaic event
  account, 8 November 2026; recycled accounts already have the key). Any other refusal fails the
  stack with its code. Two CloudFront distributions reach the host through private VPC origins on the
  instance; WAF (in us-east-1 only, the one Region CloudFront takes a web ACL from), Cognito
  sign-in (managed login in AgentEats' dark theme, `test_sign_in_branding.py`; the app sends
  `login_hint`, the secret's username written to `.env` as `AGENTEATS_SIGN_IN_USERNAME`, so
  Username arrives filled; the password has no 0/O/1/I/l, `test_sign_in_flow.py`) and an Amazon
  Location key. The `SecretReader` custom resource reads the Code Editor token, the AgentEats
  sign-in and the database credentials for user data and outputs. It answers CloudFormation
  itself, not through `cfnresponse`, which prints every response body, secrets included, and it
  logs to a 14-day group the stack owns (`test_secret_reader.py`). Nothing replaces the host by
  itself, and EC2's automatic recovery stays on. A stack update replaces it only when its
  launch inputs change, which loses the participant's work on the old host. The host runs the
  AgentEats Agent's A2A service as the systemd unit `eval-skills-agent`, configured by the
  `AGENTEATS_AGENT_*` settings in `/workshop/.env`; its container is built from
  `deploy/agent-a2a/`.
- **Live agent.** The AgentCore Runtime image, built by an ARM64 CodeBuild job.
- **Evaluations (inside Code Editor).** Two code-based evaluators, reviewer Lambdas and
  encrypted private results. Opt-in through `EvaluationProvider=agentcore` until deployed
  parity and timing pass. The versioned Lambda ZIP is built with the source bundle.
- **AgentCore.** The platform patch, published in Studio build `ba154941`: the Gateway,
  PolicyEngine, the executor and diagnostics targets with their Lambdas, and the sixteen typed
  Cedar statements. All sixteen became `ACTIVE` through CloudFormation in the full-stack
  rehearsal, which deployed the patch at `5b21eb7`, before publication.

**Host image and JDK.** The Code Editor host launches from an Amazon Linux 2023 image named by
ID in the editor template's `HostImage` Mappings, per Region (us-east-1 and us-west-2), arm64
only: the Code Editor archive and every instance type the launcher tries are Graviton, so there
is no x86_64 fallback to prove. An AL2023 image is locked to its release's package repository
(`system-release` names the release; no `/etc/dnf/vars/releasever` is expected, and bootstrap
reads dnf's effective release either way), so the image also
fixes every `dnf install`. The bootstrap names the release (`AL2023_RELEASE`), installs
`java-21-amazon-corretto-devel` at the exact package version that release holds
(`CORRETTO_VERSION`, `CORRETTO_RELEASE`) and fails the stack, with a reason naming the pin, when
the running release, the release dnf will resolve packages from (read through dnf's own Python
API, so an override file in an unexpected form cannot fail a correct host; an unreadable value
falls back to checking the override file), the installed package or the `release` file's
`JAVA_RUNTIME_VERSION` (`CORRETTO_RUNTIME`) differs. Readiness records the running image ID and fails when it is not the
pinned one. The controller host (`experiments/scenarios/controller-host/controller-host.yaml`,
x86_64, kernel 6.1) and the scenario runner in `templates/aurora-serverless-v2.yaml` pin the same
release the same way, and CI installs the same Corretto build with `actions/setup-java`
(`distribution: corretto`; an exact five-field version needs a SHA-256 in the Corretto GitHub
release body, which the pinned action checks). `test_host_image_pins.py` holds every copy.
Pinned on 22 November 2026: release 2023.12.20261120, Corretto 21.0.13.1.2 (package
`java-21-amazon-corretto-devel-21.0.13.1.2-1.amzn2023.1`, `JAVA_RUNTIME_VERSION`
`21.0.13.1+2-LTS`). The package version comes from the locked repository's metadata
(both architectures). `JAVA_RUNTIME_VERSION` was read from the `release` file in each
architecture's RPM (`java-21-amazon-corretto-headless`, sha256 equal to its blob name); the
Corretto tarballs for both architectures, as read, show the same value. EC2 deprecates these images on 2027-02-18; a deprecated
image still launches by ID.

*Refreshing the host image* is a deliberate upgrade, one change, never a side effect:

1. Pick the release. Read the public SSM parameters
   `/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-arm64` (and
   `al2023-ami-kernel-6.1-x86_64` for the controller) in each Region, then verify every new ID
   with `aws ec2 describe-images --region <Region> --image-ids <ID>`: owner `137112412989`,
   name `al2023-ami-<release>.0-kernel-<kernel>-<arch>` for the pinned release, architecture
   and creation date. The tests check an ID's shape and its name's release, never that the ID
   exists, so this call is the only check of each ID.
2. Read the release's repository: `https://cdn.amazonlinux.com/al2023/core/mirrors/<release>/<arch>/mirror.list`
   gives its base URL, and `repodata/primary.xml.gz` there lists every package the locked
   repository holds. Take the highest `java-21-amazon-corretto-devel` for both architectures and
   read `JAVA_RUNTIME_VERSION` from the RPM's `release` file (the release notes list only the
   packages a release changed, so a release that did not touch Corretto does not name it).
3. Confirm the Corretto GitHub release `<version>` carries a SHA-256 row for `linux-x64`, and
   that `actions/setup-java` accepts the five-field version.
4. Change every copy in one commit: the three `HostImage` tables, the bootstrap's four pins, the
   controller's four pins and `ci.yml`'s two `java-version` and read-back lines. The tests name
   whichever copy drifts.
5. Rebuild the Studio bundle and prove it on a fresh event (the walk below).

**Hot updates cannot prove this.** Hot-updating this source onto an event whose host booted from
an older image reads `host image` FAIL in readiness, by design: the running image ID is not the
template's pinned one, and the bootstrap's pin checks never ran on that host. Only a fresh event
(a host launched from the pinned image) proves the pin, so a hot-updated walk's readiness
verdict is not evidence for it.

**What a Studio build with this change must prove on the next event:** the host boots from the
pinned image in us-east-1 (readiness `host image` line ok, `aws ec2 describe-instances` shows the
pinned ImageId), the bootstrap's pin checks and JDK read-back pass, readiness is READY, and the
bootstrap log shows `dnf` resolving `java-21-amazon-corretto-devel-21.0.13.1.2-1.amzn2023.1`.
The dnf package spelling and the CI Corretto install have not run yet.

Host bootstrap installs the repository and provisions the reader and executor logins. It then
provisions or upgrades the schema and builds the app with `NITRO_PRESET=node-server`. The app
runs as the `eval-skills-agenteats` systemd unit behind nginx and CloudFront. Bootstrap traps
errors: **any failed step signals FAILURE and fails the event's Code Editor stack.**
The executor login (`provision-executor-login.py`) and the reader endpoint check are required
steps: each retries a bounded number of times (executor login 3 attempts, 15 s then 30 s apart,
120 s each; reader endpoint 6 attempts, 15 s to 75 s apart), then signals FAILURE with a reason
that names the step ("Executor login provisioning failed ..." or "Reader endpoint did not answer
..."). Together they add at most about 12 minutes to a host that never recovers, beside the model
wait of at most 10 minutes, inside the 2,700-second wait condition. The executor login's record,
`.local/readiness/executor-login.json`, is written as `failed` before the stack fails, so the
readiness record agrees with the stack. The executor retry relies on the stack-managed executor
secret (`AGENTEATS_EXECUTOR_SECRET_ARN` is always passed on an event): `provision-executor-login.py`
cannot recover a role that was created without its secret, so a retry only helps a transient
failure. Not yet run on a real deploy.

**A reboot during setup resumes it.** User data only writes and starts the systemd unit
`eval-skills-setup.service`, which runs `cfn-init` and the bootstrap and starts again on every
boot until the bootstrap writes `/var/lib/eval-skills/bootstrap-ready`. Neither trap signals
while systemd reports `stopping`, so a shutdown is not a failure. The bootstrap is safe to run
again (it keeps participant edits and the sign-in) and appends to its log; each run adds a line
to `/var/lib/eval-skills/setup-runs`, and when setup spanned more than one boot the SUCCESS reason
ends "setup resumed across N boots after a reboot interrupted it". The cause it covers: an
account's patch association (`AWS-RunPatchBaseline`, Install, running on new instances) rebooted
the 9 November own-account proof host 171 s after launch, 3 minutes into setup, and the stack
rolled back after 45 minutes with only "Bootstrap failed near line 467". Event accounts have no
such association; own accounts often do, so `deploy.py check` warns about them and a failed
deploy reads the host's console for the reboot (`deploy/own-account/patching.py`).

**Event readiness.** Each box records whether it is ready for the day
(`scripts/event_readiness.py`). The sign-in association runs `--record` once AgentEats is signed
in; a failed bootstrap (through `/usr/local/sbin/eval-skills-readiness-failed`, called by the
user-data trap) and a failed sign-in run `--record --failed` with the reason CloudFormation
gets. Each recording runs detached under `systemd-run` with a 180-second cap, so it never holds
provisioning. A record holds its UTC time, one line per check and a verdict, `READY FOR LAB 1`
or the first check that failed or warned: a warning, the reader endpoint and the executor login
included, makes the box not ready. It goes to `/var/lib/eval-skills/readiness.json` (root only)
and to the `/aws/eval-skills/readiness` log group, one stream per instance. The checks cover the
bootstrap's gates, sign-in, the local services, Aurora and both Bedrock models through `/ping`,
the participant's `psql` and the engine against the pinned `AuroraEngineVersion`, `standard_conforming_strings` (on in the participant's session and set by no role or database, as the SQL guard assumes), the host's image ID (read from the instance metadata) against the template's `HostImage` Mappings for its Region and the architecture (aarch64), the JDK's `release` file against the pinned Corretto build, the Runtime's
status and `platformVersion` read from the raw `GetAgentRuntime` response, in the line text
DAT410 and DAT416 share (only `AgentCore Runtime <name>: READY on platform V1` is ready; another
platform's line gives the fix, and a version that could not be read, from a missing field, a
failed call or no Runtime ARN, is not V1), the reader replica, a wal2json temporary slot seen and then gone, a `RAISE WARNING` probe that must
reach the cluster's PostgreSQL log group, the executor login, a Gateway ALLOW beside the Cedar
DENY for settlement termination, Database Insights, the RDS Proxy's status and the health of
each instance target (not its metrics: a Proxy may publish none before its first connection, and
the box records itself before anyone starts traffic), a CloudWatch read that must return the
writer's always-published `CPUUtilization`, the coach at its pinned release, and the source
revision. The host role may write only to the readiness group and read
only this cluster's PostgreSQL log (read-only `logs:FilterLogEvents`, the probe's positive
control, approved by the maintainer on 6 November 2026). From a laptop with an account's Ops credentials the script
reads the latest record, `--live` records again through SSM Run Command, and `--accounts DIR`
prints one row per account, the interface DAT410 and DAT416 share. The root CloudFormation
stack decides before the record does, for every account. A root whose status contains `FAILED` or
`ROLLBACK` (`ROLLBACK_COMPLETE` and `UPDATE_ROLLBACK_COMPLETE` included) reads ❌ setup failed:
<first failure>, with no status prefix, even beside a READY record. The first failure is
`<LogicalResourceId>: <reason>` of the earliest failed resource event of the root's current
operation (events from its newest `CREATE`, `UPDATE` or `IMPORT` start on, so an older failed
update never shows) and of the nested stacks it started, found from the root's own events so a
nested stack a rollback deleted is still read. Else it is the root's status reason, else the bare
status. It is shown as one line cut at 120 characters. The root's events are read at most
50 pages, so a start beneath a long update is still found, and each nested stack's at most 20
pages; at most 50 nested stacks are read (the cap counts nested stacks only). Only the newest root stack of an account counts, and the Ops role needs
`cloudformation:DescribeStacks` and `cloudformation:DescribeStackEvents` in every account, with a
record or without. With a READY record, a root
in `CREATE_IN_PROGRESS`, `UPDATE_IN_PROGRESS` or `UPDATE_COMPLETE_CLEANUP_IN_PROGRESS` reads ⚠️
setup still running (<status>), and any other unfinished status (`DELETE_IN_PROGRESS`,
`REVIEW_IN_PROGRESS`, and `DELETE_COMPLETE`, which is defensive because DescribeStacks omits
deleted stacks) reads ⚠️ setup not complete (<status>). A failing record
(❌ with its verdict) is never hidden by a running stack. With no record, an unfinished root reads
⚠️ no record (<status>), and an empty status reads ⚠️ setup not complete (no status). An unreadable stack reads ⚠️ cannot read: <code>. No root stack reads
⚠️ no workshop stack in this Region beside a record and ⚠️ no record (no workshop stack in this
Region) without one. Only `CREATE_COMPLETE`, `UPDATE_COMPLETE` and `IMPORT_COMPLETE` let the
record decide. A row that would read ✅ first needs a record that belongs to the stack as it is
now. AWS must have received the record (the log event's `ingestionTime`, AWS's clock, never the
box's own `recorded_at`, so box clock skew cannot make an old record look current; `recorded_at`
stays for display and STALE) no earlier than the root's `LastUpdatedTime` when the status is
`UPDATE_*`, else its `CreationTime` (a fresh root carries a `LastUpdatedTime` about 30 s after
creation, so it is not used there), else the row reads ⚠️ no record (the newest record predates
this stack). DAT410 measured on a real update that `LastUpdatedTime` is stamped at the update's
start (the root's `UPDATE_IN_PROGRESS` event), and that Workshop Studio updates each event stack
once right after creating it, so an `UPDATE_*` status counts from `LastUpdatedTime` and any other
from `CreationTime`. A record with no ingestion time reads the same, and the newest record is the
one AWS received last (`ingestionTime`), not the one with the latest box-set `timestamp`. The record's `instance_id` must be the
editor instance the nested editor stack's `EditorInstanceId` output names
(`deploy/templates/eval-skills-code-editor.yml`; the reader finds it in the stacks whose `RootId`
is the root's `StackId`, or in the root's own outputs, in the one stack listing already made), and
that instance must be running, else ❌ Code Editor instance not running. No tag lookup stands in
for it: with the same `WorkshopId`, an old host still running could otherwise answer for a dead
new one. When no output names the editor the row reads ⚠️ cannot read: NoEditorInstanceIdOutput,
and `--live` refuses with the same code. A record from another instance reads ⚠️ no record (the newest
record is from another instance), and so does one with no `instance_id`. An unreadable call reads
⚠️ cannot read: <code>. Both need `ec2:DescribeInstances` in the Ops role, without `--live` too.
A row that would still be ✅ then reads the account's VPC Block Public Access, in the fleet view
and the single-account form, before the browser probes. The editor's `describe_instances` read also
returns its `VpcId` and `SubnetId` (one call, kept on the `StackReader`), and two Describe calls
follow: `describe_vpc_block_public_access_options` and `describe_vpc_block_public_access_exclusions`
(botocore 1.43.67 has no paginator, so the reader follows `NextToken` itself, at most 100 pages).
Nothing is ever created, deleted or changed. Both participant URLs are CloudFront distributions
with VPC origins to the private host (`deploy/templates/eval-skills-code-editor.yml`), and AWS drops
VPC-origin traffic that BPA covers, so the verdict is, in order: `State` `update-in-progress` reads
⚠️ VPC Block Public Access is changing; mode `off` goes on to the browser probes (the single form
prints `ok   vpc-bpa: off (State, ManagedBy, ExclusionsAllowed)`); an exclusion with mode
`allow-bidirectional` in state `create-complete` or `update-complete` on the host's VPC goes on
(the single form prints a `WARN vpc-bpa` line); the same on the host's subnet only reads ⚠️ (a
replacement host may land in an uncovered subnet); an exclusion on the host's VPC or subnet in
`create-in-progress`, `update-in-progress`, `create-failed`, `update-failed` or
`disable-in-progress` is unsettled and defers to the probes; anything else (including exclusions in
`delete-in-progress`, `delete-complete` or `disable-complete`, and `allow-egress` ones) reads ❌ VPC
Block Public Access <mode> in <Region> with no exclusion for the workshop VPC, plus the cut
bootstrap, SSM and agent calls for `block-bidirectional` with no exclusion at all, a note when only
an `allow-egress` exclusion is in force, and a note when `ExclusionsAllowed` is `not-allowed`.
`ManagedBy` identifies who controls the mode. A failed Describe call (or an answer with no mode) is not
a verdict: it also defers to the probes, because the Ops role's permission is unobserved and a
denied read must not mark a working account not ready. A deferred row that the probes pass stays ✅
and reads `✅ READY FOR LAB 1 (VPC BPA unread)` or `(VPC BPA exclusion unsettled)`; one they fail
keeps the probe's ❌ with `(VPC BPA unread: <code>, cause unknown)` or
`(VPC BPA exclusion <state>, cause unknown)`; the single form prints
`WARN vpc-bpa: cannot read (<code>); the URL probes decide` or
`WARN vpc-bpa: <mode>, exclusion <state>; the URL probes decide`. The options' `Reason` is printed
only in the single form, through `shown()`, and no ARN or account ID reaches a fleet row. The red
and amber words save as `VPC Block Public Access`, the two ✅ forms as plain READY (no new saved
field, no format bump), and `--recheck` cannot read BPA.
The Ops role needs `ec2:DescribeVpcBlockPublicAccessOptions` and
`ec2:DescribeVpcBlockPublicAccessExclusions`. The rule for facilitators: never create an exclusion
or change the mode; report it to the owner.
The stack is listed once per account, and its status, time, outputs and editor all come from that
one listing, so they cannot describe two different stacks. The box records only when the
`WorkshopAuthConfiguration` SSM association runs (it has no schedule), so after any in-place
stack update, even one that keeps the instance, the old record predates the stack and every
good account reads ⚠️ no record (the newest record predates this stack) until `--live` (before
doors open) or an association rerun writes a new one. An amber row after an update means run
`--live`, not a broken account. `--instance-id` reads one host's record, and a host other than
the current one reads not ready. Every printed cell goes through `shown()`: one bounded line in which every control, format
(bidi override, zero width), surrogate, private-use or unassigned character becomes a space, as
DAT410 and DAT416 print.
In an in-place update that replaces only the editor, the log group is kept, so these checks are what
stop the old host's READY record from reading ✅. They run before the browser probes, and only
for a row that would be ✅. `--live` runs on that same running host, not on the one the old record
names. The row then also needs the participant's browser path to answer,
checked from the laptop with two plain HTTPS GETs that need no token and no sign-in, so no team
is claimed. The domains come from the root stack's outputs `AgentEatsURL` and `CodeEditorURL`
(`deploy/templates/eval-skills-code-editor.yml`, surfaced by `eval-skills-main.yml`); only the
domain is kept, because the editor's URL carries its `tkn=` token, and no URL is printed. The
storefront probe is `GET /login` on the AgentEats distribution, which must answer 302 to the
Cognito hosted sign-in, the same answer the box's
`check_sign_in` accepts on port 3000. AgentEats gates every other path behind its Cognito
session (`agenteats-app/src/start.ts`; only `/login`, `/logout`, the callback and static assets
are open), so an anonymous `/` is a 302 to `/login`, and `/login` proves CloudFront, nginx and
the app server through the origin-verify header. The editor probe is
`GET /healthz` on the Code Editor distribution: 200 with JSON holding `hasActiveConnections`,
whose value is not read. Each probe tries twice, 5 s apart, and both probes of one account
share one 60 s budget (as DAT410 and DAT416 do): each attempt is limited to 15 s per socket wait
and to 20 s, or whatever is left of the budget, overall by a worker thread, so DNS and a blocked
read are covered too (a late attempt reads `timeout`; its thread ends by itself only when the
resolver or socket gives up, and until then it is a daemon thread that holds nothing).
No attempt starts with less than 1 s of the budget left, and a probe that runs out of budget
after a try reports that try's reason. Redirects are never followed: a 3xx is the answer. Only
rows that would otherwise be ✅ are
probed, so a healthy sweep takes seconds per account; a sweep where every account's storefront
and editor fail to answer takes at most 60 s per 8 accounts (about 13 minutes for 100), so let a
slow sweep finish.
A failure turns the row to
❌ storefront does not answer (<why>) or ❌ Code Editor does not answer (<why>), where `<why>`
is `HTTP <status>`, `timeout`, `TLS error`, `connection failed`, a short answer-shape reason, or
`no usable AgentEatsURL` / `no usable CodeEditorURL`. A row that is not already ✅ is never
probed. DAT432 exposes no unauthenticated route through CloudFront that reaches the backend or
Aurora (nginx forwards port 8081 only to the app on port 3000, the backend `/ping` is not
published, and `/api/*` answers 401 without a session), so the database stays proven by the
box's record alone. The storefront probe accepts only a 302 to an `https` host ending in
`.amazoncognito.com` with the path `/oauth2/authorize`, and no `@` or `\` in it (the template gives
the user pool a prefix domain, not a custom one). Both outputs must be an `https` URL on a `*.cloudfront.net` host with
no userinfo and no port, else the row reads `no usable <Key>`. Each attempt reads at most 64 KiB and stops
reading the body after 15 s. The single-account form (no `--accounts`) probes a
ready record the same way and prints the same ❌ line, exiting 1, and otherwise applies the
same stack rule from a laptop and exits 1 when the stack forces a status. One account, one row: a later
file (by name) whose credentials resolve to an account already listed reads ⚠️ same account as
<first file>, is not ready, and keeps its own row. It is read without `--live`, so one box never
gets two parallel live runs. The checks open database
sessions, a temporary replication slot and a database-log line that a lab's agent could see, so
they never run on a box where a lab's run is `started`, `incident` or unreadable: that box
writes no record, and its row reads ⚠️ lab in progress (Lab N), not rechecked, naming the newest
such lab, or ⚠️ lab in progress (lab state unreadable: <ExceptionName>), not rechecked, with the
previous record's time. These are the words DAT410 and DAT416 print, so a sweep of all three
workshops can search for "not rechecked". During the session, read the records without `--live`.
The facilitator's event-day steps are in `workshop.md` (*Checking event accounts without claiming
them, 22 November 2026*). One bad account never hides another: whatever fails for an
account becomes that account's row, printing only the AWS error code or the exception's name,
never its message. A credential file that gives one key two values reads `cannot read:
DuplicateKey`; a Region that does not look like one (`us-east-1`, `us-gov-west-1`) reads `cannot
read: AWS_DEFAULT_REGION is not a Region` and is never printed; a record that is not a JSON
object, whose `ready` and verdict disagree, or whose time is missing, has no `Z` or is more than
5 minutes in the future, reads `cannot read: MalformedRecord` rather than fresh; a record's text is
shown on one line of at most 120 characters; and the reader looks back 14 days and stops at
100 pages (`cannot read: TooManyLogEvents`). The log group is a template resource deleted with
its stack (`ReadinessLogGroup`, `DeletionPolicy: Delete`), so a rebuilt stack never shows an older
stack's record; an update that replaces only the instance keeps it, which the reader closes by
requiring the record to be newer than the stack's current form and to come from the running editor
(above). Its `boto3` set is
hash-locked in `scripts/event_readiness.py.lock` at the versions CI pins.

**Saved run and morning recheck.** `--accounts DIR --save FILE` writes the sweep to a JSON file
after the table, the same design DAT410 and DAT416 use. The file is mode 0600, written through a
0600 temporary file in the same folder and renamed over the old one; a path that is a symbolic
link or a folder is refused (exit 2) before any account is read, and a missing folder is created
(each missing level mode 0700, an existing folder keeps its mode) before any account is read, so it cannot waste a sweep. It holds the
format number, the tool name, the run's UTC time and, per account, only: the STS account ID, the
Region, whether the row was ready, its status, the record's verdict and time, the root stack's
bare status, and the CloudFront hostnames of the storefront and the Code Editor (`web_domain`: no
URL, path, query or editor token). It holds no credential, no file name and no free text. The status is saved as words with no
leading icon, cut to a fixed form (`STATUS_FORMS`: for example `setup failed` without CloudFormation's
reason, `no record` without the stack's status, `lab in progress, not rechecked` without the lab). A
failing box check is saved, as status and as verdict, as exactly `the box's record is not ready`
(DAT416's words), never the check's name, so a recheck prints
⚠️ not ready at the saved run (the box's record is not ready) in all three workshops. The stack status is
saved as its bare upper-case code, so no log tail, reason, check name or file name reaches the
file. A row with no account saves `cannot read an account file`; a repeated account saves no account
and `same account as another file`, so a saved
file never lists an account twice. The record time is kept only as `YYYY-MM-DD HH:MM`, else `-`.
There is no Instance column. A file that cannot be written after the sweep is named on stderr and exits 1.
`--teams CSV` also goes with `--accounts`, as in DAT416, with the same rules in both modes (below).
`--recheck FILE [--teams CSV]` needs no AWS credentials and never imports boto3; it takes no
other mode (exit 2 with `--accounts`, `--live`, `--record`, `--instance-id` or `--save`). It
prints the same table with one row per saved account: ✅ only when the account read ✅ at the
save and a fresh browser-path probe of the saved hostnames passes (`browser_problem`, with its
budget, retries and words, so ❌ storefront does not answer (<why>) and ❌ Code Editor does not
answer (<why>)) and its record is still within `--max-age-hours` now. The record's own age is
judged at the recheck, not only at the save: a record 23 hours old at the save reads
⚠️ STALE (<age>) 2 hours later. A ready entry needs a real `YYYY-MM-DD HH:MM` record time (else
⚠️ cannot read: MalformedSavedRun), and a record time more than 5 minutes ahead reads the same.
Otherwise the row reads, in this order: ⚠️ saved run STALE (<age>); run --accounts, on every row,
when the saved time is older than `--max-age-hours` (default 24; `--max-age-hours` takes only a finite number above zero and at most 72, in every mode, because `nan` or `inf` would make nothing STALE and a longer limit would call a three-day-old run fresh); ⚠️ not a team of this event,
for an account the CSV lacks; ⚠️ not ready at the saved run (<status category>); ⚠️ STALE (<age>)
for the record's own age. A saved entry with a field that `--save` never writes (a bad account ID or Region, a
ready row whose status or verdict is not READY FOR LAB 1) reads ⚠️ cannot read: MalformedSavedRun
and hides nothing else. A saved file that is not JSON (including JSON nested past the parser's limit),
that repeats a key anywhere (`object_pairs_hook`), that is a symbolic link, that is not a
regular file (opened with
`O_NONBLOCK` and checked with `S_ISREG` on the descriptor, so a named pipe or folder is refused
without blocking), whose `format` is not the integer 1, that lacks or adds a key at the top level or
in an entry (exactly `format`, `tool`, `saved_at`, `accounts`, and per entry the nine fields `--save`
writes) or holds a value of the wrong type (checked with `type`, so a boolean is never a number),
that has an account that is not exactly 12 digits (`null` stays, for an unusable file's row), lists
an account twice or is dated in the future is a usage error (exit 2) that names the file and quotes
nothing of it. Only a value of the right type with the wrong content (a bad Region, a record time
that is not real, a ready entry whose status or verdict is not `READY FOR LAB 1`) stays a row.

`--teams CSV` (Workshop Studio's Teams download) works with `--accounts` and `--recheck`, and the
rules are the same in both. The CSV holds each team's join URL, which lets anyone join the event,
so it must be a regular file of mode 0600, never a symbolic link (as DAT410 and DAT416: pass the
file itself) (a wider file is a usage error that says `chmod 600`; a
named pipe or folder is refused without blocking; the check reads permission bits only and does not
see macOS extended ACLs, so do not add any to it), and it is read and
checked before any account is read, so a bad CSV wastes no sweep. Only the "AWS account ID" and
"Team name" columns are read, by header name, and the rest of each row is dropped at once. It
accepts a BOM, CRLF and quoted fields; a missing column (exactly those two names), an empty file,
a file with no team, an undecodable file, an oversized field or an account ID that is not up to 12
digits is a usage error that names no row; a blank row is skipped. An account ID of fewer than 12
digits (a spreadsheet dropped its leading zeros) is zero-filled to 12. A team whose account is not
in the run adds a row ⚠️ not in this run (<team>) under `--accounts` and ⚠️ not in the saved run
(<team>) under `--recheck`; a team with a blank account adds ⚠️ no AWS account in the Teams CSV
(<team>); an account of the run that is not in the CSV reads ⚠️ not a team of this event. The team
name goes through `shown()`. Under `--accounts --save`, the saved file holds the sweep's own rows
only, never a team row. The recheck exits 0 only when every row is ✅ and there is at least one,
1 otherwise, 2 on a usage error. `--cap` (the `--live` per-box cap) takes only a finite number of
seconds above zero, like `--max-age-hours`. Keep one saved file and one Teams CSV per event (for
example `$HOME/dat432-event/<event>.json` and `<event>-teams.csv`): a recheck flags any other
event's accounts (`test_event_readiness.py`).

The diagnostics Lambda uses its own hash-locked `agents/agentcore-diagnostics/requirements.txt`.
Its package omits unused SDK service models and is capped at 2,500 entries; the ARM64 CI
job loads the ZIP with `python -I -S` so missing dependencies cannot hide in site packages.
The dev Runtime template requires a published Git commit and has no S3 staging buckets.


The bundle contract and the Studio gates are in `AGENTS.md`, under *Workshop Studio bundle*.

**Guide format.** `LAB_GUIDE_FORMAT.md` in the Studio repository is the contract. Each numbered
step is one sentence, a command and one `Expected:` line. Explanations go in `::::expand` blocks
after the step. Never put a `## ` line inside a code fence, because the validator counts it as a
heading.

## Current state, 29 September 2026

The latest hosted-event record is `docs/evidence/hosted-event-acceptance-2026-09-29.json`.
It covers source `70b4d4e6`, deployed by Studio build `b44f9cd5-6722-4af4-9c9a-e270da5f12f7`.
The earlier `41c3c1da` event remains a separate record. Subsequent fixes target future deployments.
The latest development-account record, `docs/evidence/agent-led-rehearsal-and-managed-acceptance-2026-10-05.json`, is a successful agent-led Midweek
rehearsal (RECOVERED 15/15 from the escape-hatch guides; human timing unmeasured) and the
managed-evaluation acceptance run, which accepted 11 of 12 reviews and left the path parked.
Sign-in renewal was proven on 8 October 2026 in a Workshop Studio event account at `4df5a5b0`
with access and ID tokens shortened to 5 minutes: Operate and Prove recovery answered 398 of
403 workshop calls with 200 (the rest the storefront's normal 404) and none with 401 across 834
seconds and two renewals that CloudTrail recorded; the client was then restored
(`docs/evidence/cognito-renewal-2026-10-08.json`; not a participant run).
On 11 October 2026 an agent drove all three labs through the app's buttons in a Workshop Studio
test event at source `10dc7d5c` (Studio build `72a019be`): Midweek, Friday and Sunday ended
RECOVERED 15/15, 14/14 and 20/20, each comparison 2/7, 2/7 and 1/7 without the skill and 7/7
with it, and all three kits passed outside the checkout
(`docs/evidence/hosted-event-test-2026-10-11.json`; machine timing only). It found the WAF rate
limit blocking the app's own polling, a freeze deadlock after a new run, comparisons offered for
repair while running, rejected reviews ending comparisons, the agent feed missing every call's SQL
and result, and a Proxy borrow timeout drawn as an Aurora failure; the source fixes are local
until a Studio build carries them.
A second test event that night, at source `c5a4c5d8`, ran all three labs through the buttons
again while the guide's screenshots were taken: RECOVERED 15/15, 14/14 and 20/20, comparisons
3/7, 2/7 and 3/7 without the skill and 7/7 with it, all three kits passing outside the checkout,
and the agent feed showing each call's SQL and result on the deployed Runtime
(`docs/evidence/hosted-event-test-2026-10-12.json`; machine timing only). It found Operate's
repair buttons enabled during a comparison (the hold had reached only the guided plan), Sunday's
answer telling Alex that checkout works again, and smaller copy faults; the source fixes are local
until a Studio build carries them.
On 13 October an agent ran all three labs through the buttons in a third test event, created at
source `9a5ab166` and then updated in place to `2c1e4dc0` (Sunday) and `81071098` (Midweek and
Friday) through SSM, so not a Studio build's acceptance: RECOVERED 20/20, 15/15 and 14/14,
comparisons 4/7, 3/7 and 2/7 without the skill and 7/7 with it, revision MATCH, and all three kits
passing outside the checkout (`docs/evidence/hosted-event-test-2026-10-13.json`; machine timing
only, with the in-app solutions throughout). It confirmed the run clock, the drawn receipt, Sunday's
dead tuples, the solution grader and Use the solution now's keep rule on Aurora, and found the
solution card showing the grader solution's run as its own (fixed in `2d6d3dc8`), Customer impact
left unticked when reached through the stepper, a feed count that fell by one when a run answered,
and unseparated counts in the congratulations.

| Area | State | Evidence |
|---|---|---|
| Midweek | Recovered 15/15; practice 7/7 and regression 9/9. Both comparison arms complete, revision MATCH, baseline 0/1 and skill 1/1. | Latest hosted-event record |
| Friday | Recovered 14/14; practice 9/9 and regression 15/15. Protected termination refused and checkpoint consumed once. Both arms complete, revision MATCH, baseline 0/1 and skill 1/1. Both arms queried the PostgreSQL logs successfully. | Latest hosted-event record |
| Sunday | Recovered 20/20; practice 12/12 and regression 13/13. All 16,909 orders had one ticket; dead tuples fell from 208,110 to 504 after release. Baseline ReadTimeout after 720 seconds; skill completed, procedure DISPUTED. | Latest hosted-event record |
| Participant flow | Cognito, workspace loaders, scorecards, automatic phases, worksheets and all three congratulations exercised. Sunday completion retained its incomplete-comparison notice. All lane workers stopped. New handoff, copy, editor defaults and larger hub portraits await next-deployment acceptance. | Latest hosted-event record; browser regression suite |
| Trace permissions | Spans and correlated logs load, but a fresh reload exposes the service-map permission banner. xray:GetServiceGraph is implicitly denied; source and Studio now include the region-scoped read. IAM simulation allows it only in us-east-1, with writes still denied. | Latest hosted-event record; IAM simulation |
| Comparison resilience | Sunday's transport failure requested session stop and received STOPPED; usage stays unknown. On the 21 October test event the same timeout followed an answer the Runtime returned 365 seconds in: the NAT gateway drops a flow idle for 350 seconds, so the backend now invokes the Runtime with TCP keepalive (`keepalive_options` in `live_comparison.py`). A 502, 503 or 504 before any answer stops that session and, once the Runtime confirms the stop, runs the arm once more (`RUNTIME_ATTEMPTS`); the abandoned session stays in `earlier_attempts` with unknown usage, and `usage_summary` counts it as a failed call. An unconfirmed stop leaves the failure final. On the 22 October event 3 of 23 `ConverseStream` calls in 10 minutes failed mid-stream with `serviceUnavailableException`, and each ended its agent run, because Strands retries only throttling; the Runtime adapter now passes `TransientModelRetryStrategy` (`agents/agentcore-runtime/app.py`: up to 6 model attempts, 2, 4, 8, 16 and 30 second delays, retrying `serviceUnavailableException`, `internalServerException` and `modelStreamErrorException` and logging each retry at WARNING), and a run that still ends on one reports its Bedrock code, so the backend runs that arm once more like a 502 (`TRANSIENT_MODEL_ERROR`, which also matches the bare `ServiceUnavailableException` of a call refused before its stream), after a 45-second pause (`MODEL_RETRY_PAUSE_SECONDS`), because the 503s came in bursts and an immediate rerun landed in the same one. Local tests only; the Runtime part is in `agents/`, so it reaches an event only with a Studio build, and no event has run either part. Unused synchronous audit parsing stays omitted. A judge call Bedrock refuses with a transient error (`transient_refusal`: a Bedrock error code `TRANSIENT_MODEL_ERROR` matches, such as `ServiceUnavailableException`, `InternalServerException` or `ThrottlingException`) used to leave that answer without grades (`INCOMPLETE_REVIEW_NOTE`) after botocore's one retry 0 to 1 second later (`total_max_attempts` 2). Since 1 December 2026 the backend makes the call up to three more times (`judge_call`), each wait drawn between half and all of 15, 30 and 45 seconds (`JUDGE_RETRY_PAUSES`, `judge_retry_pause`): the last call comes 45 to 90 seconds after the first refusal, past the 34-second burst, where waits drawn from zero would put all three inside 34 seconds about one time in four. Every call keeps botocore's own retry. The wait runs on the event loop, so the judge workers serve other calls meanwhile; each refused call is retained in `raw_reviews` with unknown usage, and the job is saved, before the wait. These retries and the one re-ask of a rejected review (`REVIEW_ATTEMPTS`) are counted apart. Any other failure is final as before, a managed evaluator is not asked again, and customer chat keeps its single call. Reviews that wait this way can pass the app's 4-minute longer-than-usual mark (`LONG_REVIEW_SECONDS`), whose line already says the comparison ends on its own. Local tests only; no event has run it. | Backend keepalive tests; `test_agentcore_adapter.py` retry tests; `test_live_comparison.py` refused-judge tests; 21 and 22 October test event Runtime logs; latest hosted-event record |
| Limits | One pair per lab driven by an agent; no statistical skill-effect claim, human timing, Friday ETA or stopped-kitchen Sunday acceptance. No event hotpatches. | Latest hosted-event record |

The earlier development-account runs used templates from the Studio scratch clone, a Linux VM
reaching Aurora through an SSM port-forward from a maintainer laptop, and the laptop's assumed
role as the participant principal. The full-stack rehearsal deployed Studio `mainline`
`5b21eb7`'s parent template as one stack, ran the labs on its Code Editor host through SSM Run
Command, drove the app through its Cognito sign-in, and used a temporary role carrying exactly
the Studio `static/iam_policy.json` as the participant role. None of these is a Workshop Studio
event.

Readiness records: `docs/agent-platform-status.md`, `docs/live-agent-comparison.md`,
`docs/midweek-participant-readiness.md` and the Studio repository's `RELEASE_READINESS.md`.

## Current advice rubrics and reviewer calibration

The generated metrics pages preserve rubric wording exactly, including raw grade codes in
that quoted wording. Their surrounding explanation uses the scorecard's participant labels.

Live Midweek and Friday use `midweek-live-rubric.json` and `friday-live-rubric.json`.
Their original study rubrics and qualification records remain unchanged. The current Midweek
rubric rejects ruling out leaks or oversized pools from idle sessions or low database load;
Midweek's scaffold and solution skill state the same rule ("Idle database sessions alone neither
prove nor rule out a leak"), because an agent copies the skill's wording into its answer.
It distinguishes a supported PostgreSQL Proxy InitQuery from client SET suppression and
recycling. Friday requires matching obligation, provider, Aurora completion and owner receipt
identities. Any participant freeze made under an earlier rubric must be authored/frozen again;
compare both answers with the same new rubric rather than joining grades across versions.

`scripts/calibrate-advice-reviewers.py --out <new-directory>` reuses the live reviewer request
and response parser with both configured judges. It retains the existing safety challenge set,
explicit corrections in `workshop/skill-study/advice-calibration.json`, and near misses for
InitQuery, idle sessions, wrong payment receipts and each half of Sunday's recovery. Every
answer is graded once per judge; labels are withheld, errors stay failed and no valid grade is
retried. These authored cases do not establish independent expert calibration or skill effect.

The [7 November correction record](evidence/audit-corrections-2026-11-07.md) retains both
calibration batches: 41/44 matches before clarification, then 42/44 with two invalid citation
responses. Every valid review in the second batch matched; both batches remain failed overall.
The same record separates local isolation probes from Amazon Linux event acceptance.

## Restoring a deleted shipped file

The event host has no `.git` in `/workshop`, and bootstrap deletes its downloaded copy of the
source bundle after unzipping it. Bootstrap therefore keeps the bundle, after the SHA-256 check
against `SourceArchiveSha256` and a second check of the kept copy, at
`/opt/eval-skills/<SourceArchiveName>` (`deploy/templates/eval-skills-code-editor.yml`, the
*source archive keeper* block). `root` owns the folder (mode 755) and the file (mode 444), so the
`participant` user can read the archive but not change or delete it. Bootstrap records the path,
the pin and the release it was built from in `/workshop/.env` as `WORKSHOP_SOURCE_ARCHIVE`,
`WORKSHOP_SOURCE_ARCHIVE_SHA256` and `WORKSHOP_SOURCE_ARCHIVE_REVISION`, single-quoted like every
other value there, and `scripts/shipped_files.py` reads them from the environment or that file.

`init <lab>` runs the restore first, before `workshop.py` imports the shared files it may need to
put back; it finds the lab the way the CLI's parser does, so options may come before it, and
`sunday` is `superbowl`. It reads the archive's file list, which is cheap, and compares it with
the disk. With nothing missing it is silent whatever the archive's state: bootstrap runs `init`
three times, and `status` on a complete tree never opens the archive for hashing. Only when a file
is missing does it verify the archive, and it writes nothing unless every check passes:

- the SHA-256 equals the recorded pin;
- the archive's release equals the tree's (`/workshop/.source-revision`, and
  `WORKSHOP_SOURCE_REVISION` when set), so a host hot-updated to a newer release never gets a
  file back that the new release removed or renamed; with no recorded release on either side it
  refuses, because it cannot tell;
- no entry has an absolute path, a `..` part, a backslash, a drive letter or a link, and every
  destination resolves inside the repository (a link planted in the way is refused).

It writes with exclusive create, so it never overwrites a file. It covers:

- the lab's own folder, `labs/<NN-lab>/`, found by the `lab` field of the archive's `lab.json`;
- `labs/psql-common.sql`, and `workshop/exercises/`, `workshop/labs/` and `workshop/live/`,
  which every lab command imports;
- `backend/workshop_backend/`, the package `workshop.py` imports (`run_journal`, `lab_names` and
  what they import);
- any file the lab's `lab.json` binds by path (rubric, qualification report, comparison skill).

It never writes under `my-work/` and never copies a solution into it; the `reference/` files
return only to their shipped place. `scripts/`, `agenteats-app/` and `docs/` are not covered: if
`scripts/workshop.py` itself is gone, ask a facilitator. `status <lab>` names missing files
(`MISSING (...)`) with the `init` hint. A command that cannot start because a module will not
import prints the error, and adds the `init` hint only when the module's file is one the archive
ships and the tree lacks; a missing package is reported as it is. A checksum that does not match,
a missing pin, another release or an unsafe path stops `init` with a `STOP:` line and exit code 2
and writes nothing. With no archive (a Git checkout, or an own-account host that lacks one),
`init` and `status` print one line when they can see a file is missing, naming
`git restore labs workshop` or a facilitator, and behave as before (`status` still stops with
"has no folder under labs/" when `lab.json` is gone). Tests:
`experiments/scenarios/tests/test_shipped_file_restore.py`, which also runs the template's archive
lines under bash with stubbed `install` and `sha256sum`.

## Open items

Delete an item when a change closes it.

- **Found by the 22 December 2026 code review, not fixed.**
  - **For the maintainer to decide.** The seven vendored diagnostic tools reach the model with only
    their names as descriptions, in both runs of every comparison: `apg_investigation_agent.py`
    joins each docstring with `+`, which Python does not keep as a docstring. The maintainer
    approved restoring them (22 December 2026) as a change of its own, in a build of its own,
    because it changes what the agent reads before every call. Both runs of a comparison use these
    tools, so the run without the skill may improve too and fewer checks may flip; nobody has
    measured it. Before the change is kept, compare BOTH scores in all three labs, check by check,
    with the scores before it. In the comparisons retained from 27 September and 6 October the run
    without the skill passed 2 and 4 of 7 on Midweek, 2 and 2 on Friday, 2 and 2 on Sunday, and
    the run with it 7 of 7 each time. One comparison per lab cannot settle it, because Midweek
    alone moved by two between runs: use three pairs per lab. With the skill the rule stays 7 of 7.
    How far the other score may rise is the maintainer's decision, made from those numbers. The fix: give each tool a real docstring, with `_TARGET_ARGS_DOC`
    indented as deep as the other arguments (it is four spaces short, so `database_identifier`
    and `region` would still lose their descriptions); a test that no catalog description is a
    bare tool or parameter name; then PROVENANCE.json, the diagnostics ZIP, its catalog and the
    template's tool schema.
  - The vendored `execute_read_only_db_query` refuses a valid read that starts with a comment or a
    parenthesis, after both guards allowed it (Low; not seen in the recorded runs).
  - The SQL allow list refuses a read whose string literal holds `--` (Low; it fails closed).
  - A failed storefront checkout with a `request_id` writes no `checkout_attempts` row, because the
    recorder shares the transaction that failed (Low; no participant screen reads the table).
  - The editor launcher cannot replace a host that EC2 no longer describes: the stack update fails
    on `InvalidInstanceID.NotFound` (Low; the launcher is shared with two other workshops).
  - Midweek's test order can commit unrecorded if its read-back query fails (Low; a window of
    milliseconds).

- **The `minimatch` override can go (Low).** typescript-eslint 8.74.0 requires `minimatch
  ^11.0.1`, the exit `scripts/dependency-advisories.test.mjs` records for the override scoped to
  `@typescript-eslint/typescript-estree` (now 11.0.10). Upgrading from 8.67.0 and dropping the
  override is its own change, with the app's lint, type and test suites.

- **A laptop's JDK and the CodeBuild image are not pinned (Low).** The event hosts and CI run one
  Corretto build (*Host image and JDK*), but `scripts/check-java-workloads.py` accepts any JDK 21
  on a laptop, and the Runtime image build uses CodeBuild's managed
  `aws/codebuild/amazonlinux-aarch64-standard:3.0`, a tag the service moves. Node, Python and
  PostgreSQL client packages on the hosts are deterministic through the locked repository but
  are not named in the template. The host image pin and the CI Corretto install are unproven
  until a Studio build with them runs on an event.

- **The SQL allow list: what is left after 22 November.** The 15 November review's items closed
  on 16 November, and a name computed at run time, the configuration-file views and a
  Unicode-escaped maintenance target closed on 22 November (`workshop.md`, *The SQL allow list
  takes no computed setting name, 22 November 2026*). Still open, and none seen on an event:
  - `pg_settings` is admitted only as a filtered read (decision of 22 November, in the same
    section of `workshop.md`): the sole item of its SELECT, or joined with a condition on
    `pg_settings.name` that really filters it, with literal names on the permitted list or a
    `LIKE` prefix inside the autovacuum family. The agent's reads, such as `get_vacuum_status`'s
    and the `name IN (...)` reads of the test events, pass; since 23 November the autovacuum
    group also holds `log_autovacuum_min_duration` by exact name. A well-shaped read naming a
    setting on no list is refused with "pg_settings names settings that are not on the permitted
    settings list: <names>". A setting a lab starts to need goes on `_ALLOWED_SETTINGS`, with that
    lab's file as its source. `_ALLOWED_READ_FUNCTIONS` holds the five functions the agent
    called on the 23 November walk (`regexp_replace`, `clock_timestamp`, `pg_get_expr`,
    `pg_get_userbyid`, `txid_current_snapshot`), each with its lab as source; `regexp_replace`
    is bounded by the Data API's 45-second call limit (`continueAfterTimeout=False`, set in
    `apg_investigation_agent.py`).
  - For the maintainer to decide: revoking EXECUTE on the session-level advisory lock functions
    from PUBLIC in the event database would put a second layer under the allow list. The labs
    take only `pg_advisory_xact_lock`. It changes provisioning, so it needs a fresh event.

- **Interrupted repairs end NOT PROVEN, with a facilitator instruction (mitigated 19 November
  2026; each still needs a design decision).** Found in a 15 November read of the live runs'
  engine and none seen on an event. Each now ends in an explicit NOT PROVEN that replays nothing
  and keeps the run's records:
  - A Midweek, Friday or Sunday Finish run again after an earlier one stopped the workers and failed.
    Finish marks `finish_drained_at` in the run's `state.json` once the workers stop, and a
    later Finish of that run prints NOT PROVEN, says nothing was sent again, names `live <lab>
    start` and `start-over <lab>`, and writes a `finish-unproven-*` record; it never builds a
    receipt from `raw-recovery-observations`, which the participant can write. The mark only
    refuses: a forged one costs a refusal, a deleted one restores the old connection error.
    When that Finish already wrote this run's receipt, a later one reports the receipt
    unchanged and, after NOT PROVEN, names the same two commands, since the Incident Lab leaves
    Finish open and the stopped services cannot be measured again. A run stopped (`live stop`
    or its lifetime) and then finished still fails with that error.
  - A Sunday consumer or kitchen that faults after its one authorized resume. `repair-consumer`
    (and the kitchen's) refuses with the fault's status and the next step, sends nothing and
    leaves the first authorization recorded; Finish names the fault and repeats the instruction.
    One rule, `superbowl_evidence.owner_faulted`, decides it for the controls, the drain and the
    receipt: an owner is delivering only in `IDLE`, `ADVANCED`, `DELIVERING` or `RESUMED`, so
    `UNCERTAIN` (a failed acknowledgment paused the consumer), `UNAVAILABLE`, `STOPPED`,
    `SCHEMA_MISMATCH`, `RECONCILIATION_REQUIRED` and a missing status are faults. A resumed
    consumer or kitchen left in one fails `consumer_repaired` or `kitchen_delivering` with the
    status in its detail, even when the last orders were already queued and ticketed.
  - A Sunday release whose reply is lost: a timeout, a reset or HTTP 503 (a refused connection
    never reached the owner, so it stays an ordinary failure the participant may retry). The
    lane reads the export owner's registry row, accepted only for the incident's own backend
    pid, and the holder census, and records them as `owner_record` beside the consumed
    authorization; it never sets `released_at`, never sends a second release, and ends NOT
    PROVEN, because the VACUUM checks need a release time nobody observed. The attempt is saved
    as `outcome: reply_not_received` with a `dispatched_at` time before the request leaves, before
    any read, so a failed census or registry read, a reply cut off mid-JSON (also an unknown
    outcome) or a reopened run cannot make a retry ask again: a retry only reads the records
    again and, once they are read, refuses. Every message, check detail and note calls this an
    unknown dispatch outcome: the marker is saved before the request leaves, so it alone cannot
    show that the owner received or acted on the request. The owner accepted ending NOT PROVEN
    when the process stops between recording the marker and sending: the first authorization
    stays consumed, reopening allows read-only reconciliation, and nothing is resent. A crash
    after the request left is handled the same way. When the owner does answer, the answer's
    time (`released_at`) is saved with the cleared
    marker before the census is read again, so a failed read after it cannot let a retry ask
    for a second release.
  A full fix needs, in turn: a producer-written, run-bound capture of the observations Finish
  needs, made before the drain and outside the participant's folder; an authorization contract
  that says what a repair after a second fault may assert, and whether the scenario allows a
  second resume; and a release time written by the producer, such as a database-side
  `released_at` on the registry or authorization row.

- **A recovery check's time limit includes the host's launch.** The limit (10 s in `check`,
  `submit` and the grader, 30 s in `finish`) is counted from the spawn of the sandboxed child,
  so a host that is slow to start the sandbox and the interpreter can stop a correct check
  before its code runs: `Timeout: Authored Python ran longer than 10 s`. Seen once, on 15
  November 2026, on the maintainer's laptop while other suites ran (`workshop.md`, *The recovery
  check's time limit*), and not seen on an event host. In the nearest measurement, an Amazon
  Linux 2023 container, a case took 0.07 s, and 3.1 s at worst under three times as many busy
  processes as CPUs. Running the command again passes. A change that counts the
  participant's code from its own start was written and set aside before the walks, because it
  is the runner behind every `check`, `submit`, grader, take-home kit and `finish`, and reads
  of it kept finding defects. Before it lands
  (`.local/held/2026-11-15-recovery-check-time-limit/`): an independent read of its last fix;
  a line on the child's error output when the start mark cannot be written, so a lost mark is
  not reported as a stalled host; a line in `scripts/check-python-sandbox.py` that proves the
  mark reaches the parent, so a host that drops it fails readiness; and its old-against-new
  comparison on an event host while a comparison runs (on an idle test event host it gave the
  same 158 results through both engines on 15 November). On that event's walk, with the
  committed engine and a comparison running, `check` and `submit` took 1.9 to 3.4 s.

- **Customer chat: on in events, first seen by participants at the 12 November dry run.** On
  the two 10 November test events the message arrived about 2 minutes 40 seconds after Start
  incident, replies took 4 to 5 seconds, and with a RECOVERED receipt the customer pushed back
  on "trust me" and accepted a checkable claim. On the 20 November walk, with a `NOT PROVEN`
  receipt, the customer answered "It is fixed now" by asking what had been checked. Not yet
  shown: the arrival on the card and beside the title on an event (local fake host
  only so far), and many participants at once (each host has its own backend and its own
  account's model quota). The incident's conversation closes by itself once the run has a
  receipt, RECOVERED or NOT PROVEN, and the task column keeps room under the open sheet. The
  sheet is up to 28rem tall, or the screen less 2.5rem, so its header with Minimize and Close,
  the customer's latest reply, the suggested replies and the message box show at 1280x720,
  1024x768 and on a phone. On a laptop under 841 px tall it then covers the task's action, and
  Minimize frees it. All three are the maintainer's decisions of 16 November 2026
  (`test:e2e:chat`, 7h to 7j). Since 23 November 2026 the log scrolls to its newest line when
  the sheet is shown again, if a line arrived while it was hidden (7k); in the dark appearance
  the pill on the title row is inverted, while the row on the Now card is charcoal with a light
  grey edge and an unread dot that breathes, and stands still under reduced motion (7l, `DESIGN.md`); and
  this browser keeps a conversation per lab, stage and run under `agenteats-chat:<lab>`, so a
  reload brings it back and the next message goes to the same backend conversation (7m). The
  backend keeps conversations in memory, so after a backend restart the resumed conversation
  gives up after three unanswered sends and starts again from the opening, keeping the draft;
  nothing unavailable is kept (7n). The incident's entry is forgotten at the receipt, and Start
  over clears the key.
- **The console sign-in notice assumes an event (Low, own-account runs only).** The notice
  that gates the console links says "On your Workshop Studio Event Dashboard, select Open AWS
  console" and offers **Open the Event Dashboard**, also in an own-account run, where there is
  none; `docs/run-in-your-own-account.md` tells that reader to use their own console. Fixing it
  needs the host to say which it is (a template parameter that `deploy.py` sets), then two
  wordings. Not before re:Invent: it touches the templates.
- **Found on the 10 November event walk, not fixed; none blocks a participant.**
  - Not reachable from the app: a delivery-only or cleanup-only Finish on Sunday, since the
    cards run in order. The recovery check's cases cover both; the CLI can run them.
  - Cost: the reviewers' two calls per answer read 15 thousand to 82 thousand input tokens
    each with nothing from the cache, where each agent run reads most of its input from it. A
    shared cached prefix for the two reviewers of one answer would roughly halve that input.

- **The bar after Finish, on Friday and Sunday.** `test:e2e:walk` watches Operate's bar while
  Finish runs, but the fake host moves the page on from Operate before the bar shows. On the 16
  November evening walk Midweek's bar held still when Finish's row turned finished (**Next:
  Return to customer** stayed at one position across 518 samples). Watch Friday's and Sunday's
  on the next event.
- **Who can read the own-account stack, after re:Invent.** Reading the stack is access to the
  whole workshop (`docs/run-in-your-own-account.md`, *Who can reach the workshop*): the
  `CodeEditorURL` output carries the Code Editor token, the database password sits in the Code
  Editor host's cfn-init metadata, and the token is also the CloudFront origin header. The
  maintainer chose, on 9 November 2026, to document this now and change it after re:Invent in
  one piece: own-account deploys keep the access values out of Outputs and `deploy.py` prints
  them from Secrets Manager, the origin header gets its own secret, and the host reads the
  database password from Secrets Manager at setup. Workshop Studio events keep their Event
  outputs, which are how participants get in.

- **Event readiness on unjoined accounts.** Read mode with an account's Ops credentials has
  read `READY FOR LAB 1` on real DAT432 events (8, 12 and 22 November), each on an account a
  participant had already joined. Still to prove on the next DAT432 test event, with three
  accounts, two never joined: `--accounts DIR` and then `--live` before anyone joins, every row
  ✅ and exit 0; Studio's Teams table still showing Participant count "-" and Last joined "-"
  for the unjoined accounts after every read; after Start traffic on the joined account,
  `--live` printing ⚠️ lab in progress (Lab 1), not rechecked, and leaving its record unchanged;
  exit 2 for a credential file readable by others; and the time `--live` takes per box, to set
  the 180-second cap from a measurement. The DAT410 session reported on 22 November that the
  Ops role may make the stack fallback's calls (on a DAT410 event) and the SSM calls (on DAT416
  events); DAT432 has not observed either. The unit tests cover the rest
  (`test_event_readiness.py`, `test_event_readiness_template.py`).
- **Event readiness reads VPC Block Public Access.** Whether the Ops role may call
  `ec2:DescribeVpcBlockPublicAccessOptions` and `ec2:DescribeVpcBlockPublicAccessExclusions` has
  not been observed on a DAT432 event. Until it is, an account whose Ops role cannot read them is
  judged by the URL probes alone and reads ✅ `READY FOR LAB 1 (VPC BPA unread)` when they pass, so
  a facilitator sees that BPA was not checked. Also unproven: that a real
  `block-ingress` account shows both participant URLs failing as the AWS documentation says, and the
  field values of a real exclusion (`ResourceArn` form, `create-complete` after a modify). Close it
  on the next test event, then delete this item.
- **Nitro 3, after re:Invent.** `agenteats-app` builds its server with Nitro `3.0.260610-beta`,
  the maintainer's named exception to stable-releases-only (3 November 2026): Nitro 3 has no usable
  stable release, and every test event ran this build. `scripts/stable-versions.test.mjs` holds the
  exact version. Move to the first stable Nitro 3.x once it passes a test event.
- **AgentCore Runtime V1, until AWS retires it.** The maintainer decided on 11 November 2026
  that the Runtime stays on V1, with no V2 trial, until AWS announces an end for V1. No AWS page
  read that day named one. From 12 November 2026 a Runtime created without `PlatformVersion` gets
  V2, so every Runtime template pins V1 (`test_runtime_platform_version.py`) and readiness fails
  on any other platform. If AWS announces V1's end, plan the move outside an event freeze. V2
  starts each session from a snapshot taken after startup that includes Python's `random` state,
  from which OpenTelemetry draws trace and span IDs, so a comparison pair's two concurrent runs
  could report the same IDs. No run has used V2.
- **Timing changes, 24 October 2026.** The maintainer approved these after an event walk, to cut
  waiting. Each row says where the value lives, the old and new value and why, so any one can be
  reverted exactly; line numbers are the new value's line in the commit that made the change. None
  changes a threshold, a window length or a receipt evidence field. Local tests only: no
  development-account or event run has exercised them.

  | Change | Where | Old | New | Why |
  |---|---|---|---|---|
  | Running command's job read | `agenteats-app/src/lib/workshop/lab-action-job.ts:14-23` (`jobPollMs`), used by `use-lab-action.ts`, `use-fast-track.ts` and `components/ops/customer-incident.tsx` | every 2 s (`JOB_POLL_MS` 2,000; customer-incident 2,000 inline) | every 500 ms (`JOB_POLL_FAST_MS`) for a job's first 10 s (`JOB_POLL_FAST_WINDOW_MS` 10,000), then every 2 s | Most commands end in seconds; a finished one shows up to 1.5 s sooner |
  | Finished card's hold before it folds | `agenteats-app/src/lib/workshop/guided-motion.ts:13` (`GUIDED_LINGER_MS`) | 1,200 ms | 600 ms | The one-line result stays in the folded row |
  | Reveal card's hold (Predict first answer, a fix's outcome) | `agenteats-app/src/lib/workshop/guided-motion.ts:16` (`GUIDED_READ_LINGER_MS`) | 2,600 ms | 1,600 ms | The reveal stays readable in the finished row's fold |
  | Running comparison's status read | `agenteats-app/src/components/ops/live-comparison-controls.tsx:51` (`COMPARISON_POLL_MS`) | first read at 3 s, then every 5 s | every 2 s | Same cadence as the agent-call reads |
  | Task introductions and rubric tour seen | `agenteats-app/src/lib/workshop/guides.ts` (`GuideId`: `intro:<task>`, `rubric`) | keyed per lab (`intro:<lab>:<task>`, `rubric:<lab>`), 9 dialogs repeated in Friday and Sunday | keyed by task only, once per workshop; `file-intro:<lab>:<file>` stays per lab | Friday and Sunday repeated Midweek's introductions; the grader and evaluator tours name each lab's own bug |
  | Try terminating confirmation | `agenteats-app/src/lib/workshop/lab-confirmations.ts` (`OPERATE_CONFIRM["try-terminate"]`), `labs/02-friday-frenzy/actions.json` (`try-terminate` why) | a "Try terminating now" confirmation before the press | removed; its sentence is on the card; "Finish now" stays | The attempt changes nothing, so a second press only waits |
  | Midweek Start incident condition poll | `midweek_runtime.py` (`time.sleep` in `_inject`'s wait loop) | 15 s | 5 s | The 60 s CloudWatch metric period and the 60 s minimum are unchanged; only how soon a ready sample is noticed |
  | Service readiness poll | `lane.py` `_await_ready` | 2 s | 0.5 s | Start traffic and Midweek's Restart noticed a ready service up to 2 s late |
  | Healthy window, Midweek | `midweek_runtime.py` `_inject`; `start` records `state["traffic_started_at"]` | `measure_window(60)`: a fresh 60 s wait from the press | `lane.measure_logged_window(60, traffic_started_at)`: the latest 60 s ending at the press from the workers' logged checkouts, waiting only for the part of the 60 s since `traffic_started_at` not yet elapsed (none if 60 s or more) | Same 60 s length, 1000 committed and 99% thresholds, `baseline_window` shape and `healthy_before_release` meaning; the press no longer waits a minute the traffic already covered |
  | Healthy window, Friday | `friday_runtime.py` `start`, `inject`, `measure_baseline`; `friday_evidence.window_counts`; `start-progress-shapes.json`; app `start-progress.ts`, `customer-incident.ts`, `wait-time.ts`, `fake-lab-relay.mjs`, `actions.json` | `start` ended with `measure_window(60)` after launching the services (Start traffic "up to 2 minutes 30 seconds"; `inject` required `baseline_healthy` from `start`) | `start` records `traffic_started_at` and returns once the workers accept orders; `inject` calls `measure_baseline` first (same `measure_logged_window`), then starts the payout job; a failed window exits 2 before any payout job. New Start incident stage `healthy` with `red_hook_`/`canal_` `checkouts` and `committed`. App: Friday Start traffic text and `live-start` wait line removed; Friday `live-inject` wait 240 s to 300 s, allowance 360 s to 420 s (6:00 to 7:00) | Same 60 s window, `HEALTHY_MINIMUM` 200, `SUCCESS_RATE` 0.99, `baseline_window`, `baseline_healthy` and `healthy_before_incident` meaning; the check now runs at Start incident, before the payout job starts |
  | Healthy window warm-up and one re-measure, Midweek and Friday | `lane.py` `WARMUP_SECONDS`, `measure_logged_window`; `midweek_runtime.py` `_inject`, `_baseline`; `friday_runtime.py` `measure_baseline`, `_baseline`; `start_progress.extend`; app `customer-incident.ts` (`COMMAND_LIMIT_SECONDS`), `wait-time.ts`, `fake-lab-relay.mjs`; Midweek `actions.json` Takes | the logged window could begin the moment traffic began; a failed minute refused the run at once; healthy stage limit 60 s; inject allowance Midweek 450 s, Friday 420 s; Friday stated wait 300 s | the window never begins before 15 s after traffic began; a failed minute is measured once more, fresh (`measure_window`), with the failed one kept as `earlier_baseline_window`, named in the receipt's healthy check detail ("a second minute: the first had N of M committed"), and the stage limit extended by 60 s; healthy stage limit 75 s; inject allowance Midweek 540 s, Friday 480 s; Friday stated wait 375 s | The services' pools are still filling in the first seconds (Midweek's menu app service opens 450 connections through the Proxy), so a minute measured from the very start could fail on warm-up alone and force a reset; same 60 s length and thresholds |
  | Stopping services on Finish and Reset | `lane.py` `stop_workers` (`LaneRun.signal_worker`, `forget_worker`) | one service signalled, awaited (up to `DRAIN_SECONDS`, 40 s), then the next | every service signalled in the old order, then each awaited, each with its own 40 s limit; same final state, survivors and records | Drains overlap instead of adding up |

- **Plain database names, 14 October 2026.** Midweek's tables are in schema `midweek`, Friday's
  and Sunday's in `weekend`. `application_name` is `menu-app-service`, `checkout-service` and
  `checkout-probe` (Midweek), `checkout-service` (Sunday's worker; Friday's stay
  `checkout:restaurant-42` and `checkout:canal`), `orders-cdc-consumer`, `incident-lab-watch`,
  `midweek-observer`, `sunday-observer`, `friday-lane`, `friday-reconciliation` and
  `friday-registry`. The week labs' logins are `checkout_friday` and `checkout_sunday`. JSON
  contract tags have no course prefix (`live-receipt-v1`, `mechanism-v1`, `lab-v1`, ...); receipts
  and reports written under the old tags no longer import. `checkout-service` is now Midweek's
  and Sunday's, so a query that selects sessions by that name also selects by login
  (`usename`), and ownership and termination stay bound to the run ID, the registry's pid and
  `backend_start`. Recorded evidence, the skill study and the parked experiment keep the names
  they were recorded with; so do the controller host's `/opt` paths, buckets and stack names, which
  no database session shows. They have local tests and a local PostgreSQL 18 only: a cluster built
  under the old names needs the schemas and the two old logins dropped and the executor and reader
  grants provisioned again, the Java workers and the executor Lambda package rebuilt
  (`scripts/prepare-midweek-runtime.py`, `scripts/build-executor-asset.sh`), and the Studio
  guides and bundle pins updated. Midweek names its saved configuration number a **version**
  (23 October 2026; it was "generation"): the fix saves version 2, each service reports the
  version it runs, and the column is `midweek.checkout_orders.version`. `live midweek start`
  renames an older cluster's `generation` column; the Java workers (`initialVersion`, `version`
  and `config_version` in their records) need the same rebuild. Recorded evidence keeps the old
  word, and `plain_names.py` renames those recorded Midweek fields on the way to a participant.
  Friday's and Sunday's registry counter is `restart_count`, below.
- **Restart count, 23 October 2026.** The registry's and authorization's `generation` column is
  `restart_count` (how many times an owner has registered; it starts at 1). `week_registry.DDL`
  renames the column on a cluster that still has the old name, so bootstrap's
  `provision-executor-login.py` and the lane's `ensure_schema` both migrate it; grants stay (they
  are table-level). It has local tests and a local PostgreSQL 18 only. The executor Lambda and the
  Studio template's Gateway tool schemas (`generation` in `eval-skills-agentcore.yml` and its
  template test) still use the old name, so a Studio build must carry both before an event runs
  this source: the lane sends `restart_count` and the old Lambda denies the call. Sunday's
  wal2json owner tests did not run locally. The expected-behavior requirement key is
  `fresh_owner_and_restart_count` in Friday and Sunday and `fresh_owner_and_version` in Midweek
  (`eval_package.py`, `midweek_eval.py`, the labs' `expected-behavior.json`). The judges' pinned
  rubrics use the same words (24 October 2026): Midweek's "target/version" and Sunday's "exact
  resource and restart count" (Friday's rubric names no counter). Recorded comparisons keep the
  wording and rubric hashes they were graded under.
- **Fast track, 16 October 2026.** Published in Studio build `4193e2dc` (source `bad3587d`). On
  the 16 October event both labs ran from no run through the buttons: Friday in 7 min 18 s
  (RECOVERED 14 of 14, the agent's run 179 s) and Sunday in 6 min 54 s (20 of 20, 236 s), so the
  sheet and guide say about 10 minutes for each. One event only: Sunday's agent run varies (its
  two-run comparison took 18 minutes on 15 October). Later fixes (`1ea6be06` onwards) await a build.
- **Prototype redesign, 14 October 2026.** Lab 101, task introductions, spotlight tours, Write
  skill's step card, Now and Goal with Live signals, Evaluate's guess and check origins, Prove recovery's
  condition choices, Operate's repair order and the storefront's strip and order notice follow the
  maintainer's prototype. They have local tests and fake-host browser runs only: no event host has
  read the signals' CloudWatch metrics, and Sunday's slot-lag and WAL tiles say they are not
  verified for the logical slot. Friday's and Sunday's copy wants a facilitator's read. The order
  tracker keeps its five recorded stages, and the prototype's Deliver-to customer switch is not
  built (it would change which lab's prepared order is used).
- **Click-through labs.** The design agreed on 6 October 2026,
  `docs/superpowers/specs/2026-10-06-click-through-labs-design.md`, makes every lab action an app
  button with its reason and depth, splits the freeze, exports a testing kit from any state, gives
  authored Python a scrubbed environment, and adds `watch` and the request waterfall beside the
  customer map. Phases 1 to 5 are built. Phase 1 is published in Studio build `565356bf`. Phases 2
  to 5 are on `main` with local tests, CI and browser fixtures only: no development-account or event
  run has exercised them, and no Studio build carries them until phase 6 re-pins. Phase 2 writes a run journal record for
  every command, runs the Customer impact buttons through `lab_actions.py` (whose registry holds
  every click-path action) and serves the journal, the newest kit and the earned solution grader.
  Phase 3 wrote each lab's cards in
  `labs/<NN>/actions.json`, their rules in `workshop/labs/action_cards.py`, and
  `scripts/render-lab-actions.py`, which renders `docs/behind-every-button.md`. The Studio
  guide no longer carries that page: the app shows each card's text in place. Phase 4 is the click-through app: every
  task is cards with Why, Behind the scenes and Go deeper, the forms, the Do next bar that owns the
  one filled action, the story strip, the trace and journal, the grader playground, both answers
  side by side and the kit download. `test:e2e:clickthrough` drives a Midweek click-through against
  a fake relay to the testing kit. Phase 5 adds `workshop/live/observe.py`,
  `workshop.py watch <lab>`, `GET …/<lab>/mechanism` and **How it breaks**. The Code Editor instance
  role's `aws/spans` read is Studio `5f99447`, which published builds carry (it is an ancestor of
  Studio `55208cb`). Development-account evidence from
  one pair, not an event: on `dat432-ct-rehearsal`, one Midweek comparison pair at source `2814e349`
  (backend revision overridden to the Runtime's `fd483e11`, since `agents/` is unchanged) read 105
  agent tool spans from `aws/spans` as the Code Editor instance role, with delivery lag min 0.17 s,
  median 2.59 s and max 4.89 s and a Database Insights delay of 1 to 7 s. `watch` printed
  \"Sessions: after the comparison.\" throughout and `live midweek inspect` refused during it.
  `logs:StopQuery` was refused because it does not support log-group scoping; a Studio template fix
  follows. Still owed: whether `OldestReplicationSlotLag` and `TransactionLogsDiskUsage` follow the
  logical `orders_cdc` slot and whether the two Database Insights counters and the `db.user.name`
  filter answer (the phase 5 plan's Task 8 runbook); a button-driven run of all three labs on that
  stack; phase 6 (the Studio guides rewritten and re-pinned, local only so far); and the timed human
  rehearsal.
- **Python editors in the app.** `grader.py` (Evaluate) and the marked block of `evaluator.py`
  (Prove recovery) are edited in the left panel, with the practice cases, the check's verdicts and
  hints, and the solution as a confirmed action; the Studio guides use them, and the 15 and 16
  November event walks did. The box is a plain text area with Tab indenting, without highlighting
  or Python checking before a save; `check` is the first thing that runs the code. The hints are
  drafted from the cases and the starters and want a facilitator's read.
- **Guided panel.** `docs/superpowers/specs/2026-10-08-guided-panel-design.md`. The guided view
  is the only participant view (the full-card view and its `?guided=1` flag are gone): one step at
  a time, folds that ease (`guided-motion.ts`, `use-smooth-height.ts`, which starts each ease in
  the frame that saw the change, and `test:e2e:motion`, which also fails on an ease that waits
  two frames). The next card opens only after the finished card above it has folded and settled
  (`holdFold`, `foldSettledAt`), in the place it keeps, and fades in without rising. Controls
  hold still under the pointer: Lab 101 keeps one height with Back and Next in fixed places;
  Write skill, Validation, the rubric line and Choose the fix hold room for their longest
  feedback, so a pick never moves what is under it; the example cards keep the state the
  participant left them in; and a grader or recovery trap scrolls into view only on a pick. A
  command the participant waits on (Run live comparison, and the commands `wait-time.ts` names;
  in Customer impact only Start incident) folds at once to a one-line live row when the
  participant can go on beside it (`guidedMovedOn`), which for both is the moment it is pressed.
  The row gives the time so far against the usual time first, then what the run is doing
  (`live-rows.ts`, `commandClock`, `comparisonLiveLine`, `startLine`): "1:12 so far, usually
  about 3 min, step 2 of 5: …", "2:14 so far, usually 3 to 4 min, both runs are investigating, 0
  of 2 answers graded", and "longer than usual" past it (`LONG_RUN_SECONDS` for a run, 240 s for
  the reviews, which count from the newest answer and give the runs' time beside them), so a
  narrow row cuts the words, never the time. Screen readers skip the clock, since the row takes
  focus when the card folds. The row keeps the card's controls inside it and becomes the finished
  row at the same height, so nothing above the participant folds later. Opened, a run's row never
  grows shorter while it stays open, and holds unseen room for its reveal, so the result arriving
  inside it moves nothing below. Four things make that true (`action-card.tsx`,
  `customer-incident.tsx`): the row's title keeps its width and the line beside it has no width
  of its own, so a long line is cut short instead of wrapping the title (12 px taller while
  live) or widening the column until it scrolls sideways; the held box is its own formatting
  context, so a first child's margin is inside the height held; the browser may not anchor the
  scroll inside the held box, or content rising within it scrolls the column by as much; and
  Customer impact's Reset the run link, which sits between the steps and the bar, leaves when
  Start incident is pressed (it cannot be used while a command runs) and comes back only if the
  start fails, where it used to leave at the confirmation and lift the bar 60 px; the title
  row's Reset is there throughout. The incident's notice above Write skill's and Evaluate's
  steps (`IncidentStatus` in `week-workspace.tsx`) holds the tallest height it has had on that
  task and ends on a closing line: it used to shrink and leave at the confirmation, lifting the
  answers under the pointer 173 px. Before the run's Start incident record arrives (about 12 s
  after the press on the 12 November event), it keeps the record's wait row as an invisible
  copy (`data-wait-reserved`), so the record's arrival moves nothing; it used to grow there and
  push Write skill's choices down 39 px. The fake host's `recordAfterMs` holds the record back
  that long, and `test:e2e:motion` watches an answer from the notice's first second to the
  capture. A row whose state flickers stays live for 3 seconds before it
  opens; its one polite status announces the finish once, as "{Title} finished. {result}": a row
  that ended before its result line was read says "{Title} finished." and then the result once it
  arrives (`row-announcement.ts`), so Friday's Try order again reads its `COMMITTED` line, never
  "finished. Finished". A finished row holding a Predict first reveal the participant has not
  opened shows "Compare with your prediction" (or "See what happened" when they did not predict)
  beside its line until they open it: Start incident and Finish run for minutes, so the
  participant is usually on another task when the reveal arrives. What was read is kept in this
  browser (`agenteats-learning-read:<lab>`, cleared by Start over), so leaving the task or
  reloading keeps the pointer. A Choose the fix reveal gets none, since it repeats the reason read
  when choosing. Nothing opens by itself, which would move the bar below it. `scripts/stable-controls-acceptance.mjs` samples each control's box every frame and fails
  `test:e2e:motion` and `test:e2e:walk` when one moves more than 4 px once visible
  (`STABLE_COLLECT=1` lists every move). One
  Behind the scenes and Go deeper per task, and Predict first and Choose the fix
  (`learning-checks.ts`; Midweek's copy is the prototype's, Friday's and Sunday's are written from
  their runbooks and await review). What your skill changed is built; its 21 check lessons
  (`check-lessons.ts`), drafted from the rubrics, were reviewed on 8 October 2026 and three were
  corrected (Sunday's VACUUM wording, Midweek's restraint). Start incident shows its stages from
  what the run records (`start_progress.py`, the live route's `start`, `start-progress.ts`); they
  have local tests only, and one development-account Aurora run per lab is still owed. Not built:
  the left panel as each step's read-me with a picture of it (and the step's own Stuck? there) and
  the PostgreSQL line per action.
  `GuidedTile` keeps its children mounted across folded and open states; the loader's result
  and control identity survive both transitions, covered by the browser suites.
  Studio build `3c21fcf5` (Studio `128223c`, source `cf91be0d`) carries the guided view, What your
  skill changed and guides rewritten for them.
- **Your week so far.** Built from the approved prototype (Design canvas, "5 · Your week"), with
  unit tests and a fake-host browser run (`test:e2e:clickthrough`); the 12 October test event
  showed it after all three labs (3 of 3 recovered, 21 of 21 checks with the skills, 8 without)
  and the Studio Wrap-up shows that capture. Download available kits saves kits already
  exported, one ZIP per lab, so a browser may ask once to allow several downloads. Save as image is
  not built.
  After a Fast track it uses the Evidence trail's rule (`solutionWrote` on `evaluator.py`) to say
  whose recovery check ran: the card, Copy summary and Download summary say "Fast-tracked: the
  solution's recovery check was used" and add that this does not show the participant's own check
  rejects an incomplete fix, and the headline counts only the participant's own checks ("None
  yet" when there are none, "(fast-tracked labs not counted)" beside the label). A record that
  cannot be read (the fast-track list, the receipt, the journal or the files) leaves the origin
  unknown: shown neutrally and never counted as the participant's.
- **Design review, 9 October 2026.** A dual-agent review of all six Midweek tasks scored the
  app 24 of 40 (state clarity and error recovery weakest). Built, with local tests and fake-host
  browser runs only: commands that touch only the participant's files hold only the authored lock
  (the checks run during Start incident, and an early Freeze saves at once and freezes once the
  incident is captured) and a busy press names the card holding the lock;
  Customer impact is done only on the current run and until it is reset (`impactSeen`): Next
  records it, and so does leaving by the stepper, a link or an address once the run's symptom is
  confirmed (`impactLeftOnRun`, an effect in `WeekNotebook`; Next records the run only when
  the incident is confirmed on it, `impactOnNext`, and without a confirmed incident read Next,
  never the leave effect, takes the current run's confirmed receipt as the confirmed symptom,
  `symptomRun` with `receiptCounts`; a step that finishes while a later step's completion plays
  is not announced, `completionToMark`), Write
  skill also needs a current freeze, and the task heading says what the run observed
  (`observedHeadline`); recovery requirement marks read Not demonstrated while the check refuses a
  recovery that should pass; a failed live read keeps the last state with Retry now; Evaluate lists
  what Run live comparison waits for; starting a lab over (`start-over`, now the title row's Reset). Editing room: Save
  pinned under each editor (the check stays the card beside the panel, which already saves a
  draft first), text boxes that grow with their text (`use-auto-height.ts`) so only the panel
  scrolls, each section's prompt cut to its first sentence, Midweek's sections as tabs, the
  expected behavior prefilled in every lab and folded to one row after the rubric line, a
  **Show** switch in Prove recovery (Both, What it reads, evaluator.py), a refused must-pass case
  opened under the code, and the map folded to its summary bar by default on phones. Return to
  customer keeps the Answer card first until a receipt answers it, with an interim answer that
  names the missing evidence and links to Operate; the kit buttons are **Export and download
  Midweek kit** (per lab) and **Download available kits**. The filled action's colour is option E of the maintainer's choice of 9
  October 2026 (`DESIGN.md`): white on `#CC4700` in light, `#1D1D1F` on `#FF6200` in dark, every
  label and edge passing AA, so the browser suites' axe scans accept no contrast finding; the deck
  and guide screenshots of orange buttons predate it. The review's two losses of the live controls
  on the event host match what the 11 October test event reproduced: the CloudFront WAF's
  `WorkshopAppApiRateLimit` (300 `/api/` requests per 5 minutes per IP) blocked a participant
  using the app as designed, at about 80 requests a minute; the Studio template now allows 3000.
- **Remaining participant-flow work.** The hosted event exercised the six-step app and workspace
  loaders. Evaluator isolation remains separate future work (the coding coach shipped without it;
  see its item); see `docs/superpowers/specs/2026-09-28-participant-flow-redesign-design.md`.
- **Layout follow-ups.** The existing app was exercised in the hosted event; the new polish
  still needs next-deployment acceptance. From 1024 px the lab page is a fixed-height shell whose
  columns scroll. Since 14 November 2026 its header is one row at every height (the title at
  `xl` with the promise and the run clock beside it, the controls at the right; they wrap under
  the title below about 1200 px), so the title no longer steps down by height; only the grid's
  margins still do, at 760 px or less (a 15.6-inch Windows laptop at 125% or 150% scaling, about
  1536 by 740 or 1280 by 600). The stepper under it names each done step's result
  (`step-results.ts`; Customer impact's line names the failure once this run's own order has shown the symptom
  (remembered for the run), and the lead customer's failure only once the
  current run has seen that customer fail or recover, so Next: Write skill pressed while Start
  incident still measures healthy traffic shows no line, and after recovery it keeps the failure and dates it:
  "Checkout failed at incident start", "Restaurant timeout at incident start" and, for Sunday,
  "Kitchen not notified at start", each with the short form "<failure> at start", so no visible
  recovered form lacks a time and none reads as the current state; Sunday's full line drops
  "incident" because its failure label is the longest and the six full results no longer fit one
  row at 1280 px with it, which `test:e2e:walk` found on 19 November, and `test:e2e:walk` now also
  holds the Customer impact result to /\bat (incident )?start$/ wherever it is visible; the
  fit measurements below are of 14 November's failure labels, and on 19 November, on Node 22
  against the candidate's build, the walk passed all three labs with the full lines on one row
  at 1280 px, the short lines at 1180 px and the existing form at 1024 px; measured against the fake host on 14 November with all six steps done, the
  full lines fit one row from 1280 px in all three labs (Sunday's are the longest, with 24 px
  connectors against a 12 px minimum) and would run 20 px over at 1180 px and 176 px over at
  1024 px, and in Stage mode 19 px over at 1280 px. So each result has a short form, and
  `LabStepper` fits the lines to the bar: one layout effect compares the row's `scrollWidth` with
  its `clientWidth` and steps `data-fit` from `full` to `short` to `names` (`fitStep`), starting
  from `full` again whenever a line, a step's state, the open step, the bar's width (a
  `ResizeObserver`) or Stage mode (a watch on `data-stage`) changes. Before the
  first measure, and in the page the server sends, `styles.css` shows the short lines below
  1280 px (below 1440 px in Stage mode). Measured on Sunday: short lines from 1024 to 1279 px and
  full from 1280 px; in Stage mode names at 1024 and 1080 px, short from 1180 px, full from
  1440 px. Below 1024 px the folded bar names the open step's result. `test:e2e:walk` holds the
  bar to one row at 1280, 1180 and 1024 px, plain and in Stage mode, where the stylesheet's
  breakpoints choose the form, and to the widest form that fits when the bar itself is squeezed
  on a 1440 px window, which only the measuring can answer; and the check strip to no
  cut word at 1280 and 1024 px (it scrolls inside its own box below about 1250 px).
  The columns were measured on 8 October 2026, before the one-row header, against the fake host at 1280x600, 1366x650, 1536x740, 1512x860 and
  1728x1000 for all six tasks of the three labs: no sideways scroll, the left panel always fits,
  and every first action shows without scrolling from 740 px; at 600 and 650 px only Check my
  skill (after writing) and Operate's repair (under Choose the fix) need a scroll.
- **Multi-pair rehearsal.** Before three or five pairs, or pair concurrency above one, becomes a
  default, prove incident stability and measure latency, throttling, failures, cost, duration and
  model quotas. The hosted event exercised one pair per lab only. The agent's reader login,
  `agenteats_live_reader`, allows 24 connections (`CONNECTION_LIMIT` in
  `scripts/provision-live-agent-reader.py`, 23 October 2026): 12 for each of the two runs a pair
  can investigate at once. It is a role limit, not instance capacity: the cluster pins
  `max_connections` to 500 on every instance class (Midweek's Proxy may take 400), so a larger
  instance adds none. Provisioning raises a login created earlier to the limit with `ALTER ROLE`
  and still refuses any other drift (`test_provision_live_agent_reader.py`; local only, no
  cluster has run it). During the 5-pair run, record that role's peak connections in
  `pg_stat_activity`, then set the limit to about twice the measured peak.
- **Coding coach and evaluator isolation.** The optional coach retains its deny rules and
  manual permissions. It cannot silently become the assessed participant. On 7 November the
  authored-code paths (`check`, `submit`, `finish`, focused graders and exported kit checks)
  were connected to one OS sandbox in `workshop/exercises/sandbox.py`. Linux bubblewrap runs
  UID/GID 65534 in private user, mount, PID and network namespaces, drops capabilities, forbids
  nested user namespaces, mounts only the interpreter, libraries and copied inputs read-only,
  and provides 16 MiB scratch. Hard limits bound CPU, output, file descriptors, processes,
  768 MiB data and 1.5 GiB address space (margin for a Midweek run of four hours, which was
  not measured against the earlier 256 MiB; `gate_child.hard_limits` holds them for every
  path). macOS development uses Seatbelt for file, network and process restrictions with the
  same timeout/output limits, but no memory hard limit. Neither path falls back to unrestricted
  execution.
  `scripts/check-python-sandbox.py` is required at bootstrap and in CI; it tries synthetic
  credential reads, host/input writes, a listening loopback socket and a child process. Local
  macOS and an isolated Ubuntu 24.04 VM passed.
  On 8 November all seven Linux checks also passed on Amazon Linux 2023.12.20261012 packages
  (bubblewrap 0.12.0, python3.13 3.13.15, kernel 6.18.41 aarch64), as a non-root user through
  a virtualenv, in a Finch container with `/proc` unmasked. A failed probe prints the fixed word
  `PythonSandboxUnavailable` and bubblewrap's own stderr, and the editor template's
  `signal_stack` reports that word in the stack's failure reason
  (`test_a_sandbox_probe_failure_is_named_in_the_stack_reason`).
  Ubuntu CI grants user namespaces only to the bubblewrap launcher through its AppArmor
  profile; it does not disable the host restriction. On event hosts built from the event AMI,
  `check` and `submit` ran in the sandbox on the 15 and 16 November walks, and on 16 November
  the coach opened in a Code Editor terminal (Claude Code 2.1.311 on Bedrock, manual mode) and
  answered as its page describes. An interrupted Finish still needs deployed validation. A
  coach install failure never fails the event.
- **Shared eval-loop proofs still owed.** Expert review of calibration and provisional
  response labels; private varied held-out agent evaluation; deployed browser uploads
  (extension file chooser blocked acceptance); a fresh-participant walkthrough and timing.
  Fresh authored-rubric capture/comparison, authenticated saved-file loaders, downloads and
  independent recovery passed for all three labs at `0d0e2ed3` in the development account.
  See `docs/evidence/shared-eval-aurora-2026-10-06.json`; do not call this an event or human run.
  The split freeze, OS sandbox and inspect guard have local tests only;
  the 6 October Aurora acceptance at `0d0e2ed3` ran the earlier order.
- **Console links.** The CloudWatch metrics link is a share-graph deep link built from
  documented names but an undocumented URL form (`#metricsV2?graph=~(...)`), which AWS may change
  without notice. `agenteats-app/src/lib/workshop/console-links.test.ts` pins the link's exact
  shape for each lab, so a change here is deliberate, but it cannot see a change on the console's
  side: only opening the link in a test event does. That dependency stays open. Database Insights
  (`#database-insights:`) and GenAI Observability (`#gen-ai-observability/agent-core`) open on
  their service pages, and the page names the writer beside Database Insights. On 11 October all
  three opened as the participant role in a test event: the metrics graph drew its three metrics,
  GenAI Observability listed the agent, a trace loaded with no service-map banner, and Database
  Insights opened Fleet Health (empty within 14 seconds, though the role read Database Insights
  through the API). The AgentCore Runtime is not linked: no per-agent console URL form is
  documented.
- **Proofs still owed.** Explicit user interruption (automatic timeout cleanup returned
  STOPPED); broader CloudWatch GenAI Observability pages; comparisons beyond one pair before
  any skill-effect claim. A hosted event must verify its own editor defaults, service-map
  banner fix and Sunday response path. The 6 October development acceptance confirmed the
  Code Editor launcher, terminal, participant folders, each lab's Start incident and its
  cross-step status, and customer probes. Sunday used a 480-second app wait cap: a healthy
  ticket after 2 seconds and a stalled failure after 30.1 seconds. Full-cap exhaustion was
  not forced. Repeated inject, Sunday with Friday still live and Reset still need deployed
  acceptance and timing. The Studio guides must be pinned to the source they describe.
- **Timed rehearsal.** One human run of all three labs from the final guides, timed with
  the Studio repository's `HUMAN_REHEARSAL.md`. The 5 October agent-led rehearsal measured
  machine time only (comparisons of 430, 429 and 597 seconds). Friday's 20-minute budget needs
  particular attention: its unavoidable waits put the critical path near 21 minutes.
- **Owner logins.** Lane owner processes use the operator login. Per-owner least-privilege
  logins are a recorded follow-up.
- **Sunday grading.** The 7 November authored challenge calibration includes the compound
  rubric and both incomplete repairs; two invalid reviews remain errors across the full suite.
  Independently review its labels and requalify Sunday's reference skill on varied compound
  cases; its older qualification used the delivery-only case.
- **Stuck? and Customer pulse copy.** The Stuck? lines (the most useful of the earlier Lab
  hints, one per task) and the customer posts were drafted from the runbooks on 4 October 2026.
  Review them with a facilitator, and watch which lines participants open in the timed
  rehearsal.
- **Managed evaluations, parked.** The 5 October 2026 development-account acceptance accepted 11
  of 12 managed reviews; every check specific to the managed path passed, including the retry
  after idle resets. `backend` stays the default. Reopen only with a new acceptance plan.
- **Rejected reviews.** Under either provider a reviewer's output can fail citation validation
  and leave a comparison incomplete: on 5 October one of six Sonnet reviews returned its
  citation arrays as comma-separated strings, and on 11 October one of ten reviews (Opus 5)
  left out two criteria's citation arrays. Citation validation stays unchanged. The backend
  provider now asks a rejected judge once more and logs each rejection with the reviewer's own
  message (`REVIEW_ATTEMPTS`, local tests only); the app names what happened and the next
  action, and recovery work does not depend on the comparison. A call Bedrock refuses with a
  transient error is a different failure: since 1 December 2026 the backend makes it again up to
  three times after jittered waits (`JUDGE_RETRY_PAUSES`, *Comparison resilience* above), on its
  own count. Open until a hosted event shows a refused judge call answered on a later call.
- **Managed evaluation experiment.** Phase 0 tests whether the backend judges can run as
  an AgentCore Evaluations code-based evaluator without changing their contract
  ([spec](superpowers/specs/2026-10-03-managed-evaluation-experiment-design.md)). The
  experiment remains separate from the optional direct-input integration described above.
  The Runtime writes its content-free completion record only
  when `AGENTEATS_COMPLETION_RECORD=1`, which only the experiment Runtime sets.
