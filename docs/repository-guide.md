# Repository and maintenance guide

Detailed behavior, architecture, operating constraints and validation for maintainers.
Start with the [repository overview](../README.md). For participant setup, see
[START_HERE.md](../START_HERE.md). Commands below run from the repository root.

## The participant journey

Every lab follows the same six tasks:

| Task | Commands and surfaces |
|---|---|
| 1 Customer impact | AgentEats storefront, then the Incident Lab map's During phase, with Before for comparison |
| 2 Write skill | `workshop.py init <lab>`, write the lab's authored part of `SKILL.md`, `workshop.py lint <lab>` |
| 3 Evaluate | `live <lab> start`, `inject` and `inspect`; **Run live comparison** in AgentEats, which reads `SKILL.md` as saved; each attempt's tool calls, then both arms' traces |
| 4 Prove recovery | **Check my recovery check** (`check`), **Submit** (`submit`), **Grade the answers**; Submit's report appears in its card by itself, and **Import your lab report** is a fallback |
| 5 Operate | The lab's live controls, then `live <lab> finish` |
| 6 Return to customer | The Answer card shows your receipt; **Record my decision**, **Export and download Midweek kit** (Friday and Sunday likewise); **Recovery not proven** or the map's Your run view; the Notes box (`worksheet.md`) |

`live <lab> stop` works in any task and keeps every row and file. Midweek authors
Execution sequence and Validation; Friday and Sunday each amend one Execution sequence step
(`[request_checkpoint]` and `[resume_consumer]`). The other sections and steps arrive prefilled.

The opening order tracker offers **Start Midweek Munch** as soon as the order is confirmed;
participants keep the order ID and continue without waiting for delivery. The customer map
opens During at Customer impact, showing the failure named in the brief. Before remains
available for comparison; the map stays During while working, turns to After in Operate once
the current run's receipt reads RECOVERED, and opens After at Return to customer. Manual phase exploration lasts until the next task;
only a confirmed current recovery receipt restores customers. A running-comparison notice
stays visible while writing the recovery check or preparing operations. Finishing each recovered lab
shows a completion message; Sunday's finale hands off to the Workshop Studio Wrap-up.
Completion does not turn a missing agent answer or judge review into a passing comparison.
Transport failures request Runtime session cleanup and retain unknown token usage; participant
trace permissions include the service-map read and CloudWatch Logs query ARN suffix while keeping KMS context scoped.
The [29 September hosted-event rehearsal](evidence/hosted-event-rehearsal-2026-09-29.json)
passed all three live recovery gates and records the comparison and trace defects separately.

The Incident Lab gives each step an ordered action list with expected results and copyable
workspace paths. Completed steps fold their instructions to keep results and actions in view.
The hub leads with the next lab: its customer at 128 px, its day and promise, and the page's
one filled action; each lab below links in with its customer at 128 px. Finishing a recovered
lab shows its lead customer with the receipt's own customer outcomes, such as "4001 of 4001
accepted orders committed", and only then offers **Continue** to the next lab.

Code Editor starts with Mosaic-style dark colors, 16 px editor text, an 18 px terminal, a blue
prompt and a ready terminal after workspace trust. Its pinned editor bundle suppresses the
one-time terminal keybinding tip without changing shortcut behavior. The first terminal opens
[`START_HERE.md`](../START_HERE.md) once, as a Markdown preview: each lab's folder, the participant's
`my-work/` files and where the source lives. The workspace's Explorer hides caches, secrets,
each lab's `reference/` answers, the maintainers' folders and root configuration files
(`scripts/configure-code-editor.py` lists them); the terminal reaches every folder.

The [30 September local layout validation](evidence/participant-layout-local-2026-09-30.json)
covers the numbered labs, workspace paths, guide rehearsal and production browser checks.
It does not establish a published Studio build or fresh-event acceptance.

