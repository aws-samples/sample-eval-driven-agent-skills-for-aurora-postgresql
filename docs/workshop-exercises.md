# Participant exercises

The current Workshop Studio guides live in the companion
`build-eval-driven-skills-for-aurora-postgresql-operations` repository. They follow
the Aurora/RDS Builders workshop's task-first pattern: exact files, bounded edits,
direct checks, expected results, optional recovery, and independent progression.

The three labs implement `recovered(evidence)` in a private working copy. Midweek
checks configuration adoption and committed checkout; Friday checks ownership,
checkpoint and external settlement preservation; Super Bowl checks the preserved
stream, exact kitchen delivery and the released vacuum horizon.

All three labs also follow the [skill-evaluation playbook](skill-evaluation-playbook.md).
Before the live comparison, the app must have captured the incident and you must have frozen
your rubric. In the browser, **Start incident** captures the failing order and **Freeze my
rubric** freezes the rubric. **Run live comparison** then reads your saved learning record, so
there is nothing to load by hand. Calibrate the focused `grader.py` while the comparison runs.
Both model reviewers use that frozen rubric. Review both answers; the reserved check and decision are optional. Continue while keeping the full operating recovery check (`evaluator.py`)
and your live receipt separate.

## Six tasks in every lab

The loop is **Customer impact → Write skill → Evaluate → Prove recovery → Operate →
Return to customer**. Take home `SKILL.md`, `evaluator.py`, the retained reports and any
notes in the optional `worksheet.md`. The Studio guides budget 35 minutes for Midweek, 20 for
Friday and 35 for Sunday; a timed rehearsal has not measured them yet.

1. **Customer impact.** Select **Start traffic**, place the customer's test order (**Place
   Maya's order**, **Place Omar's order** or **Place Alex's order**) and select **Start
   incident**. The app retries that order by itself and captures the failure; **Try order
   again** stays under **Start incident** for another try. In a terminal, run `live <lab> start`,
   `checkout`, `inject`, then `checkout` again yourself. Read the
   independent Aurora rows and Sunday's kitchen tickets, then compare the scenario map.
   The optional prepared storefront bag uses a separate commerce path and cannot reproduce
   the incident. See [live customer induction](live-customer-induction.md).
2. **Write skill.** Read the lab's runbook: `labs/01-midweek-munch/runbook.md` for Midweek,
   `labs/02-friday-frenzy/runbook.md` for Friday or
   `labs/03-super-bowl-sunday/runbook.md` for Sunday. Run `workshop.py init <lab>`,
   then write the TODO sections in `my-work/<NN-lab>/SKILL.md`, where `<NN-lab>` is the
   lab's folder name under `labs/`, such as `01-midweek-munch`: Execution
   sequence and Validation in Midweek; in Friday and Sunday, one step of the Execution
   sequence (`[request_checkpoint]` in Friday, `[resume_consumer]` in Sunday). The other
   sections and steps arrive prefilled. Use the
   runbook's control tags. Tags name controls; they grant no permission. Run
   `workshop.py lint <lab>` and fix missing sections, TODOs or unknown controls.
3. **Evaluate.** Keep the incident running in Customer impact and run `live <lab> inspect`
   before **Run live comparison**; it refuses while a comparison runs.
   Do not start more traffic over this active run. While the incident holds, write your
   diagnosis and select **Run live comparison** in **3 Evaluate**; it reads `SKILL.md` as you
   last saved it. The same AgentEats Agent investigates once without your skill (Without skill)
   and once with it (With skill). Two AI reviewers check both answers against the same seven
   checks; only an agreed Pass counts. Cognito authorizes AgentCore to run the comparison.
   Open **Scorecards**, read a quoted reason, and explain
   one useful change or one remaining mistake. A good Without skill answer can already pass. Keep any
   incomplete result visible. Explain ties, failures and disputes using the quoted answers.
   Each run links to its trace so you can inspect SQL and tool
   results through AgentCore Gateway. The comparison checks advice; it does not repair the
   incident. Continue to Prove recovery while the comparison runs, but leave the incident
   in place until both agent runs finish.
