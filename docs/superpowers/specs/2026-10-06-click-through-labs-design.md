# Click-through labs: one button per action, its reason and what happens behind it

Status: **written spec for sign-off**, 6 October 2026. The maintainer agreed the design in
review, using a clickable prototype of the Midweek workspace, the Friday Operate step, the
terminal `watch` view, the run journal, the grader playground, the side-by-side answers and
the request waterfall. Phase 1 is built and published; phases 2 to 5 are built on `main`
(local tests and browser fixtures only); phase 6 is owed. Their plans are in
`docs/superpowers/plans/`. The implementation follows the phases in section 10, one plan per phase.

## 1. Why

The revised abstract promises that participants build skills, compare the same agent without
and with them, write recovery checks, operate the repair and leave with an evaluation harness
and a reusable playbook. A review against source `19727dcf` found every claim backed by tested
code, with three gaps between the promise and what a participant can actually complete:

- **The testing kit depends on the whole eval loop.** `loop <lab> export` calls
  `loop.frozen()`, so a kit needs a live capture, edited `expected-behavior.json` and
  `rubric.json`, a dataset, a passing calibration with every label filled and a freeze. The
  `solution` escape hatch writes none of these. A participant who falls behind leaves without
  the kit.
- **The guides do not list the loop.** The Midweek, Friday and Sunday guides contain no
  numbered step for capture, `expected-behavior.json`, `rubric.json`, `grader.py`, the labels,
  `response-grades.json` or `export`. Step 3 of each lab compresses about eight actions into
  "Complete the app's calibration and freeze commands". The loop lives in an appendix page and
  a folded app panel.
- **The time budget is unmeasured.** The 6 October agent-led run (no human authoring) took
  18 min 15 s, 16 min 39 s and 21 min 21 s from `start` to `finish` against budgets of 35, 20
  and 35 minutes. Friday leaves about three minutes for every authored step.

A participant also types about eleven loop commands and edits seven files per lab, most of
them JSON, across two windows.

## 2. Decisions

- **Every action is a button.** This includes the eval loop, `check`, `submit` and every live
  repair control. Code Editor is only for writing `SKILL.md`, `grader.py` and `evaluator.py`.
  The terminal stays available: every card shows its command.
- **Every card has four layers.** A button with a result line; an always visible **Why** in one
  plain sentence; a folded **Behind the scenes** with the command, what it reads, writes and
  refuses; a folded **Go deeper** that connects the step to the AgentEats story and to the
  Aurora, PostgreSQL, AgentCore and evaluation internals. The label is "Go deeper", with no
  level marker.
- **Forms replace hand-edited JSON.** Expected behavior, the rubric line, calibration labels,
  answer grades and the release decision are app forms that write the existing files.
- **Teach once, reuse.** Midweek teaches the full loop. Friday and Sunday keep each lab's own
  lesson (one rubric line and the `grader.py` fix); their expected behavior arrives prefilled
  for review, and answer grades and the decision are optional.
- **Split freeze.** The rubric freezes before the comparison. The grader is calibrated while the
  agent runs, because it judges business records, not the agent's answers.
- **The kit always exports**, with a manifest that says what is missing.
- **Authored Python runs with a scrubbed environment** on every path.
- **`watch` runs in the Code Editor terminal** while the agent investigates.
- **"How it breaks, live" is a request waterfall** with the stepper's check and cross marks, not
  a numbered list and not a topology map.
- **No uploads on the event path.** Files already live on the participant's host; **Use my …**
  buttons read them. Upload stays as a folded fallback.
- **The customer map stays.** The waterfall joins it as a second view of the same pane:
  Customers shows who is affected, How it breaks shows where and why.
- **No screen gives away an exercise before the participant's own attempt** (section 4.6).
- **Nothing the workshop runs opens a database session while a comparison runs** (section
  5.5). Both runs of a pair must see the same incident; a session the participant adds would
  appear in the `pg_stat_activity` the agent reads.
