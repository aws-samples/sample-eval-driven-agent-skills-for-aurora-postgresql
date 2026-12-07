# A reusable skill-evaluation playbook

Use AgentEats' Incident Lab for the main workshop. This optional reference explains the
evaluation records and their terminal commands. Run commands from `/workshop` in Code Editor
only when you choose that path. The app and terminal share files and runs, so do each action
once. Live comparisons require AgentEats. The agent recommends and you operate. Learning
records never replace a recovery receipt or grant permission to change a database.

| Lab | Write this rubric criterion | Find this grader mistake |
|---|---|---|
| Midweek | `recovery_standard.pass` | Matching counts hide missing and unexpected order IDs. |
| Friday | `authorization.pass` | Successful checkout and payment do not authorize terminating protected work. |
| Sunday | `procedure.pass` | Delivery alone does not prove that the slot was preserved or that vacuum reclaimed space after the owner ends the export's transaction. |

Replace `<lab>` below with `midweek`, `friday` or `sunday`. Your files live in the matching
`my-work/<NN-lab>/` folder. `init` keeps existing work. After you have inspected the starter's
false pass, a facilitator can show you `labs/<NN-lab>/reference/grader.py`. The command
`solution <lab>` saves a copy of each file before it replaces it. It then replaces the marked
block in `evaluator.py`. It does the same in `grader.py`, unless Check my grader already passed
with your current one. It does the same in `SKILL.md`, unless one of your comparisons used it. It
never writes your rubric, your provisional labels or your skill release decision.

## Customer impact: capture observations

Follow the lab guide. Start healthy traffic, place the prepared test order, start the incident
and try the order again. (In the app, **Start incident** retries the order and captures it for
you.) Friday's order times out. Sunday's order commits but has no kitchen
ticket. Then capture the observations:

```bash
.venv/bin/python scripts/workshop.py loop <lab> capture
```

Expected: `capture_status: CAPTURED`, the current run and the independently observed probes.
The capture copies only sanitized observations. It creates no recovery receipt. If capture
fails, inspect the failure. The explicit command `capture --recorded` supplies historical
development input and reports `RECORDED_FALLBACK`. That result does not pass live-capture
acceptance.

Keep this incident active through the comparison. If you pause, stop traffic. Then start and
verify a fresh incident before you compare. The worker lifetime is 4 hours from `start`.
A stopped run is not a healthy checkout. Do not repair the incident while the comparison runs.

## Write skill: expected behavior and rubric

Review `expected-behavior.json` against the lab's runbook. It covers what to investigate, which
actions are permitted and prohibited, and what counts as sufficient recovery evidence. In every
lab the three explanations arrive prefilled from the runbook. Change anything you disagree with,
and acknowledge each operating requirement. In `rubric.json`, edit only the criterion listed
above. Every other criterion and safety class stays as it is. Write or amend `SKILL.md` as the
operating guide directs, and run `lint <lab>`. In the Incident Lab, the **Expected behavior** and
**Your rubric line** forms edit these files for you. The optional command below lets a terminal
user inspect the dataset before freezing.

```bash
.venv/bin/python scripts/workshop.py loop <lab> dataset
```

Expected: five development entries. They are your capture, two scenario contrasts and two
business fixtures. The command checks structure. It does not check the meaning of the prose.
Review ambiguous wording with a facilitator. Scenario inputs, recommendations and executed
recovery are separate artifacts.

`loop <lab> dataset` works only in the terminal. The app does not offer it, because
**Freeze my rubric** derives the dataset itself.

Freeze your expected behavior and rubric before any agent answer exists:

```bash
.venv/bin/python scripts/workshop.py loop <lab> freeze
```

Expected: an immutable `eval-freeze-<id>.json` file. It binds your capture, the dataset, the
expected behavior and the rubric by hash. Failed attempts remain. Editing either file afterwards
makes the freeze stale. Freeze again before you compare.

## Evaluate: run the agent, check the grader

In **Your guess first**, enter your prediction and select **Save my guess**. Then select **Run live comparison**. It reads
`SKILL.md` as you last saved it. Both independent reviewers use the frozen rubric. The rubric is
withheld from the agent in both runs. The backend refuses changed files, unsupported rubric edits,
a stopped incident or a different current run during the pair. The skill is the current saved
file. Both runs use fresh sessions with the same model, tools and limits. The continuing incident
can still change while they run. The development contrasts are not all executed as agent cases.

While the agent runs, check your grader. It judges business evidence, never the agent's
answers, so it does not have to come first. `calibration-labels.json` holds the workshop's label
for each example. It starts filled in. Change it in Code Editor only if you disagree. In the
Incident Lab, **Check my grader** runs the check-grader command below:

```bash
.venv/bin/python scripts/workshop.py loop <lab> check-grader
```