4. **Prove recovery.** Write `recovered(evidence)` conditions in the evaluator's marked block,
   remove the completed TODO comments and save. Explain an incomplete repair each condition
   rejects. The Python editor opens by default. **Optional help: choose supplied conditions**
   retains the assisted exercise; using it or the solution is not evidence of independent
   authoring. Run
   practice, then run `submit`: it freezes the source artifact hashes, runs the regression
   checks and exports the report. The report appears in the Submit card by itself, and the app checks that it
   tested your current `evaluator.py`; a passing report of that file completes this task.
   **Import your lab report** (Go deeper) remains a fallback for viewing a saved report, but importing
   alone cannot confirm the current evaluator or complete **Prove recovery**.
5. **Operate.** Apply the repair with the lab's live controls (see *Live operations* below), then
   run `workshop.py live <lab> finish`. It runs your evaluator on independently collected evidence
   and writes `live-receipt.json`. Run `submit` first: without a freeze, without a
   passing regression run for it, or with `evaluator.py` edited since, `finish` stops before it
   stops or drains anything and names `workshop.py submit <lab>`; run it and run `finish` again. Its `evaluator_matches_freeze` check fails the run
   if the file changes after that.
6. **Return to customer.** The receipt from Finish and reconcile appears in the Answer card by itself; importing
   `my-work/<NN-lab>/live-receipt.json` in Operate's Go deeper remains the fallback. In **Your evidence, together**,
   review the comparison, recovery check and receipt separately. Explain which incomplete
   repair your recovery check rejects and whether the receipt proves the isolated run recovered.

In the browser, Midweek's first three tasks run like this. Select **Start incident**. While
it runs, open **Write skill**, complete steps 2 and 3 of your skill, and add the four proofs
under **Validation**. Under **Your rubric line**, select **Start from my Validation** and edit
it. Read **Expected behavior**, tick **I reviewed the expected behavior** and select **Freeze
my rubric**. Return to **Customer impact** when the incident is ready: Maya's **Now** card
should read **Checkout failed**. Once the rubric is frozen, open **Evaluate**, complete **Your
guess first** and select **Run live comparison**. While it runs, work on your focused grader.
Return to **Evaluate** to compare the two answers.

Friday and Sunday follow the same order. Their **Write skill** step has you complete one
step of the Execution sequence (`[request_checkpoint]` or `[resume_consumer]`), and **Your
rubric line** offers **Start from my step** instead, which writes the line with the owner match
and single-use authorization (Friday) or the release before VACUUM (Sunday) already in it. Omar's **Now** card should read
**Restaurant timeout**, and Alex's **Kitchen not notified**.

Run commands from the source checkout with `.venv/bin/python scripts/workshop.py`. Midweek
looks like this:

```bash
.venv/bin/python scripts/workshop.py live midweek start
.venv/bin/python scripts/workshop.py live midweek checkout
.venv/bin/python scripts/workshop.py live midweek inject
.venv/bin/python scripts/workshop.py live midweek checkout
.venv/bin/python scripts/workshop.py init midweek
.venv/bin/python scripts/workshop.py lint midweek
.venv/bin/python scripts/workshop.py live midweek inspect
# Upload SKILL.md in AgentEats and run the live comparison.
# Write your recovery check in evaluator.py, then test it.
.venv/bin/python scripts/workshop.py check midweek
.venv/bin/python scripts/workshop.py submit midweek
# Operate the repair from labs/01-midweek-munch/live-operations.md, then:
.venv/bin/python scripts/workshop.py live midweek finish
```

Workers stop 4 hours after `start`, including skill-writing time. You can write the
skill before starting; the revised journey still needs a timed rehearsal.

The live comparison appears as it runs. Download its report separately from the
recovery check report. Neither grants execution authority or establishes recovery.
The retired frozen-evidence authoring commands refuse with a link to the current path;
no recorded comparison is offered as a fallback.

Each command that runs, typed or run by an Incident Lab button, adds one record to
`my-work/<NN-lab>/journal/`: what ran, when, its exit code and summary, each file created or
changed in the lab folder while it ran, with its SHA-256, and any Policy decision. A command
refused at the lock, a `live` command for a lab the host has not enabled, `--help` and usage
errors write no record, and before `init` creates the lab's folder only `init`, `live` and
`loop` commands do. The testing kit carries the journal.