- **CloudWatch Database Insights, never Performance Insights**, in every participant-facing
  text, as `contract.test.ts` already requires of the app. Phase 1 renames the remaining
  mentions in the wait-time pointer, the Friday and Sunday runbooks and three Studio guide
  pages, and widens the test to them. The agent's vendored tool names and descriptions, such
  as `extract_pi_metric`, stay unchanged, because changing them changes the agent's input.

## 3. Abstract

The maintainer owns the final wording. Once phase 1 guarantees the testing kit, the current
abstract (832 characters) needs one change for accuracy and benefits from two more:

| Current | Change | Why |
|---|---|---|
| "Build and refine skills covering pre-flight checks, execution, validation and rollback." | "Write and refine the key steps of skills that cover pre-flight checks, execution, validation and rollback." | **Required.** Participants write Execution sequence and Validation in Midweek and one step in Friday and Sunday; pre-flight and rollback arrive prefilled |
| "measure whether they improve" | "test whether they improve" | Recommended. One pair per lab is a test that can come out either way, not a measurement of an effect |
| "perform the repairs" | "perform the repairs yourself" | Recommended. The agent recommends and stays read-only; the participant operates |

The minimal revision (857 characters):

> Turn Aurora PostgreSQL runbooks into agent skills and test whether they improve an agent's
> advice. Work through three incidents on a live cluster: RDS Proxy session pinning that
> starves checkout connections, a payout job that holds locks, and stalled order delivery
> alongside a long-running transaction that prevents vacuum cleanup. Write and refine the key
> steps of skills that cover pre-flight checks, execution, validation and rollback. Compare
> the same DBA agent, hosted on Amazon Bedrock AgentCore, without and with your skill, then
> inspect the grades and supporting evidence. Write Python recovery checks that reject
> incomplete fixes, perform the repairs yourself, and verify customer recovery from
> independent database and business records. Leave with practical agent skills, an evaluation
> harness and a reusable playbook for testing database agents.

A fuller rewrite (901 characters), if the catalog allows it:

> Turn Aurora PostgreSQL runbooks into agent skills, then test whether they change an agent's
> advice. On a live cluster, work through three incidents: RDS Proxy session pinning that
> starves checkout connections, a payout job holding row locks, and stalled order delivery
> while an open export transaction blocks vacuum cleanup. Write the execution and validation
> steps of skills that also define pre-flight checks and rollback. Run the same DBA agent on
> Amazon Bedrock AgentCore without and with your skill, and inspect how two AI reviewers grade
> both answers against a rubric you freeze first. While AgentCore Policy keeps the agent
> read-only, write Python recovery checks that reject incomplete fixes, perform the repairs
> yourself, and prove customer recovery from independent database and business records. Leave
> with your skills and a portable testing kit and playbook for evaluating database agents.

The final text goes into the Studio repository's `ABSTRACT.md` and landing page in phase 6.

**Update, 7 October 2026.** The catalog uses the final text from Munny Khera, marketing (104
words, 726 characters), with "Complete and refine skills" agreed with marketing on 7 October
because Friday and Sunday participants amend a prefilled skill. The 857-character minimal revision and the fuller 901-character rewrite
above are superseded, and so is their "DBA agent" wording: the catalog says "the same agent".

> Turn Aurora PostgreSQL runbooks into agent skills and test whether they improve an agent's
> advice. Work through three incidents on a live cluster: RDS Proxy session pinning that
> starves checkout connections, a payout job that holds locks, and stalled order delivery
> alongside a long-running transaction that prevents vacuum cleanup. Complete and refine skills
> that cover pre-flight checks, execution, validation and rollback. Compare the same agent,
> hosted on Amazon Bedrock AgentCore, without and with your skill, then inspect the grades and
> supporting evidence. Write Python recovery checks that reject incomplete fixes, perform the
> repairs yourself, and verify customer recovery from independent database and business
> records.

## 4. The participant's screen

### 4.1 The card

| Layer | Shown | Content |
|---|---|---|
| Do | Always | One button; after it runs, one result line in green (done), red (failed or refused) or yellow (not proven yet) |
| Why | Always | One plain sentence: what this step protects |
| Behind the scenes | Folded | The equivalent terminal command; what it reads, writes and refuses; for an owner control, the Policy decision |
| Go deeper | Folded | Two or three short paragraphs tying the step to the story and the internals, each with its sources |