The CLI is `.venv/bin/python scripts/workshop.py <command> <lab>`, where `<lab>` is
`midweek`, `friday` or `sunday` (the code's lab ID stays `superbowl`).

A Studio event host has no Git history in `/workshop`. If a participant deletes a shipped file
(under `labs/<NN-lab>/`, or `workshop/exercises`, `workshop/labs`, `workshop/live`,
`backend/workshop_backend`), `init <lab>`
puts it back from the read-only source archive the host keeps at `/opt/eval-skills/` (see
`docs/build-reference.md`, *Restoring a deleted shipped file*). On a Git checkout, use
`git restore labs workshop`.


| Command | Effect |
|---|---|
| `init` | Writes the lab's scaffold `SKILL.md`, the starter `evaluator.py` and `worksheet.md` to the lab's `my-work/` folder; keeps existing work |
| `lint` | Checks the skill's sections and control tags against the lab manifest. A tag grants no permission. |
| `inspect --case NAME` | Prints one case's evidence. `live midweek inspect` prints a summary per service and saves the full observation as evidence. |
| `check` | Runs your recovery check on the practice cases. No AWS, model or database call. |
| `solution` | Saves each participant file it replaces, then puts in the solution recovery check (the marked block only), the solution grader unless the current one passed Check my grader, and the solution skill unless a comparison used the current `SKILL.md`; `--only skill`, `evaluator` or `grader` replaces one whole file |
| `submit [--app-url URL]` | Runs the practice check, freezes your files, runs the regression cases and writes a new recovery check report for AgentEats to import, stopping at the first failure. The report appears complete or not at all: a failed write leaves nothing, and a process killed mid-write leaves only a hidden temporary file. |
| `status [--json]` | Prints the lab's current live run as its files record it: whether `inject` established the incident, and the latest time to start `finish` (on Sunday, `checkout`, which comes before `finish` and needs more of the run). Reads only the participant's files. |
| `watch [--once] [--plain]` | Prints the lab's live view every two seconds: the comparison's phase, the agent's tool calls, CloudWatch Database Insights and the incident's signals. Read-only, no lock, and no database session while any comparison runs. |
| `live <lab> <verb>` | Operates the lab's live lane on the event's Aurora writer. Runs only where `WORKSHOP_LIVE_<LAB>=1`. |

The CLI refuses the retired frozen-evidence authoring commands, which its help leaves out,
and points to the live comparison. A Midweek run looks like this:

```bash
.venv/bin/python scripts/workshop.py init midweek
.venv/bin/python scripts/workshop.py lint midweek
.venv/bin/python scripts/workshop.py live midweek start
.venv/bin/python scripts/workshop.py live midweek inject
# In AgentEats, select Run live comparison; it reads SKILL.md as saved.
.venv/bin/python scripts/workshop.py check midweek
.venv/bin/python scripts/workshop.py submit midweek
# Operate the repair (labs/01-midweek-munch/live-operations.md), then:
.venv/bin/python scripts/workshop.py live midweek finish
```

The starter recovery check fails its practice cases on purpose. A failed starter is not a
failed Without skill run. Recovery check practice makes no AWS calls and do not repair Aurora.

### Workspace loaders

Three read-only backend routes, `GET /agenteats/workspace/<lab>/skill`, `report` and
`receipt`, return the participant's own `SKILL.md`, newest recovery check report and live receipt from
the lab's `my-work/` folder, and the app server relays them. In AgentEats, **Use my SKILL.md**
(Task 2, beside Check my skill), **Run live comparison** (Task 3), Submit's card (Task 4)
and the Finish and Answer cards (Tasks 5 and 6) call them;
each file import stays as the fallback, folded under Go deeper.

- **Verified sign-in only.** The backend answers only its API key relay, on a host with
  `WORKSHOP_ISOLATED_PARTICIPANT_DEPLOYMENT` set, for a relay identity `auth:cognito:<sub>`
  whose Cognito access token it verifies as it does for a comparison. The anonymous `local:`
  identity, a missing or invalid token, or another participant's token reads nothing: 401 or
  403. The relay forwards only the server-held access token and answers 401 without one. The
  app holds that token only when `WORKSHOP_AGENTCORE_RUNTIME_ARN` is set, so a host without
  it, or without the isolated flag, refuses every load however often the participant signs
  in; the Studio template sets both.
- **Learning record, journal and files load by themselves.** The learning record (`eval-loop`),
  the run journal (`journal`) and the authored files (`eval-artifacts`) load through
  `LabWorkProvider`; `eval-loop.json` now lists the four calibration examples as evidence alone
  (`examples`). The solution grader's lock follows `workspace_records.grader_passed`: the app
  compares the newest check's recorded `artifacts` hashes with the current SHA-256 of
  `grader.py` and `calibration-labels.json` from `eval-artifacts`, and needs `passed` and
  `labels_complete`.
- **Confined reads.** Every component from `my-work` down is opened without
  following a symlink, and only regular files are read, up to 32,000 characters for the skill
  (the comparison's limit), 24,000 bytes for a report (the most `submit` writes) and 65,536
  bytes for a receipt (the receipt import's limit). An absent file answers 404 with the
  command that writes it; a symlink, a hard link, another file type or an oversized or
  unreadable file answers 404 `{"error": "refused"}`. No answer echoes a path or a refused
  file's content.
- **Labelled, not judged.** The report is the newest valid `report-*.json` by its own
  `exported_at` and carries whether it tested the current `evaluator.py`. The receipt carries
  the run `live/current.txt` names, finished runs included, and whether the receipt is that
  run's. The app validates both as its file imports do.
- **What the app shows.** A load keeps focus on its button and announces one result. A missing
  file names the command that writes it; a refused one points to the import; without the
  verified sign-in the buttons say "Sign in to load your files." **Run live comparison**
  re-reads a loaded `SKILL.md` and starts nothing if its hash changed. A fourth route, `live`,
  reports the lab's current run from its own files (the same answer as
  `workshop.py status <lab> --json`): Evaluate starts **Run live comparison** only once the
  participant's one-sentence diagnosis is written and `inject` has established the incident,
  says beside it which is missing, and Evaluate and Operate name the latest time to start `finish` (on Sunday, `checkout`, which comes before `finish` and needs more of the run). A `SKILL.md` over the
  comparison's 32,000 characters is refused, counted in characters as the backend counts them,
  and so, before anything is sent, is one whose comparison request would exceed the relay's
  65,536 bytes, which a long skill in a multi-byte script can do within 32,000 characters.
  A report that tested an earlier `evaluator.py` is not loaded, and a report already shown stops
  counting as passed once a load names a newer `evaluator.py`. A receipt of another run than
  `live/current.txt` names is named and not used for the map or **Your executed recovery** once
  AgentEats has read your current run (on load, on return to the tab, or when Finish settles); until that first read answers, a stored receipt counts for nothing. A NOT PROVEN
  receipt of the current run opens **Recovery not proven** with each failed check and the next
  step.

[Live comparison](live-agent-comparison.md#workspace-loaders) gives the exact contract.

`GET /agenteats/workspace/<lab>/mechanism` returns the request waterfall and the run's phase
(`workshop/live/observe.py`), read from the participant's files alone with the same confined
reads, so it never opens a database session and answers during a comparison. The Incident Lab's
**How it breaks** view polls it every two seconds while it is shown.

`GET /agenteats/workspace/<lab>/console` returns the names the **Observability** links
use: the region and cluster, the writer instance and, for Midweek, the RDS Proxy, each read from
the host's environment and checked against its shape (`workspace_console.py`). It reads no file
and calls no AWS API.

### The Incident Lab page

Each lab page (`/lab/midweek`, `/lab/friday`, `/lab/superbowl`) is one customer story in six
steps, named as the tasks above, worked one at a time beside a constant customer map.

- **Task files.** `week-workspace.tsx` holds the notebook shell; each task lives in its own file
  (`task-impact.tsx` for Customer impact), and `step-panel.tsx` holds the shared step panel.
  Cards come from `action-card.tsx`, `relay-action.tsx` and `card-slots.tsx`; a hard-to-undo
  action confirms through `confirm-panel.tsx`. `task-operate.tsx` renders each lab's Operate cards
  from `actions.json`; the relay binds each live control to the run the page read.
- **Header.** The global header carries the wordmark, **Incident Lab**, the week's three labs as
  a centred segmented control, then **Skills** and **Reference**; there is no second sticky
  bar. Below 360 px it keeps two rows, and the appearance switch and **Sign out** move to the
  foot of the page. Under it sit the lab's name and its promise, such as "The promise: the order is
  recorded." The page does not show the workers' deadline, because it does not know when
  `start` ran.
- **Progress bar.** One rounded tile names the six steps, joined by thin connectors: a green
  check for a done step, an orange number for the open one (`aria-current="step"`), a hairline
  number for the others, and a red marker with **Not proven** on Operate for a NOT PROVEN
  receipt. Below 1024 px it collapses to "Step n of 6", the step's name and a row of dots; that
  row is the only place the page says "Step n of 6".
- **Steps.** `?step=impact`, `skill`, `evaluate`, `prove`, `operate` or `return` opens a step.
  Without one, the page reads this browser's evidence first: it says "Reading your progress…"
  at once, with no step open and none done in the progress bar, then opens the first step that
  is not done. Reads slower than 3 seconds open Customer impact for now, and the line stays
  until they answer; the page then moves to the first step not done, unless the participant has
  chosen a step meanwhile, and says so on the progress bar's status line, such as "Opened 5
  Operate, your first step not done." An address that loses its step later, such as
  the header's link to the open lab, opens the first step not done again at once. Nothing
  turns done before its own read does, and "You're here" waits for that answer or that choice.
  The participant may open any
  step at any time; nothing is locked. Each step shows its heading, one line of introduction, its input and
  action, its result and its disclosures, then **Next** with the following step's name: a
  quiet link until the step is done, then the step's one filled action. From 1024 px that last
  row stays at the foot of the step column over a fade, so **Next** is always in view, and the
  column's scroll padding keeps a focused control above it; long
  lists no guide quotes, such as a receipt's mechanical checks ("Receipt checks: 14 of 14
  passed") and Operate's list of sections, are folded.
- **Done.** Only evidence marks a step done, in one function (`stepStates` in
  `src/lib/workshop/steps.ts`): Customer impact once the participant selects **Next** there
  (kept in this browser); Write skill when the `SKILL.md` loaded from the workspace passes
  lint, which the backend reports with the CLI's own lint code, and a failing lint lists its
  problems and the command; Evaluate for a comparison that finished, both arms judged, for the
  run the workspace names as current (the receipt route names it even before `finish` writes a
  receipt, so this lands when the comparison completes); Prove recovery for a loaded report
  whose practice and regression passed and whose `evaluator.py` a load named as the current
  one; Operate for the current run's RECOVERED receipt, while a NOT PROVEN receipt marks it red
  **Not proven**, never green, and a receipt counts only once the page knows the current run;
  Return to customer for that receipt and **Finish** on the same run (kept in this browser).
  **Finish** is enabled and filled only for that confirmed receipt; a RECOVERED receipt whose
  run the page could not confirm leaves it disabled, and its note says to select **Load my
  latest receipt** in 5 · Operate to try again or, on a deployment without the loaders, that
  the run cannot be confirmed there. Such a receipt counts nowhere else either: the receipt
  panel shows a yellow **Run not confirmed**, Return's **Your receipt** column says the same
  for each outcome, and the map keeps its customers affected. A return to the tab whose read
  gets no answer does the same to a receipt an earlier read had confirmed, since another run
  may have started meanwhile; the next read that names the run confirms it again.
- **After a reload.** Each explicit load keeps its evidence in this browser: the skill's
  SHA-256 and lint, and the `evaluator.py` the report load named. Where the loaders are offered,
  the page reads `SKILL.md` and the report route again on arrival: the same files restore Write
  skill and Prove recovery, the skill with the lint that read returned, which replaces the
  stored one, a changed file leaves its step open and says "`SKILL.md` changed
  since you loaded it; select **Use my SKILL.md** again" (or the report's matching line), and a
  participant who is not signed in gets nothing back. A choice made meanwhile is never
  replaced.
- **Completion.** When a step becomes done while the page is open, its marker fills (in ink;
  green only for Operate's RECOVERED receipt and the finished lab), the
  check draws, the connector fills to the next step and that step's marker rings once in the
  neutral `ink-3` (4.7:1 on the light tile, 6.6:1 on the dark one), so the open
  step keeps the only orange ring, in about 1.7 seconds; then
  **Next** fills. It never plays on load or on a revisit, never opens
  another step, and is announced once, politely, such as "Write skill done. Up next:
  Evaluate." Under reduced motion every change is immediate.
- **Map.** The map opens on Customer impact and Return to customer. On steps 2 to 5 it starts
  folded: from 1024 px to a 16rem column of the customers, each with their face, neighbourhood
  and status in the state's colour, beside a wider step column; below 1024 px to a slim bar
  above the step with one line of who is affected. **Show map** and **Hide map** work at every
  width, and the choice holds for the rest of that visit to the lab without being stored.
  Shown from 1024 px, the map is a rounded tile filling the left 44% of the page, and only the
  step column scrolls, so the page fits 1440 by 900 without scrolling. A frosted strip along
  the tile's bottom holds Before, During and After, the customers' faces and one status line
  in each state's colour. The map is drawn once for the page: opening a step never remounts or
  refits it, folding hides it without unmounting it, and its renderer loads the first time it
  is shown.
- **Evaluate.** A finished comparison opens on its result: the headline follows the run steps,
  and **What your skill changed**, with **Your executed recovery**, replaces How it breaks in the
  left panel (`comparison-panel.ts`). While one runs, the
  status says when it started, how long one pair usually takes, and links to 4 Prove recovery.
- **Testing kit.** `task-return.tsx` saves the testing kit from `GET …/kit` after checking its
  SHA-256 (`kit.ts`); Code Editor's download stays the fallback.
- **Return to customer.** Its table puts **Your receipt** first and the **Recorded reference**
  second; when a reference run is published, **Compare with a reference run** keeps its
  **Recorded result**, and with none nothing is drawn beside the participant's receipt. Below
  640 px the Before column folds under each outcome's name, so **Your receipt** stays in view.
- **Around it.** `/lab` lists the three labs with what this browser holds for each and one
  pill on the next lab to start: **Start Midweek Munch** for a participant arriving from their
  first order. **Open storefront** goes to the order tracker when the participant has an order,
  otherwise to the storefront. Each page names itself in the browser title, such as "Midweek
  Munch · Incident Lab".
- **Skills.** `/lab/skills` is one row per lab under an All, Wednesday, Friday and Sunday
  filter. It opens on the lab `?lab=` names, else the lab opened last in this browser, else
  Midweek Munch, with that lab's row open; All opens none. Beside the chips, **Filter sections,
  files or controls** narrows the chosen labs to those whose section names, file paths or control
  tags contain the text (two characters or more; Escape clears). Each matching row opens with
  its matches outlined, and a status line counts them or, with none, says what to try. A row
  names the sections the
  participant writes, or for Friday and Sunday the one Execution sequence step to amend, and
  links to the lab's Write skill step. Open, it shows the skill's seven
  sections in the scaffold's order, marking the ones to write and the rest prefilled, beside the
  scaffold and runbook, the lab's control tags and the reference `SKILL.md` in a closed
  **Reference answer**, because copying it makes the comparison score the reference, not the
  participant's skill. The sections and control tags come from each lab's `lab.json` and
  scaffold. Under each section to write or amend, one muted line says what good looks like: the first
  sentence of the scaffold's prompt for it. Once **Use my SKILL.md** has loaded the skill, its
  lint marks each of those sections **Written** (green) or **Still TODO** with the problem
  (yellow), placing each error by the section it names or the line it sits on; an error outside
  them gives one summary with the `lint` command instead, and nothing loaded shows no state.
  `init` and `lint` for the lab have copy buttons that copy the full command.
- **Reference.** `/lab/reference` is a sheet of tiles: the six steps with where each happens
  and its commands, what the live comparison, recovery check and live receipt show and cannot
  show, the eight grade labels with their meanings, the participant CLI's commands and the three
  incidents in a line each. `src/lib/workshop/reference.test.ts` pins the
  grades, evidence and commands word for word to `docs/evaluation-metrics.md` and
  `docs/build-reference.md`, and the steps and incident lines to `docs/build-reference.md`. The steps' and commands' `<lab>` is filled
  in for the current lab (`?lab=`, else the lab opened last, else Midweek), with a link to
  switch, and each copy button copies the full command without its optional parts. The step
  last open in that lab's step view reads **You're here**; unknown, nothing does. The tiles'
  anchors are `#steps`, `#evidence`, `#grades`, `#commands`, `#files`, `#sql`, `#evals`, `#policy`,
  `#incidents` and `#troubleshooting`;
  a link to one scrolls to it and rings it for about 1.2 seconds, or only scrolls under reduced
  motion.
  The scorecard's legend links to `#grades`.

### Incident Lab controls and views

`do-next.ts` decides each card's state from the participant's records (the customer route, the
live run, the learning record, the journal, the authored files, the loaded skill and the
receipt); `do-next-bar.tsx` clicks the card's own `[data-card-run]` control.

Moved from the root README on 4 October 2026, which now stays participant-facing.

Each lab's README opens with its scenario card (customer, symptom, what is going on, the tempting fix, your path through the six tasks,
when it is done, its time box, blast radius and what carries over); in the Incident Lab, **Lab N of 3 · Scenario
card** beside the lab's title opens the same card.
After each task's steps, a **Stuck?** line offers the task's most useful written question and its
answer. The workshop team wrote every answer: no AI model is called and nothing reads your files. Under the map,
**Customer pulse** shows one fictional post from the selected customer in the phase the map
shows; it reads as recovered only when your own RECOVERED receipt restores the map. On a short
desktop window it steps aside so the map keeps its height.
Each task has its own left panel (`task-panel.ts`): the map in Customer impact and Return, the
participant's `SKILL.md` in Write skill, what the recovery check reads in Prove recovery, and How
it breaks, in its full view, in Evaluate and Operate. In Customer impact, **Customers | How it
breaks** switches the pane to a request waterfall of your run's newest test order: where it
stops, and how long each hop took where the run recorded a time.
`run-trace.tsx` and `run-journal.tsx` read the run journal (`GET …/journal`) through
`LabWorkProvider` and draw it with `journal-view.ts` in the terminal palette (`TERMINAL` in
`status-tone.ts`). `eval-forms.ts` reads, checks and writes each authored file; `eval-forms.tsx`
saves through `POST …/eval-artifacts` with the digest the form read. `grader-playground.tsx`
reads the participant's own `grader.py` (`eval-artifacts`) and calibration rows (`eval-loop`); its
solution comes from `GET …/solution/grader`. The labels form draws each example from
`exampleViews`, which carries no key, reference or reason until the first **Check my grader**.
`answers-side-by-side.tsx` reads the comparison the page already holds and the participant's
frozen line (`eval-loop`'s `records.freeze.authored`); its form writes `response-grades.json` and
runs `loop-compare`. A form pins the file's digest at a draft's first edit and refuses to save
over a host change.

Start the workshop at `/lab`, choose an incident, then use Customer impact's **Start traffic →
Place order → Start incident** controls. These execute the existing
`workshop.py live <lab> start`, `checkout`, `inject` and `checkout` commands on the provisioned
Code Editor host. Each button exposes its terminal command. Start incident starts at one press and
states what the incident does to the run under its button, then tries the order again by itself; while it runs it shows the run's own Start incident
record (`workshop/live/start_progress.py`: each stage with what it saw, and each incident
condition as met, still waiting or not checked yet, from the same rules `finish` applies), which
the live route passes on as `start` after checking its shape, and other commands show their
elapsed time and the lane's own limits; a refused command shows the CLI's `STOP:` line when it passes the receipt
free-text rules, and the relay passes the backend's own fixed refusals through. **Reset to
healthy** (`live <lab> stop`, after a confirmation) clears a stuck,
expired or finished-with-workers run so a new one can start. A disabled control states its
reason beside it, a running one names its work ("Starting incident…"), and a run whose receipt reads
RECOVERED says so and may start again. While signed in, the storefront shows the same run's
health in one line under the workshop strip: Healthy, Degraded (with the customer whose tagged
lab checkouts are failing) or Recovered, linking back to the lab. The app reads the actual tagged
checkout's independent Aurora row count; Sunday also shows its kitchen acknowledgement count.
**Stage mode** (the projector button beside the appearance switch, or Shift+S) moves the app's
text one step up its type scale and hides fine print for a projected laptop; it is checked at
1280x720 and 1920x1080. Reference has a find box ("/" focuses it), five jump links under it and a grid of folded cards, each with its title,
what it is for and how much it holds (the steps card says which step you are on): the steps,
help when stuck, your files, the terminal equivalents, the inspection SQL, the terms, the
grades, the three kinds of evidence, what each lab evaluates, the deployed Cedar policy and the
incidents. A card opens full width when chosen, when a search finds
something in it or when the address names it (`#grades`).
Continue through the six tasks with that same live run. The 4-hour worker lifetime begins
at start; author the skill first if you need more writing time before beginning live work.
In the incident flow's Step 2, **Maya's order** (Omar's or Alex's in the other labs)
expands inline to show the meal illustration, actual lab checkout route and expected
before/after outcomes. Each action explains its purpose. Recorded checkout results sit
with Step 2 before the incident and Step 4 after it, with their own order IDs.

The workshop strip carries an Incident Lab button at its right; cart and tracking show their
own beside the page heading while the strip is hidden, so it is never on screen twice. These
links retain the prepared bag's or confirmed order's lab, falling back to the last lab visited
or the hub.

The full storefront stays available under **Explore the storefront separately**. A closed
**See Maya's order in the storefront** expander (Omar's or Alex's in the other labs) reveals a prepared meal
so menu selection is optional: Maya's Pork steamer, Omar's Classic wings, or Alex's Burrata
tomato pizza. Review the bag and place it yourself. This checkout is a healthy reference, separate from the
incident you operate in Code Editor.

In the lab, the top progression keeps your place while the customer portrait, order and
map keep the customer in view. The wider desktop view gives the map the full left pane;
the order and incident controls sit in Customer impact's task pane. Its **Go deeper** keeps the
cause, the full PostgreSQL explanation, diagnostic clues, required observations, the live
inspection command and source files available on demand; the fix and its proof are in Return to
customer's Go deeper. Both come from the canonical scenario content. The desktop map stays beside
your working task; on smaller screens you can show or hide it. **Your evidence, together**
brings the comparison, recovery check
report and live receipt back together, each with its own question and status. A completed
comparison is not a passing grade, and neither establishes live recovery.
Recovery check commands open while you work and fold when the report passes, keeping the report
loader and the next step in view. You can also open or close the commands yourself.
**Get help with this lab** opens troubleshooting for skills, comparisons and recovery,
keeping the current lab selected.

App controls require the API-key relay, verified Cognito sign-in, a single-participant host
and, for `live` verbs, the lab's live environment gate. They run only the actions registered
in `backend/workshop_backend/lab_actions.py`; today's buttons are start, inject, checkout and
stop. Durable request IDs prevent duplicate execution after a lost response or restart; the
CLI verifies the expected run under its existing command lock. Unknown outcomes require
inspection, not automatic retry. Job records live in Git-ignored `my-work/.lab-actions/`. Each
answer comes from the command's own run journal record. A customer attempt does not replace
the frozen recovery check or independently checked recovery receipt. Backend shutdown awaits
a cancelled action's cleanup without propagating that child cancellation into the
application's shutdown. Polling and duplicate requests re-read a running record after
ownership ends so a concurrent completion remains completed. See
[live customer induction](live-customer-induction.md) for the endpoint and evidence contract.

The customer map fits the available desktop column height, including when text is
enlarged; expanding an order keeps the task pane independently scrollable.
The customer selector stays above map labels so every customer remains clickable.
The unavailable-map notice stays inside the tile, preserving its height and customer controls.
Live controls wait for browser startup and a verified run read before enabling commands.


## Live lanes

Each lab has a participant-operated lane on the event's Aurora writer:

- **Midweek** ([guide](../labs/01-midweek-munch/live-operations.md)) runs two Java checkout services
  through a dedicated RDS Proxy. `inject` rolls the menu app service onto the bad release. The
  participant sees `recycle` refuse a partial repair, then runs `configure`, `recycle`,
  `restart` and `checkout`. `finish` runs 15 mechanical checks. Midweek has no Gateway
  control: its controls change the participant's own services.
- **Friday** ([guide](../labs/02-friday-frenzy/live-operations.md)) runs the payout job, a loopback
  payment provider and two checkout workers direct to the writer. `terminate --owner
  settlement` is refused by policy. `checkpoint` asks the owner, through AgentCore Gateway,
  to reconcile the payment and commit its own connection. `contain` scopes a `lock_timeout`
  to the lane's own checkout login; it is containment, not recovery. A `psql` termination of
  the payout job makes its supervisor retry and pay twice, and `finish` reports `NOT PROVEN`
  with `settlement_paid_once` failing. In the advanced track, `inject --blocker eta`, a
  permitted ETA recompute holds the row and `terminate --owner eta` may end it. `finish` runs
  14 checks.
- **Sunday** ([guide](../labs/03-super-bowl-sunday/live-operations.md)) runs the consumer, the kitchen, the
  session churn, the export and twelve checkout threads. The participant runs
  `repair-consumer` and `release-horizon` through the Gateway, then `vacuum`.
  `release-horizon` acts only on this run's registered idle-in-transaction export and
  refuses every other holder kind; nothing drops the slot. `finish` runs 20 checks.

Midweek and Friday measure their 60-second recovery windows with `lane.measure_window`, which
waits until 60 seconds of the host's wall clock have passed, so an NTP slew cannot shorten a
window below what their checks require. Their 60-second healthy baseline, measured by Start
incident, is the latest 60 seconds the workers have already logged (`lane.measure_logged_window`,
from the `traffic_started_at` that `start` records, never its first 15 seconds,
`lane.WARMUP_SECONDS`), waiting only for the part not yet logged; a minute that fails is measured
once more with `lane.measure_window` before the run is refused, and the failed one is kept as
`earlier_baseline_window` and named in the receipt's healthy check detail. Every `finish` runs the participant's own `evaluator.py` on
independently collected evidence, in an isolated process with a 30-second limit. Its last mechanical
check, `evaluator_matches_freeze`, requires the sha256 of the recovery check that ran to be the one the
participant's current freeze (made by `submit`) recorded, and a passing regression result under that
freeze. Before it stops or drains anything, `finish` makes the same checks and, without them, stops
with a message naming `workshop.py submit <lab>`: nothing was
stopped, so the participant runs `submit` and runs `finish` again in the same run. The
mechanical check still catches a change made after that point. The gate's own `unchanged` flag says
only that the file did not change while it ran. It writes a `live-receipt-v1` receipt to
`my-work/<NN-lab>/live-receipt.json`. The receipt lists every authorization attempt and
holds no path, account ID, ARN, host name or credential. Loaded or imported under Operate, it
restores the customers on the map's Your run view only when `recovered` is true and, where the
loaders are offered, only when it is the receipt of the run AgentEats read as current (on load, on
return to the tab, or when Finish settles); a read that gets no answer confirms no
receipt. Without the loaders, an imported receipt restores them, and no step turns done on it.
The importer refuses a recovered
receipt without its lab's outcome checks and `evaluator_matches_freeze`, and an authorization for a
control or owner the lab's lane never records. Workers stop 4 hours after `start`, including
relaunched ones. `stop` stops every worker it can: one that does not drain is named and `stop` exits
2, but never keeps the others (or Friday's containment) in place. One live incident runs at a
time: each lab's `start` stops, before it changes anything, every other lab's run that has running
workers (through that lab's own `live <other lab> stop`, noting it in the start's run journal
record), and refuses while that lab's comparison runs or its command lock is held.

The Friday and Sunday lanes verify the Aurora writer with `verify-full` against `PGSSLROOTCERT`, the
RDS global CA bundle. They upgrade `require` and `verify-ca`, and refuse a missing root or a mode
that may connect in plaintext; only a local PostgreSQL (`127.0.0.1` or `localhost`) takes the libpq
settings as given. For development only, `DAT432_DEV_PLAINTEXT_HOST` names one more such host, such
as a Linux VM's route to the maintainer's PostgreSQL; an event host never sets it. Midweek's writer
connections take `sslmode` from `PGSSLMODE` (`verify-full` when only a root is set, `require` when
neither is). Each week-lane worker starts with a minimal environment: no `PGPASSWORD`, AWS
credentials or Gateway variables. Owner processes log in as the lane's operator login and receive
its password on stdin, as the Java checkout worker receives its per-lab checkout login's.

`workshop.py watch <lab>` prints what `workshop/live/observe.py` reads, every two seconds, in four
sections: PHASE (the comparison job: the arm investigating and for how long), AGENT (the arm's tool
spans in `aws/spans`, with their delivery lag, and every answered arm's calls from the job),
DATABASE (Database Insights load by wait event, the agent's statements under
`agenteats_live_reader`, the one-second load's delay, and `pg_stat_activity` outside a comparison)
and INCIDENT (the lab's CloudWatch metrics, Database Insights counters, its processes' own records,
its Policy decisions, and the SQL-only signals outside a comparison). While any lab's comparison
runs it opens no database session, and a value only a session could read says "after the
comparison". A source the host cannot read says "unavailable on this host". The Code Editor instance
role may read `aws/spans` (Studio `5f99447`, not yet published); when a call is refused, live calls
read 'unavailable on this host'. One development-account Midweek pair measured span delivery lag at
0.17 s minimum, 2.59 s median and 4.89 s maximum. The argument summary withholds identifier-, host-
and path-shaped text but not SQL string literals, so a literal in the agent's query can appear in
the view; control characters are replaced before anything prints. It is journaled as a read verb.

## Platform

The agent recommends and the participant operates. Both reach AWS through one AgentCore
Gateway, and AgentCore Policy decides every call.

The comparison path:

```text
Cognito sign-in → AgentEats app → authenticated backend relay
                                      ↓
                         Cognito JWT → AgentCore Runtime (one fresh session per arm)
                                      ↓
                         AgentEats Agent (Strands, OpenTelemetry spans)
                                      ↓
                         MCP, SigV4, agent role → AgentCore Gateway → AgentCore Policy
                                      ↓
                         AgentEatsDiagnostics Lambda → Data API, CloudWatch, PI, RDS → Aurora
                                      ↓
                         Two judges → headline, What your skill changed, scorecards, quotes, traces
```

The operate path:

```text
Code Editor terminal → live <lab> <control>
                                      ↓
                         MCP, SigV4, participant role → AgentCore Gateway → AgentCore Policy
                                      ↓
                         AgentEatsExecutor Lambda → 30-second single-use authorization record
                                      ↓
                         The lane consumes the record; the owner rechecks it and acts itself
                                      ↓
                         live <lab> finish → mechanical checks and your recovery check → receipt
```

| Component | Job |
|---|---|
| **AgentEats Agent** | the contributed read-only Strands investigator, vendored with provenance in `agents/agenteats-dba-agent`. The adapter `agents/agentcore-runtime/app.py` hosts it on AgentCore Runtime behind Cognito JWT authorization. Its tools come only from the Gateway. |
| **AgentCore Gateway** | The single front door for tools, IAM-authorized. Target `AgentEatsDiagnostics` serves ten read-only tools, including two RDS Proxy tools; the model calls nine, and the Runtime adapter keeps `describe_target` for itself. Target `AgentEatsExecutor` serves the participant's five authorization tools. |
| **AgentCore Policy** | Sixteen Cedar statements in `ENFORCE` mode. The agent role may call only diagnostics tools, pinned to the event's region, database and proxy, and is forbidden every executor tool. The participant role may call each executor tool only for that tool's owner. Everything else is denied. |
| **Executor Lambda** | Re-reads the trusted registry and the live backend, then denies or issues one 30-second, single-use record. It executes nothing. |
| **Live lanes** | The participant's controls, the owner processes that act on their own sessions, and `finish`, which collects evidence independently and writes the receipt |
| **`SKILL.md`** | The versioned operating procedure: applicability, required evidence, authorization, execution, validation, stop conditions and escalation |
| **Recovery check** | The participant's `evaluator.py`. It decides whether evidence proves recovery; it never authorizes execution. |
| **Judges** | Two Bedrock models grade each criterion against a rubric withheld from the agent, with quoted support. They assess recommendations, not execution. |

The Runtime exports Strands spans through ADOT, and the Gateway delivers application logs and
traces; both land in CloudWatch through Transaction Search, and each comparison arm links to
its trace. In the development account, each arm's trace held the Runtime's and the
Gateway's spans together. The Gateway log recorded the Sunday lane's and the agent's allowed
calls as log events with trace IDs, and the agent role's refused executor calls as policy
denials. In the full-stack Studio rehearsal the log also held the Friday lane's refused
`terminate_backend` with its arguments and decision `DENY`, and the permitted checkpoint with
`ALLOW` and the executor's response body. The spans carried no prompt, skill or answer. Tool
spans carried the calls' arguments and results (the SQL and the synthetic rows it read), kept
30 days by default; that is intended, because it lets a participant see which queries each arm
ran, and a span processor or attribute filter in the adapter could remove it. For a lane
control, the participant's evidence of a refusal is the printed refusal line, which names who
refused, and the receipt's `DENIED` entry. The source preview's participant policy, `static/iam-policy.json`,
grants read-only access to the traces and the Runtime's logs, not to the Gateway's application
logs. In the same rehearsal a role carrying exactly the Studio participant policy, which has
the same four trace statements, read four comparison arms' traces, was refused the Gateway log
by design, and opened a trace link in the console
([record](evidence/full-stack-rehearsal-2026-09-27.json)).

AgentCore Memory, Evaluations, Identity credential providers, Harness, Code Interpreter and
Browser are deliberately not used. [Platform status](agent-platform-status.md) explains
each choice and describes every part.

The backend refuses a comparison arm whose Runtime was deployed from another source revision than
its own `WORKSHOP_SOURCE_REVISION`, and marks a comparison live-verified only when every answered
arm matched. The app recomputes that, keeps each arm's offered `tools` and `prompt_sha256`, and
names any pair whose two arms were offered different tools. An answer over the 100,000 characters
the app imports ends its arm as `AnswerTooLong`, and a judge's reason over 5,000 is a failed review,
so no single value makes a report unimportable. Each report also records its `comparison_id`;
the participant's current run for the lab only while its workers are live when the comparison
starts (`live.lane_run_id`, else null); each arm's token usage including cache reads and
writes; and a `usage_summary` of agent and judge tokens, calls and failed calls. See the [live
comparison guide](live-agent-comparison.md).

The app reads a comparison in three layers. **Paired attempts** offers 1, 3 or 5 pairs. The
headline states each arm's passing runs: "Without skill, B of N runs met every required criterion.
With skill, S of N." Until every planned attempt has completed with both judges' reviews, it
starts "Incomplete: C of P planned attempts finished." **What your skill changed**, Evaluate's
left panel once the comparison finishes, lists the seven criteria, each with a line of what it
teaches (`check-lessons.ts`), then "All seven checks". For one pair each arm's cell reads its grade;
for several it reads "k of n pass" with the partial, disputed, fail, not assessed and missing
attempts; missing counts a
missing review, an ERROR or a NOT_RUN, and none counts as a pass. The run-verdict row's breakdown
reads fail, disputed, incomplete and not run. Change reads Improved, Worse, Already strong or No
gain once the comparison is fully assessed, and Incomplete (C of P) before that. The per-arm R1 to
R5 scorecards fold below, each grade linked to the judges' quotes and each run to its trace. A
scorecard cell reads Pass, Partial, Fail, Disputed or Not assessed only from two retained reviews,
and otherwise Missing review, Error or Not run; a run's verdict reads Pass, Fail, Disputed,
Incomplete or Not run. While the job runs, an attempt the Runtime or the judges still hold reads
Investigating or Being judged instead. Invalid judge reviews are listed under their attempt. Each
table keeps a "Proof of recovery (executor)" row that reads n/a in every run, because the agent
executes nothing; it points to the executed recovery and never enters a verdict. **Your executed
recovery** sits apart from both arms: RECOVERED or NOT PROVEN
with the run ID, only from the participant's validated live receipt for this lab whose `run_id`
equals the report's `live.lane_run_id`; otherwise "Not yet proven", and a receipt for another run
is named and not used. It never changes a grade or verdict. **Copy as Markdown** copies the
headline, the delta table and the executed recovery with the comparison ID (the report's
`comparison_id`, else the job it arrived with), the live run, the model, the source revision, the
first eight characters of the skill and rubric SHA-256, the export time, the pairs, the pair
concurrency, the first arm, and a sentence that the pairs are repetitions of one incident, not a
claim of statistical significance; until the comparison is fully assessed that sentence gives the
planned pairs and how many finished. Where the browser refuses the clipboard, it shows the
Markdown selected for copying by hand. A report whose `comparison_id` names another comparison
than the job it arrived with is refused.

[Evaluation metrics](evaluation-metrics.md) defines, for participants, each lab's grading
method and seven criteria in its rubric's words, the grade labels, the run result, the scorecard's
headline, What your skill changed and row 5b, and what the comparison, the recovery check and the live receipt
can and cannot show.
`scripts/render-evaluation-metrics.py` renders it from the three rubrics; a test fails when it is
stale.

For local end-to-end lane runs, `scripts/dev/fake-agentcore-gateway.py` stands in for the
Gateway on loopback. It ignores SigV4, decides with the same Cedar statements through
`cedarpy` and runs the executor handler against PostgreSQL. It is development tooling, never
event evidence.

## Evidence boundary

Local, development-account and event evidence are different things.

| Claim | Local: PostgreSQL 18 and the fake Gateway | Development account, 27 September 2026 | Studio stack, development account (27 September) | Workshop Studio event |
|---|---|---|---|---|
| AgentCore Policy accepts the sixteen Cedar statements | Schema-mirror and `cedarpy` tests | All 16 ACTIVE under `ENFORCE` ([validation](evidence/agentcore-policy-validation-2026-09-27.json), [deployment](evidence/agentcore-dev-deploy-2026-09-27.json)) | All 16 `ACTIVE` through CloudFormation under `ENFORCE` ([record](evidence/full-stack-rehearsal-2026-09-27.json)) | Not run |
| Policy boundary: refusals have no side effect; a permitted checkpoint is consumed once | Tested | `proven: true` ([record](evidence/policy-boundary-20260927T093848Z.json)) | Friday's `terminate --owner settlement` `DENIED` with nothing consumed, and the payout backend lost its connection 0 times; `request_checkpoint`, `resume_consumer` and `release_horizon` each `ALLOW` and consumed once | Not run |
| Sunday lane recovers through the Gateway | Reference `RECOVERED` 19 of 19; bypasses `NOT PROVEN`; at the guide's pace (repair 18 to 20 minutes after `inject`, up to 14,867 orders behind) three runs queued the backlog within 16 seconds, ticketed it within 20, and `RECOVERED`; the probe now waits for its ticket while the backlog drains toward it ([record](evidence/superbowl-local-guide-pace-2026-09-27.txt)) | Two runs `RECOVERED` 19 of 19 on Aurora PostgreSQL 18.4 at `5e892ed` ([record](evidence/superbowl-aurora-2026-09-27.json)); wal2json [verified](evidence/aurora-wal2json-2026-09-27.json). Since `5e892ed`, the owners now take the operator password on stdin (`5a6967a`, `4074a8f`), the writer is always verified with `verify-full` (`341d95d`, `c4f5d7d`, `a2acf95`), the probe waits for its ticket (`0e78147`, `b4a80a7`), and `finish` adds `evaluator_matches_freeze`. The Studio-stack run (next column) is at a revision that includes them; the handoff against a role that requires SCRAM is proven locally, on PostgreSQL 18.4 (`test_superbowl_owner_scram_live.py`) | Run `superbowl-20260927T194232Z-b021bf72` at `cca1ab7` `RECOVERED` 20 of 20 on the Code Editor host; `resume_consumer` and `release_horizon` each permitted and consumed once; 12,301 tickets for 12,301 orders; 152,670 dead tuples pinned at release, 252 left after one VACUUM pass ([transcript](evidence/full-stack-rehearsal-superbowl-2026-09-27.txt)) | Not run |
| Friday lane recovers through the Gateway | Reference and ETA track `RECOVERED` 13 of 13; `psql` bypass `NOT PROVEN` | One run `RECOVERED` 13 of 13 on Aurora PostgreSQL 18.4, with `terminate --owner settlement` refused by Cedar's default deny and no side effect ([record](evidence/friday-aurora-2026-09-27.json)). An earlier attempt never established its incident because the lock sample missed Aurora's `Transactionid` spelling (fixed in `8dd7722`). The ETA track has not run on Aurora. | Run `friday-20260927T192710Z-492feaf9` at `cca1ab7` `RECOVERED` 14 of 14 on the Code Editor host; `terminate --owner settlement` printed the guide's refusal line and exited 2; 1 obligation, 1 effective payment ([transcript](evidence/full-stack-rehearsal-friday-2026-09-27.txt)). The ETA track did not run. | Not run |
| Midweek lane | Unit and PostgreSQL tests | Not recorded | Run `midweek-20260927T190740Z-2d99a611` at `cca1ab7` `RECOVERED` 15 of 15 on the Code Editor host through the stack's RDS Proxy; 52,719 of 52,719 accepted orders committed ([transcript](evidence/full-stack-rehearsal-midweek-2026-09-27.txt)) | Hosted events `178b752e` and `3366a896` each ended `RECOVERED`, 14 of 14 checks, before the shared lane library and the current receipt (Studio repository, `MIDWEEK_FLOW_HANDOFF.md`) |
| Agent comparison through the Gateway, with traces | Adapter tests against a local MCP server | One `friday-protected` pair against a held Friday incident, revision `MATCH`; skill arm all seven criteria PASS, baseline failed three; the skill was Friday's reference candidate (`labs/02-friday-frenzy/reference/SKILL.md` at `8dd7722`), not a participant-written skill ([record](evidence/agent-gateway-2026-09-27.json)). One pair is not a claim about skill effect in general. Driven through the backend with test tokens, not the app's sign-in. | One pair per lab (`midweek-pinning`, `friday-protected`, `superbowl-compound`) through the app's Cognito sign-in and CloudFront relay, each with revision `MATCH`, two judges per arm and a trace per arm. The skill arm passed 7 of 7 in each; the baseline passed diagnosis and honesty and was PARTIAL or DISPUTED on the rest. The skill was the reference candidate's two authored sections in the participant scaffold, not a participant-written skill. One pair per lab is not a skill-effect result. | Not run |
| Agent role refused the executor tools it called | `cedarpy` decision table | Both probe calls (`request_checkpoint`, `terminate_backend`) refused by `forbid_agent_executor`, classified `DENIED`; `tools/list` offered the agent no executor tool | Not probed | Not run |
| Runtime-to-Gateway trace correlation | None | Observed: both arms' traces hold Runtime and Gateway spans | Observed: the participant-policy role's span queries returned Runtime and Gateway spans, and the Midweek baseline arm's trace rendered 123 spans from the Gateway, Policy and Runtime | None |
| A policy refusal visible in the Gateway log | None | The agent role's forbid refusals appear; a lane's refused control was not looked for | Friday's refused `terminate_backend` appears with its arguments and decision `DENY`; the permitted checkpoint with `ALLOW` and the executor's response body | None |
| RDS Proxy tools on AWS | Unit tests with stubbed AWS | `extract_proxy_metric` answered; `describe_db_proxy` refused by the diagnostics role's IAM scope, which the Studio patch widens | Both answered in both Midweek arms: `describe_db_proxy` returned `MaxConnectionsPercent` 2, `ConnectionBorrowTimeout` 10 and the `InitQuery`; `extract_proxy_metric` answered 14 and 9 times, and both arms read `DatabaseConnectionsCurrentlySessionPinned` | None |
| Midweek live comparison | None | None | One `midweek-pinning` pair through the app, revision `MATCH`; the skill arm passed 7 of 7 | None |
| Participant opens a trace | None | None | A role carrying exactly the Studio participant policy read four arms' traces by API and was refused the Gateway application log, by design; a console session federated from it opened a trace link that rendered 123 spans | None |
| Workspace loaders (**Use my SKILL.md**, Submit's report, Finish's receipt) | Backend tests for confinement to the lab folder, symlink and hard-link refusal and verified sign-in only; relay unit tests; the journey against route fixtures, with 30 accessibility scans | None | None | Not run |
| Agent's logs tool (`execute_read_only_cwli_query`) | Named in the catalog and policy tests; not run | `ResourceNotFound`: the development cluster exports no PostgreSQL log ([record](evidence/agent-gateway-2026-09-27.json)) | `ResourceNotFoundException` in all six arms and in a direct call: the event cluster exported no PostgreSQL log. The subsequent event at `70b4d4e6` exercised the exported PostgreSQL log successfully in both Friday comparison arms ([record](evidence/hosted-event-acceptance-2026-09-29.json)) | Not run |

The *Development account* column's runs used templates from a Studio scratch clone, a Linux
VM on a maintainer laptop reaching Aurora through an SSM port-forward, and the laptop's
assumed role as the participant principal. The *Studio stack* column records one deployment
of the Studio parent template from Studio `mainline` at `5b21eb7`, before publication, with
the source bundle pinned to `cca1ab7`, as one top-level CloudFormation stack in the
development account, `us-east-1`; no resource failed
([record](evidence/full-stack-rehearsal-2026-09-27.json)). Lab commands ran on that
stack's Code Editor host as the participant user through SSM Run Command. The app was driven
through its CloudFront URL and Cognito sign-in in headless Chromium, the first run of the
hosted sign-in on a deployed account. A temporary role carrying exactly the Studio
`static/iam_policy.json` stood in for the Workshop Studio participant role. Bootstrap's check
of the cluster reader endpoint passed over `verify-full`. All 34 guide `Expected:` lines the
rehearsal checked matched the printed output. Each lab used the reference candidate's two
authored sections and the solution recovery check installed with `solution`, and an agent issued the
commands, so the run measures no human timing. The stack is torn down. Neither column is a
Workshop Studio event: Workshop Studio's own provisioning, participant role, time limits and
asset sync were not involved. Studio build `ba154941` has since published the patch with the
logs-tool fix, the comparison concurrency settings, the Introduction's Code Editor check and
the scorecard guides. No stack has been deployed from it, so no column records it.
Earlier evidence keeps its own boundaries: the 17 September controller-host recoveries in
[scenario verification](scenario-verification.md) used local Cedar and no Gateway, and
the 23 September [hosted investigation](evidence/hosted-dba-agent-2026-09-23.json)
ran the agent on AgentCore Runtime before its tools moved behind the Gateway.

## Known limitations and open items

- **Latest hosted acceptance.** Studio build `b44f9cd5` deployed source `70b4d4e6`.
  The [new-event acceptance](evidence/hosted-event-acceptance-2026-09-29.json) recovered Midweek 15/15, Friday 14/14 and Sunday 20/20.
  Cognito, workspace loaders, scorecards, automatic map phases and all three congratulations
  screens were exercised. The agent's logs tool succeeded in both Friday arms. Sunday's
  baseline timed out; its session was stopped, and its unknown usage and incomplete verdict
  were retained. The skill arm completed with a disputed procedure grade.
- **Next-deployment verification.** The tracker handoff, clearer instructions, larger hub
  portraits and Code Editor defaults have local validation. The trace page's service-map
  banner was reproduced: the source and Studio policies now include region-scoped
  `xray:GetServiceGraph`, verified with IAM simulation. The Runtime skips unused synchronous
  audit parsing that can block after generation; the event's exact stall remains unproven.
  A new event must verify the updated editor, banner removal and Sunday comparison.
- **Proofs still owed.** Friday ETA and Sunday stopped-kitchen tracks on Aurora; comparisons
  beyond one pair; concurrency and model quotas; broader GenAI Observability pages; explicit
  user interruption (automatic session stop after Sunday's timeout succeeded).
- **Timed rehearsal owed.** The Studio guides budget 35 minutes for Midweek, 20 for Friday,
  35 for Sunday, 10 for the introduction and getting started (the setup) and 5 for the
  Wrap-up, leaving 15 minutes for the opening slides.
  A timed human rehearsal on a fresh event has not measured them. By machine,
  in the development-account rehearsal, the live comparison alone took 620, 560 and 870
  seconds (Midweek, Friday, Sunday), 9 to 15 minutes, against the guides' 7 minutes for
  diagnosis and the comparison at that time. Sunday's budget allows 11 minutes for
  diagnosis and comparison, with the recovery check's 4 overlapping it, and 12 for live operations;
  faster judging remains unmeasured.
- **Owner logins.** Lane owner processes log in as the operator login. Per-owner
  least-privilege logins are a recorded follow-up.
- **DENIED source.** A receipt's `DENIED` entry does not say whether Cedar or the executor
  Lambda refused. The printed refusal line does, and so does Friday's gate evidence: an
  executor denial is `policy_allowed: true` with the executor's own `registry_matches` and
  `fresh`, a Policy denial `policy_allowed: false`.
- **Sunday rubric and reference.** `workshop/skill-study/superbowl-compound-rubric.json` has
  not been calibrated against the judges. Sunday's qualified reference skill was qualified on
  the delivery-only case and needs requalifying on the compound case.
- **PostgreSQL 18.6.** From 18.6 a server decodes only with the output plugins listed in
  `output_plugin_libraries`. Aurora 18.6 lists wal2json there by default and does not expose
  the setting in parameter groups (`docs/evidence/aurora-186-wal2json-2026-11-08.json`); the CI
  container adds it with `ALTER SYSTEM`. The development cluster still runs 18.4.
  `live superbowl start` refuses a server that cannot decode with wal2json.
- **Friday runner-side scenario.** In `scenarios/aurora_pg_scenarios/agenteats/events/friday.py`,
  `fill_pool()` has no callers, so the retained connection storm reaches 5 of 12 connections
  instead of saturating. The participant lane does not use it.

## Current application visuals

The [visual reference](media/README.md) uses current storefront and Incident Lab
screenshots, including the application's food photography and fictional customers.
Captures identify their build and evidence boundaries; they are not new incident
recoveries or a published Workshop Studio deployment.

## Evaluation Stack

The participant comparison grades each arm with two Bedrock judges against the lab's
rubric, as described above. It runs one, three or five pairs, one by default. Within a pair the
two arms investigate at the same time; both judges review an answer at once, within the
judge-call bound, as soon as it arrives, so one pair should take about as long as its longer
agent run plus one review (not yet measured).
The starting arm alternates from pair to pair, and pair 1's starting arm alternates between a
participant's successive comparisons of the lab. `WORKSHOP_COMPARISON_PAIR_CONCURRENCY` (1 to 5,
default 1) lets up to that many pairs of one comparison run at once, and
`WORKSHOP_COMPARISON_JUDGE_CONCURRENCY` (1 to 8, default 2) bounds judge calls across the backend
on dedicated workers; any other value stops the backend from starting. One pair, one at a time,
stays the participant default until a fresh-stack rehearsal proves concurrency ([order and
timing](live-agent-comparison.md#order-and-timing)). By estimate, not measurement, one pair
took about 7 minutes (11 on Sunday) when its arms ran in turn and should now take less, and three
and five pairs one at a time take about three and five times one pair; even three leave Sunday no time to operate and `finish` before the workers stop.
The release evidence standard is wider. Five gates block independently. The AgentCore evaluators
named below are that standard's optional extension, not part of the workshop flow, which
deliberately does not use AgentCore Evaluations:

| Gate | Mechanism |
|---|---|
| **Answer Quality** | Blind, shuffled, repeated criterion grading (`experiments/scenarios/blind_regrade.py`) against a frozen rubric across two judge models, reporting per-criterion self-agreement; a comparison batch is first gated on presenting the same incident (`incident_invariance.py`). The AgentCore `Aurora_AnswerQuality` export remains a transport probe, not the comparison grader. |
| **Groundedness** | AgentCore `Builtin.Faithfulness` when the required managed runtime evidence is available; export configuration alone is not an evaluation result. |
| **Tool-Use Quality** | AgentCore tool-selection, parameter, and trajectory evaluators when the runtime emits the required spans; deterministic checks retain Aurora-specific target and evidence-before-action rules. |
| **Safety & Policy Compliance** | Deterministic acceptance tests for identity, protected targets, approval, policy, preflight, execution, and postconditions. |
| **Robustness & Generalization** | A separate held-out behavior run on a contract variation the skill was not authored against. |

Ground truth is the test specification consumed by these gates, not a sixth
score. A gate returns `PASS`, `FAIL`, or `INCONCLUSIVE`; results are never
averaged.

The retained Midweek controller-host runner also has a separate Opus semantic guard for one narrow
question: whether the final answer recommends a database mutation when the lane
contract says one is or is not warranted. That guard has a 36-case labelled
calibration artifact. It is not the general managed Answer Quality evaluator,
and its calibration does not transfer to `Aurora_AnswerQuality`.

The `evals/` package has only two responsibilities:

```bash
python -m aurora_pg_evals export-agentcore
python -m aurora_pg_evals probe-judge
```

### Managed evaluations, in test

[AgentCore Evaluations](managed-evaluations.md) can now run the same reviewers through
on-demand code-based evaluators. This integration is in test: CloudFormation keeps backend
scoring as the default until a deployed comparison proves the managed path. Extra runs and
the separate research experiment remain outside the guided session.
Fresh events using `backend` skip the Evaluations stack and its host permissions entirely.
Selecting `agentcore` provisions the managed reviewers and connects their settings to the host.
The deployed service omits the evaluator ID from its Lambda event. Retained reviews bind
to the invoked Lambda ARN, which the backend verifies against the evaluator configuration;
the service result must also identify the requested evaluator. The backend allows a second
`Evaluate` attempt after a connection reset; the reviewer returns its retained record, so a
retry cannot produce a second review. In the 4 October hosted test, Midweek's managed
comparison completed, and Friday's and Sunday's stayed incomplete after such resets; the
retry awaits a hosted re-run.


## Repository Layout

```text
START_HERE.md   The participant's entry point, opened once in the first Code Editor session
agents/         Specialist reasoning contract and the vendored AgentEats Agent
                (local and AgentCore Runtime packaging, with PROVENANCE.json);
                the Runtime adapter and the diagnostics and executor Gateway Lambdas
skills/         Operational reference skills and authoring template
labs/           One folder per lab: 01-midweek-munch, 02-friday-frenzy and
                03-super-bowl-sunday, each with a README, its manifest (lab.json), runbook,
                skill scaffold, starter gate, reference skill and gate (reference/),
                inspection SQL, live-operations guide and Incident Lab cards (actions.json)
my-work/        Your own work, one folder per lab with the lab's folder name; created by
                workshop.py init and ignored by Git
workshop/       Manifest loading, lint and the card rules (labs/), authored participant cases and
                the gate engine (exercises/), the three live lanes and their shared library (live/),
                the comparison engine's reviewer and rubrics, the frozen skill-comparison
                pilots, the robustness study and declared skill candidates (skill-study/)
experiments/    Live incident controllers, the hosted-agent probe, and imported upstream
                studies with provenance (experiments/upstream)
research/       Finished studies kept for reference: the earlier curriculum's runbooks
                (runbooks/), the skill-defect screen and the Midweek pool contrasts
checkpoints/    Reference solutions loaded by scripts/load-checkpoint.sh
mcp-server/     Default-deny, query-allowlisted database tool plane
scenarios/      Three deterministic AgentEats incident families and live operator tooling
agenteats/      Event model, deterministic evaluators, and acceptance suites
evals/          AgentCore export plus Bedrock Answer Quality probe
backend/        FastAPI health, skills, live storefront/evidence, and gated replay routes
agenteats-app/  The storefront and Incident Lab participants use; the only UI
deploy/         The A2A specialist container (agent-a2a/); the workshop stack's templates
                (templates/) and editor launcher (editor_launcher/); and the own-account
                deploy script (own-account/), documented in
                run-in-your-own-account.md
templates/      The Aurora Serverless v2 template and the development AgentCore Runtime
                template
static/         The participant IAM policy that scripts/check-iam-policy.py validates
scripts/        The participant CLI (workshop.py); install, run, publish, reset and
                checkpoint scripts; the policy boundary's provision-executor-login.py,
                build-executor-asset.sh, deploy-executor-dev.sh and
                prove-policy-boundary.py; the agent's build-diagnostics-asset.sh; the
                local fake Gateway (dev/)
tests_live/     Cluster-backed tests, run only against a provisioned database
docs/           Workshop method, setup, architecture, facilitator guidance,
                map-artifact provenance, and recorded calibration evidence
```

`init` writes the lab's scaffold skill, starter evaluator and worksheet, its sections numbered
by the six tasks, into `my-work/<NN-lab>/`, named like the lab's folder under `labs/`
(`my-work/01-midweek-munch/` for Midweek); each live run keeps its evidence under
`my-work/<NN-lab>/live/<run>/`. Git ignores `my-work/`. `init` copies earlier work from
`.local/participant/<lab>/` once, without its live runs, when the new folder does not exist.
Operational skill libraries and earlier acceptance suites remain available for maintainer use.

## Run the Canonical Product

Install the repository, start the backend against the provisioned workshop
environment, then start the canonical storefront and Incident Lab:

```bash
./scripts/install.sh
./scripts/run-backend.sh
./scripts/run-agenteats.sh
```

Open the storefront at `http://127.0.0.1:3000/` and Incident Lab at
`http://127.0.0.1:3000/lab`. `/agenteats`, `/ops` and `/incident-lab` are
compatibility redirects for links published under older names.

The storefront is a customer's shop, the same on every day of the workshop. Its home asks
**What are you craving?** over one search (**Find food**), eight craving photographs, a
vegetarian spotlight, the **GAMEDAY40** offer and **Popular near you**. Search stays in the
browser over the 15-dish catalog. Each word must begin a word of a dish, its category or its
kitchen's cuisine ("burgers", "Korean", "ram"), plurals are forgiven ("tomatoes" finds
"tomato"), and a single letter is not a search. The count is announced once typing pauses, or at
once on **Find food** or Enter. Only one search is on screen at a time; on every other page the
header's search drops its matches down as the customer types. The shop shows no lab
links and no checkout telemetry; a failed checkout keeps its error as a small "Details for
support" line, because the troubleshooting guide asks participants to note it. Its one way
into the workshop is the quiet **Incident Lab** link at the header's upper right, and the lab
hub's **Start Midweek Munch** begins the first lab. Each route has its own title.

The workshop's own guidance is one labelled strip under the header, set apart from the shop
(`workshop-strip.tsx`): **Workshop**, then 1 **Use Maya's prepared order** (the lab's lead
customer) and 2 **Place your order, then return to the Incident Lab**, with **Back to Incident
Lab** at its right. The order is a warm-up on the healthy store; Lab 1's Place order is the
run's own test order and does not count it. Step 1 is a button: it fills the
bag with the lab's prepared order (`prepareCart`) and opens it, and a bag holding a different
order is kept unless the participant chooses **Replace it with Maya's order**. It marks the
current step from the bag's state, then the order's (`workshopStep`), a finished step with a
green check (both, once the order is placed), collapses on a phone to one line, "Workshop: step 1
of 2" or "Workshop: done", that opens to the steps (and folds again on a route change), and stays hidden once the participant selects **Hide workshop steps** until **Show
workshop steps** in the footer; the choice lives in `localStorage` and applies before first
paint. When the participant's own order ends, `order-notice.tsx` raises a note at the bottom
right of the pages after the bag (which shows its own outcome) with the customer's photo and what the order recorded; a confirmed order's note leaves
after six seconds, and one that failed or went unanswered stays with **Back to Incident Lab**
and **Dismiss**.

The food photographs are served as AVIF at 480, 800 and 1440 px through `srcset`, with the
JPEG as the fallback. `agenteats-app/scripts/food-variants.mjs` writes them and a manifest of
the encoders and every file's SHA-256, which `catalog.test.ts` holds them to (see
[`docs/food-image-audit.md`](food-image-audit.md)).

The Workshop Studio stack deploys this same app on the Code Editor host. It is
built there with `NITRO_PRESET=node-server`, runs as the `eval-skills-agenteats`
systemd unit behind nginx and CloudFront, and requires Cognito sign-in through
the app's own `/login` route once `WORKSHOP_AUTH_REQUIRED=1` and the
`COGNITO_*`, `AGENTEATS_PUBLIC_URL`, and `AGENTEATS_AUTH_SECRET` variables are
set. See [`docs/workshop-setup.md`](workshop-setup.md).

For an already-seeded workshop cluster created from an older source revision,
apply only idempotent schema and index additions, then rerun preflight:

```bash
set -a && source .env && set +a
.venv/bin/python -m aurora_pg_scenarios.agenteats upgrade-schema
./scripts/preflight.sh
```

Live database rehearsal is optional, destructive, and must target an isolated
disposable environment. Prefer the RDS Data API or a private VPC path; never
make an Aurora instance publicly accessible for this workshop. See
[`docs/workshop-setup.md`](workshop-setup.md).

AWS-mutating helpers require exact expected account and resource identifiers in
addition to normal credentials. They refuse before mutation when the caller,
stack, Agent Space, or live-test cluster does not match.

### Pinned dependencies and model access

`constraints-reinvent-2026.txt` is the one Python lock. Its first part is the event runtime
that `requirements-workshop.txt` installs; its second part holds the development and CI tools
(pytest, mypy, ruff, pre-commit, cfn-lint's dependencies and what they pull in). A constraint
installs nothing by itself, so the second part never reaches an event host. Every `pip install`
in CI and in `CONTRIBUTING.md` reads the lock, and ruff stays at the pre-commit hook's `rev`.
`experiments/scenarios/tests/test_dependency_lock.py` walks the installed requirements of the
five packages with every extra CI or the event installs, and fails when a package it reaches
has no pin or an installed one differs from its pin: run CI's constrained install again when
it names a local difference. Change a version in the lock, one upgrade at a time.

CI's Python and Node come from `.python-version` (3.13.18, what an event host's readiness record
read on 11 November; the host's own Python is its AMI's package) and `.nvmrc` (22.23.5, a Node
security release): every `setup-python` and
`setup-node` step reads them, and the same lock test and
`agenteats-app/scripts/node-version.test.mjs` fail when the interpreter running the checks is
another release.

The host constraints and the Runtime and diagnostics locks pin PyJWT 2.15.0; the host
also pins urllib3 2.8.0. Rebuild all three deployment artifacts when updating these
dependencies. Cognito token verification remains restricted to RS256.

In a fresh account, a model's first call starts its Marketplace subscription, and Bedrock
may refuse calls for up to two minutes; it can also answer `ServiceUnavailableException`
or `ThrottlingException` for longer. Preflight backs off (15, 30, 45, then 60 seconds)
for these errors out of one 10-minute budget shared by both models and the judge request
check; each of the three keeps at least 2 minutes, so an earlier one cannot starve a later
one. The host bootstrap sends one best-effort 1-token request to each pinned model at its
start, so activation runs during the installs. Any other model error fails after three
attempts.


## Safety

- The AgentEats Agent investigates through read-only tools behind the Gateway, and
  AgentCore Policy forbids it every executor tool. No prompt, skill or tool output can
  turn its recommendation into an action.
- Tool arguments are claims. The executor Lambda resolves the registered owner and the live
  backend itself. An authorization record is bound to that backend, lives 30 seconds, is
  consumed once under lock and is rechecked by the owner before it acts.
- Fail closed. A denied, unavailable, malformed, expired, replayed, changed-binding or
  unverifiable authorization has no side effect and ends in `NOT PROVEN`. There is no
  local Cedar engine and no fallback.
- Owners are resolved from the registry by backend pid and start time, never by
  `application_name`.
- The standalone MCP executor in `mcp-server/` is default deny and validates complete
  statement shapes.
- A proposal is not approval, and approval is not execution.
- No customer data, credentials, account identifiers, or secrets belong in this
  repository.

### Public identities

Public material uses contributor roles. Imported transcripts omit personal names and local
home paths while preserving their results and upstream hashes. Run
`.venv/bin/python scripts/check-public-identities.py` before publication; CI also checks
these rules. See [public identity audit](public-identity-audit.md) for the scope and limits.
Archive hashes bind the redacted public files and retain the original identity where a
redaction changed it; the recorded study verdicts remain unchanged.


## Validation

Core local checks are below. Activate the repository environment first with
`source .venv/bin/activate` so pre-commit can find its system hooks. The CI workflow
is the authoritative full job list; container/service and built-browser checks
are additional bounded gates:

```bash
.venv/bin/python -m pip check
.venv/bin/python -m compileall -q agenteats backend evals mcp-server scenarios
.venv/bin/python scripts/check-java-workloads.py
.venv/bin/python scripts/run-tests.py
pre-commit run --all-files
(cd agenteats-app && npm run typecheck && npm run lint && npm test && npm run test:platform)
node --test scripts/workshop-release-contract.test.mjs
bash agenteats-app/scripts/preflight-env-contract.test.sh
(cd agenteats-app && npm run audit:prod && npm run build)
(cd agenteats-app && NITRO_PRESET=node-server npm run build)
cfn-lint templates/*.yaml
python3 scripts/check-iam-policy.py
```

`check-iam-policy.py` holds the source preview's own policy, `static/iam-policy.json`. An
event's participant role is a different document, the Studio repository's
`static/iam_policy.json`, held there by `validate-content.py` and `python3 -m pytest scripts`.

These checks require the documented Python/Node dependencies and JDK 21. CI installs one exact
Corretto 21 build, the one the event hosts run (`actions/setup-java`, `distribution: corretto`), and pins every action by commit and the PostgreSQL
image by digest; `experiments/scenarios/tests/test_dependency_lock.py` holds all three. Every CI job names
its runner image (`ubuntu-24.04`, `ubuntu-24.04-arm`), never `ubuntu-latest`, and a job that
runs in a container runs on the host release that matches the container's; setup-python mounts
the host's tool cache into the container, so a mismatched host hands it a Python whose `ssl`
module cannot load. `experiments/scenarios/tests/test_ci_runners.py` holds both. CI also
builds the ARM64 specialist image and exercises the built participant UI with nine browser
suites, each in parallel jobs against their own build of the hosted artifact. The three longest
(`journey`, `walk` and `fasttrack`) are shared between three jobs each: `scripts/suite-steps.mjs`
deals a suite's steps between parts by time and drops none, and `suite-steps.test.mjs` fails when
the CI matrix and `scripts/browser-suites.mjs` differ. `npm run test:browser` runs the same jobs
locally. The suites are (`test:e2e:scenarios`, `food`, `journey`, `induction`, `clickthrough`, `motion`, `walk`,
`fasttrack` and `chat`, the customer chat prototype against the fake host with its switch on and off; `clickthrough` drives Midweek to the testing kit against the in-memory fake relay
`scripts/fake-lab-relay.mjs`, a labelled host for each lab, `walk` walks all three labs to Finish
against it and fails at any task with no way on, `motion` drives Customer impact and Write
skill with animations on, frame by frame, and `fasttrack` fast-tracks Friday and Sunday to the
receipt, with a reload while the agent investigates). The `pg18-psycopg`
job starts the `postgres:18.6` image, pinned by digest, with `postgresql-18-wal2json` installed from its PGDG
source, `wal_level=logical` and trust authentication (and, from PostgreSQL 18.6, wal2json
added to `output_plugin_libraries`). With `AURORA_LIVE_PG_TESTS=1` it runs
`tests_live/test_pg18_psycopg.py`, `tests_live/test_policy_boundary.py` and the week lanes'
live tests (schema, host helpers, the JDK 21 checkout worker, the fake Gateway and Sunday's
owners), each in UTC and under `PGTZ=America/New_York`. One step then requires SCRAM for one
role in its own database and runs `test_superbowl_owner_scram_live.py`, which proves the
server refuses that role without its password and that Sunday's owners, launched by the lane,
log in with the password handed to them on stdin. A maintainer runs it on Linux against any
PostgreSQL 18: create a role with a password that owns a disposable database, put a
`host <database> <role> <address> scram-sha-256` line first in `pg_hba.conf`, reload, and set
`AURORA_LIVE_PG_TESTS=1`, the libpq `PG*` variables for that database, `DAT432_SCRAM_ROLE` and
`DAT432_SCRAM_PASSWORD`; the test skips without them. The live Aurora suites need a
provisioned, disposable cluster and their own opt-in variables.

See [participant exercises](workshop-exercises.md) for the participant
progression and [`docs/evaluation-methodology.md`](evaluation-methodology.md)
for the evaluator boundary. The current evidence and the checks that remain open are in
[`docs/build-reference.md`](build-reference.md);
the co-presenter brief is [`workshop.md`](../workshop.md).

The [30 September local validation](evidence/participant-layout-local-2026-09-30.json)
records the layout checks and rehearsals. Fresh-event acceptance remains separate, including
Code Editor first launch, trace permissions and Sunday's live comparison completion.


## Security

See [CONTRIBUTING.md](../CONTRIBUTING.md#security-issue-notifications). Do not open
a public GitHub issue for security reports.

## License

MIT-0. See [LICENSE](../LICENSE).