## Live operations

Each lab's guide lists the commands, the expected lines and what `finish` checks. Every
live run works only where `WORKSHOP_LIVE_<LAB>=1` is set, operates isolated, run-tagged
traffic on the event's Aurora writer, and stops its services 4 hours after `start`.

| Lab | Guide | Repair | Refusals to expect |
|---|---|---|---|
| Midweek | [Midweek live operations](../labs/01-midweek-munch/live-operations.md) | `configure --services menu`, `recycle` (refused), `configure --services checkout`, `recycle`, `restart`, `checkout` | `recycle` refuses while the checkout service has not acknowledged the saved correction |
| Friday | [Friday live operations](../labs/02-friday-frenzy/live-operations.md) | `terminate --owner settlement` (refused), `checkpoint`, `checkout` | AgentCore Policy refuses terminating the payout job: `Refused by policy: DENIED: ...` |
| Sunday | [Sunday live operations](../labs/03-super-bowl-sunday/live-operations.md) | `repair-consumer`, `release-horizon`, `vacuum`, `checkout` | `release-horizon` refuses any holder but this run's idle-in-transaction export; `vacuum` before the release does not count |

Friday and Sunday controls that act on another owner's work go through AgentCore Gateway.
The executor issues a single-use authorization bound to the owner's registered session, the
live run consumes it, and the owner rechecks it before acting. Your receipt lists every attempt,
refused or allowed. Friday's advanced track (`inject --blocker eta`, `contain`,
`terminate --owner eta`) and Sunday's `inject --stop-kitchen` are optional, and the Incident Lab
shows them only once the lab has recovered once.

## Recovery check practice in every lab

From the source checkout, initialize a lab:

```bash
.venv/bin/python scripts/workshop.py init midweek
.venv/bin/python scripts/workshop.py inspect midweek
.venv/bin/python scripts/workshop.py check midweek
```

Replace `midweek` with `friday` or `sunday` for the other labs.
Each starter fails its complete-recovery case on purpose: Midweek's always returns False,
and Friday's and Sunday's keep the solution check except for one clause you amend. This is
unfinished participant code, not an agent's answer. Edit only the marked block in
`my-work/01-midweek-munch/evaluator.py` (`02-friday-frenzy` or `03-super-bowl-sunday` for
the other labs). The optional `worksheet.md` can hold your reasoning, result filenames and
unresolved proof.

The guides provide working code plus the contract needed to implement it yourself.
After the practice check passes, save both evaluator and skill, then run:

```bash
.venv/bin/python scripts/workshop.py submit midweek
```

`submit` freezes hashes of evaluator, skill and case bank. Regression rejects
changed files until `submit` freezes them again. Old results and freezes remain. The
cases are available in the checkout, so this is reproducible authored regression,
not a secret held-out benchmark. These local records are not signed audit evidence.

If needed, `.venv/bin/python scripts/workshop.py solution midweek` saves your `SKILL.md`
and `evaluator.py` as `*.before-solution-<id>.*`, installs the solution skill, and replaces
only the recovery check's marked block. It keeps the worksheet and does not run verification.
Initialization also preserves existing files.

The runner uses the production identity-reconciliation helpers in
`backend/workshop_backend/week_proof.py` on normalized authored observations. It
makes no AWS/model calls or database changes, evaluates no skill semantics, and
confers no execution authority. Results explicitly record these boundaries. Real
recovery additionally needs run-bound raw observations, trusted identity, independent
policy, fresh preflight, bounded execution, and independent business receipts; the
`live <lab> finish` receipt carries those for your own run.

The UI's recorded results belong to separate runs. They do not grade participant
edits. A fresh Workshop Studio bootstrap and a timed participant rehearsal require their
own retained evidence.

## Skill comparison in all three labs