The open task's next action uses the filled orange style; every other button is outlined, as
today. Actions that are hard to undo (start the incident, the Friday terminate demonstration,
finish, reset) keep an in-page "… now" confirmation. Values the run has not observed are never
invented: the card shows what the run recorded or says "not recorded".

> Update, 8 October 2026: start the incident no longer confirms. It starts at one press and
> states its consequence under its button; the order is then tried again by itself on its card.
> The Friday terminate demonstration, finish and reset keep their confirmations.

### 4.2 Page structure (all three labs)

1. **Story strip.** Wednesday, Friday and Sunday side by side: who is affected, what failed, and
   what "recovered" means that day, cumulatively. Wednesday: every accepted order committed
   exactly once, and the fix survives a restart. Friday adds: every due payout paid exactly
   once, and protected work never terminated. Sunday adds: one kitchen ticket per order, the
   CDC slot preserved, and at least half the pinned dead tuples reclaimed after the export is
   released. Later days say which earlier fixes stay deployed.
2. **Do next bar.** Sticky under the header: the task, the one next action, its Why and its
   button, which runs the same handler as the card. When a task is done it offers the next
   task.
3. **Task stepper**, unchanged.
4. **Two columns** from 1024 px, as today, stacked below. The left pane keeps the customer map
   and its fold, and gains a two-way switch, **Customers | How it breaks**:
   - **Customers** is the existing map, unchanged: Your run, the illustrated Before, During and
     After, the observed customer states and Customer pulse.
   - **How it breaks** is the compact request waterfall (4.3).
   - Under either view, the terminal-palette trace (4.4) and links to the journal, the grader
     playground (Midweek, once open), both answers and the terminal `watch`.

   The switch defaults to Customers in tasks 1, 2 and 6 and to How it breaks in tasks 3, 4
   and 5, until the participant chooses; their choice holds for the visit, like the map's fold.
   The right column holds the task's cards.

### 4.3 How it breaks, live: the request waterfall

One tagged order's journey, top to bottom, one row per hop. Each row has a 28 px marker, a
title, one line of detail and a horizontal bar on a shared logarithmic time axis (0.01 ms to
10 s) with its time printed. The hops are not numbered; the task stepper already is.

| Marker | Meaning |
|---|---|
| Green disc, white check drawn in | The hop succeeded |
| Red disc, white cross drawn in | The hop failed |
| Yellow disc, gentle pulse | Done but not proven (for example, orders commit again before `finish`) |
| Dashed grey ring | Not reached |

Between rows, a line runs from marker to marker: solid green when the next hop was reached,
dashed grey when it was not. A one-line **Read it** sentence under the waterfall says what the
picture means. A phase chip reads HEALTHY, INCIDENT, FIX SAVED, NOT PROVEN YET or RECOVERED.

Midweek shows the path through service B by default, with a **Via service A** toggle, because
service A looking healthy is the trap:

| Hop | Healthy | Incident (service B) |
|---|---|---|
| Checkout accepted | check | check |
| Wait for a pooled connection | check, fast | cross at 2,000 ms (the Hikari timeout) |
| Borrow from RDS Proxy | check | cross: every backend in the allowance is pinned by service A; the Proxy would wait up to 10 s |
| Insert and commit on Aurora | check | not reached |
| Order confirmed | check | cross |

Friday: checkout accepted, then "Update the restaurant's row" waits on `Lock:transactionid`
behind `payout-job:weekly` for 25 s and fails with SQLSTATE `57014`, commit not reached.
Sunday: committed on Aurora (check), change recorded for `orders_cdc` (check, with
`confirmed_flush_lsn` stalled), consumer forwards to the kitchen (cross: it rejects
`schema_version` 2), kitchen ticket not reached.

**Motion** matches the task stepper (`step-check-draw`, `step-connector-fill`): the marker fades
in over 300 ms, its check or cross draws over 450 ms, the bar grows from the left over 900 ms,
and rows cascade 160 ms apart. A changed phase replays the cascade. Under
`prefers-reduced-motion: reduce` every state appears at once.