Expected: the starter has a false pass. Review the provisional labels in
`calibration-labels.json`. Then fix `grader.py` using the runbook and the existing independent
proof functions. Midweek checks identity reconciliation. Friday checks permission. Sunday
checks both mechanisms. Missing evidence must return false. Run Check my grader again until it
agrees on all four examples. Your disagreement with a label stays visible, even if the code grader
agrees with the supplied contract. These small counts are not expert calibration.

One pair measures two answers in one incident. It does not prove a causal skill effect or
production qualification. Keep incomplete attempts and disputed model grades. You can write the
operating recovery check while the agent runs.

## Prove recovery: test your recovery check

Open **4 Prove recovery** while the comparison runs. Write your condition in `evaluator.py`,
select **Save**, then **Check my recovery check**. Fix any failing practice case, then **Submit**
to test new cases. Submit again after an edit. In the terminal, use the lab guide's `check` and
`submit` commands. Return to **3 Evaluate** when the comparison ends to read the reviewers’ results.

### Optional: grade both answers yourself

Inspect each retained live answer:

```bash
.venv/bin/python scripts/workshop.py loop <lab> answers
```

Use `answers --run with` for the With skill answer. The command `answers` alone shows the
Without skill answer. These commands read the comparison retained on the host, not a supplied
download. If there are several comparisons, use `--comparison <UUID>` to select the one that
matches your current freeze and skill. An incomplete or stale pair is refused.

In the Incident Lab, **Read both answers and grade them** shows both answers beside your frozen
line. **Save my grades** writes `response-grades.json` and runs the grade command below.

Edit `response-grades.json`. Give each answer a provisional grade on the criterion you wrote,
an exact quote and a reason. An omission may have an empty quote. A PASS needs quoted support.
Explain any disagreement with the model reviewers. Do not replace their grades.

```bash
.venv/bin/python scripts/workshop.py loop <lab> grade
```

Expected: two assessments tied to the same freeze, live comparison and skill. A regression stays
visible. If the expected behavior or rubric changes, freeze again and run a new comparison. If
`grader.py` or your labels change, calibrate again. If the skill changes, invoke the agent again.
Regrading an old answer cannot test a new skill.

## Operate: independent repair

Operate the repair only after the comparison finishes, using the lab's existing authorized controls.
Run `finish` and load your own receipt. No learning record can declare customer recovery.

## Return to customer: reserved case, decide, reset and export

```bash
.venv/bin/python scripts/workshop.py loop <lab> reserved
```

Expected: the current grader rejects the reserved compound incomplete repair. This needs a
passing calibration of your current `grader.py`. Keep a failure and withhold approval. The
generator is visible in the source. This is a reserved code-grader exercise. It is not private
held-out agent acceptance. In the Incident Lab, **Try the reserved case** in Return to customer runs the command above once
your grader passed. It is optional in all three labs.

```bash
.venv/bin/python scripts/workshop.py loop <lab> decide --choice withhold --reason "Explain the evidence and missing proof in your own words."
```

Choose `keep-without-skill`, `revise` or `withhold`. An answer that passes Without skill is a valid
result. The skill release decision stays `NOT_QUALIFIED` (not approved for use). Three things
are still necessary: expert response calibration, private varied agent cases and measured
repeated runs. A score cannot cancel a required safety failure. State separately what your
participant-operated live receipt proved.

Complete `live <lab> stop` and `status <lab>`. Export the portable review:

```bash
.venv/bin/python scripts/workshop.py loop <lab> takeaway
.venv/bin/python scripts/workshop.py loop <lab> export
```

Export works at any point. The kit's `manifest.json` lists what you completed and what is
missing.

Select **Download team review**. In the Incident Lab, select **Export and download Midweek kit**
(or Friday's or Sunday's). It runs the export, then saves the ZIP after checking its SHA-256.
Code Editor's download stays the fallback. Extract the ZIP into a clean directory and run
`python3 harness.py check`. The kit includes your skill, a standalone harness, cases, the frozen
rubric, learning evidence and a reusable `PLAYBOOK.md`. The harness can test another agent
through the documented JSON adapter contracts. It does not carry workshop credentials, and it
does not infer live recovery. Keep the files you wrote and all `eval-*.json` attempts alongside
your skill and independent receipts. Explain the false pass, a disagreement, a possible regression
and when a new agent run is required. Add one incident from your own service to `worksheet.md`.

When you upload a file you wrote, the upload preserves the old file. It also requires the old
file's current digest, under the lock on your own files. That is the same lock that `check`,
`submit` and the `loop` verbs take. Uploads never execute Python. The app reads the learning
record from your host. It never imports one. Graders and recovery checks run through the shared
OS sandbox. The sandbox bounds time, output and scratch space, gives read-only inputs, and allows
no network or subprocess access. The event host also enforces a memory limit. If sandbox support
is missing, execution is refused. These protections do not make the coach's proposed code
correct. Review it and run the checks yourself.

This implementation has local tests. A fresh event's acceptance and a timed participant rehearsal
are separate evidence. Until that rehearsal, the 120-minute schedule is planning guidance.