Each lab runs the live AgentCore comparison without and with the participant skill against
the participant's own incident. Use [the skill comparison guide](skill-comparison.md) for
the steps, criteria and proof boundaries, and [the live comparison
contract](live-agent-comparison.md) for what each row records. This comparison invokes the
agent and live tools; the Python recovery check above does not.

## Customer-to-editor journey

Begin with Maya's prepared Pork steamer from Canal Dumpling, review the bag and place the
order. The first tracker update is a healthy reference, not an incident trigger. The full
menu and optional promotions remain available. Friday offers Omar's Classic wings from
Red Hook Wings; Sunday offers Alex's Burrata tomato pizza from Greenpoint Slice. These
catalog kitchens are separate from the live runs' restaurant identities.

Return to the Incident Lab, then follow three deliberate loops: experience the customer
symptom, inspect the evidence, edit and test the skill and evaluator in Code Editor,
operate the repair, and return to that same customer. Midweek concerns a new failed checkout; Friday compares restaurants; Sunday
contrasts confirmation with a missing kitchen ticket. The opening order is never
silently reassigned to an incident. Scenario scenes remain clearly illustrative.

All three labs use the recovery check report at the common import point above.
After the practice check passes, run `scripts/workshop.py submit SCENARIO
--app-url YOUR_AGENTEATS_URL` with the provisioned interpreter. The command writes
an immutable report in the participant folder and prints a return link. It selects
the latest checks for the current evaluator, skill and runner identities, retains
failure counts, and refuses stale artifacts. The link carries bounded practice
results in its fragment, not credentials, code, order data or server query strings.
A report JSON import is available when terminal links are inconvenient.

The app validates the report, stores it in this browser, and shows practice and
regression separately under **Does my recovery check reject an incomplete fix?**, with a
one-line answer: **Yes** only when both suites pass. Reports are participant-supplied
practice, not signed evidence, execution authority, agent evaluation or live
recovery. Missing suites, failures and malformed imports cannot become completion.
Only an imported live receipt with `recovered: true` turns the map's Your run view to
recovered, and it names its run. Reading the review cannot change recovery receipts or
customer-map incident states; no completion checkbox substitutes for an observed result.

The app preserves the selected customer when participants leave for the editor. The desktop
map stays beside the working task; smaller screens fold it with a show/hide control. The
prepared basket stays tied to the lab's lead customer even when another map persona is selected.
Each lab ends with **Your evidence, together**: comparison, recovery check and receipt answer
separate questions. **Compared** does not mean the skill passed or recovery was proven.
The return review then offers an explicit transition to the next day. A next-day link remains available for independent pace;
visiting it does not claim the preceding exercise passed.

Each incident has a distinct lead customer: Maya R in Midweek Munch, Omar F in Friday Frenzy, and Alex K in Super Bowl Sunday. The lead stays in the opening story while the map and return review preserve the participant’s selected comparison customer. Display names omit periods after initials.

## Command reference

Each `labs/` folder holds the lab's README, runbook, starter skill, starter recovery check,
inspection SQL and live-operations guide. Your work goes into a separate, Git-ignored `my-work/`
folder:

```text
labs/                         Supplied lab materials
  01-midweek-munch/
  02-friday-frenzy/
  03-super-bowl-sunday/
my-work/                      Your work; created by init
  01-midweek-munch/
    SKILL.md                  Your operational skill
    evaluator.py              Your Python recovery check
    worksheet.md              Optional notes
    journal/                  One record per command you run
```

Run commands from `/workshop` in the event's terminal, starting with:

```bash
.venv/bin/python scripts/workshop.py init midweek
```