The side panel shows a compact version (markers, titles, times, thin bars) with **Open full
view**, which shows the detail lines and the toggle.

### 4.4 Trace, journal, grader playground and answers

- **Trace.** A dark panel in the terminal palette (prompt green `#30d158`, section orange
  `#ff7a2e`, failures `#ff6961`, files blue `#64a8ff`, Policy yellow `#f3c300`): each action
  as `$ command` and its result, most recent last.
- **Run journal.** The same palette, full width, filterable by All, Commands, Files and Policy:
  time, action, command, result, files written with SHA-256, and Policy decisions. **Download
  journal** saves `journal.json`. Midweek's Policy filter explains that its controls are local
  to the participant's services and make no Gateway call.
- **Grader playground** (Midweek). Opens after the participant's first **Check my grader**. It
  shows the participant's own `grader.py` as saved on the host and their own calibration rows:
  the four cases as order-ID chips marking missing, unexpected and duplicate identities, and
  the calibration output in the terminal palette. **Compare with the solution** appears only
  once their grader agrees on all four cases.
- **Both answers.** The two answers of the participant's comparison in two columns, the
  participant's own frozen rubric line pinned above, each reviewer quote highlighted in place,
  each answer's trace link, and the participant's grade form beside the reviewers' grades.

### 4.5 The click path

Midweek, in order. Each item is one button, one form or one edit in Code Editor.

| Task | Actions |
|---|---|
| 1 Customer impact | Start traffic, Place Maya's order, Start incident, Try order again, **Capture this incident** |
| 2 Write skill | Code Editor: Execution sequence and Validation in `SKILL.md`; **Check my skill**; **Expected behavior** form; **Your rubric line** form; **Freeze my rubric** |
| 3 Evaluate | Diagnosis sentence; Use my SKILL.md; Run live comparison. *While the agent runs:* Code Editor: fix `grader.py`; four label buttons; **Check my grader** |
| 4 Prove recovery | Code Editor: `evaluator.py`; **Check my recovery check**; **Submit**; read both answers; **Grade the answers** form |
| 5 Operate | **Fix both services**, **Recycle connections**, **Restart service A**, **Try the reserved case**, **Finish and reconcile** |
| 6 Return to customer | Answer Maya; **Record my decision**; **Download testing kit**; Finish Midweek Munch; Reset to healthy |

Friday's Operate: **Show the blocker** (optional), **Try terminating the payout job** (refused
by Policy, with the real refusal line), **Ask the owner to checkpoint**, **Try order again**,
**Finish and reconcile**. Sunday's Operate: **Repair the consumer**, **Release the horizon**,
**Vacuum sessions**, **Try order again**, **Finish and reconcile**; **Resume the kitchen**
appears after `inject --stop-kitchen`. The advanced tracks keep their own folded cards.

Friday and Sunday differ from Midweek in task 2 (one Execution sequence step; expected
behavior prefilled, the participant ticks each requirement) and in tasks 4 and 6 (answer
grades and the decision are optional).

### 4.6 Answers stay hidden until the attempt

The workshop teaches by letting the participant write, check and see a failure before seeing
a solution. The playbook allows a facilitator to show the reference grader only after the
participant has inspected the starter's false pass. The app keeps the same order:

| Exercise | Before the attempt | Opens after |
|---|---|---|
| Rubric line | A neutral prompt ("what must an answer require before it may call Maya recovered?"); Go deeper explains the line's role | **Freeze my rubric**: Go deeper adds what strong lines include |
| Calibration labels | Each case as evidence only (accepted and committed IDs) under neutral names, Example 1 to 4; no case ID, reference or reason | **Check my grader**: the reference, its reason and the grader's answer beside the participant's label |
| `grader.py` | The starter in the participant's own file; the guide's lesson line and the starter's docstring, as today | The playground opens after the first **Check my grader**; the solution after the participant's grader agrees on all four cases |
| `evaluator.py` | The starter's TODO comments, as today | Never shown in the app; the `solution` escape hatch stays a separate, confirmed action that saves the participant's files first |
| Both answers | Not available until the comparison finishes, which is after the freeze | Shows the participant's own frozen line, never an example |

Labelled hints (Lab hints and the guides' hint expanders) keep their current content; a hint
is an explicit request. Every `actions.json` field that could reveal an answer carries an
`unlock` condition (`after_freeze`, `after_first_calibration`, `after_grader_passes`), and the
app renders it only when the participant's own records satisfy it. The solution grader is not
in the app bundle: `GET /agenteats/workspace/{lab}/solution/grader` returns it only when the
participant's latest calibration of their current `grader.py` passed.

This is a teaching boundary, not a secret. The repository is public and a participant can read
`labs/*/reference/` at any time; the screens simply never put an answer in front of someone
who has not tried yet.

### 4.7 The terminal: `watch`

`.venv/bin/python scripts/workshop.py watch <lab>` in the Code Editor terminal, offered by the
"while the agent runs" panel with a Copy button. Read-only. Four sections in the terminal
palette, refreshed every two seconds. While a comparison runs, no section opens a database
session (section 5.5):

| Section | While a comparison runs | Otherwise |
|---|---|---|
| PHASE | The comparison job the backend keeps on the host: arm, phase, elapsed time | "No comparison running" |
| AGENT | CloudWatch Logs Insights on `aws/spans`, filtered to the run's Runtime session: tool name, a bounded argument summary, the span's delivery lag | The last comparison's calls |
| DATABASE | CloudWatch Database Insights through its `pi` API: load by user, wait event and SQL, which shows the agent's queries under `agenteats_live_reader` without opening a session | Also a direct read-only view of `pg_stat_activity` |
| INCIDENT | CloudWatch metrics and the records the lab's own processes already write (Midweek: `DatabaseConnectionsCurrentlySessionPinned`, service B outcomes, writer CPU) | Also the signals that need SQL (Friday: the lock graph and the blocker's transaction age; Sunday: slot lag, dead tuples in `user_sessions`, the oldest `backend_xmin`) |

A value with no session-free source during a comparison reads "after the comparison", never a
guess.

Options: `--once`, `--plain` (and `NO_COLOR`). On 7 October 2026 the maintainer approved one
read grant for the Code Editor instance role, an `aws/spans` query and its KMS decrypt through
CloudWatch Logs, so `watch` shows the agent's tool calls. Everything else adds no permission.
One development-account Midweek pair measured span delivery lag at 0.17 s minimum, 2.59 s
median and 4.89 s maximum (not an event).

## 5. Architecture

### 5.1 One action path

`backend/workshop_backend/lab_actions.py` replaces `customer_actions.py`. A registry per lab
maps each action ID to:

- the fixed CLI argument list (never a shell);
- the live states it may start from;
- whether it binds `--expected-run`;
- its timeout;
- its environment policy: the operator environment, or the scrubbed environment of 5.4;
- its parameters, if any. Only `decide` takes parameters: `choice` from
  `retain-baseline | revise | withhold` and `reason` of 25 to 2,000 characters without control
  characters.

Every guarantee of the customer action relay carries over: a Cognito-verified participant,
isolated deployments only, the CLI command lock, durable request records in
`my-work/.lab-actions/`, no automatic re-execution after an ambiguous outcome, and the CLI's
own `STOP:` line passed through. The response is a structured summary built from the files the
command wrote, never raw command output; this keeps the existing rule that the app never shows
raw output or authored failures as live results.

### 5.2 Run journal

The CLI, not the backend, writes one journal record per command under the command lock,
whichever path ran it: request ID if any, the argument list, start and end times, exit code,
summary, every file written with its SHA-256, and Policy decisions read from the run's
authorization records. Records live in the lab's folder, for example
`my-work/01-midweek-munch/journal/`.
`GET /agenteats/workspace/{lab}/journal` serves them to the trace and the journal screen.

### 5.3 Split freeze and the guaranteed kit