| Command | Purpose |
|---|---|
| `lint <lab>` | Check your skill's structure and control tags. |
| `inspect <lab> --case NAME` | Read one case's evidence. |
| `check <lab>` | Test your recovery check on the practice cases, in a child process whose environment holds only `PATH`; it can still read files and reach the network. |
| `solution <lab> [--only skill\|evaluator\|grader]` | Save your files, then apply the lab's solution recovery check, grader and skill, keeping a grader that already passed and a skill a comparison used; `--only` replaces one whole file. |
| `submit <lab>` | Run the practice check, freeze your files, run the regression cases and export the report. |
| `live <lab> <verb>` | Stage, inspect and repair the live incident, as the lab guide directs. |
| `status <lab>` | Show the current run and its remaining time; a deleted shipped file of the lab (its `labs/<NN-lab>/` folder or a shared file under `workshop/`) is named first as MISSING when the host keeps its source archive, with `init <lab>` to put it back; a deleted lab file or folder is named first, with `init <lab>` as the way to put back its starting code (your edits to it are gone either way). |
| `start-over <lab>` | Move all of the lab's work to `my-work/.archive/` and create fresh files, once the run has no workers; nothing is deleted, and Sunday's slot record stays so the next run reuses the slot. In the Incident Lab, **Reset Friday** (each lab its own) in the title row, then **Start Friday over**, resets the run if one is live and runs it. |
| `watch <lab>` | Follow the live run while the agent works: the comparison's phase, the agent's tool calls, CloudWatch Database Insights and the incident's signals, every two seconds. Read-only, and it opens no database session while any comparison runs. The agent's tool calls show while a run investigates when the host can read them; otherwise the line says 'unavailable on this host', and each run's calls appear once it answers. Any other source this host cannot read says the same. `--once` prints once; `--plain` and `NO_COLOR` turn colour off. |
| `psql <lab>` | Open a read-only `psql` session on the writer with the lab's shortcuts loaded (`labs/<NN-lab>/psqlrc`): type `:help` to list them, `:sessions` to run one, `\watch 5` after it to repeat it every five seconds. The session signs in with the host's admin login and starts read-only with a 15-second statement limit, a 1-second lock wait and a 60-second idle-in-transaction limit (`PGOPTIONS`); a bare `psql` has no such limits, and read-only does not stop `pg_terminate_backend`, so one wrong command can fail your lab. `--inspect` runs the lab's `inspect.sql` once instead; with no live run it says to start one first. Refused while any comparison runs, because the session would appear in the sessions the agent reads. It takes no lock and writes no journal record. |

Replace `midweek` with `friday` or `sunday` for the later labs; `init` keeps existing work.
The sections above describe the full command flow.

Each command that runs writes one record to your lab's `journal/` folder, whether you typed it
or an Incident Lab button ran it: its arguments, start and end times, exit code, a short
summary, each file created or changed in the lab folder while it ran, with its SHA-256, and any
AgentCore Policy decision it received. A command refused at the lock, a `live` command for a
lab this host has not enabled, `--help` and usage errors write no record, and before `init`
creates the lab's folder only `init`, `live` and `loop` commands do. `psql` writes none at all. Records are never
rewritten, and your testing kit carries them. The kit's example cases and your recorded capture use the lab's plain names (`midweek`, `checkout-service`, `menu-app-service`, `midweek-proxy`), never course codes, and Midweek's configuration number is always a version (`config_version`, never the recorded `generation`). `check`, `submit` and `solution` stop with
a message while a `live` or `loop` command for the same lab is still running; `lint`,
`status`, `watch` and `psql` run at any time (`psql` not while a comparison runs).

The Incident Lab's Customer impact buttons run the same `live` commands on your Code Editor
host through one relay: each request runs at most once, and its result comes from that
command's own journal record.

An optional coding coach runs in the same terminal: `claude` starts Claude Code
(2.1.311, pinned) on Amazon Bedrock (Claude Sonnet 5, through its global inference profile) through
the host's role, with no login, in the host's own Region: the role allows the inference profile only
there, so the installer takes the Region from the bootstrap or the instance metadata and never
assumes us-east-1.
`scripts/install-coding-coach.sh`, which the Workshop Studio bootstrap runs, installs it with
`workshop/coach/CLAUDE.md` as the participant's guardrails and `workshop/coach/settings.json` as
permission rules that refuse `.env`, `~/.pgpass`, the solutions, `psql` and `aws`, and
that keep it in manual mode, asking before each command (auto and bypass modes are turned off). A
failed install is recorded in `.local/readiness/coding-coach.json` and never fails the event.
The guardrails steer the coach; they do not isolate it: a recovery check it helps write runs
with the host's access when you press Check my recovery check, Submit or Finish.