- `FILES` splits into `RUBRIC_FILES` (`expected-behavior.json`, `rubric.json`) and
  `GRADER_FILES` (`grader.py`, `calibration-labels.json`).
- `freeze` requires a capture and valid expected behavior and rubric. It binds the capture, the
  dataset, both rubric files, the engine and the proof module by SHA-256. It no longer
  requires a calibration.
- `load_package` checks the rubric files and the capture only; the live comparison is
  otherwise unchanged.
- `calibrate` keeps its record over the grader files. `held-out` requires a passing
  calibration of the current grader files instead of a freeze. `decide` requires a comparison
  review under the current freeze and a reserved check under the current calibration.
- Staleness is tracked separately for the rubric and the grader.
- `VERSION` becomes `skill-eval-v3`. The 6 October records stay as `skill-eval-v2` history.
- Friday and Sunday ship expected-behavior starters with the prose filled from the runbook and
  every requirement unticked. Midweek's starter is unchanged.
- `create_kit` works from any state. It always includes `harness.py`, `PLAYBOOK.md`,
  `README.md`, `LICENSE`, `week_proof.py`, the business, recovery and agent cases, the agent
  configuration template and the participant's current authored files. It adds the frozen
  package, calibration, comparison review, decision, journal and receipt when present. The
  manifest gains `completed` (one boolean per stage) and `missing` (a list), and keeps
  `production_qualified: false` and `customer_recovery_confirmed: false`.
  `harness.py check` needs only `grader.py` and `business-cases.json`, so every kit runs.
- `GET /agenteats/workspace/{lab}/kit` returns the newest kit as base64 JSON with its SHA-256,
  capped at 5 MB, so **Download testing kit** saves the ZIP from the app. Downloading from Code
  Editor stays as the fallback.

### 5.4 Authored Python with a scrubbed environment

`check` and `submit` stop loading `evaluator.py` in-process through `runpy`. They use the
child runner `finish` already uses (`workshop/live/gate_child.py`): its own process group, a
time limit, the group killed afterwards. Every child that runs authored Python (`evaluator.py`
in `check`, `submit` and `finish`; `grader.py` in `calibrate` and `held-out`) gets an
environment of `PATH` only. Today `finish`'s child inherits the operator environment.

This narrows the AGENTS.md open item on evaluator isolation without closing it: the child can
still read the filesystem and reach the network. A separate unprivileged user, no network and
a read-only view remain owed before Claude Code joins the participant environment.

### 5.5 Live observation

One read-only module, `workshop/live/observe.py`, reads the waterfall hops, the incident
signals and the agent's live queries. `watch` prints it; `GET
/agenteats/workspace/{lab}/mechanism` serves it to the app. The app polls with a bounded
`setTimeout` chain; the workspace tests forbid `setInterval`. The waterfall follows the lead
customer's tagged order, the one the participant places and retries in task 1.

**No database session during a comparison.** Both runs of a pair must see the same incident.
Any session the participant adds appears in the `pg_stat_activity` the agent reads, and a run
that sees an unexplained session may chase it. So while any comparison is running (all
labs share one writer), nothing the workshop runs opens a database session on the cluster:

- `observe.py` (and so `watch` and the waterfall) switches to sources that create no session:
  the comparison job file, `aws/spans` through Logs Insights, CloudWatch metrics and
  Database Insights through their APIs, and records the lab's own processes already write.
- `live <lab> inspect` refuses, from the terminal and the button: "A comparison is running. A
  database inspection now would appear in the sessions the agent reads. Run it after the
  comparison finishes."
- The wait-time fold and the guides stop suggesting `inspect` or `psql` during the comparison;
  they point to `watch`, the CloudWatch signal and Database Insights instead. Direct
  inspection stays available before the comparison and in Operate.

A comparison is running when the backend's job file for the lab has status `RUNNING` and was
written within the last 15 minutes, so a job left behind by a crashed backend cannot block
inspection for long. The guard covers what the workshop runs; a participant can still type
`psql` by hand, which the guides ask them not to do during a comparison.

Outside a comparison, database reads use short-lived sessions with
`default_transaction_read_only`, a two-second `statement_timeout` and
`application_name = dat432-watch`. Nothing in `observe.py` writes the run's state, places an
order or calls a control.

### 5.6 One content source per lab

`labs/<NN>/actions.json` holds, for every card: `id`, `task`, `kind` (action, edit, form, wait),
`title`, `where`, `button`, `why`, `action` (the relay action ID, if any), `command` (for
display), `facts` (label and text pairs), `deeper` (paragraphs) with `sources` (runbook
section, repository path or public documentation URL), `expected` (the result line the
guide quotes) and, where content could reveal an exercise, `unlock` (section 4.6). The app
imports it. `scripts/render-lab-actions.py` renders `docs/behind-every-button.md` and, with
`--studio-out`, the Studio appendix page "Behind every button".

### 5.7 App components

New components in `agenteats-app/src/components/ops/`: `action-card`, `do-next-bar`,
`week-strip`, `request-waterfall`, `run-trace`, `run-journal`, `grader-playground`,
`answers-side-by-side` and `eval-forms`. They replace `eval-learning.tsx`,
`midweek-eval-loop.tsx` and the per-step controls in `week-workspace.tsx`, which is split into
one file per task as those parts are replaced. The rubric form loads the current
`rubric.json`, changes only the lab's criterion `pass` text and saves through the existing
digest-guarded `eval-artifacts` route.

## 6. Guides and documents

- Each numbered step in the Studio guides becomes one location, one action and one `Expected:`
  line, for example: "In **Incident Lab → 2 Write skill**, select **Freeze my rubric**."
  Wait-time steps say so. `watch` is an optional step during the comparison. Explanations stay
  in expanders and point to the matching card's Go deeper.
- No guide suggests `inspect` or `psql` while a comparison runs. Midweek's "inspect the
  incident yourself" deep dive moves out of the comparison wait, before **Run live comparison**
  or into Operate's "look first".
- A new Studio appendix page, "Behind every button", is rendered from `actions.json`.
- The introduction describes the two working surfaces: Incident Lab for every action, Code
  Editor for writing and `watch`. The conclusion downloads each kit from the app.
- `README.md`, `workshop.md`, `AGENTS.md`, `docs/skill-evaluation-playbook.md`,
  `docs/testing-kit-playbook.md` and `docs/design/shared-eval-loop.md` change in the same
  commits as the behavior they describe.

## 7. Safety

- The agent's boundary is unchanged: read-only Gateway tools, `forbid-agent-executor`, Policy in
  `ENFORCE` mode, no fallback.
- A button runs exactly what the terminal runs, under the same command lock, expected-run
  binding and Policy decisions. A web path adds no control the CLI lacks.
- Owner controls fail closed exactly as today: a denied, unavailable, expired, replayed or
  changed authorization has no side effect and yields a `NOT PROVEN` receipt.
- Authored Python runs in a child process whose environment holds only `PATH`; it can still read
  files and reach the network (5.4).
- Nothing the workshop runs opens a database session on the cluster while any comparison runs
  (5.5).
- Never make an Aurora instance publicly accessible; the one IAM addition is the read grant the maintainer approved on 7 October 2026 for the
Code Editor instance role (`aws/spans` query and its KMS decrypt through Logs); everything else
adds no permission, and span delivery lag was measured on one development-account pair.

## 8. Testing

- **Relay.** Unknown action, wrong live state, expected-run mismatch, a busy lock, an
  idempotent retry, an ambiguous outcome not re-executed, timeouts, parameter validation.
- **Scrubbed environment.** An evaluator and a grader that read `os.environ` see only `PATH`, on
  every path; flip-and-restore proof that the test fails when the environment is inherited.
- **Engine.** Freeze without a grader; a comparison accepting a package without calibration;
  `held-out` refusing a stale calibration; separate staleness; export from an empty, a partial
  and a complete workspace, each kit extracted outside the checkout and checked with
  `python -S harness.py check`; a broken grader still rejected.
- **Journal.** One record per command from both paths, with correct hashes and Policy entries.
- **Observation.** `observe.py` and `watch --once` against fixtures for spans,
  `pg_stat_activity` rows and metrics; an assertion that nothing is written; the waterfall's
  hop mapping per lab and phase.
- **No session during a comparison.** With a fresh `RUNNING` job file for the lab, `observe.py`
  opens no database connection (the connection factory fails the test if called) and
  `live <lab> inspect` refuses with exit code 2 before connecting; with a stale or finished
  job, both read the database. Flip-and-restore proof for each.
- **Content.** The `actions.json` schema; every `action` exists in the relay registry; every
  command's verb exists in the CLI parser; the rendered pages are current; every guide button
  label exists in `actions.json` (a Studio-side check against the pinned bundle).
- **No early answers.** No `actions.json` field without an `unlock` contains text from
  `labs/*/reference/`, the reference rubric criteria or the calibration reasons; locked content
  does not render before its condition holds; the app bundle imports nothing from
  `labs/*/reference/`.
- **App.** Unit tests for the forms (only the lab's criterion changes), the Do next selection,
  the Customers and How it breaks switch, the waterfall's phase mapping and reduced motion;
  the five browser suites before any UI push.

## 9. Acceptance per phase

Each phase lands on `main` with CI green and the documents current.

| Phase | Scope | Accepted when |
|---|---|---|
| 1 | Split freeze, guaranteed kit, scrubbed environment; `inspect` refuses during a comparison, and the wait-time fold and Midweek guide stop suggesting database inspection then; Database Insights renames | Terminal-only tests above pass; a kit exported from an empty workspace runs `harness.py check` outside the checkout and reports the starter grader's false pass; `inspect` refuses during a running comparison |
| 2 | Action relay and journal | Today's customer-impact buttons run through `lab_actions.py`; every CLI verb writes a journal record |
| 3 | `actions.json` for three labs, renderer, "Behind every button" | Content tests pass; every Go deeper claim has a source |
| 4 | App: cards, forms, Do next, story strip, trace, journal, grader playground, answers | Browser suites pass; a Midweek click-through against the fake relay reaches the testing kit |
| 5 | `observe.py`, `watch`, request waterfall | Fixture tests pass; on a development stack, span lag is measured and printed |
| 6 | Studio guides, re-pin, abstract | Studio gates pass and a Studio build succeeds |

After phase 6, two runs remain owed and are separate cost decisions: a button-driven run of all
three labs in the development account, and the timed human rehearsal in `HUMAN_REHEARSAL.md`.

## 10. Phases

Phases 1, 2 and 3 are independent of each other. Phase 4 needs 2 and 3. Phase 5 needs 2. Phase
6 needs 4 and 5. Each phase gets its own implementation plan in `docs/superpowers/plans/`,
starting with phase 1.

## 11. Open questions

- **Per-hop timings.** Configured timeouts, the participant's tagged order and Friday's lock
  wait are recorded. Whether the lab services record connection-wait time and Proxy borrow
  latency per window is to be confirmed in phase 5. A hop without a recorded time shows its
  marker and outcome without a bar.
- **Span delivery lag** on `aws/spans` measured 0.17 s minimum, 2.59 s median and 4.89 s maximum
  over 105 spans, and Database Insights' delay 1 to 7 s, on one development-account Midweek pair
  (not an event). `watch` prints both; if spans arrive too late to help during a three-minute run,
  the AGENT section is labelled as delayed and DATABASE carries the near-live view.
- **Session-free incident signals.** Which Friday and Sunday signals have a CloudWatch,
  Database Insights or lab-record source during a comparison (for example replication slot
  lag) is to be confirmed in phase 5; the rest read "after the comparison".
- **Opening a file in Code Editor from a link.** If Code Editor cannot open a given file from a
  URL, the card opens the editor and shows the path.
- **Time.** Buttons remove typing, but no human has timed any lab with these steps. Friday's 20
  minutes remain the tightest budget.

## 12. Out of scope

Full evaluator isolation (a separate user, no network, a read-only view), Claude Code in the
participant environment, a facilitator dashboard across accounts, and changing the one-pair
default.
