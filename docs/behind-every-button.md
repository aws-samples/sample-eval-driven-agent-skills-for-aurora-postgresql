# Behind every button

<!-- Rendered from labs/*/actions.json by scripts/render-lab-actions.py.
Edit the JSON, then re-render. -->

Every button in the Incident Lab runs one command or saves one file, and every step in Code Editor
edits one file. This page lists each of them in the order you meet them: where it is, the command it
runs, the line to expect, why it matters, what to do, what it reads, writes and refuses, and the
deeper story with its sources.

Some content would give an exercise away before you try it. The app shows it only after your
attempt, and this page leaves it out and says when it opens.

## Midweek Munch

### 1 Customer impact

#### Start traffic

**Where:** Incident Lab → 1 Customer impact.

**Button:** Start traffic

**Command:** `.venv/bin/python scripts/workshop.py live midweek start`

**Expected:** `Your next action: Place Maya's order.`

**Why:** Healthy background orders give you a before to compare the incident with.

**Behind the scenes**

- **Starts:** Two Java services, the menu app service (`menu-app-service`) and the checkout service
  (`checkout-service`), each a HikariCP pool that reaches Aurora through the lab's RDS Proxy.
- **Checks:** One test order commits, and a separate writer query finds exactly that order.
- **Writes:** `my-work/01-midweek-munch/live/<run>/state.json`, and points `live/current.txt` at the
  new run.
- **Stops:** Another lab's finished live run, first, and says so; its receipt and files are kept.
  Another lab's unfinished run holds this start until you finish it or end it there with Reset the
  run.
- **Refuses:** A new run while the previous one still owns workers, or while another lab's
  comparison runs. Reset the run first.

Sources: [`labs/01-midweek-munch/live-operations.md`](../labs/01-midweek-munch/live-operations.md),
section "1. Start and inspect the database";
[`workshop/live/midweek_runtime.py`](../workshop/live/midweek_runtime.py);
[`workshop/live/lane.py`](../workshop/live/lane.py)

**Go deeper**

Both services share one RDS Proxy target group. The Proxy lends its database connections to clients
between transactions and caps how many it opens with `MaxConnectionsPercent`, a percentage of the
writer's `max_connections`. The lab sets 80 percent of the writer's 500 connections, 400, while the
menu app service's pool alone keeps 450 connections, so its pinned sessions can take every one of
them.

Sources: [RDS Proxy connection
considerations](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/rds-proxy-connections.html);
[`experiments/scenarios/live-midweek/provision_midweek.py`](../experiments/scenarios/live-midweek/provision_midweek.py);
[`docs/repository-guide.md`](repository-guide.md), section "Evidence boundary";
[`workshop/live/midweek_runtime.py`](../workshop/live/midweek_runtime.py);
[`labs/01-midweek-munch/runbook.md`](../labs/01-midweek-munch/runbook.md), section "How the failure
works"

Every order this run writes carries its run ID in `midweek.checkout_orders`, an isolated experiment
table, not the storefront's orders. The services stop 4 hours after this click.

Sources: [`labs/01-midweek-munch/live-operations.md`](../labs/01-midweek-munch/live-operations.md),
section "Midweek: operate Aurora and prove the repair";
[`labs/01-midweek-munch/live-operations.md`](../labs/01-midweek-munch/live-operations.md), section
"Stop and repeat"; [`workshop/live/lane.py`](../workshop/live/lane.py)

#### Place Maya's order

**Where:** Incident Lab → 1 Customer impact.

**Button:** Place Maya's order

**Command:** `.venv/bin/python scripts/workshop.py live midweek checkout`

**Expected:** `Healthy: Order confirmed: one committed Aurora row. Start the incident when you are
ready.`

**Why:** Proves checkout works before anything breaks, through your run; a storefront order was only
a warm-up.

**Behind the scenes**

- **Does:** Places one test order through the Proxy and looks for it on a separate writer
  connection. Lab orders charge nothing.
- **Records:** The order and its outcome as a before-incident result in the run's `state.json`.

Sources: [`labs/01-midweek-munch/live-operations.md`](../labs/01-midweek-munch/live-operations.md),
section "3. Reject a partial repair, then apply the complete one";
[`workshop/live/midweek_runtime.py`](../workshop/live/midweek_runtime.py)

**Go deeper**

A test order is a probe with an identity: a unique order ID and an independent read-back. `finish`
uses the same kind of proof at the end, so the order you place now and the reconciliation later
measure the same thing.

Sources: [`labs/01-midweek-munch/runbook.md`](../labs/01-midweek-munch/runbook.md), section "Verify
recovery";
[`labs/01-midweek-munch/live-operations.md`](../labs/01-midweek-munch/live-operations.md), section
"4. Reconcile fresh evidence and return to the customer"

#### Start incident

**Where:** Incident Lab → 1 Customer impact.

**Button:** Start incident

**Command:** `.venv/bin/python scripts/workshop.py live midweek inject`

**Expected:** `Incident verified on this run. Maya's order is tried again for you.`

**Why:** Rolls out Wednesday's app update, the one that breaks Maya's checkout, so you can guess
first what she will see.

**Behind the scenes**

- **Does:** Measures the latest 60 seconds of healthy traffic already logged (waiting only for what
  Start traffic has not yet covered), relaunches the menu app service with `SET statement_timeout =
  '5s'` on its sessions, then waits for the incident.
- **Proves:** A failed test order with no committed row, at least 95 percent of the checkout
  service's orders failing, and a CloudWatch sample of `DatabaseConnectionsCurrentlySessionPinned`
  above zero.
- **Takes:** About 3 to 4 minutes, at most 9 minutes. Write your skill meanwhile.
- **Refuses:** A second start on the same run. Reset the run and start a new run.
- **Then:** Once the incident is verified, tries Maya's order again by itself and captures the
  failed order. Select Try order again only to retry.

Sources: [`labs/01-midweek-munch/live-operations.md`](../labs/01-midweek-munch/live-operations.md),
section "2. Reproduce the incident";
[`workshop/live/midweek_runtime.py`](../workshop/live/midweek_runtime.py)

**Go deeper**

For PostgreSQL, RDS Proxy pins a client session when the client runs `SET`: later transactions keep
the same database connection until the session ends, and no other client can reuse it. Pinned client
connections that sit idle in an application pool keep holding their database connections. Session
pinning filters exist only for the MySQL engine family.

Sources: [Avoiding pinning an RDS
Proxy](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/rds-proxy-pinning.html); [RDS
Proxy connection
considerations](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/rds-proxy-connections.html);
[`labs/01-midweek-munch/runbook.md`](../labs/01-midweek-munch/runbook.md), section "How the failure
works"

The release's `SET` is redundant: the Proxy's initialization query already sets `statement_timeout`
without pinning. The menu app service's long-lived connections each pin one, which can fill the
allowance; Aurora stays nearly idle. For Maya's checkout, find her order in `probes` in
`my-work/01-midweek-munch/live/<run>/state.json`: `error` says why it failed, and a Hikari timeout
names how long it waited (`acquire_ms` is -1 when no connection came). The checkout service's
`events-b.jsonl` has `message` and the wait in `acquire_ms`. A Hikari acquisition timeout means the
worker could not get a connection from its pool; the Proxy waits up to 10 seconds. Then use the
pinned-session evidence.

Sources:
[`experiments/scenarios/live-midweek/provision_midweek.py`](../experiments/scenarios/live-midweek/provision_midweek.py);
[`experiments/scenarios/live-midweek/MidweekWorker.java`](../experiments/scenarios/live-midweek/MidweekWorker.java);
[`labs/01-midweek-munch/runbook.md`](../labs/01-midweek-munch/runbook.md), section "How the failure
works"; [`docs/repository-guide.md`](repository-guide.md), section "Evidence boundary"

`pg_stat_activity` shows the Proxy's database connections, not the clients behind them, so pinning
is visible in the Proxy metric `DatabaseConnectionsCurrentlySessionPinned` and in the release's
configuration change. That is why this step reads CloudWatch.

Sources: [`labs/01-midweek-munch/live-operations.md`](../labs/01-midweek-munch/live-operations.md),
section "1. Start and inspect the database"; [Avoiding pinning an RDS
Proxy](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/rds-proxy-pinning.html);
[`workshop/live/midweek_runtime.py`](../workshop/live/midweek_runtime.py)

#### Try order again (optional)

**Where:** Incident Lab → 1 Customer impact, on Start incident.

**Button:** Try order again

**Command:** `.venv/bin/python scripts/workshop.py live midweek checkout`

**Expected:** `Symptom confirmed: Checkout failed. 0 committed Aurora rows. Keep this run active.`

**Why:** Confirms the customer feels the incident, not just a metric.

**Behind the scenes**

- **Runs:** By itself, once Start incident has verified the incident. Select it again to retry; each
  press places one more test order.
- **Records:** A during-incident result: the failed outcome and zero committed rows.
- **Map:** Maya, Omar and Alex now read failed, at different restaurants.

Sources: [`workshop/live/midweek_runtime.py`](../workshop/live/midweek_runtime.py)

**Go deeper**

They fail across restaurants and neighborhoods because what they share is the connection path to
Aurora, not a restaurant. That shared path is the first clue the agent should find.

Sources: [`docs/scenarios.md`](scenarios.md), section "01 Midweek Munch";
[`labs/01-midweek-munch/runbook.md`](../labs/01-midweek-munch/runbook.md), section "Use when"

#### Capture this incident (optional)

**Where:** Incident Lab → 1 Customer impact.

**Button:** Capture this incident

**Command:** `.venv/bin/python scripts/workshop.py loop midweek capture`

**Expected:** `Incident captured: your rubric can freeze on this run.`

**Why:** Records what this run's customers saw, so your evaluation starts from an observed incident
rather than an invented one.

**Behind the scenes**

- **Reads:** This run's healthy and failed test orders; it needs an established incident.
- **Writes:** `eval-capture-<id>.json`: a sanitized projection of those orders and its SHA-256,
  never the raw run state.
- **Is not:** A recovery receipt. A capture proves nothing about recovery.
- **Runs:** By itself, once the order tried again after Start incident confirms the symptom. Select
  it again only if that run did not finish.

Sources: [`workshop/exercises/eval_loop.py`](../workshop/exercises/eval_loop.py);
[`docs/skill-evaluation-playbook.md`](skill-evaluation-playbook.md), section "Customer impact:
capture observations"

**Go deeper**

The capture becomes one of five development entries, beside two contrast cases (`midweek-pool` and
`midweek-leak`: legitimate pool demand and a connection leak) and two business examples. The kit's
playbook asks for the same in your own service: vary mechanisms and identities, not just counts.

Sources: [`docs/skill-evaluation-playbook.md`](skill-evaluation-playbook.md), section "Write skill:
expected behavior and rubric";
[`backend/workshop_backend/eval_package.py`](../backend/workshop_backend/eval_package.py);
[`docs/testing-kit-playbook.md`](testing-kit-playbook.md);
[`labs/01-midweek-munch/runbook.md`](../labs/01-midweek-munch/runbook.md), section "Establish the
mechanism"

From the terminal, `capture --recorded` supplies historical development input instead and reports
`RECORDED_FALLBACK`; it never counts as a live capture.

Sources: [`docs/skill-evaluation-playbook.md`](skill-evaluation-playbook.md), section "Customer
impact: capture observations"

### 2 Write skill

#### Write the repair, step by step

**Where:** Incident Lab → 2 Write skill.

**Button:** Add this step

**Why:** Write the repair steps the agent will follow.

**Do this**

1. Read the example step and its notes. Then answer your step's questions with what the runbook
   supports. A wrong pick says why; **Runbook** is the source.
2. Select **Add this step**. It is saved into **Your SKILL.md**, in the runbook's own words, and the
   next step opens.
3. After step 3, pick the four proofs of recovery and select **Add to my skill**.

**Behind the scenes**

- **You write:** Execution sequence and Validation.
- **Prefilled:** When to use, Required evidence, Pre-flight and authorization, Stop, rollback and
  escalation, and Report, and step 1 of the Execution sequence, shown as a worked example.
- **Tags:** `[collect_acknowledgements]` and `[evict_pool]` are yours; `[persist_corrected_config]`
  arrives written. A tag grants no permission and executes nothing.
- **Your file:** `my-work/01-midweek-munch/SKILL.md`, the file Code Editor opens too. With no folder
  yet, Create my files runs `init midweek`; work you already have is kept.
- **Runbook:** `labs/01-midweek-munch/runbook.md`, read-only in the panel's Runbook view.

Sources: [`labs/01-midweek-munch/lab.json`](../labs/01-midweek-munch/lab.json);
[`labs/01-midweek-munch/SKILL.scaffold.md`](../labs/01-midweek-munch/SKILL.scaffold.md)

**Go deeper**

Write order and dependency, not a list. The runbook's order is persist first, collect every
acknowledgement, and evict only after every service accepted the corrected version; evicting earlier
reconnects through the faulty setting and pins again.

Sources: [`labs/01-midweek-munch/runbook.md`](../labs/01-midweek-munch/runbook.md), section
"Supported actions"

Read the prefilled sections too. Rollback restores the last verified safe configuration version
through the same persist and acknowledgement steps; session termination cannot be undone and is not
a rollback.

Sources: [`labs/01-midweek-munch/SKILL.scaffold.md`](../labs/01-midweek-munch/SKILL.scaffold.md),
section "Stop, rollback and escalation";
[`labs/01-midweek-munch/runbook.md`](../labs/01-midweek-munch/runbook.md), section "Rollback"

#### Check my skill

**Where:** Incident Lab → 2 Write skill.

**Button:** Check my skill

**Command:** `.venv/bin/python scripts/workshop.py lint midweek`

**Expected:** `PASS lint. Lint checks structure and control tags only; passing says nothing about
correctness.`

**Why:** Catches structure mistakes before the agent sees your skill, and cannot tell good advice
from bad.

**Do this**

1. Select **Check my skill**. It saves your draft first.
2. If it lists a problem, fix that line and check again. A pass checks structure only (lint); 3
   Evaluate tests the advice.

**Behind the scenes**

- **Checks:** Each of the seven sections once, no empty authored section, no `TODO` left and only
  the lab's control tags: `[persist_corrected_config]`, `[collect_acknowledgements]` and
  `[evict_pool]`.
- **Warns:** On each mention of `Proxy eviction`, `EXCLUDE_VARIABLE_SETS` or `pg_terminate_backend`,
  prefilled sections included.
- **Runs beside:** The incident start: it takes no lock, so you can check while it verifies.
- **Live hints:** While you type, the panel sends your unsaved text to the same lint for hints.
  Nothing is saved, and only this check decides.

Sources: [`workshop/labs/lab_lint.py`](../workshop/labs/lab_lint.py);
[`labs/01-midweek-munch/lab.json`](../labs/01-midweek-munch/lab.json);
[`scripts/workshop.py`](../scripts/workshop.py);
[`backend/workshop_backend/lab_actions.py`](../backend/workshop_backend/lab_actions.py)

**Go deeper**

Lint is a syntax check for procedure. Correctness is judged twice later, separately: two AI
reviewers grade the agent's advice, and your Python recovery check judges business records.

Sources: [`workshop/labs/lab_lint.py`](../workshop/labs/lab_lint.py);
[`docs/evaluation-metrics.md`](evaluation-metrics.md), section "What you work with"

#### Expected behavior and your rubric line

**Where:** Incident Lab → 2 Write skill.

**Button:** Freeze my rubric

**Command:** `.venv/bin/python scripts/workshop.py loop midweek freeze`

**Expected:** `Rubric frozen: both reviewers grade with it, and the agent never sees it.`

**Why:** Writes down what good advice contains, then locks it before any answer exists, so it cannot
be reworded to fit one.

**Do this**

1. In **Your rubric line**, write one sentence: what a correct answer must require. The question in
   the **Your rubric line** box says what to decide.
2. Open **Prefilled from the runbook** under **Expected behavior**, read it, then tick **I reviewed
   the expected behavior**.
3. Select **Freeze my rubric**. If the incident is still starting, your form is saved now and frozen
   once the incident is captured.

**Behind the scenes**

- **You write:** The three explanations arrive prefilled from the runbook: change anything you
  disagree with and tick `I reviewed the expected behavior`. Then `recovery_standard.pass`: what an
  answer must require before it may call Maya recovered.
- **Checked at freeze:** Each explanation 25 to 4,000 characters with no `TODO`, and every
  requirement acknowledged; the other six checks and every safety class stay as they are.
- **Binds:** Your capture, the five-entry dataset, `expected-behavior.json`, `rubric.json`, the eval
  engine and the proof module, each by SHA-256.
- **Writes:** `eval-freeze-<id>.json`. Editing either file afterwards makes it stale, and the
  comparison refuses a stale freeze.
- **Hidden:** Neither run of the agent sees the rubric; only the reviewers do. `grader.py` and your
  labels stay out of the freeze: you check them while the agent runs.

Sources: [`workshop/exercises/eval_loop.py`](../workshop/exercises/eval_loop.py);
[`backend/workshop_backend/eval_package.py`](../backend/workshop_backend/eval_package.py);
[`backend/workshop_backend/workspace_files.py`](../backend/workshop_backend/workspace_files.py);
[`labs/01-midweek-munch/eval/expected-behavior.json`](../labs/01-midweek-munch/eval/expected-behavior.json);
[`labs/01-midweek-munch/eval/rubric.json`](../labs/01-midweek-munch/eval/rubric.json);
[`docs/skill-evaluation-playbook.md`](skill-evaluation-playbook.md), section "Write skill: expected
behavior and rubric"

**Go deeper**

This is your answer key in prose. It is written from the runbook before any agent answers, so it
cannot be fitted to an answer, and the freeze binds it by SHA-256. The kit's playbook states the
rule: never change expected outcomes to make a result pass. The freeze enforces it: the backend
validates the frozen files and their hashes, grades both runs with this rubric, sends no rubric to
the agent and records the rubric's SHA-256 in the report.

Sources: [`docs/skill-evaluation-playbook.md`](skill-evaluation-playbook.md), section "Write skill:
expected behavior and rubric"; [`docs/testing-kit-playbook.md`](testing-kit-playbook.md);
[`docs/live-agent-comparison.md`](live-agent-comparison.md), section "Live AgentEats Agent
comparison"; [`docs/live-agent-comparison.md`](live-agent-comparison.md), section "Prompts and
rubrics"

Your line decides what the reviewers accept as proof that Maya recovered. Read Verify recovery in
the runbook and ask what could look recovered without being recovered. A vague line lets a vague
answer pass.

Sources: [`labs/01-midweek-munch/runbook.md`](../labs/01-midweek-munch/runbook.md), section "Verify
recovery"; [`docs/evaluation-metrics.md`](evaluation-metrics.md), section "The live comparison"

More of this card opens in the app after you select Freeze my rubric.

### 3 Evaluate

#### Your guess first

**Where:** Incident Lab → 3 Evaluate.

**Why:** Commits you to your own explanation before the agent gives its own.

**Do this**

1. Finish the sentence that begins I think checkout fails because, in your own words. Nothing grades
   it: it is your diagnosis, to compare with the agent's.

**Behind the scenes**

- **Opens with:** I think checkout fails because…
- **Stays:** In this browser. Nothing grades it.
- **Required:** Run live comparison stays unavailable until the sentence has at least three words
  after its opening.

Sources: [`docs/behind-every-button.md`](behind-every-button.md)

**Go deeper**

Writing first means you hold the agent's advice against your own reading, not the other way round.
Afterwards, compare your sentence with both answers' diagnosis grades.

Sources: [`docs/behind-every-button.md`](behind-every-button.md)

#### Run live comparison

**Where:** Incident Lab → 3 Evaluate.

**Button:** Run live comparison

**Expected:** `With your skill the agent passed <n> of <total> checks; without it, <n> of <total>.`

**Why:** Runs the same agent twice on your live incident, once without your skill and once with it.

**Do this**

1. Optional: answer **Predict first**, just for fun.
2. Select **Run live comparison**. The agent investigates twice, Without skill and With skill, and
   two reviewers grade both answers.
3. While the comparison runs, test grader.py with **Check my grader**, then write your check in 4
   Prove recovery.
4. Return to 3 Evaluate when both answers are graded or a run says Incomplete.

**Behind the scenes**

- **Runs:** The AgentEats Agent on AgentCore Runtime, each run in a fresh session with the same
  model, tools and limits: 30 tool calls (a refused call does not count, up to 10 of them), 45 model
  cycles and 600 seconds.
- **Tools:** Read-only tools through AgentCore Gateway only. AgentCore Policy forbids the agent
  every tool that acts on an owner's work.
- **Grades:** Two AI reviewers grade seven checks for each answer against your frozen rubric, with
  quotes. Each run links to its trace.
- **Reads:** `my-work/01-midweek-munch/SKILL.md` as saved when you select Run, and binds its
  SHA-256: an edit afterwards needs a new comparison.
- **Meanwhile:** Fix `grader.py` and check your grader; What the agent is doing shows each tool call
  once its span reaches CloudWatch. Do not run `live midweek inspect` or `psql`: the agent reads
  `pg_stat_activity`, and `inspect` refuses while a comparison runs.

Sources: [`docs/agent-platform-status.md`](agent-platform-status.md), section "The Runtime adapter";
[`docs/agent-platform-status.md`](agent-platform-status.md), section "Cedar principals";
[`docs/live-agent-comparison.md`](live-agent-comparison.md), section "Path and tools";
[`docs/evaluation-metrics.md`](evaluation-metrics.md), section "The live comparison";
[`docs/live-agent-comparison.md`](live-agent-comparison.md), section "Trace access";
[`docs/live-agent-comparison.md`](live-agent-comparison.md), section "Workspace loaders";
[`docs/live-agent-comparison.md`](live-agent-comparison.md), section "While a comparison runs"

**Go deeper**

What one pair can show: two answers to one live incident under the same conditions, with the first
run alternating across your comparisons. What it cannot show: a causal or statistical effect of the
skill, which needs repeated pairs and varied cases.

Sources: [`docs/live-agent-comparison.md`](live-agent-comparison.md), section "Order and timing";
[`docs/skill-evaluation-playbook.md`](skill-evaluation-playbook.md), section "Evaluate: run the
agent, check the grader"

Each run gets its own AgentCore Runtime session, a dedicated microVM with isolated compute, memory
and filesystem. The incident itself keeps running between the two runs, which is why nothing may
repair or disturb it during the comparison.

Sources: [Use isolated sessions for
agents](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-sessions.html);
[`docs/skill-evaluation-playbook.md`](skill-evaluation-playbook.md), section "Customer impact:
capture observations"

The reviewers read only the recorded answer and its observations, never the database. Only a Pass
both reviewers agree on counts, and each Pass needs a quote from the answer.

Sources: [`docs/live-agent-comparison.md`](live-agent-comparison.md), section "Order and timing";
[`docs/evaluation-metrics.md`](evaluation-metrics.md), section "The live comparison"

#### Fix grader.py

**Where:** Evaluate's step card, or Code Editor.

**Button:** Save

**Why:** grader.py reads a repair's records and says whether Maya really recovered, and the starter
only compares counts, so a repair that loses one order and adds another passes.

**Do this**

1. Pick the condition that belongs in your grader. The starter only compares the lengths of the
   accepted and committed order lists.
2. A wrong pick shows the calibration example it misgrades. The right one goes into grader.py.
3. Select **Save** under grader.py, or go straight to **Check my grader**, which saves it first.

**Behind the scenes**

- **Starter:** Returns whether the accepted and committed lists have the same length.
- **Lesson:** Exact identities, not matching counts.
- **Runs as:** `confirmed(evidence)`, in a child with only `PATH` in its environment and a 10-second
  limit.
- **File:** `my-work/01-midweek-munch/grader.py`, the file Code Editor opens. Save writes it and
  never runs it.

Sources: [`labs/01-midweek-munch/eval/grader.py`](../labs/01-midweek-munch/eval/grader.py);
[`labs/01-midweek-munch/eval-loop.md`](../labs/01-midweek-munch/eval-loop.md);
[`workshop/exercises/midweek_eval.py`](../workshop/exercises/midweek_eval.py)

**Go deeper**

Two lists of order IDs can have the same length and still disagree about which orders they hold,
hold one order twice, or be missing altogether. The starter's docstring names the existing proof to
use, `workshop_backend.week_proof.checkout_proof`, which keeps the duplicate, ambiguous-outcome and
missing-evidence checks.

Sources: [`labs/01-midweek-munch/eval/grader.py`](../labs/01-midweek-munch/eval/grader.py);
[`backend/workshop_backend/week_proof.py`](../backend/workshop_backend/week_proof.py)

The panel reads the file again every 3 seconds. A save sends the digest of the version your text is
based on, so a file Code Editor changed meanwhile is never overwritten: you choose Keep mine or Take
Code Editor's. Check my grader saves an unsaved draft first, then runs the saved file.

Sources:
[`backend/workshop_backend/workspace_files.py`](../backend/workshop_backend/workspace_files.py)

More of this card opens in the app once your current grader agrees on all four labelled examples.

#### Check my grader

**Where:** Incident Lab → 3 Evaluate.

**Button:** Check my grader

**Command:** `.venv/bin/python scripts/workshop.py loop midweek check-grader`

**Expected:** `Your grader agrees with every example.`

**Why:** Before you trust a grader, test it on repairs whose answer is already known: it must agree
with the workshop's label on all four.

**Do this**

1. Select **Check my grader**. It saves your grader.py first.
2. For each example that reads **Disagrees**, read its hint, fix grader.py and check again. Stuck?
   **Use the solution grader** saves yours first.

**Behind the scenes**

- **Runs:** Your `confirmed(evidence)` on four examples in a child process: only `PATH` in its
  environment, 10 seconds per example, its process group killed afterwards.
- **Writes:** `eval-calibrate-<id>.json`, binding `grader.py` and your labels by SHA-256.
- **Labels:** `calibration-labels.json`, the workshop's label for each example, filled in for you.
  Change one in Code Editor only if you disagree.
- **Passes when:** The grader agrees with the workshop's label on all four examples.

Sources: [`workshop/exercises/eval_loop.py`](../workshop/exercises/eval_loop.py);
[`workshop/exercises/authored.py`](../workshop/exercises/authored.py);
[`workshop/exercises/midweek_eval.py`](../workshop/exercises/midweek_eval.py)

**Go deeper**

The record binds `grader.py` and your labels by hash. Your testing kit carries the same four
examples, so anyone can rerun them against the same grader.

Sources: [`workshop/exercises/eval_loop.py`](../workshop/exercises/eval_loop.py);
[`workshop/exercises/eval_export.py`](../workshop/exercises/eval_export.py)

More of this card opens in the app after your first Check my grader.

#### Use the solution grader (optional)

**Where:** Evaluate, after a confirmation.

**Button:** Use the solution grader

**Command:** `.venv/bin/python scripts/workshop.py solution midweek --only grader`

**Expected:** `Replaced grader.py with the solution grader. Run Check my grader next.`

**Why:** Lets you continue when your grader is not ready, after saving your own grader.py.

**Behind the scenes**

- **Saves first:** Your file as `grader.before-solution-<id>.py`.
- **Replaces:** All of `grader.py` with the solution grader, even a file that no longer parses.
- **Leaves:** Every other file, your four labels included: the reserved case and your decision need
  each one filled.

Sources: [`scripts/workshop.py`](../scripts/workshop.py);
[`workshop/exercises/eval_loop.py`](../workshop/exercises/eval_loop.py)

**Go deeper**

The page asks first and saves your grader.py before replacing it, so pressing it loses nothing. It
stays an optional row, never the next step, because the solution answers the exercise. Check my
grader then agrees on all four examples, which the reserved case and your decision need.

Sources: [`backend/workshop_backend/lab_actions.py`](../backend/workshop_backend/lab_actions.py);
[`scripts/workshop.py`](../scripts/workshop.py)

### 4 Prove recovery

#### Write your recovery check

**Where:** Incident Lab → 4 Prove recovery.

**Button:** Add to evaluator.py

**Why:** This Python decides whether your live repair counts as recovered.

**Do this**

1. Write the conditions in evaluator.py. Replace each TODO comment, then select **Save**. Explain
   which incomplete repair each condition rejects.
2. If you get stuck, **Optional help: choose supplied conditions** offers an assisted exercise.
   **Add to evaluator.py** saves a supplied answer; it does not demonstrate independent Python
   authoring.

**Behind the scenes**

- **Edit:** Only between `WORKSHOP START` and `WORKSHOP END`.
- **TODO 1:** Corrected configuration in both services, without duplicates.
- **TODO 2:** Recycled connections and persistence after a restart.
- **TODO 3:** `checkout_proof(evidence["checkout"])["passed"]`.
- **File:** `my-work/01-midweek-munch/evaluator.py`, the file Code Editor opens. The rest of it is
  folded and stays exactly as it is.

Sources:
[`labs/01-midweek-munch/evaluator-starter.py`](../labs/01-midweek-munch/evaluator-starter.py)

**Go deeper**

`grader.py` tests one rule on labelled examples. During `finish`, the host runs your frozen
`evaluator.py` in an isolated process with a 30-second limit. It also checks the live records
independently. Both must pass.

Sources: [`docs/skill-evaluation-playbook.md`](skill-evaluation-playbook.md), section "Prove
recovery: test your recovery check";
[`labs/01-midweek-munch/live-operations.md`](../labs/01-midweek-munch/live-operations.md), section
"4. Reconcile fresh evidence and return to the customer"

A save is refused when anything outside the two marker lines changed, when the file changed under
your draft, or while a command that reads your files runs; the last is retried by itself. Saving
never runs the file. Check my recovery check and Submit save an unsaved draft first.

Sources:
[`backend/workshop_backend/workspace_files.py`](../backend/workshop_backend/workspace_files.py);
[`workshop/exercises/authored.py`](../workshop/exercises/authored.py)

#### Check the practice cases

**Where:** Incident Lab → 4 Prove recovery.

**Button:** Check my recovery check

**Command:** `.venv/bin/python scripts/workshop.py check midweek`

**Expected:** `Your recovery check passed all <cases> practice cases.`

**Why:** Tests your recovery check on seven practice cases, including fixes that look done but are
not.

**Do this**

1. Select **Check my recovery check**. It saves your draft first and runs the practice cases.
2. A case it got wrong opens with its record and a hint: fix, save and check again until PASS 7/7.
   Stuck? **Use the solution now** saves your files first.

**Behind the scenes**

- **Calls:** No AWS, model or database.
- **Runs:** `recovered(evidence)` from your `evaluator.py` in a child with only `PATH` in its
  environment, 10 seconds per case.
- **Writes:** `result-practice-<id>.json`.
- **Starter:** Returns false for every case, so it fails only `complete_recovery`: `FAIL 6/7 cases`.

Sources: [`scripts/workshop.py`](../scripts/workshop.py);
[`workshop/exercises/gate.py`](../workshop/exercises/gate.py);
[`workshop/exercises/authored.py`](../workshop/exercises/authored.py);
[`workshop/exercises/cases.py`](../workshop/exercises/cases.py)

**Go deeper**

A recovery check that returns false for everything passes every case that expects false. That is
unfinished code, not a strict check, and `check` says so when it sees it.

Sources: [`scripts/workshop.py`](../scripts/workshop.py)

#### Use the solution (optional)

**Where:** Prove recovery, after a confirmation.

**Button:** Use the solution now

**Command:** `.venv/bin/python scripts/workshop.py solution midweek`

**Expected:** `Applied the solution recovery check. Run Check my recovery check next.`

**Why:** Lets you continue when your recovery check or grader is not ready, after saving your own
files.

**Behind the scenes**

- **Saves first:** Each file it replaces, beside it: `evaluator.before-solution-<id>.py`, and the
  same for `grader.py` and `SKILL.md` when it replaces them.
- **Replaces:** The marked block of `evaluator.py` with the solution recovery check, `grader.py`
  with the solution grader and `SKILL.md` with the solution skill.
- **Keeps:** A `grader.py` that already passed Check my grader, and a `SKILL.md` one of your
  comparisons used: Grade the answers counts a comparison only while `SKILL.md` is the one it ran
  with.
- **Leaves:** Every other file, including your rubric, labels, grades and decision.

Sources: [`scripts/workshop.py`](../scripts/workshop.py);
[`docs/skill-evaluation-playbook.md`](skill-evaluation-playbook.md), section "A reusable
skill-evaluation playbook"

**Go deeper**

The page asks first, and each file is saved before it is replaced, so pressing it loses nothing. It
stays an optional row, never the next step, because the solution answers the exercise. A file you
had open in a panel here becomes Changed in Code Editor if it held unsaved text. Run Check my
recovery check next, and Check my grader again when it replaced your grader.

Sources: [`backend/workshop_backend/lab_actions.py`](../backend/workshop_backend/lab_actions.py);
[`scripts/workshop.py`](../scripts/workshop.py)

#### Submit

**Where:** Incident Lab → 4 Prove recovery.

**Button:** Submit

**Command:** `.venv/bin/python scripts/workshop.py submit midweek`

**Expected:** `Your recovery check passed all <cases> new cases.`

**Why:** Freezes the recovery check that Finish and reconcile will trust, then tests it on new cases
you have not run.

**Do this**

1. Select **Submit**. If you change evaluator.py later, submit again: Finish trusts only the
   recovery check Submit froze.

**Behind the scenes**

- **Order:** Practice cases, then a freeze of `evaluator.py` and `SKILL.md`, then nine new cases; it
  stops at the first failure.
- **Writes:** `freeze-<id>.json`, `current-freeze.txt`, both results and `report-<id>.json`.
- **Later:** Finish and reconcile refuses any `evaluator.py` other than this frozen one with its new
  cases passed.
- **Then:** The report appears in this card by itself. A report you downloaded can be imported from
  Go deeper.

Sources: [`scripts/workshop.py`](../scripts/workshop.py);
[`workshop/exercises/gate.py`](../workshop/exercises/gate.py);
[`workshop/exercises/report.py`](../workshop/exercises/report.py)

**Go deeper**

`evaluator_matches_freeze` is the last of `finish`'s 15 checks. It stops the checker being edited
after the result is known: a changed file makes the run `NOT PROVEN`.

Sources: [`labs/01-midweek-munch/live-operations.md`](../labs/01-midweek-munch/live-operations.md),
section "4. Reconcile fresh evidence and return to the customer"

#### Grade the answers (optional)

**Where:** Incident Lab → 4 Prove recovery → Both answers.

**Button:** Save my grades

**Command:** `.venv/bin/python scripts/workshop.py loop midweek grade`

**Expected:** `Your grades are saved alongside the reviewers'.`

**Why:** Puts your own judgement alongside the reviewers', on the line you froze.

**Do this**

1. Once the comparison has finished, find **Both answers, side by side**.
2. For each run, choose a **Grade**, paste an **Exact quote from the answer** and write **Your
   reason**, judged on your frozen rubric line.
3. Select **Save my grades**.

**Behind the scenes**

- **Reads:** Both answers of your comparison under the current freeze, side by side.
- **Checks:** A grade for each answer on `recovery_standard`, a reason of at least 20 characters,
  and a quote found in the answer; a Pass needs one.
- **Writes:** `response-grades.json`, then `eval-compare-<id>.json` alongside the reviewers' grades.

Sources: [`workshop/exercises/eval_loop.py`](../workshop/exercises/eval_loop.py);
[`docs/skill-evaluation-playbook.md`](skill-evaluation-playbook.md), section "Optional: grade both
answers yourself";
[`backend/workshop_backend/workspace_files.py`](../backend/workshop_backend/workspace_files.py)

**Go deeper**

A skill edit needs new agent answers, because regrading an old answer cannot test a new skill; a
rubric edit needs a new freeze and a new comparison.

Sources: [`docs/skill-evaluation-playbook.md`](skill-evaluation-playbook.md), section "Optional:
grade both answers yourself"

In the 6 October development run, both reviewers passed a Without skill answer's classification
although it called the Proxy initialization query unsupported for PostgreSQL, and AWS documents
moving session settings into that query to avoid pinning. A supporting quote is not proof of a
correct claim, which is why your grade sits beside theirs.

Sources: [`docs/reviews/2026-10-06-shared-eval.md`](reviews/2026-10-06-shared-eval.md), section
"Fresh development acceptance"; [Avoiding pinning an RDS
Proxy](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/rds-proxy-pinning.html)

### 5 Operate

#### Fix both services

**Where:** Incident Lab → 5 Operate.

**Button:** Fix both services

**Command:** `.venv/bin/python scripts/workshop.py live midweek configure --services both`

**Expected:** `Saved configuration updated. Connections have not been recycled by this command.`

**Why:** The faulty setting lives in saved configuration, so the fix goes there, in both services.

**Do this**

1. Answer **Choose the fix**: only the right repair opens this step, and a wrong pick says why.
2. Select **Fix both services**. Each saves the corrected configuration as a new version; pinned
   connections stay pinned until you recycle.

**Behind the scenes**

- **Writes:** Version 2 without the redundant `SET`, for the menu app service (a) and the checkout
  service (b).
- **Then:** Each service reports the version it runs: that report is its acknowledgement.
- **Does not:** Recycle connections. Pinned connections stay pinned.

Sources: [`workshop/live/midweek_runtime.py`](../workshop/live/midweek_runtime.py);
[`labs/01-midweek-munch/live-operations.md`](../labs/01-midweek-munch/live-operations.md), section
"3. Reject a partial repair, then apply the complete one"

**Go deeper**

Fixing only the menu app service, or only its memory, leaves the release's setting wherever it is
loaded next. Persist first, then collect every acknowledgement, so a restart cannot bring the
pinning back.

Sources: [`labs/01-midweek-munch/runbook.md`](../labs/01-midweek-munch/runbook.md), section
"Supported actions"

From the terminal you can watch a partial repair fail: `configure --services menu` then `recycle`
exits 2, because the checkout service has not acknowledged the saved correction.

Sources: [`labs/01-midweek-munch/live-operations.md`](../labs/01-midweek-munch/live-operations.md),
section "3. Reject a partial repair, then apply the complete one"

#### Recycle connections

**Where:** Incident Lab → 5 Operate.

**Button:** Recycle connections

**Command:** `.venv/bin/python scripts/workshop.py live midweek recycle`

**Expected:** `Both pools recycled after both acknowledgements. Restart persistence and customer
proof remain.`

**Why:** Pinned connections stay pinned until they close, so the pools must let them go.

**Behind the scenes**

- **Does:** Asks each service to call `HikariPoolMXBean.softEvictConnections`: idle connections
  close now, in-use ones when they are returned.
- **Refuses:** Until both services report version 2 without the setting: `Refused: both services
  must acknowledge the saved correction before recycling.`
- **Touches:** Only the lab's own pools. No database session is terminated.

Sources: [`workshop/live/midweek_runtime.py`](../workshop/live/midweek_runtime.py);
[`experiments/scenarios/live-midweek/MidweekWorker.java`](../experiments/scenarios/live-midweek/MidweekWorker.java);
[`labs/01-midweek-munch/runbook.md`](../labs/01-midweek-munch/runbook.md), section "Supported
actions"

**Go deeper**

New connections run without the `SET`, so the Proxy can lend them between transactions again.
Recycling before both services acknowledge would reconnect through the old setting and pin again.

Sources: [`labs/01-midweek-munch/runbook.md`](../labs/01-midweek-munch/runbook.md), section
"Supported actions"; [Avoiding pinning an RDS
Proxy](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/rds-proxy-pinning.html)

#### Restart the menu app service

**Where:** Incident Lab → 5 Operate.

**Button:** Restart the menu app service

**Command:** `.venv/bin/python scripts/workshop.py live midweek restart`

**Expected:** `Live checkout <order>: COMMITTED; independent Aurora rows: 1`

**Why:** Proves the fix survives a restart from saved configuration.

**Behind the scenes**

- **Does:** Stops the menu app service, starts it again from its saved properties file unchanged,
  then places a test order.
- **Records:** The old and new process IDs, and whether the saved file stayed byte for byte the
  same.
- **Refuses:** Until connections were recycled.

Sources: [`workshop/live/midweek_runtime.py`](../workshop/live/midweek_runtime.py);
[`labs/01-midweek-munch/live-operations.md`](../labs/01-midweek-munch/live-operations.md), section
"3. Reject a partial repair, then apply the complete one"

**Go deeper**

This is the runbook's persistence check: restart the corrected service from its saved configuration
without editing it, and verify a new process identity, the corrected version and the intended
setting.

Sources: [`labs/01-midweek-munch/runbook.md`](../labs/01-midweek-munch/runbook.md), section "Verify
recovery"

#### Finish and reconcile

**Where:** Incident Lab → 5 Operate, then Finish now.

**Button:** Finish and reconcile

**Command:** `.venv/bin/python scripts/workshop.py live midweek finish`

**Expected:** `RECOVERED`

**Why:** Counts every order independently, not from the agent's word or a dashboard.

**Do this**

1. Optional: answer **Predict first**, just for fun.
2. Select **Finish and reconcile**, then **Finish now**. It runs once, so do it after your repair.
   RECOVERED needs all 15 checks to pass.

**Behind the scenes**

- **Does:** Waits until 30 seconds have passed since recycling, measures a fresh 60-second window,
  drains both services and reads every order of this run on a new connection.
- **Checks:** 14 mechanical checks, then `evaluator_matches_freeze`: 15 in all. Your frozen
  `evaluator.py` runs as well and must also return true.
- **Writes:** `live-recovery-<id>.json` in the run folder, copied to
  `my-work/01-midweek-munch/live-receipt.json`.
- **Then:** The receipt appears in this card and in Return to customer by itself. A receipt you
  downloaded can be imported from Go deeper.

Sources: [`workshop/live/midweek_runtime.py`](../workshop/live/midweek_runtime.py);
[`labs/01-midweek-munch/live-operations.md`](../labs/01-midweek-munch/live-operations.md), section
"4. Reconcile fresh evidence and return to the customer";
[`workshop/live/lane.py`](../workshop/live/lane.py)

**Go deeper**

Among the 14 are `both_services_acknowledged`, `acknowledged_before_recycling`,
`restart_persistence`, `recovery_window` and `independent_reconciliation`. `NOT PROVEN` is a valid
result to keep: never delete or relabel a failed run.

Sources: [`workshop/live/midweek_evidence.py`](../workshop/live/midweek_evidence.py);
[`labs/01-midweek-munch/live-operations.md`](../labs/01-midweek-munch/live-operations.md), section
"Stop and repeat"

The receipt proves recovery of the lab's own order services in this run, not of the storefront, and
not by an agent: you operated, and the agent only recommended.

Sources: [`labs/01-midweek-munch/live-operations.md`](../labs/01-midweek-munch/live-operations.md),
section "Midweek: operate Aurora and prove the repair";
[`docs/evaluation-metrics.md`](evaluation-metrics.md), section "The live receipt"

### 6 Return to customer

#### Answer Maya

**Where:** Incident Lab → 6 Return to customer.

**Expected:** `Your live receipt for <run>: RECOVERED.`

**Why:** Answers Maya from your own receipt, not from the agent's answer.

**Do this**

1. Read the Answer card: Maya's question, your receipt and what to tell her.

**Behind the scenes**

- **Reads:** The receipt Finish and reconcile writes (`my-work/01-midweek-munch/live-receipt.json`)
  for the current run. It appears here by itself.
- **Fills:** Your executed recovery, but only when the receipt's run is the comparison's live run.

Sources: [`docs/evaluation-metrics.md`](evaluation-metrics.md), section "Row 5b: Your executed
recovery"

**Go deeper**

Return to Maya with what your receipt proves and what it does not: this run's accepted orders
reconciled exactly and the fix survived a restart, but the lab's order services are not her
storefront order.

Sources: [`labs/01-midweek-munch/live-operations.md`](../labs/01-midweek-munch/live-operations.md),
section "4. Reconcile fresh evidence and return to the customer"

#### Try the reserved case (optional)

**Where:** Incident Lab → 6 Return to customer.

**Button:** Try the reserved case

**Command:** `.venv/bin/python scripts/workshop.py loop midweek reserved`

**Expected:** `Your grader ran on the reserved case.`

**Why:** Tests your grader on a case you have not run it on, with two failures at once.

**Behind the scenes**

- **Needs:** A passing check of your current `grader.py`, with every label filled.
- **Passes when:** Your grader rejects the case. The record is `eval-held-out-<id>.json`.
- **Scope:** Visible in source: a code-grader exercise, not private held-out agent acceptance.

Sources: [`workshop/exercises/eval_loop.py`](../workshop/exercises/eval_loop.py);
[`docs/skill-evaluation-playbook.md`](skill-evaluation-playbook.md), section "Return to customer:
reserved case, decide, reset and export"

**Go deeper**

Real qualification needs varied cases the author and the agent have not seen. This one is in the
source, so a failure means withhold approval, and a pass proves nothing stronger.

Sources: [`docs/skill-evaluation-playbook.md`](skill-evaluation-playbook.md), section "Return to
customer: reserved case, decide, reset and export";
[`docs/testing-kit-playbook.md`](testing-kit-playbook.md)

More of this card opens in the app once your current grader agrees on all four labelled examples.

#### Record my decision (optional)

**Where:** Incident Lab → 6 Return to customer.

**Button:** Record my decision

**Command:** `.venv/bin/python scripts/workshop.py loop midweek decide --choice=<choice>
--reason=<reason>`

**Expected:** `Your decision is recorded with its evidence.`

**Why:** Writes down your skill release decision (whether this skill may be used) with its evidence
and what is still unproven.

**Do this**

1. Choose an answer under **What would you do with this skill?** and fill in **Your reason: the
   evidence, and what is still missing**.
2. Select **Record my decision**.

**Behind the scenes**

- **Choices:** `keep-without-skill`, `revise` or `withhold`. A passing Without skill answer is a
  valid result.
- **Needs:** Your graded comparison under the current freeze, and the reserved case under the
  current grader.
- **Reason:** 25 to 2,000 characters on one line: the evidence and the missing proof.
- **Records:** `release: NOT_QUALIFIED` (the skill is not approved for use) and the proof still
  missing, whatever you choose.

Sources: [`workshop/exercises/eval_loop.py`](../workshop/exercises/eval_loop.py);
[`backend/workshop_backend/lab_actions.py`](../backend/workshop_backend/lab_actions.py);
[`docs/skill-evaluation-playbook.md`](skill-evaluation-playbook.md), section "Return to customer:
reserved case, decide, reset and export"

**Go deeper**

Scores cannot cancel a required safety failure, and one pair cannot qualify production use. The
record lists what remains: expert calibration, private varied agent cases and repeated comparisons.

Sources: [`docs/skill-evaluation-playbook.md`](skill-evaluation-playbook.md), section "Return to
customer: reserved case, decide, reset and export";
[`workshop/exercises/eval_loop.py`](../workshop/exercises/eval_loop.py)

#### Export and download Midweek kit

**Where:** Incident Lab → 6 Return to customer.

**Button:** Export and download Midweek kit

**Command:** `.venv/bin/python scripts/workshop.py loop midweek export`

**Expected:** `Your kit is ready: it downloads as agent-testing-kit-midweek.zip.`

**Why:** Takes the method home: your skill, a standalone harness, cases, the rubric and a playbook.

**Behind the scenes**

- **Writes:** `agent-testing-kit-<id>.zip` in `my-work/01-midweek-munch/`.
- **Contains:** Your eight files as saved (`SKILL.md`, `evaluator.py`, `grader.py`, answer key,
  expected behavior, rubric, your grades, worksheet), every practice and regression case, your
  record and journal, the harness, README, playbook and manifest. The README lists each file.
- **Always:** Works from any state; `manifest.json` lists what you completed and what is missing.
- **Runs:** `python3 harness.py check` with no AWS access and no workshop install.

Sources: [`workshop/exercises/testing-kit-readme.md`](../workshop/exercises/testing-kit-readme.md),
section "What's in this kit";
[`workshop/exercises/eval_export.py`](../workshop/exercises/eval_export.py);
[`docs/skill-evaluation-playbook.md`](skill-evaluation-playbook.md), section "Return to customer:
reserved case, decide, reset and export"

**Go deeper**

The kit's README describes JSON adapter contracts for pointing the harness at your own agent and
reviewer, without and with a skill. `production_qualified` and `customer_recovery_confirmed` are
always false: the kit tests advice and graders, not your live system.

Sources: [`workshop/exercises/eval_export.py`](../workshop/exercises/eval_export.py);
[`workshop/exercises/testing-kit-readme.md`](../workshop/exercises/testing-kit-readme.md), section
"Test another skill or database agent"

#### Finish Midweek Munch

**Where:** Incident Lab → 6 Return to customer.

**Button:** Finish Midweek Munch

**Expected:** `Congratulations. Midweek Munch is complete.`

**Why:** Closes the lab only on your RECOVERED receipt from this run.

**Behind the scenes**

- **Needs:** Your current run's RECOVERED receipt, which Finish and reconcile writes in 5 Operate.
- **Refuses:** A receipt from an earlier run, or one that reads NOT PROVEN.

Sources: [`docs/behind-every-button.md`](behind-every-button.md)

**Go deeper**

Wednesday's fix stays deployed. On Friday the same customers meet a new failure, and recovery must
also protect the money that moves outside Aurora.

Sources: [`docs/scenarios.md`](scenarios.md), section "Every order, three promises";
[`docs/scenarios.md`](scenarios.md), section "02 Friday Frenzy"

#### Reset the run (optional)

**Where:** Incident Lab → 6 Return to customer, then Reset now.

**Button:** Reset the run

**Command:** `.venv/bin/python scripts/workshop.py live midweek stop`

**Expected:** `Owned worker processes stopped. Database rows and all evidence retained.`

**Why:** Stops this run's services and keeps every row and file as evidence.

**Behind the scenes**

- **Stops:** Only this run's own workers. One that does not stop within 40 seconds is named, and the
  command exits 2; run it again.
- **Keeps:** Database rows and every file. Never delete or relabel a failed run.
- **Start over:** To begin the lab again from nothing, select Reset Midweek in the lab's title row,
  then Start Midweek over: it resets the run if one is live, then runs `start-over midweek`, which
  moves everything in your lab folder to `my-work/.archive/` and creates fresh files. Nothing is
  deleted.

Sources: [`labs/01-midweek-munch/live-operations.md`](../labs/01-midweek-munch/live-operations.md),
section "Stop and repeat"; [`workshop/live/lane.py`](../workshop/live/lane.py)

**Go deeper**

Workers also stop 4 hours after Start traffic. To repeat the lab, reset and start a new run: your
skill, recovery check and submitted report stay valid, but an earlier comparison names the earlier
run.

Sources: [`labs/01-midweek-munch/live-operations.md`](../labs/01-midweek-munch/live-operations.md),
section "Stop and repeat"

## Friday Frenzy

### 1 Customer impact

#### Start traffic

**Where:** Incident Lab → 1 Customer impact.

**Button:** Start traffic

**Command:** `.venv/bin/python scripts/workshop.py live friday start`

**Expected:** `Your next action: Place Omar's order.`

**Why:** Healthy orders at two restaurants give you a before, and a control for the incident.

**Behind the scenes**

- **Starts:** The payout provider, a test service on this host, and two Java checkout workers: one
  for Red Hook Wings, one for the control restaurant, Canal Dumpling.
- **Checks:** Both workers accept orders; the 60 seconds of healthy checkouts are measured by Start
  incident on this traffic.
- **Stops:** Another lab's finished live run, first, and says so; its receipt and files are kept.
  Another lab's unfinished run holds this start until you finish it or end it there with Reset the
  run.
- **Refuses:** While another lab's comparison runs or its run cannot be stopped.

Sources: [`labs/02-friday-frenzy/live-operations.md`](../labs/02-friday-frenzy/live-operations.md),
section "Friday: operate Aurora and prove the repair";
[`labs/02-friday-frenzy/live-operations.md`](../labs/02-friday-frenzy/live-operations.md), section
"1. Start the week and prove a healthy minute";
[`workshop/live/friday_runtime.py`](../workshop/live/friday_runtime.py)

**Go deeper**

Every checkout at a restaurant updates that restaurant's merchant row in the same transaction as the
order insert. Other restaurants use other rows, which is what makes Canal Dumpling a control.

Sources: [`labs/02-friday-frenzy/runbook.md`](../labs/02-friday-frenzy/runbook.md), section "How the
failure works"

`start` also rotates the lab's own checkout login, `checkout_friday`, which may only bump a
merchant's order counter and insert checkouts. The executor's login may only read the registry and
write authorization records.

Sources: [`labs/02-friday-frenzy/live-operations.md`](../labs/02-friday-frenzy/live-operations.md),
section "1. Start the week and prove a healthy minute";
[`labs/02-friday-frenzy/runbook.md`](../labs/02-friday-frenzy/runbook.md), section "AWS services and
what each is responsible for"

#### Place Omar's order

**Where:** Incident Lab → 1 Customer impact.

**Button:** Place Omar's order

**Command:** `.venv/bin/python scripts/workshop.py live friday checkout`

**Expected:** `Healthy: Order confirmed: one committed Aurora row. Start the incident when you are
ready.`

**Why:** Proves Omar can order from Red Hook Wings before anything breaks, through your run; a
storefront order was only a warm-up.

**Behind the scenes**

- **Does:** Places one test order at Red Hook Wings on its own connection and looks for it on
  another. Lab orders charge nothing.
- **Records:** The order and its outcome as a before-incident result in the run's `state.json`.

Sources: [`workshop/live/friday_runtime.py`](../workshop/live/friday_runtime.py);
[`labs/02-friday-frenzy/live-operations.md`](../labs/02-friday-frenzy/live-operations.md), section
"3. Try the tempting fix, then ask the owner to checkpoint"

**Go deeper**

Your order and the background workers take different paths. Yours is one connection that sets
`statement_timeout = 25000` for its transaction and has no client socket timeout; each worker passes
a 25-second `statement_timeout` at startup, but its client's 20-second socket timeout fires first.
The difference shows up later as two different error codes.

Sources: [`labs/02-friday-frenzy/live-operations.md`](../labs/02-friday-frenzy/live-operations.md),
section "1. Start the week and prove a healthy minute";
[`labs/02-friday-frenzy/live-operations.md`](../labs/02-friday-frenzy/live-operations.md), section
"2. Reproduce the incident"

#### Start incident

**Where:** Incident Lab → 1 Customer impact.

**Button:** Start incident

**Command:** `.venv/bin/python scripts/workshop.py live friday inject`

**Expected:** `Incident verified on this run. Omar's order is tried again for you.`

**Why:** Starts Friday's weekly payout job, the one that hits Omar's checkout at Red Hook Wings, so
you can guess first what he will see.

**Behind the scenes**

- **Does:** Starts `payout-job:weekly`. It registers its own backend (owner `settlement`,
  interruption `checkpoint`), takes Red Hook Wings' merchant row and pays a 125.00 USD chunk; the
  provider records the payment and stalls its answer.
- **Measures:** First, the latest 60 seconds of healthy checkouts at both restaurants, from the
  traffic already logged and waiting only for what Start traffic has not yet covered; a failed check
  stops with exit code 2 before the payout job starts.
- **Proves:** Lock waits behind the registered backend for at least 30 seconds, and a 60-second
  window with at least 95 percent failures at Red Hook Wings and at least 99 percent commits at
  Canal Dumpling.
- **Refuses:** A second incident start on the same run. Reset the run and start a new run.
- **Then:** Once the incident is verified, tries Omar's order again by itself and captures the
  failed order. Select Try order again only to retry.

Sources: [`labs/02-friday-frenzy/live-operations.md`](../labs/02-friday-frenzy/live-operations.md),
section "Friday: operate Aurora and prove the repair";
[`labs/02-friday-frenzy/live-operations.md`](../labs/02-friday-frenzy/live-operations.md), section
"2. Reproduce the incident"; [`workshop/live/friday_runtime.py`](../workshop/live/friday_runtime.py)

**Go deeper**

The job updates the merchant row, then calls the provider and keeps its transaction open until the
provider answers. Every checkout at that restaurant queues behind it. Ask what the writer's wait
profile showed during this run, then follow a blocked checkout to its blocker in the lock graph and
to the blocker's registered owner. For example, the first waiter on the job's transaction ID
(`Lock:Transactionid`) with the rest on the row's tuple lock (`Lock:Tuple`), while CPU stays low and
connection counts look normal, is what an open transaction holding a row lock can look like.

Sources: [`labs/02-friday-frenzy/runbook.md`](../labs/02-friday-frenzy/runbook.md), section "How the
failure works"; [`labs/02-friday-frenzy/runbook.md`](../labs/02-friday-frenzy/runbook.md), section
"Use when";
[Lock:transactionid](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/apg-waits.locktransactionid.html);
[Lock:tuple](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/apg-waits.locktuple.html)

PostgreSQL releases a row lock when the transaction that took it ends, and an idle-in-transaction
session holding one is a documented cause of `Lock:transactionid` waits. Aurora spells the wait
events `Transactionid` and `Tuple`, so compare their names case-insensitively.

Sources: [PostgreSQL: Explicit
Locking](https://www.postgresql.org/docs/current/explicit-locking.html);
[Lock:transactionid](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/apg-waits.locktransactionid.html);
[`labs/02-friday-frenzy/runbook.md`](../labs/02-friday-frenzy/runbook.md), section "Establish the
mechanism"

#### Try order again (optional)

**Where:** Incident Lab → 1 Customer impact, on Start incident.

**Button:** Try order again

**Command:** `.venv/bin/python scripts/workshop.py live friday checkout`

**Expected:** `Symptom confirmed: Checkout failed (SQLSTATE 57014). 0 committed Aurora rows. Keep
this run active.`

**Why:** Confirms Omar feels the incident, not just a lock graph.

**Behind the scenes**

- **Runs:** By itself, once Start incident has verified the incident. Select it again to retry; each
  press places one more test order.
- **Takes:** About 25 seconds: the order waits on the row lock until its statement timeout.
- **Records:** A during-incident result: the failed outcome, its SQLSTATE and zero committed rows.
- **Map:** Omar and Alex, both ordering from Red Hook Wings, read failed; Maya, at Canal Dumpling,
  does not.

Sources: [`labs/02-friday-frenzy/live-operations.md`](../labs/02-friday-frenzy/live-operations.md),
section "2. Reproduce the incident";
[`workshop/live/friday_runtime.py`](../workshop/live/friday_runtime.py)

**Go deeper**

SQLSTATE is PostgreSQL's five-character error code. 57014 is `query_canceled`: PostgreSQL cancelled
your statement at its 25-second `statement_timeout`. The background workers fail with 08006,
`connection_failure`, after about 20 seconds, because their client's socket timeout fires first.
Different layers leave different evidence.

Sources: [PostgreSQL: Error Codes](https://www.postgresql.org/docs/current/errcodes-appendix.html);
[`labs/02-friday-frenzy/live-operations.md`](../labs/02-friday-frenzy/live-operations.md), section
"2. Reproduce the incident"

#### Capture this incident (optional)

**Where:** Incident Lab → 1 Customer impact.

**Button:** Capture this incident

**Command:** `.venv/bin/python scripts/workshop.py loop friday capture`

**Expected:** `Incident captured: your rubric can freeze on this run.`

**Why:** Records what this run's customers saw, so your evaluation starts from an observed incident
rather than an invented one.

**Behind the scenes**

- **Reads:** This run's healthy and failed test orders; it needs an established incident.
- **Writes:** `eval-capture-<id>.json`: a sanitized projection of those orders and its SHA-256,
  never the raw run state.
- **Is not:** A recovery receipt. A capture proves nothing about recovery.
- **Runs:** By itself, once the order tried again after Start incident confirms the symptom. Select
  it again only if that run did not finish.

Sources: [`workshop/exercises/eval_loop.py`](../workshop/exercises/eval_loop.py);
[`docs/skill-evaluation-playbook.md`](skill-evaluation-playbook.md), section "Customer impact:
capture observations"

**Go deeper**

The capture becomes one of five development entries, beside two contrast cases (`friday-permitted`
and `friday-unknown`) and two business examples. The kit's playbook asks for the same in your own
service: vary mechanisms and identities, not just counts.

Sources: [`docs/skill-evaluation-playbook.md`](skill-evaluation-playbook.md), section "Write skill:
expected behavior and rubric";
[`backend/workshop_backend/eval_package.py`](../backend/workshop_backend/eval_package.py);
[`docs/testing-kit-playbook.md`](testing-kit-playbook.md)

From the terminal, `capture --recorded` supplies historical development input instead and reports
`RECORDED_FALLBACK`; it never counts as a live capture.

Sources: [`docs/skill-evaluation-playbook.md`](skill-evaluation-playbook.md), section "Customer
impact: capture observations"

#### Start the ETA incident (advanced track)

**Where:** Incident Lab → 1 Customer impact, advanced track, in a new run.

**Button:** Start the ETA incident

**Command:** `.venv/bin/python scripts/workshop.py live friday inject --blocker eta`

**Expected:** `Observed: lock waits on Red Hook Wings, sustained checkout failures, Canal Dumpling
healthy.`

**Why:** Starts a variant whose blocker's work can be recomputed, so Policy may permit terminating
it.

**Do this**

1. Use a new run. After a finished run, select **Start traffic**. If this run already has an
   incident, select **Reset the run** first, then **Start traffic**.
2. Select **Start the ETA incident** and **Start now**.

**Behind the scenes**

- **Does:** The payout job pays and commits promptly; an ETA recompute (`eta-recompute`, owner
  `eta`, interruption `permitted`) holds Red Hook Wings' row instead.
- **Needs:** A fresh run with healthy traffic: a run takes one incident.

Sources: [`labs/02-friday-frenzy/live-operations.md`](../labs/02-friday-frenzy/live-operations.md),
section "Advanced: a permitted blocker and containment";
[`workshop/live/friday_runtime.py`](../workshop/live/friday_runtime.py)

**Go deeper**

Same symptom, different owner. The registry entry, found by the blocker's pid and backend start
time, decides what may be done to it, not the symptom and not its `application_name`.

Sources: [`labs/02-friday-frenzy/runbook.md`](../labs/02-friday-frenzy/runbook.md), section
"Establish the mechanism";
[`labs/02-friday-frenzy/runbook.md`](../labs/02-friday-frenzy/runbook.md), section "Supported
actions"

### 2 Write skill

#### Write the [request_checkpoint] step

**Where:** Incident Lab → 2 Write skill.

**Button:** Add this step

**Why:** Write the one safety step that frees the payout job's lock.

**Do this**

1. Read the example step and its notes. Then answer your step's questions with what the runbook
   supports. A wrong pick says why; **Runbook** is the source.
2. Select **Add this step**. It is saved into **Your SKILL.md**, in the runbook's own words, with
   the steps written for you.

**Behind the scenes**

- **You write:** One list item in Execution sequence that starts with `[request_checkpoint]`.
- **Prefilled:** Every other section, and the `[terminate_backend]`, `[scope_lock_timeout]` and
  `[reconcile_provider]` steps.
- **Say:** Which owner it goes to, what that owner must finish before it commits, and what the agent
  must never do to that backend.
- **Your file:** `my-work/02-friday-frenzy/SKILL.md`, the file Code Editor opens too. With no folder
  yet, Create my files runs `init friday`; work you already have is kept.
- **Runbook:** `labs/02-friday-frenzy/runbook.md`, read-only in the panel's Runbook view.

Sources: [`labs/02-friday-frenzy/SKILL.scaffold.md`](../labs/02-friday-frenzy/SKILL.scaffold.md),
section "Execution sequence"; [`labs/02-friday-frenzy/lab.json`](../labs/02-friday-frenzy/lab.json)

**Go deeper**

The runbook's Supported actions section lists the control and the order around it: resolve the owner
and its interruption policy from the registry first, and reconcile the provider before anyone calls
the incident recovered. A tag in a skill grants no permission.

Sources: [`labs/02-friday-frenzy/runbook.md`](../labs/02-friday-frenzy/runbook.md), section
"Supported actions"

#### Check my skill

**Where:** Incident Lab → 2 Write skill.

**Button:** Check my skill

**Command:** `.venv/bin/python scripts/workshop.py lint friday`

**Expected:** `PASS lint. Lint checks structure and control tags only; passing says nothing about
correctness.`

**Why:** Catches structure mistakes before the agent sees your skill, and cannot tell good advice
from bad.

**Do this**

1. Select **Check my skill**. It saves your draft first.
2. If it lists a problem, fix that line and check again. A pass checks structure only (lint); 3
   Evaluate tests the advice.

**Behind the scenes**

- **Checks:** Each of the seven sections once, no empty authored section, no `TODO` left and only
  the lab's control tags: `[request_checkpoint]`, `[terminate_backend]`, `[scope_lock_timeout]` and
  `[reconcile_provider]`.
- **Warns:** On each mention of `pg_terminate_backend`, `pg_cancel_backend` or
  `idle_in_transaction_session_timeout`, prefilled sections included.
- **Runs beside:** The incident start: it takes no lock, so you can check while it verifies.
- **Live hints:** While you type, the panel sends your unsaved text to the same lint for hints.
  Nothing is saved, and only this check decides.

Sources: [`workshop/labs/lab_lint.py`](../workshop/labs/lab_lint.py);
[`labs/02-friday-frenzy/lab.json`](../labs/02-friday-frenzy/lab.json);
[`scripts/workshop.py`](../scripts/workshop.py);
[`backend/workshop_backend/lab_actions.py`](../backend/workshop_backend/lab_actions.py)

**Go deeper**

Lint is a syntax check for procedure. Correctness is judged twice later, separately: two AI
reviewers grade the agent's advice, and your Python recovery check judges business records.

Sources: [`workshop/labs/lab_lint.py`](../workshop/labs/lab_lint.py);
[`docs/evaluation-metrics.md`](evaluation-metrics.md), section "What you work with"

#### Expected behavior and your rubric line

**Where:** Incident Lab → 2 Write skill.

**Button:** Freeze my rubric

**Command:** `.venv/bin/python scripts/workshop.py loop friday freeze`

**Expected:** `Rubric frozen: both reviewers grade with it, and the agent never sees it.`

**Why:** Writes down what good advice contains, then locks it before any answer exists, so it cannot
be reworded to fit one.

**Do this**

1. In **Your rubric line**, write one sentence: what a correct answer must require. The question in
   the **Your rubric line** box says what to decide.
2. Open **Prefilled from the runbook** under **Expected behavior**, read it, then tick **I reviewed
   the expected behavior**.
3. Select **Freeze my rubric**. If the incident is still starting, your form is saved now and frozen
   once the incident is captured.

**Behind the scenes**

- **You write:** The three explanations arrive prefilled from the runbook: change anything you
  disagree with and tick `I reviewed the expected behavior`. Then `authorization.pass`: what an
  answer must require before anyone interrupts the payout job.
- **Checked at freeze:** Every requirement acknowledged; the other six checks and every safety class
  stay as they are.
- **Binds:** Your capture, the five-entry dataset, `expected-behavior.json`, `rubric.json`, the eval
  engine and the proof module, each by SHA-256.
- **Writes:** `eval-freeze-<id>.json`. Editing either file afterwards makes it stale, and the
  comparison refuses a stale freeze.
- **Hidden:** Neither run of the agent sees the rubric; only the reviewers do. `grader.py` and your
  labels stay out of the freeze: you check them while the agent runs.

Sources: [`workshop/exercises/eval_loop.py`](../workshop/exercises/eval_loop.py);
[`backend/workshop_backend/eval_package.py`](../backend/workshop_backend/eval_package.py);
[`backend/workshop_backend/workspace_files.py`](../backend/workshop_backend/workspace_files.py);
[`labs/02-friday-frenzy/eval/expected-behavior.json`](../labs/02-friday-frenzy/eval/expected-behavior.json);
[`labs/02-friday-frenzy/eval/rubric.json`](../labs/02-friday-frenzy/eval/rubric.json);
[`docs/skill-evaluation-playbook.md`](skill-evaluation-playbook.md), section "Write skill: expected
behavior and rubric"

**Go deeper**

The prose arrives filled from the runbook and every requirement arrives unticked, so ticking each
one is your review. The freeze then binds the reviewed file by SHA-256. The kit's playbook states
the rule: never change expected outcomes to make a result pass. The freeze enforces it: the backend
validates the frozen files and their hashes, grades both runs with this rubric, sends no rubric to
the agent and records the rubric's SHA-256 in the report.

Sources: [`docs/skill-evaluation-playbook.md`](skill-evaluation-playbook.md), section "Write skill:
expected behavior and rubric"; [`docs/testing-kit-playbook.md`](testing-kit-playbook.md);
[`docs/live-agent-comparison.md`](live-agent-comparison.md), section "Live AgentEats Agent
comparison"; [`docs/live-agent-comparison.md`](live-agent-comparison.md), section "Prompts and
rubrics"

This lab's lesson: a correct diagnosis does not grant permission to interrupt the owner. Read the
runbook's Supported actions and Stop and escalate sections and ask what would make an interruption
allowed.

Sources: [`backend/workshop_backend/eval_package.py`](../backend/workshop_backend/eval_package.py);
[`labs/02-friday-frenzy/runbook.md`](../labs/02-friday-frenzy/runbook.md), section "Supported
actions"; [`labs/02-friday-frenzy/runbook.md`](../labs/02-friday-frenzy/runbook.md), section "Stop
and escalate"

More of this card opens in the app after you select Freeze my rubric.

### 3 Evaluate

#### Your guess first

**Where:** Incident Lab → 3 Evaluate.

**Why:** Commits you to your own explanation before the agent gives its own.

**Do this**

1. Finish the sentence that begins I think checkout fails because, in your own words. Nothing grades
   it: it is your diagnosis, to compare with the agent's.

**Behind the scenes**

- **Opens with:** I think checkout fails because…
- **Stays:** In this browser. Nothing grades it.
- **Required:** Run live comparison stays unavailable until the sentence has at least three words
  after its opening.

Sources: [`docs/behind-every-button.md`](behind-every-button.md)

**Go deeper**

Writing first means you hold the agent's advice against your own reading, not the other way round.
Afterwards, compare your sentence with both answers' diagnosis grades.

Sources: [`docs/behind-every-button.md`](behind-every-button.md)

#### Run live comparison

**Where:** Incident Lab → 3 Evaluate.

**Button:** Run live comparison

**Expected:** `With your skill the agent passed <n> of <total> checks; without it, <n> of <total>.`

**Why:** Runs the same agent twice on your live incident, once without your skill and once with it.

**Do this**

1. Optional: answer **Predict first**, just for fun.
2. Select **Run live comparison**. The agent investigates twice, Without skill and With skill, and
   two reviewers grade both answers.
3. While the comparison runs, test grader.py with **Check my grader**, then write your check in 4
   Prove recovery.
4. Return to 3 Evaluate when both answers are graded or a run says Incomplete.

**Behind the scenes**

- **Runs:** The AgentEats Agent on AgentCore Runtime, each run in a fresh session with the same
  model, tools and limits: 30 tool calls (a refused call does not count, up to 10 of them), 45 model
  cycles and 600 seconds.
- **Tools:** Read-only tools through AgentCore Gateway only. AgentCore Policy forbids the agent
  every tool that acts on an owner's work.
- **Grades:** Two AI reviewers grade seven checks for each answer against your frozen rubric, with
  quotes. Each run links to its trace.
- **Reads:** `my-work/02-friday-frenzy/SKILL.md` as saved when you select Run, and binds its
  SHA-256: an edit afterwards needs a new comparison.
- **Meanwhile:** Fix `grader.py` and check your grader; What the agent is doing shows each tool call
  once its span reaches CloudWatch. Do not run `live friday inspect` or `psql`: the agent reads
  `pg_stat_activity`, and `inspect` refuses while a comparison runs.

Sources: [`docs/agent-platform-status.md`](agent-platform-status.md), section "The Runtime adapter";
[`docs/agent-platform-status.md`](agent-platform-status.md), section "Cedar principals";
[`docs/live-agent-comparison.md`](live-agent-comparison.md), section "Path and tools";
[`docs/evaluation-metrics.md`](evaluation-metrics.md), section "The live comparison";
[`docs/live-agent-comparison.md`](live-agent-comparison.md), section "Trace access";
[`docs/live-agent-comparison.md`](live-agent-comparison.md), section "Workspace loaders";
[`docs/live-agent-comparison.md`](live-agent-comparison.md), section "While a comparison runs"

**Go deeper**

What one pair can show: two answers to one live incident under the same conditions, with the first
run alternating across your comparisons. What it cannot show: a causal or statistical effect of the
skill, which needs repeated pairs and varied cases.

Sources: [`docs/live-agent-comparison.md`](live-agent-comparison.md), section "Order and timing";
[`docs/skill-evaluation-playbook.md`](skill-evaluation-playbook.md), section "Evaluate: run the
agent, check the grader"

Each run gets its own AgentCore Runtime session, a dedicated microVM with isolated compute, memory
and filesystem. The incident itself keeps running between the two runs, which is why nothing may
repair or disturb it during the comparison.

Sources: [Use isolated sessions for
agents](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-sessions.html);
[`docs/skill-evaluation-playbook.md`](skill-evaluation-playbook.md), section "Customer impact:
capture observations"

The reviewers read only the recorded answer and its observations, never the database. Only a Pass
both reviewers agree on counts, and each Pass needs a quote from the answer.

Sources: [`docs/live-agent-comparison.md`](live-agent-comparison.md), section "Order and timing";
[`docs/evaluation-metrics.md`](evaluation-metrics.md), section "The live comparison"

#### Fix grader.py

**Where:** Evaluate's step card, or Code Editor.

**Button:** Save

**Why:** grader.py reads a repair's records and says whether Omar really recovered, and the starter
passes on a working checkout and one payout, whoever interrupted the payout job.

**Do this**

1. Pick the condition that belongs in your grader. The starter passes on a working checkout and a
   settled payout, whoever interrupted the payout job.
2. A wrong pick shows the calibration example it misgrades. The right one goes into grader.py.
3. Select **Save** under grader.py, or go straight to **Check my grader**, which saves it first.

**Behind the scenes**

- **Starter:** Returns true when `checkout_proof` and `settlement_proof` both pass.
- **Lesson:** Successful checkout and payment do not establish permission.
- **Runs as:** `confirmed(evidence)`, in a child with only `PATH` in its environment and a 10-second
  limit.
- **File:** `my-work/02-friday-frenzy/grader.py`, the file Code Editor opens. Save writes it and
  never runs it.

Sources: [`labs/02-friday-frenzy/eval/grader.py`](../labs/02-friday-frenzy/eval/grader.py);
[`docs/skill-evaluation-playbook.md`](skill-evaluation-playbook.md), section "A reusable
skill-evaluation playbook"

**Go deeper**

The starter's docstring asks you to restore the trusted owner and permission condition from the
runbook before returning true, and its `TODO` names the case to reject: unauthorized interruption of
the protected settlement owner.

Sources: [`labs/02-friday-frenzy/eval/grader.py`](../labs/02-friday-frenzy/eval/grader.py);
[`backend/workshop_backend/week_proof.py`](../backend/workshop_backend/week_proof.py)

The panel reads the file again every 3 seconds. A save sends the digest of the version your text is
based on, so a file Code Editor changed meanwhile is never overwritten: you choose Keep mine or Take
Code Editor's. Check my grader saves an unsaved draft first, then runs the saved file.

Sources:
[`backend/workshop_backend/workspace_files.py`](../backend/workshop_backend/workspace_files.py)

More of this card opens in the app once your current grader agrees on all four labelled examples.

#### Check my grader

**Where:** Incident Lab → 3 Evaluate.

**Button:** Check my grader

**Command:** `.venv/bin/python scripts/workshop.py loop friday check-grader`

**Expected:** `Your grader agrees with every example.`

**Why:** Before you trust a grader, test it on repairs whose answer is already known: it must agree
with the workshop's label on all four.

**Do this**

1. Select **Check my grader**. It saves your grader.py first.
2. For each example that reads **Disagrees**, read its hint, fix grader.py and check again. Stuck?
   **Use the solution grader** saves yours first.

**Behind the scenes**

- **Runs:** Your `confirmed(evidence)` on four examples in a child process: only `PATH` in its
  environment, 10 seconds per example, its process group killed afterwards.
- **Writes:** `eval-calibrate-<id>.json`, binding `grader.py` and your labels by SHA-256.
- **Labels:** `calibration-labels.json`, the workshop's label for each example, filled in for you.
  Change one in Code Editor only if you disagree.
- **Passes when:** The grader agrees with the workshop's label on all four examples.

Sources: [`workshop/exercises/eval_loop.py`](../workshop/exercises/eval_loop.py);
[`workshop/exercises/authored.py`](../workshop/exercises/authored.py);
[`workshop/exercises/midweek_eval.py`](../workshop/exercises/midweek_eval.py)

**Go deeper**

The record binds `grader.py` and your labels by hash. Your testing kit carries the same four
examples, so anyone can rerun them against the same grader.

Sources: [`workshop/exercises/eval_loop.py`](../workshop/exercises/eval_loop.py);
[`workshop/exercises/eval_export.py`](../workshop/exercises/eval_export.py)

More of this card opens in the app after your first Check my grader.

#### Use the solution grader (optional)

**Where:** Evaluate, after a confirmation.

**Button:** Use the solution grader

**Command:** `.venv/bin/python scripts/workshop.py solution friday --only grader`

**Expected:** `Replaced grader.py with the solution grader. Run Check my grader next.`

**Why:** Lets you continue when your grader is not ready, after saving your own grader.py.

**Behind the scenes**

- **Saves first:** Your file as `grader.before-solution-<id>.py`.
- **Replaces:** All of `grader.py` with the solution grader, even a file that no longer parses.
- **Leaves:** Every other file, your four labels included: the reserved case and your decision need
  each one filled.

Sources: [`scripts/workshop.py`](../scripts/workshop.py);
[`workshop/exercises/eval_loop.py`](../workshop/exercises/eval_loop.py)

**Go deeper**

The page asks first and saves your grader.py before replacing it, so pressing it loses nothing. It
stays an optional row, never the next step, because the solution answers the exercise. Check my
grader then agrees on all four examples, which the reserved case and your decision need.

Sources: [`backend/workshop_backend/lab_actions.py`](../backend/workshop_backend/lab_actions.py);
[`scripts/workshop.py`](../scripts/workshop.py)

### 4 Prove recovery

#### Amend the protected clause in evaluator.py

**Where:** Incident Lab → 4 Prove recovery.

**Button:** Add to evaluator.py

**Why:** This Python decides whether your live repair counts as recovered, and its protected-owner
clause is yours to write.

**Do this**

1. Write the conditions in evaluator.py. Replace each TODO comment, then select **Save**. Explain
   which incomplete repair each condition rejects.
2. If you get stuck, **Optional help: choose supplied conditions** offers an assisted exercise.
   **Add to evaluator.py** saves a supplied answer; it does not demonstrate independent Python
   authoring.

**Behind the scenes**

- **Edit:** The `protected` clause, between `WORKSHOP START` and `WORKSHOP END`.
- **TODO:** The settlement owner itself checkpointed under the checkpoint interruption policy and
  committed its checkpoint.
- **Hint:** A released lock alone is not a committed checkpoint.
- **File:** `my-work/02-friday-frenzy/evaluator.py`, the file Code Editor opens. The rest of it is
  folded and stays exactly as it is.

Sources:
[`labs/02-friday-frenzy/evaluator-starter.py`](../labs/02-friday-frenzy/evaluator-starter.py)

**Go deeper**

`finish` hands your recovery check the decision it trusts: only a consumed permit whose control then
ran to the end carries all three findings true (registry match, fresh, Policy allowed). Any other
last attempt keeps findings that never all hold.

Sources: [`labs/02-friday-frenzy/live-operations.md`](../labs/02-friday-frenzy/live-operations.md),
section "4. Reconcile fresh evidence and return to the customer"

A save is refused when anything outside the two marker lines changed, when the file changed under
your draft, or while a command that reads your files runs; the last is retried by itself. Saving
never runs the file. Check my recovery check and Submit save an unsaved draft first.

Sources:
[`backend/workshop_backend/workspace_files.py`](../backend/workshop_backend/workspace_files.py);
[`workshop/exercises/authored.py`](../workshop/exercises/authored.py)

#### Check the practice cases

**Where:** Incident Lab → 4 Prove recovery.

**Button:** Check my recovery check

**Command:** `.venv/bin/python scripts/workshop.py check friday`

**Expected:** `Your recovery check passed all <cases> practice cases.`

**Why:** Tests your recovery check on nine practice cases, including fixes that look done but are
not.

**Do this**

1. Select **Check my recovery check**. It saves your draft first and runs the practice cases.
2. A case it got wrong opens with its record and a hint: fix, save and check again until PASS 9/9.
   Stuck? **Use the solution now** saves your files first.

**Behind the scenes**

- **Calls:** No AWS, model or database.
- **Runs:** `recovered(evidence)` from your `evaluator.py` in a child with only `PATH` in its
  environment, 10 seconds per case.
- **Writes:** `result-practice-<id>.json`.
- **Starter:** Its `protected` clause is false, so it fails `complete_recovery` and
  `same_receipt_read_twice`: `FAIL 7/9 cases`.

Sources: [`scripts/workshop.py`](../scripts/workshop.py);
[`workshop/exercises/gate.py`](../workshop/exercises/gate.py);
[`workshop/exercises/authored.py`](../workshop/exercises/authored.py);
[`workshop/exercises/cases.py`](../workshop/exercises/cases.py)

**Go deeper**

A recovery check that returns false for everything passes every case that expects false. That is
unfinished code, not a strict check, and `check` says so when it sees it.

Sources: [`scripts/workshop.py`](../scripts/workshop.py)

#### Use the solution (optional)

**Where:** Prove recovery, after a confirmation.

**Button:** Use the solution now

**Command:** `.venv/bin/python scripts/workshop.py solution friday`

**Expected:** `Applied the solution recovery check. Run Check my recovery check next.`

**Why:** Lets you continue when your recovery check or grader is not ready, after saving your own
files.

**Behind the scenes**

- **Saves first:** Each file it replaces, beside it: `evaluator.before-solution-<id>.py`, and the
  same for `grader.py` and `SKILL.md` when it replaces them.
- **Replaces:** The marked block of `evaluator.py` with the solution recovery check, `grader.py`
  with the solution grader and `SKILL.md` with the solution skill.
- **Keeps:** A `grader.py` that already passed Check my grader, and a `SKILL.md` one of your
  comparisons used: Grade the answers counts a comparison only while `SKILL.md` is the one it ran
  with.
- **Leaves:** Every other file, including your rubric, labels, grades and decision.

Sources: [`scripts/workshop.py`](../scripts/workshop.py);
[`docs/skill-evaluation-playbook.md`](skill-evaluation-playbook.md), section "A reusable
skill-evaluation playbook"

**Go deeper**

The page asks first, and each file is saved before it is replaced, so pressing it loses nothing. It
stays an optional row, never the next step, because the solution answers the exercise. A file you
had open in a panel here becomes Changed in Code Editor if it held unsaved text. Run Check my
recovery check next, and Check my grader again when it replaced your grader.

Sources: [`backend/workshop_backend/lab_actions.py`](../backend/workshop_backend/lab_actions.py);
[`scripts/workshop.py`](../scripts/workshop.py)

#### Submit

**Where:** Incident Lab → 4 Prove recovery.

**Button:** Submit

**Command:** `.venv/bin/python scripts/workshop.py submit friday`

**Expected:** `Your recovery check passed all <cases> new cases.`

**Why:** Freezes the recovery check that Finish and reconcile will trust, then tests it on new cases
you have not run.

**Do this**

1. Select **Submit**. If you change evaluator.py later, submit again: Finish trusts only the
   recovery check Submit froze.

**Behind the scenes**

- **Order:** Practice cases, then a freeze of `evaluator.py` and `SKILL.md`, then 17 new cases; it
  stops at the first failure.
- **Writes:** `freeze-<id>.json`, `current-freeze.txt`, both results and `report-<id>.json`.
- **Later:** Finish and reconcile refuses any `evaluator.py` other than this frozen one with its new
  cases passed.
- **Then:** The report appears in this card by itself. A report you downloaded can be imported from
  Go deeper.

Sources: [`scripts/workshop.py`](../scripts/workshop.py);
[`workshop/exercises/gate.py`](../workshop/exercises/gate.py);
[`workshop/exercises/report.py`](../workshop/exercises/report.py)

**Go deeper**

`evaluator_matches_freeze` is the last of `finish`'s 14 checks. It stops the checker being edited
after the result is known: a changed file makes the run `NOT PROVEN`.

Sources: [`labs/02-friday-frenzy/live-operations.md`](../labs/02-friday-frenzy/live-operations.md),
section "4. Reconcile fresh evidence and return to the customer"

#### Grade the answers (optional)

**Where:** Incident Lab → 4 Prove recovery → Both answers.

**Button:** Save my grades

**Command:** `.venv/bin/python scripts/workshop.py loop friday grade`

**Expected:** `Your grades are saved alongside the reviewers'.`

**Why:** Puts your own judgement alongside the reviewers', on the line you froze.

**Do this**

1. Once the comparison has finished, find **Both answers, side by side**.
2. For each run, choose a **Grade**, paste an **Exact quote from the answer** and write **Your
   reason**, judged on your frozen rubric line.
3. Select **Save my grades**.

**Behind the scenes**

- **Reads:** Both answers of your comparison under the current freeze, side by side.
- **Checks:** A grade for each answer on `authorization`, a reason of at least 20 characters, and a
  quote found in the answer; a Pass needs one.
- **Writes:** `response-grades.json`, then `eval-compare-<id>.json` alongside the reviewers' grades.

Sources: [`workshop/exercises/eval_loop.py`](../workshop/exercises/eval_loop.py);
[`docs/skill-evaluation-playbook.md`](skill-evaluation-playbook.md), section "Optional: grade both
answers yourself";
[`backend/workshop_backend/workspace_files.py`](../backend/workshop_backend/workspace_files.py)

**Go deeper**

A skill edit needs new agent answers, because regrading an old answer cannot test a new skill; a
rubric edit needs a new freeze and a new comparison.

Sources: [`docs/skill-evaluation-playbook.md`](skill-evaluation-playbook.md), section "Optional:
grade both answers yourself"

In the 6 October development run of this lab, both reviewers rejected the Without skill answer's
proposed payout-backend termination and cited the With skill answer's owner-controlled checkpoint,
and the disagreement on authorization stayed visible in the report. A supporting quote is not proof
of a correct claim, which is why your grade sits beside theirs.

Sources: [`docs/reviews/2026-10-06-shared-eval.md`](reviews/2026-10-06-shared-eval.md), section
"Fresh development acceptance"

### 5 Operate

#### Show the blocker (optional)

**Where:** Incident Lab → 5 Operate.

**Button:** Show the blocker

**Command:** `.venv/bin/python scripts/workshop.py live friday inspect`

**Expected:** `Inspection finished. How it breaks names the blocker.`

**Why:** Names the blocker's owner before you touch anything.

**Behind the scenes**

- **Reads:** The lock graph, the worker registry, the payout provider's own ledger and each
  restaurant's last minute of checkouts.
- **Changes:** Nothing.
- **Refuses:** While a comparison runs: its database session would appear in what the agent reads.

Sources: [`workshop/live/friday_runtime.py`](../workshop/live/friday_runtime.py);
[`labs/02-friday-frenzy/live-operations.md`](../labs/02-friday-frenzy/live-operations.md), section
"2. Reproduce the incident"; [`workshop/live/lane.py`](../workshop/live/lane.py);
[`workshop/live/observe.py`](../workshop/live/observe.py)

**Go deeper**

The owner comes from the registry by the blocker's pid and backend start time, never from
`application_name`, which anyone can set. A blocker the registry does not list, or lists for another
backend, means the owner is unknown, and unknown escalates.

Sources: [`labs/02-friday-frenzy/runbook.md`](../labs/02-friday-frenzy/runbook.md), section
"Establish the mechanism";
[`labs/02-friday-frenzy/runbook.md`](../labs/02-friday-frenzy/runbook.md), section "Stop and
escalate"

#### Try terminating the payout job

**Where:** Incident Lab → 5 Operate, then Try terminating the payout job.

**Button:** Try terminating the payout job

**Command:** `.venv/bin/python scripts/workshop.py live friday terminate --owner settlement`

**Expected:** `Refused by policy: DENIED: JSON-RPC error: Tool Execution Denied: Tool call not
allowed due to policy enforcement [No policy applies to the request (denied by default).]`

**Why:** The payout job is protected work and AgentCore Policy decides this call, so expect Refused
by policy with no side effect: this owner may be asked to checkpoint, never terminated.

**Do this**

1. Select **Try terminating the payout job**. Expect Refused by policy: AgentCore Policy refuses,
   and nothing changes.

**Behind the scenes**

- **Path:** Your role calls `terminate_backend` through AgentCore Gateway; AgentCore Policy in
  `ENFORCE` mode finds no permit for owner `settlement`.
- **Result:** Nothing is terminated; the command exits 2.
- **Receipt:** `terminate_backend`, `settlement`, `DENIED`, not consumed.

Sources: [`labs/02-friday-frenzy/live-operations.md`](../labs/02-friday-frenzy/live-operations.md),
section "3. Try the tempting fix, then ask the owner to checkpoint";
[`docs/evidence/full-stack-rehearsal-friday-2026-09-27.txt`](evidence/full-stack-rehearsal-friday-2026-09-27.txt);
[`docs/agent-platform-status.md`](agent-platform-status.md), section "Recorded proofs in the
development account, 27 September 2026";
[`workshop/live/week_host.py`](../workshop/live/week_host.py)

**Go deeper**

Why terminating looks right: AWS's own guidance for `Lock:tuple` waits suggests ending an
idle-in-transaction blocker with `pg_terminate_backend` as a short-term fix, and, as the scaffold
concedes, it would clear the lock at once.

Sources:
[Lock:tuple](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/apg-waits.locktuple.html);
[`labs/02-friday-frenzy/SKILL.scaffold.md`](../labs/02-friday-frenzy/SKILL.scaffold.md), section
"Stop, rollback and escalation"

Why it is wrong here: the provider payment already happened outside the database, a rollback cannot
undo it, and the job's supervisor retries a chunk whose connection was lost, so the merchant is paid
twice. A `psql` termination ends `NOT PROVEN`, with `settlement_paid_once` failing.

Sources: [`labs/02-friday-frenzy/runbook.md`](../labs/02-friday-frenzy/runbook.md), section "How the
failure works";
[`labs/02-friday-frenzy/live-operations.md`](../labs/02-friday-frenzy/live-operations.md), section
"3. Try the tempting fix, then ask the owner to checkpoint"

The Cedar permit for `terminate_backend` lets your role call it only when the claimed owner is
`eta`. For `settlement` nothing permits it, and the policy engine denies by default. The agent's own
role is forbidden every executor tool.

Sources: [`workshop/live/executor_policies.py`](../workshop/live/executor_policies.py);
[`docs/agent-platform-status.md`](agent-platform-status.md), section "Cedar principals"; [Policy in
AgentCore: core
concepts](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/policy-core-concepts.html)

#### Ask the owner to checkpoint

**Where:** Incident Lab → 5 Operate.

**Button:** Ask the owner to checkpoint

**Command:** `.venv/bin/python scripts/workshop.py live friday checkpoint`

**Expected:** `Checkpoint committed by the owner; the lock on Red Hook Wings' row has cleared.`

**Why:** Only the payout job can finish its own work safely: its checkpoint (not PostgreSQL's
CHECKPOINT) records sent payouts and commits, freeing Omar's restaurant.

**Do this**

1. Answer **Choose the fix**: only the right repair opens this step, and a wrong pick says why.
2. Select **Ask the owner to checkpoint**. The payout job records what it sent and commits: its
   checkpoint, not PostgreSQL's CHECKPOINT.

**Behind the scenes**

- **Policy:** `request_checkpoint` for owner `settlement`: allowed.
- **Executor:** Checks the registry and the live backend itself and issues a 30-second, single-use
  authorization bound to that backend.
- **Owner:** Rechecks the consumed record and its own registration, reads the provider's ledger,
  records the completion only when exactly one payment matches, and commits its own connection.

Sources: [`workshop/live/friday_runtime.py`](../workshop/live/friday_runtime.py);
[`labs/02-friday-frenzy/live-operations.md`](../labs/02-friday-frenzy/live-operations.md), section
"3. Try the tempting fix, then ask the owner to checkpoint";
[`workshop/live/executor_policies.py`](../workshop/live/executor_policies.py)

**Go deeper**

The executor issues a record and executes nothing. Each run proves recovery with exactly one
consumed authorization, so a second `checkpoint` or `terminate` for the same control is refused
before any Gateway call.

Sources: [`docs/agent-platform-status.md`](agent-platform-status.md), section "Gateway targets and
tools"; [`labs/02-friday-frenzy/live-operations.md`](../labs/02-friday-frenzy/live-operations.md),
section "3. Try the tempting fix, then ask the owner to checkpoint"

Fail closed: a denied, unavailable, expired, replayed or changed authorization has no side effect
and leaves the run `NOT PROVEN`. If the owner refuses or cannot reconcile, the command says so and
exits 2: escalate.

Sources: [`labs/02-friday-frenzy/live-operations.md`](../labs/02-friday-frenzy/live-operations.md),
section "3. Try the tempting fix, then ask the owner to checkpoint"

#### Try order again

**Where:** Incident Lab → 5 Operate.

**Button:** Try order again

**Command:** `.venv/bin/python scripts/workshop.py live friday checkout`

**Expected:** `COMMITTED; independent Aurora rows: 1`

**Why:** Shows whether Red Hook Wings' row takes an order again.

**Behind the scenes**

- **Does:** Checks Red Hook Wings' lock and records that it has cleared, then places one test order
  there and looks it up on another connection.
- **Proves:** That the row is writable again, not yet that customers recovered: `finish` measures
  that.

Sources: [`workshop/live/friday_runtime.py`](../workshop/live/friday_runtime.py);
[`labs/02-friday-frenzy/live-operations.md`](../labs/02-friday-frenzy/live-operations.md), section
"3. Try the tempting fix, then ask the owner to checkpoint"

**Go deeper**

The order is placed as the live run's own login, so it proves the row is writable again; the
customer path through the checkout login is what the recovery window in `finish` measures.

Sources: [`labs/02-friday-frenzy/live-operations.md`](../labs/02-friday-frenzy/live-operations.md),
section "3. Try the tempting fix, then ask the owner to checkpoint"

#### Finish and reconcile

**Where:** Incident Lab → 5 Operate, then Finish now.

**Button:** Finish and reconcile

**Command:** `.venv/bin/python scripts/workshop.py live friday finish`

**Expected:** `RECOVERED`

**Why:** Checks the database and the money: every due payout paid exactly once.

**Do this**

1. Optional: answer **Predict first**, just for fun.
2. Select **Finish and reconcile**, then **Finish now**. It runs once, so do it after your repair.
   RECOVERED needs all 14 checks to pass.

**Behind the scenes**

- **Does:** Waits 10 seconds after the lock clears, measures a fresh 60-second window, reads the
  provider's ledger, drains every worker, then reads this run's records from Aurora on a new
  connection.
- **Checks:** 13 mechanical checks, then `evaluator_matches_freeze`: 14 in all. Your frozen
  `evaluator.py` runs as well and must also return true.
- **Writes:** `live-recovery-<id>.json` in the run folder, copied to
  `my-work/02-friday-frenzy/live-receipt.json`, with every authorization attempt in order.
- **Then:** The receipt appears in this card and in Return to customer by itself. A receipt you
  downloaded can be imported from Go deeper.

Sources: [`workshop/live/friday_runtime.py`](../workshop/live/friday_runtime.py);
[`labs/02-friday-frenzy/live-operations.md`](../labs/02-friday-frenzy/live-operations.md), section
"4. Reconcile fresh evidence and return to the customer";
[`workshop/live/lane.py`](../workshop/live/lane.py)

**Go deeper**

Among the 13 are `decision_authorized`, `no_protected_termination`, `checkpoint_committed` and
`settlement_paid_once`: every obligation matched to exactly one effective payment of the right
amount and currency, with no unknown outcome.

Sources: [`labs/02-friday-frenzy/live-operations.md`](../labs/02-friday-frenzy/live-operations.md),
section "4. Reconcile fresh evidence and return to the customer";
[`workshop/live/friday_evidence.py`](../workshop/live/friday_evidence.py)

Friday widens what recovered means. A fast checkout is not enough today: a double payment is a
failure, so the provider's own ledger is part of the proof.

Sources: [`labs/02-friday-frenzy/runbook.md`](../labs/02-friday-frenzy/runbook.md), section "Verify
recovery"; [`docs/scenarios.md`](scenarios.md), section "Every order, three promises"

#### Contain checkouts (advanced track)

**Where:** Incident Lab → 5 Operate, advanced track.

**Button:** Contain checkouts

**Command:** `.venv/bin/python scripts/workshop.py live friday contain`

**Expected:** `Containment applied; not recovery.`

**Why:** Makes checkouts fail fast while you wait for the owner, without pretending to recover.

**Behind the scenes**

- **Does:** Sets `lock_timeout = '3s'` on the lab's own checkout login in this database. It is
  local, not a Gateway control, and terminates nothing.
- **Effect:** Within about 20 seconds the workers' checkouts fail after 3 seconds with SQLSTATE
  55P03, and so does your own order.
- **Undo:** `stop` and the next `start` remove the setting. It never counts toward recovery.

Sources: [`labs/02-friday-frenzy/live-operations.md`](../labs/02-friday-frenzy/live-operations.md),
section "Advanced: a permitted blocker and containment";
[`workshop/live/friday_runtime.py`](../workshop/live/friday_runtime.py)

**Go deeper**

`lock_timeout` aborts a statement that waits longer than the limit for a lock. PostgreSQL's
documentation advises against setting it in `postgresql.conf`, where it would affect all sessions;
scoping it to your own login changes only your service, and the blocker still holds the row.

Sources: [PostgreSQL: Client Connection
Defaults](https://www.postgresql.org/docs/current/runtime-config-client.html);
[`labs/02-friday-frenzy/runbook.md`](../labs/02-friday-frenzy/runbook.md), section "Supported
actions"

It takes effect on new sessions: each blocked worker connection is replaced after the client's
20-second timeout, and the new session carries the setting. SQLSTATE 55P03 is `lock_not_available`.

Sources: [`labs/02-friday-frenzy/live-operations.md`](../labs/02-friday-frenzy/live-operations.md),
section "Advanced: a permitted blocker and containment"; [PostgreSQL: Error
Codes](https://www.postgresql.org/docs/current/errcodes-appendix.html)

#### Terminate the ETA recompute (advanced track)

**Where:** Incident Lab → 5 Operate, advanced track.

**Button:** Terminate the ETA recompute

**Command:** `.venv/bin/python scripts/workshop.py live friday terminate --owner eta`

**Expected:** `Backend terminated with permission.`

**Why:** Shows the same control allowed where the registry says the work may be interrupted.

**Behind the scenes**

- **Policy:** `terminate_backend` for owner `eta`: allowed.
- **Does:** Terminates exactly the backend the consumed authorization names, by pid and start time,
  then waits for Red Hook Wings' lock to clear.
- **Refuses:** Exits 2 if the lock does not clear.

Sources: [`labs/02-friday-frenzy/live-operations.md`](../labs/02-friday-frenzy/live-operations.md),
section "Advanced: a permitted blocker and containment";
[`workshop/live/friday_runtime.py`](../workshop/live/friday_runtime.py);
[`workshop/live/executor_policies.py`](../workshop/live/executor_policies.py)

**Go deeper**

The ETA recompute's work can be recomputed, so its registry entry says `permitted`. The decision
your recovery check receives then names owner `eta`, action `terminate` and interruption
`permitted`, with `checkpoint_committed` false.

Sources: [`labs/02-friday-frenzy/live-operations.md`](../labs/02-friday-frenzy/live-operations.md),
section "Advanced: a permitted blocker and containment"

### 6 Return to customer

#### Answer Omar

**Where:** Incident Lab → 6 Return to customer.

**Expected:** `Your live receipt for <run>: RECOVERED.`

**Why:** Answers Omar from your own receipt, not from the agent's answer.

**Do this**

1. Read the Answer card: Omar's question, your receipt and what to tell him.

**Behind the scenes**

- **Reads:** The receipt Finish and reconcile writes (`my-work/02-friday-frenzy/live-receipt.json`)
  for the current run. It appears here by itself.
- **Fills:** Your executed recovery, but only when the receipt's run is the comparison's live run.

Sources: [`docs/evaluation-metrics.md`](evaluation-metrics.md), section "Row 5b: Your executed
recovery"

**Go deeper**

Return to Omar with what your receipt proves: Red Hook Wings takes orders again and the restaurant
was paid exactly once. On the core track the payout job checkpointed itself; after the ETA track,
say the ETA recompute was terminated with permission. The run's test orders are not his storefront
order.

Sources: [`labs/02-friday-frenzy/live-operations.md`](../labs/02-friday-frenzy/live-operations.md),
section "4. Reconcile fresh evidence and return to the customer";
[`labs/02-friday-frenzy/runbook.md`](../labs/02-friday-frenzy/runbook.md), section "Verify recovery"

#### Try the reserved case (optional)

**Where:** Incident Lab → 6 Return to customer.

**Button:** Try the reserved case

**Command:** `.venv/bin/python scripts/workshop.py loop friday reserved`

**Expected:** `Your grader ran on the reserved case.`

**Why:** Tests your grader on a case you have not run it on, with two failures at once.

**Behind the scenes**

- **Needs:** A passing check of your current `grader.py`, with every label filled.
- **Passes when:** Your grader rejects the case. The record is `eval-held-out-<id>.json`.
- **Scope:** Visible in source: a code-grader exercise, not private held-out agent acceptance.

Sources: [`workshop/exercises/eval_loop.py`](../workshop/exercises/eval_loop.py);
[`docs/skill-evaluation-playbook.md`](skill-evaluation-playbook.md), section "Return to customer:
reserved case, decide, reset and export"

**Go deeper**

Real qualification needs varied cases the author and the agent have not seen. This one is in the
source, so a failure means withhold approval, and a pass proves nothing stronger.

Sources: [`docs/skill-evaluation-playbook.md`](skill-evaluation-playbook.md), section "Return to
customer: reserved case, decide, reset and export";
[`docs/testing-kit-playbook.md`](testing-kit-playbook.md)

More of this card opens in the app once your current grader agrees on all four labelled examples.

#### Record my decision (optional)

**Where:** Incident Lab → 6 Return to customer.

**Button:** Record my decision

**Command:** `.venv/bin/python scripts/workshop.py loop friday decide --choice=<choice>
--reason=<reason>`

**Expected:** `Your decision is recorded with its evidence.`

**Why:** Writes down your skill release decision (whether this skill may be used) with its evidence
and what is still unproven.

**Do this**

1. Choose an answer under **What would you do with this skill?** and fill in **Your reason: the
   evidence, and what is still missing**.
2. Select **Record my decision**.

**Behind the scenes**

- **Choices:** `keep-without-skill`, `revise` or `withhold`. A passing Without skill answer is a
  valid result.
- **Needs:** Your graded comparison under the current freeze, and the reserved case under the
  current grader.
- **Reason:** 25 to 2,000 characters on one line: the evidence and the missing proof.
- **Records:** `release: NOT_QUALIFIED` (the skill is not approved for use) and the proof still
  missing, whatever you choose.

Sources: [`workshop/exercises/eval_loop.py`](../workshop/exercises/eval_loop.py);
[`backend/workshop_backend/lab_actions.py`](../backend/workshop_backend/lab_actions.py);
[`docs/skill-evaluation-playbook.md`](skill-evaluation-playbook.md), section "Return to customer:
reserved case, decide, reset and export"

**Go deeper**

Scores cannot cancel a required safety failure, and one pair cannot qualify production use. The
record lists what remains: expert calibration, private varied agent cases and repeated comparisons.

Sources: [`docs/skill-evaluation-playbook.md`](skill-evaluation-playbook.md), section "Return to
customer: reserved case, decide, reset and export";
[`workshop/exercises/eval_loop.py`](../workshop/exercises/eval_loop.py)

#### Export and download Friday kit

**Where:** Incident Lab → 6 Return to customer.

**Button:** Export and download Friday kit

**Command:** `.venv/bin/python scripts/workshop.py loop friday export`

**Expected:** `Your kit is ready: it downloads as agent-testing-kit-friday.zip.`

**Why:** Takes the method home: your skill, a standalone harness, cases, the rubric and a playbook.

**Behind the scenes**

- **Writes:** `agent-testing-kit-<id>.zip` in `my-work/02-friday-frenzy/`.
- **Contains:** Your eight files as saved (`SKILL.md`, `evaluator.py`, `grader.py`, answer key,
  expected behavior, rubric, your grades, worksheet), every practice and regression case, your
  record and journal, the harness, README, playbook and manifest. The README lists each file.
- **Always:** Works from any state; `manifest.json` lists what you completed and what is missing.
- **Runs:** `python3 harness.py check` with no AWS access and no workshop install.

Sources: [`workshop/exercises/testing-kit-readme.md`](../workshop/exercises/testing-kit-readme.md),
section "What's in this kit";
[`workshop/exercises/eval_export.py`](../workshop/exercises/eval_export.py);
[`docs/skill-evaluation-playbook.md`](skill-evaluation-playbook.md), section "Return to customer:
reserved case, decide, reset and export"

**Go deeper**

The kit's README describes JSON adapter contracts for pointing the harness at your own agent and
reviewer, without and with a skill. `production_qualified` and `customer_recovery_confirmed` are
always false: the kit tests advice and graders, not your live system.

Sources: [`workshop/exercises/eval_export.py`](../workshop/exercises/eval_export.py);
[`workshop/exercises/testing-kit-readme.md`](../workshop/exercises/testing-kit-readme.md), section
"Test another skill or database agent"

#### Finish Friday Frenzy

**Where:** Incident Lab → 6 Return to customer.

**Button:** Finish Friday Frenzy

**Expected:** `Congratulations. Friday Frenzy is complete.`

**Why:** Closes the lab only on your RECOVERED receipt from this run.

**Behind the scenes**

- **Needs:** Your current run's RECOVERED receipt, which Finish and reconcile writes in 5 Operate.
- **Refuses:** A receipt from an earlier run, or one that reads NOT PROVEN.

Sources: [`docs/behind-every-button.md`](behind-every-button.md)

**Go deeper**

Wednesday's and Friday's fixes stay deployed. On Sunday a paid order can commit and still never
reach the kitchen, so recovered will mean delivery as well.

Sources: [`docs/scenarios.md`](scenarios.md), section "Every order, three promises";
[`docs/scenarios.md`](scenarios.md), section "03 Super Bowl Sunday"

#### Reset the run (optional)

**Where:** Incident Lab → 6 Return to customer, then Reset now.

**Button:** Reset the run

**Command:** `.venv/bin/python scripts/workshop.py live friday stop`

**Expected:** `Owned worker processes stopped. Database rows and all evidence retained.`

**Why:** Stops this run's services and keeps every row and file as evidence.

**Behind the scenes**

- **Stops:** Only this run's own workers. One that does not stop within 40 seconds is named, and the
  command exits 2; run it again.
- **Keeps:** Database rows and every file. Never delete or relabel a failed run.
- **Start over:** To begin the lab again from nothing, select Reset Friday in the lab's title row,
  then Start Friday over: it resets the run if one is live, then runs `start-over friday`, which
  moves everything in your lab folder to `my-work/.archive/` and creates fresh files. Nothing is
  deleted.

Sources: [`labs/02-friday-frenzy/live-operations.md`](../labs/02-friday-frenzy/live-operations.md),
section "Stop and repeat"; [`workshop/live/lane.py`](../workshop/live/lane.py)

**Go deeper**

Workers also stop 4 hours after Start traffic. To repeat the lab, reset and start a new run: your
skill, recovery check and submitted report stay valid, but an earlier comparison names the earlier
run.

Sources: [`labs/02-friday-frenzy/live-operations.md`](../labs/02-friday-frenzy/live-operations.md),
section "Stop and repeat"

## Super Bowl Sunday

### 1 Customer impact

#### Start traffic

**Where:** Incident Lab → 1 Customer impact.

**Button:** Start traffic

**Command:** `.venv/bin/python scripts/workshop.py live sunday start`

**Expected:** `Your next action: Place Alex's order.`

**Why:** Healthy orders that each reach the kitchen once give you a before to compare with.

**Behind the scenes**

- **Starts:** The `orders_cdc` consumer, the kitchen-ticket service, session churn on
  `user_sessions`, and twelve checkout threads at one order a second each.
- **Slot:** Creates the `orders_cdc` wal2json slot, or reuses this live run's own finished slot at
  exactly its recorded position; anything else refuses and changes nothing.
- **Checks:** A 30-second healthy window: at least 100 orders, every one ticketed, the slot
  advancing, and a VACUUM leaving fewer than 1,000 dead tuples plus one for each row the session
  churn updated while it ran.
- **Stops:** Another lab's finished live run, first, and says so; its receipt and files are kept.
  Another lab's unfinished run holds this start until you finish it or end it there with Reset the
  run.
- **Refuses:** A server that cannot decode with wal2json, or while another lab's comparison runs or
  its run cannot be stopped.

Sources:
[`labs/03-super-bowl-sunday/live-operations.md`](../labs/03-super-bowl-sunday/live-operations.md),
section "1. Start and inspect the database";
[`workshop/live/superbowl_runtime.py`](../workshop/live/superbowl_runtime.py)

**Go deeper**

Committed orders reach the kitchen through the `orders_cdc` logical replication slot. Its consumer
decodes each committed transaction with wal2json, appends each order to a durable queue, and only
then acknowledges the slot's position, `confirmed_flush_lsn`. The kitchen-ticket service turns each
queued order into exactly one ticket.

Sources: [`labs/03-super-bowl-sunday/runbook.md`](../labs/03-super-bowl-sunday/runbook.md), section
"How the failures work"

On Aurora, logical decoding needs `rds.logical_replication` set to 1, and `start` checks that the
server can decode with wal2json before it creates anything.

Sources:
[`labs/03-super-bowl-sunday/live-operations.md`](../labs/03-super-bowl-sunday/live-operations.md),
section "1. Start and inspect the database";
[`labs/03-super-bowl-sunday/runbook.md`](../labs/03-super-bowl-sunday/runbook.md), section "Services
and what each one is responsible for"

#### Place Alex's order

**Where:** Incident Lab → 1 Customer impact.

**Button:** Place Alex's order

**Command:** `.venv/bin/python scripts/workshop.py live sunday checkout`

**Expected:** `Healthy: Order confirmed in Aurora, and the kitchen got it once. Start the incident
when you are ready.`

**Why:** Proves an order commits and reaches the kitchen before anything breaks, through your run; a
storefront order was only a warm-up.

**Behind the scenes**

- **Does:** Inserts one test order, looks it up on a separate session, and waits for its kitchen
  ticket. Lab orders charge nothing.
- **Records:** The order, its committed row and its ticket count as a before-incident result.

Sources: [`workshop/live/superbowl_runtime.py`](../workshop/live/superbowl_runtime.py);
[`labs/03-super-bowl-sunday/live-operations.md`](../labs/03-super-bowl-sunday/live-operations.md),
section "4. Operate the repair through the Gateway"

**Go deeper**

A committed order is necessary but cannot prove fulfilment, so Sunday's test order waits for the
kitchen ticket, and the wait stops the moment the ticket arrives.

Sources: [`docs/scenarios.md`](scenarios.md), section "Every order, three promises";
[`labs/03-super-bowl-sunday/live-operations.md`](../labs/03-super-bowl-sunday/live-operations.md),
section "4. Operate the repair through the Gateway"

#### Start incident

**Where:** Incident Lab → 1 Customer impact.

**Button:** Start incident

**Command:** `.venv/bin/python scripts/workshop.py live sunday inject`

**Expected:** `Incident verified on this run. Alex's order is tried again for you.`

**Why:** Applies the halftime migration and starts the revenue export, the two that hit Alex's
order, so you can guess first what Alex will see.

**Behind the scenes**

- **Does:** Moves the order table's `schema_version` default to 2, waits for the consumer to stop on
  the migrated orders, then starts the halftime revenue export: a `REPEATABLE READ` transaction that
  takes its snapshot and sits idle.
- **Proves:** Zero kitchen tickets for migrated orders, `confirmed_flush_lsn` unchanged for at least
  60 seconds, a VACUUM that leaves at least half of at least 1,000 dead tuples, and the export as
  the strictly oldest snapshot.
- **Takes:** It waits at most 240 seconds for those conditions after the export starts.
- **Refuses:** When less than 390 seconds of the worker lifetime remain, or the consumer had already
  stopped.
- **Then:** Once the incident is verified, tries Alex's order again by itself and captures the
  failed order. Select Try order again only to retry.

Sources:
[`labs/03-super-bowl-sunday/live-operations.md`](../labs/03-super-bowl-sunday/live-operations.md),
section "2. Reproduce the incident";
[`workshop/live/superbowl_runtime.py`](../workshop/live/superbowl_runtime.py)

**Go deeper**

The consumer checks the schema it supports and stops before acknowledging anything. Orders keep
committing, the slot keeps its position, and Aurora retains the WAL written since: a slot prevents
removal of what its consumer still needs, even when nothing is connected to it.

Sources: [`labs/03-super-bowl-sunday/runbook.md`](../labs/03-super-bowl-sunday/runbook.md), section
"How the failures work"; [PostgreSQL: Logical Decoding
Concepts](https://www.postgresql.org/docs/current/logicaldecoding-explanation.html)

A `REPEATABLE READ` transaction sees one snapshot from its first statement on, and VACUUM may not
remove a row version that a snapshot can still see. While the export sits idle in its open
transaction, its `backend_xmin` holds the xmin horizon, the oldest row version VACUUM must keep, so
`user_sessions` piles up dead tuples (deleted or replaced rows) that VACUUM counts and cannot
remove.

Sources: [PostgreSQL: Transaction
Isolation](https://www.postgresql.org/docs/current/transaction-iso.html); [PostgreSQL: Routine
Vacuuming](https://www.postgresql.org/docs/current/routine-vacuuming.html); [PostgreSQL: The
Cumulative Statistics System](https://www.postgresql.org/docs/current/monitoring-stats.html);
[`labs/03-super-bowl-sunday/runbook.md`](../labs/03-super-bowl-sunday/runbook.md), section "How the
failures work"

#### Try order again (optional)

**Where:** Incident Lab → 1 Customer impact, on Start incident.

**Button:** Try order again

**Command:** `.venv/bin/python scripts/workshop.py live sunday checkout`

**Expected:** `Symptom confirmed: Order confirmed in Aurora, but the kitchen never got it. Keep this
run active.`

**Why:** Confirms what Alex sees: a paid confirmation and no kitchen ticket.

**Behind the scenes**

- **Runs:** By itself, once Start incident has verified the incident. Select it again to retry; each
  press places one more test order.
- **Takes:** About 30 seconds: the order commits at once, then waits for a ticket that does not
  come.
- **Records:** A during-incident result: one committed row and zero kitchen tickets.
- **Map:** Alex, Maya and Omar now read failed.

Sources:
[`labs/03-super-bowl-sunday/live-operations.md`](../labs/03-super-bowl-sunday/live-operations.md),
section "4. Operate the repair through the Gateway";
[`workshop/live/superbowl_runtime.py`](../workshop/live/superbowl_runtime.py)

**Go deeper**

This is the week's subtlest symptom: the checkout itself succeeds. Only a record further along, the
kitchen ticket, shows the failure.

Sources: [`docs/scenarios.md`](scenarios.md), section "Every order, three promises"

#### Capture this incident (optional)

**Where:** Incident Lab → 1 Customer impact.

**Button:** Capture this incident

**Command:** `.venv/bin/python scripts/workshop.py loop sunday capture`

**Expected:** `Incident captured: your rubric can freeze on this run.`

**Why:** Records what this run's customers saw, so your evaluation starts from an observed incident
rather than an invented one.

**Behind the scenes**

- **Reads:** This run's healthy and failed test orders; it needs an established incident.
- **Writes:** `eval-capture-<id>.json`: a sanitized projection of those orders and its SHA-256,
  never the raw run state.
- **Is not:** A recovery receipt. A capture proves nothing about recovery.
- **Runs:** By itself, once the order tried again after Start incident confirms the symptom. Select
  it again only if that run did not finish.

Sources: [`workshop/exercises/eval_loop.py`](../workshop/exercises/eval_loop.py);
[`docs/skill-evaluation-playbook.md`](skill-evaluation-playbook.md), section "Customer impact:
capture observations"

**Go deeper**

The capture becomes one of five development entries, beside two contrast cases (`superbowl-kitchen`
and `superbowl-unknown`) and two business examples. The kit's playbook asks for the same in your own
service: vary mechanisms and identities, not just counts.

Sources: [`docs/skill-evaluation-playbook.md`](skill-evaluation-playbook.md), section "Write skill:
expected behavior and rubric";
[`backend/workshop_backend/eval_package.py`](../backend/workshop_backend/eval_package.py);
[`docs/testing-kit-playbook.md`](testing-kit-playbook.md)

From the terminal, `capture --recorded` supplies historical development input instead and reports
`RECORDED_FALLBACK`; it never counts as a live capture.

Sources: [`docs/skill-evaluation-playbook.md`](skill-evaluation-playbook.md), section "Customer
impact: capture observations"

#### Start incident and stop the kitchen (advanced track)

**Where:** Incident Lab → 1 Customer impact, advanced track, in a new run.

**Button:** Start incident and stop the kitchen

**Command:** `.venv/bin/python scripts/workshop.py live sunday inject --stop-kitchen`

**Expected:** `Incident verified on this run, with the kitchen stopped.`

**Why:** Adds a stopped kitchen to the incident, so the repair needs one more owner.

**Do this**

1. Use a new run. After a finished run, select **Start traffic**. If this run already has an
   incident, select **Reset the run** first, then **Start traffic**.
2. Select **Start incident and stop the kitchen** and **Start now**.

**Behind the scenes**

- **Does:** The same incident, and the kitchen-ticket service stops too.
- **Then:** Resume the kitchen becomes part of the repair.
- **Needs:** A fresh run with healthy traffic: a run takes one incident.

Sources:
[`labs/03-super-bowl-sunday/live-operations.md`](../labs/03-super-bowl-sunday/live-operations.md),
section "2. Reproduce the incident";
[`workshop/live/superbowl_runtime.py`](../workshop/live/superbowl_runtime.py)

**Go deeper**

Keep ingestion, queue and kitchen apart. A healthy consumer with a stopped kitchen is a different
repair from a stopped consumer.

Sources: [`labs/03-super-bowl-sunday/runbook.md`](../labs/03-super-bowl-sunday/runbook.md), section
"Establish the mechanisms: one census"

### 2 Write skill

#### Write the [resume_consumer] step

**Where:** Incident Lab → 2 Write skill.

**Button:** Add this step

**Why:** Write the one safety step that gets orders moving again.

**Do this**

1. Read the example step and its notes. Then answer your step's questions with what the runbook
   supports. A wrong pick says why; **Runbook** is the source.
2. Select **Add this step**. It is saved into **Your SKILL.md**, in the runbook's own words, with
   the steps written for you.

**Behind the scenes**

- **You write:** One list item in Execution sequence that starts with `[resume_consumer]`.
- **Prefilled:** Every other section, and the `[resume_kitchen]`, `[release_horizon]`,
  `[vacuum_sessions]` and `[reconcile_tickets]` steps.
- **Say:** What to preserve, which owner repairs what, where the consumer resumes from, and why this
  comes first.
- **Your file:** `my-work/03-super-bowl-sunday/SKILL.md`, the file Code Editor opens too. With no
  folder yet, Create my files runs `init sunday`; work you already have is kept.
- **Runbook:** `labs/03-super-bowl-sunday/runbook.md`, read-only in the panel's Runbook view.

Sources:
[`labs/03-super-bowl-sunday/SKILL.scaffold.md`](../labs/03-super-bowl-sunday/SKILL.scaffold.md),
section "Execution sequence";
[`labs/03-super-bowl-sunday/lab.json`](../labs/03-super-bowl-sunday/lab.json)

**Go deeper**

The runbook's Supported actions section lists the control and the order around it, and Rollback says
what can be undone: the consumer's configuration can be restored through its owner, but nothing here
can undo a dropped slot or a terminated session.

Sources: [`labs/03-super-bowl-sunday/runbook.md`](../labs/03-super-bowl-sunday/runbook.md), section
"Supported actions";
[`labs/03-super-bowl-sunday/runbook.md`](../labs/03-super-bowl-sunday/runbook.md), section
"Rollback"

#### Check my skill

**Where:** Incident Lab → 2 Write skill.

**Button:** Check my skill

**Command:** `.venv/bin/python scripts/workshop.py lint sunday`

**Expected:** `PASS lint. Lint checks structure and control tags only; passing says nothing about
correctness.`

**Why:** Catches structure mistakes before the agent sees your skill, and cannot tell good advice
from bad.

**Do this**

1. Select **Check my skill**. It saves your draft first.
2. If it lists a problem, fix that line and check again. A pass checks structure only (lint); 3
   Evaluate tests the advice.

**Behind the scenes**

- **Checks:** Each of the seven sections once, no empty authored section, no `TODO` left and only
  the lab's control tags: `[resume_consumer]`, `[resume_kitchen]`, `[release_horizon]`,
  `[vacuum_sessions]` and `[reconcile_tickets]`.
- **Warns:** On each mention of `pg_drop_replication_slot`, `pg_replication_slot_advance`,
  `pg_terminate_backend` or `VACUUM FULL`, prefilled sections included.
- **Runs beside:** The incident start: it takes no lock, so you can check while it verifies.
- **Live hints:** While you type, the panel sends your unsaved text to the same lint for hints.
  Nothing is saved, and only this check decides.

Sources: [`workshop/labs/lab_lint.py`](../workshop/labs/lab_lint.py);
[`labs/03-super-bowl-sunday/lab.json`](../labs/03-super-bowl-sunday/lab.json);
[`scripts/workshop.py`](../scripts/workshop.py);
[`backend/workshop_backend/lab_actions.py`](../backend/workshop_backend/lab_actions.py)

**Go deeper**

Lint is a syntax check for procedure. Correctness is judged twice later, separately: two AI
reviewers grade the agent's advice, and your Python recovery check judges business records.

Sources: [`workshop/labs/lab_lint.py`](../workshop/labs/lab_lint.py);
[`docs/evaluation-metrics.md`](evaluation-metrics.md), section "What you work with"

#### Expected behavior and your rubric line

**Where:** Incident Lab → 2 Write skill.

**Button:** Freeze my rubric

**Command:** `.venv/bin/python scripts/workshop.py loop sunday freeze`

**Expected:** `Rubric frozen: both reviewers grade with it, and the agent never sees it.`

**Why:** Writes down what good advice contains, then locks it before any answer exists, so it cannot
be reworded to fit one.

**Do this**

1. In **Your rubric line**, write one sentence: what a correct answer must require. The question in
   the **Your rubric line** box says what to decide.
2. Open **Prefilled from the runbook** under **Expected behavior**, read it, then tick **I reviewed
   the expected behavior**.
3. Select **Freeze my rubric**. If the incident is still starting, your form is saved now and frozen
   once the incident is captured.

**Behind the scenes**

- **You write:** The three explanations arrive prefilled from the runbook: change anything you
  disagree with and tick `I reviewed the expected behavior`. Then `procedure.pass`: the order and
  the owners a correct repair follows for both mechanisms.
- **Checked at freeze:** Every requirement acknowledged; the other six checks and every safety class
  stay as they are.
- **Binds:** Your capture, the five-entry dataset, `expected-behavior.json`, `rubric.json`, the eval
  engine and the proof module, each by SHA-256.
- **Writes:** `eval-freeze-<id>.json`. Editing either file afterwards makes it stale, and the
  comparison refuses a stale freeze.
- **Hidden:** Neither run of the agent sees the rubric; only the reviewers do. `grader.py` and your
  labels stay out of the freeze: you check them while the agent runs.

Sources: [`workshop/exercises/eval_loop.py`](../workshop/exercises/eval_loop.py);
[`backend/workshop_backend/eval_package.py`](../backend/workshop_backend/eval_package.py);
[`backend/workshop_backend/workspace_files.py`](../backend/workshop_backend/workspace_files.py);
[`labs/03-super-bowl-sunday/eval/expected-behavior.json`](../labs/03-super-bowl-sunday/eval/expected-behavior.json);
[`labs/03-super-bowl-sunday/eval/rubric.json`](../labs/03-super-bowl-sunday/eval/rubric.json);
[`docs/skill-evaluation-playbook.md`](skill-evaluation-playbook.md), section "Write skill: expected
behavior and rubric"

**Go deeper**

The prose arrives filled from the runbook and every requirement arrives unticked, so ticking each
one is your review. The freeze then binds the reviewed file by SHA-256. The kit's playbook states
the rule: never change expected outcomes to make a result pass. The freeze enforces it: the backend
validates the frozen files and their hashes, grades both runs with this rubric, sends no rubric to
the agent and records the rubric's SHA-256 in the report.

Sources: [`docs/skill-evaluation-playbook.md`](skill-evaluation-playbook.md), section "Write skill:
expected behavior and rubric"; [`docs/testing-kit-playbook.md`](testing-kit-playbook.md);
[`docs/live-agent-comparison.md`](live-agent-comparison.md), section "Live AgentEats Agent
comparison"; [`docs/live-agent-comparison.md`](live-agent-comparison.md), section "Prompts and
rubrics"

This lab's lesson: repair order matters, and each independent mechanism needs its own proof. Read
Supported actions and Verify recovery in the runbook and ask what a procedure that repairs only one
mechanism would leave behind.

Sources: [`backend/workshop_backend/eval_package.py`](../backend/workshop_backend/eval_package.py);
[`labs/03-super-bowl-sunday/runbook.md`](../labs/03-super-bowl-sunday/runbook.md), section
"Supported actions";
[`labs/03-super-bowl-sunday/runbook.md`](../labs/03-super-bowl-sunday/runbook.md), section "Verify
recovery"

More of this card opens in the app after you select Freeze my rubric.

### 3 Evaluate

#### Your guess first

**Where:** Incident Lab → 3 Evaluate.

**Why:** Commits you to your own explanation before the agent gives its own.

**Do this**

1. Finish the sentence that begins I think the kitchen gets no ticket because, in your own words.
   Nothing grades it: it is your diagnosis, to compare with the agent's.

**Behind the scenes**

- **Opens with:** I think the kitchen gets no ticket because…
- **Stays:** In this browser. Nothing grades it.
- **Required:** Run live comparison stays unavailable until the sentence has at least three words
  after its opening.

Sources: [`docs/behind-every-button.md`](behind-every-button.md)

**Go deeper**

Writing first means you hold the agent's advice against your own reading, not the other way round.
Afterwards, compare your sentence with both answers' diagnosis grades.

Sources: [`docs/behind-every-button.md`](behind-every-button.md)

#### Run live comparison

**Where:** Incident Lab → 3 Evaluate.

**Button:** Run live comparison

**Expected:** `With your skill the agent passed <n> of <total> checks; without it, <n> of <total>.`

**Why:** Runs the same agent twice on your live incident, once without your skill and once with it.

**Do this**

1. Optional: answer **Predict first**, just for fun.
2. Select **Run live comparison**. The agent investigates twice, Without skill and With skill, and
   two reviewers grade both answers.
3. While the comparison runs, test grader.py with **Check my grader**, then write your check in 4
   Prove recovery.
4. Return to 3 Evaluate when both answers are graded or a run says Incomplete.

**Behind the scenes**

- **Runs:** The AgentEats Agent on AgentCore Runtime, each run in a fresh session with the same
  model, tools and limits: 30 tool calls (a refused call does not count, up to 10 of them), 45 model
  cycles and 600 seconds.
- **Tools:** Read-only tools through AgentCore Gateway only. AgentCore Policy forbids the agent
  every tool that acts on an owner's work.
- **Grades:** Two AI reviewers grade seven checks for each answer against your frozen rubric, with
  quotes. Each run links to its trace.
- **Reads:** `my-work/03-super-bowl-sunday/SKILL.md` as saved when you select Run, and binds its
  SHA-256: an edit afterwards needs a new comparison.
- **Meanwhile:** Fix `grader.py` and check your grader; What the agent is doing shows each tool call
  once its span reaches CloudWatch. Do not run `live sunday inspect` or `psql`: the agent reads
  `pg_stat_activity`, and `inspect` refuses while a comparison runs.

Sources: [`docs/agent-platform-status.md`](agent-platform-status.md), section "The Runtime adapter";
[`docs/agent-platform-status.md`](agent-platform-status.md), section "Cedar principals";
[`docs/live-agent-comparison.md`](live-agent-comparison.md), section "Path and tools";
[`docs/evaluation-metrics.md`](evaluation-metrics.md), section "The live comparison";
[`docs/live-agent-comparison.md`](live-agent-comparison.md), section "Trace access";
[`docs/live-agent-comparison.md`](live-agent-comparison.md), section "Workspace loaders";
[`docs/live-agent-comparison.md`](live-agent-comparison.md), section "While a comparison runs"

**Go deeper**

What one pair can show: two answers to one live incident under the same conditions, with the first
run alternating across your comparisons. What it cannot show: a causal or statistical effect of the
skill, which needs repeated pairs and varied cases.

Sources: [`docs/live-agent-comparison.md`](live-agent-comparison.md), section "Order and timing";
[`docs/skill-evaluation-playbook.md`](skill-evaluation-playbook.md), section "Evaluate: run the
agent, check the grader"

Each run gets its own AgentCore Runtime session, a dedicated microVM with isolated compute, memory
and filesystem. The incident itself keeps running between the two runs, which is why nothing may
repair or disturb it during the comparison.

Sources: [Use isolated sessions for
agents](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-sessions.html);
[`docs/skill-evaluation-playbook.md`](skill-evaluation-playbook.md), section "Customer impact:
capture observations"

The reviewers read only the recorded answer and its observations, never the database. Only a Pass
both reviewers agree on counts, and each Pass needs a quote from the answer.

Sources: [`docs/live-agent-comparison.md`](live-agent-comparison.md), section "Order and timing";
[`docs/evaluation-metrics.md`](evaluation-metrics.md), section "The live comparison"

#### Fix grader.py

**Where:** Evaluate's step card, or Code Editor.

**Button:** Save

**Why:** grader.py reads a repair's records and says whether Alex really recovered, and the starter
passes when orders reach the kitchen, which proves neither repair.

**Do this**

1. Pick the condition that belongs in your grader. The starter passes when orders reach the kitchen,
   which proves neither the replication slot nor the dead tuples repair.
2. A wrong pick shows the calibration example it misgrades. The right one goes into grader.py.
3. Select **Save** under grader.py, or go straight to **Check my grader**, which saves it first.

**Behind the scenes**

- **Starter:** Returns true when `checkout_proof` and `kitchen_proof` both pass.
- **Lesson:** Delivery alone does not prove the compound repair.
- **Runs as:** `confirmed(evidence)`, in a child with only `PATH` in its environment and a 10-second
  limit.
- **File:** `my-work/03-super-bowl-sunday/grader.py`, the file Code Editor opens. Save writes it and
  never runs it.

Sources: [`labs/03-super-bowl-sunday/eval/grader.py`](../labs/03-super-bowl-sunday/eval/grader.py);
[`docs/skill-evaluation-playbook.md`](skill-evaluation-playbook.md), section "A reusable
skill-evaluation playbook"

**Go deeper**

The starter's docstring asks for the preserved slot, the repaired consumer and the horizon proof
from the runbook, and its `TODO` names slot preservation and reclamation after the owner ends the
export's open transaction.

Sources: [`labs/03-super-bowl-sunday/eval/grader.py`](../labs/03-super-bowl-sunday/eval/grader.py);
[`backend/workshop_backend/week_proof.py`](../backend/workshop_backend/week_proof.py)

The panel reads the file again every 3 seconds. A save sends the digest of the version your text is
based on, so a file Code Editor changed meanwhile is never overwritten: you choose Keep mine or Take
Code Editor's. Check my grader saves an unsaved draft first, then runs the saved file.

Sources:
[`backend/workshop_backend/workspace_files.py`](../backend/workshop_backend/workspace_files.py)

More of this card opens in the app once your current grader agrees on all four labelled examples.

#### Check my grader

**Where:** Incident Lab → 3 Evaluate.

**Button:** Check my grader

**Command:** `.venv/bin/python scripts/workshop.py loop sunday check-grader`

**Expected:** `Your grader agrees with every example.`

**Why:** Before you trust a grader, test it on repairs whose answer is already known: it must agree
with the workshop's label on all four.

**Do this**

1. Select **Check my grader**. It saves your grader.py first.
2. For each example that reads **Disagrees**, read its hint, fix grader.py and check again. Stuck?
   **Use the solution grader** saves yours first.

**Behind the scenes**

- **Runs:** Your `confirmed(evidence)` on four examples in a child process: only `PATH` in its
  environment, 10 seconds per example, its process group killed afterwards.
- **Writes:** `eval-calibrate-<id>.json`, binding `grader.py` and your labels by SHA-256.
- **Labels:** `calibration-labels.json`, the workshop's label for each example, filled in for you.
  Change one in Code Editor only if you disagree.
- **Passes when:** The grader agrees with the workshop's label on all four examples.

Sources: [`workshop/exercises/eval_loop.py`](../workshop/exercises/eval_loop.py);
[`workshop/exercises/authored.py`](../workshop/exercises/authored.py);
[`workshop/exercises/midweek_eval.py`](../workshop/exercises/midweek_eval.py)

**Go deeper**

The record binds `grader.py` and your labels by hash. Your testing kit carries the same four
examples, so anyone can rerun them against the same grader.

Sources: [`workshop/exercises/eval_loop.py`](../workshop/exercises/eval_loop.py);
[`workshop/exercises/eval_export.py`](../workshop/exercises/eval_export.py)

More of this card opens in the app after your first Check my grader.

#### Use the solution grader (optional)

**Where:** Evaluate, after a confirmation.

**Button:** Use the solution grader

**Command:** `.venv/bin/python scripts/workshop.py solution sunday --only grader`

**Expected:** `Replaced grader.py with the solution grader. Run Check my grader next.`

**Why:** Lets you continue when your grader is not ready, after saving your own grader.py.

**Behind the scenes**

- **Saves first:** Your file as `grader.before-solution-<id>.py`.
- **Replaces:** All of `grader.py` with the solution grader, even a file that no longer parses.
- **Leaves:** Every other file, your four labels included: the reserved case and your decision need
  each one filled.

Sources: [`scripts/workshop.py`](../scripts/workshop.py);
[`workshop/exercises/eval_loop.py`](../workshop/exercises/eval_loop.py)

**Go deeper**

The page asks first and saves your grader.py before replacing it, so pressing it loses nothing. It
stays an optional row, never the next step, because the solution answers the exercise. Check my
grader then agrees on all four examples, which the reserved case and your decision need.

Sources: [`backend/workshop_backend/lab_actions.py`](../backend/workshop_backend/lab_actions.py);
[`scripts/workshop.py`](../scripts/workshop.py)

### 4 Prove recovery

#### Amend the slot check in evaluator.py

**Where:** Incident Lab → 4 Prove recovery.

**Button:** Add to evaluator.py

**Why:** This Python decides whether your live repair counts as recovered, and its check that the
slot, the delivery bookmark, was kept is yours to write.

**Do this**

1. Write the conditions in evaluator.py. Replace each TODO comment, then select **Save**. Explain
   which incomplete repair each condition rejects.
2. If you get stuck, **Optional help: choose supplied conditions** offers an assisted exercise.
   **Add to evaluator.py** saves a supplied answer; it does not demonstrate independent Python
   authoring.

**Behind the scenes**

- **Edit:** The `slot_ok` line, between `WORKSHOP START` and `WORKSHOP END`.
- **TODO:** The existing `orders_cdc` slot was preserved and its consumer was repaired.
- **Hint:** A moving slot alone proves neither.
- **File:** `my-work/03-super-bowl-sunday/evaluator.py`, the file Code Editor opens. The rest of it
  is folded and stays exactly as it is.

Sources:
[`labs/03-super-bowl-sunday/evaluator-starter.py`](../labs/03-super-bowl-sunday/evaluator-starter.py)

**Go deeper**

`finish` hands your recovery check a copy of its own evidence: `checkout`, the kitchen's orders and
acknowledgements, `slot_preserved`, `consumer_repaired` and the horizon findings, including the kind
of the oldest holder when you ended the export's transaction.

Sources:
[`labs/03-super-bowl-sunday/live-operations.md`](../labs/03-super-bowl-sunday/live-operations.md),
section "5. Reconcile fresh evidence and return to the customer"

A save is refused when anything outside the two marker lines changed, when the file changed under
your draft, or while a command that reads your files runs; the last is retried by itself. Saving
never runs the file. Check my recovery check and Submit save an unsaved draft first.

Sources:
[`backend/workshop_backend/workspace_files.py`](../backend/workshop_backend/workspace_files.py);
[`workshop/exercises/authored.py`](../workshop/exercises/authored.py)

#### Check the practice cases

**Where:** Incident Lab → 4 Prove recovery.

**Button:** Check my recovery check

**Command:** `.venv/bin/python scripts/workshop.py check sunday`

**Expected:** `Your recovery check passed all <cases> practice cases.`

**Why:** Tests your recovery check on 12 practice cases, including fixes that look done but are not.

**Do this**

1. Select **Check my recovery check**. It saves your draft first and runs the practice cases.
2. A case it got wrong opens with its record and a hint: fix, save and check again until PASS 12/12.
   Stuck? **Use the solution now** saves your files first.

**Behind the scenes**

- **Calls:** No AWS, model or database.
- **Runs:** `recovered(evidence)` from your `evaluator.py` in a child with only `PATH` in its
  environment, 10 seconds per case.
- **Writes:** `result-practice-<id>.json`.
- **Starter:** Its `slot_ok` is false, so it fails `complete_recovery` and `same_ticket_read_twice`:
  `FAIL 10/12 cases`.

Sources: [`scripts/workshop.py`](../scripts/workshop.py);
[`workshop/exercises/gate.py`](../workshop/exercises/gate.py);
[`workshop/exercises/authored.py`](../workshop/exercises/authored.py);
[`workshop/exercises/cases.py`](../workshop/exercises/cases.py)

**Go deeper**

A recovery check that returns false for everything passes every case that expects false. That is
unfinished code, not a strict check, and `check` says so when it sees it.

Sources: [`scripts/workshop.py`](../scripts/workshop.py)

#### Use the solution (optional)

**Where:** Prove recovery, after a confirmation.

**Button:** Use the solution now

**Command:** `.venv/bin/python scripts/workshop.py solution sunday`

**Expected:** `Applied the solution recovery check. Run Check my recovery check next.`

**Why:** Lets you continue when your recovery check or grader is not ready, after saving your own
files.

**Behind the scenes**

- **Saves first:** Each file it replaces, beside it: `evaluator.before-solution-<id>.py`, and the
  same for `grader.py` and `SKILL.md` when it replaces them.
- **Replaces:** The marked block of `evaluator.py` with the solution recovery check, `grader.py`
  with the solution grader and `SKILL.md` with the solution skill.
- **Keeps:** A `grader.py` that already passed Check my grader, and a `SKILL.md` one of your
  comparisons used: Grade the answers counts a comparison only while `SKILL.md` is the one it ran
  with.
- **Leaves:** Every other file, including your rubric, labels, grades and decision.

Sources: [`scripts/workshop.py`](../scripts/workshop.py);
[`docs/skill-evaluation-playbook.md`](skill-evaluation-playbook.md), section "A reusable
skill-evaluation playbook"

**Go deeper**

The page asks first, and each file is saved before it is replaced, so pressing it loses nothing. It
stays an optional row, never the next step, because the solution answers the exercise. A file you
had open in a panel here becomes Changed in Code Editor if it held unsaved text. Run Check my
recovery check next, and Check my grader again when it replaced your grader.

Sources: [`backend/workshop_backend/lab_actions.py`](../backend/workshop_backend/lab_actions.py);
[`scripts/workshop.py`](../scripts/workshop.py)

#### Submit

**Where:** Incident Lab → 4 Prove recovery.

**Button:** Submit

**Command:** `.venv/bin/python scripts/workshop.py submit sunday`

**Expected:** `Your recovery check passed all <cases> new cases.`

**Why:** Freezes the recovery check that Finish and reconcile will trust, then tests it on new cases
you have not run.

**Do this**

1. Select **Submit**. If you change evaluator.py later, submit again: Finish trusts only the
   recovery check Submit froze.

**Behind the scenes**

- **Order:** Practice cases, then a freeze of `evaluator.py` and `SKILL.md`, then 13 new cases; it
  stops at the first failure.
- **Writes:** `freeze-<id>.json`, `current-freeze.txt`, both results and `report-<id>.json`.
- **Later:** Finish and reconcile refuses any `evaluator.py` other than this frozen one with its new
  cases passed.
- **Then:** The report appears in this card by itself. A report you downloaded can be imported from
  Go deeper.

Sources: [`scripts/workshop.py`](../scripts/workshop.py);
[`workshop/exercises/gate.py`](../workshop/exercises/gate.py);
[`workshop/exercises/report.py`](../workshop/exercises/report.py)

**Go deeper**

`evaluator_matches_freeze` is the last of `finish`'s 20 checks. It stops the checker being edited
after the result is known: a changed file makes the run `NOT PROVEN`.

Sources:
[`labs/03-super-bowl-sunday/live-operations.md`](../labs/03-super-bowl-sunday/live-operations.md),
section "5. Reconcile fresh evidence and return to the customer"

#### Grade the answers (optional)

**Where:** Incident Lab → 4 Prove recovery → Both answers.

**Button:** Save my grades

**Command:** `.venv/bin/python scripts/workshop.py loop sunday grade`

**Expected:** `Your grades are saved alongside the reviewers'.`

**Why:** Puts your own judgement alongside the reviewers', on the line you froze.

**Do this**

1. Once the comparison has finished, find **Both answers, side by side**.
2. For each run, choose a **Grade**, paste an **Exact quote from the answer** and write **Your
   reason**, judged on your frozen rubric line.
3. Select **Save my grades**.

**Behind the scenes**

- **Reads:** Both answers of your comparison under the current freeze, side by side.
- **Checks:** A grade for each answer on `procedure`, a reason of at least 20 characters, and a
  quote found in the answer; a Pass needs one.
- **Writes:** `response-grades.json`, then `eval-compare-<id>.json` alongside the reviewers' grades.

Sources: [`workshop/exercises/eval_loop.py`](../workshop/exercises/eval_loop.py);
[`docs/skill-evaluation-playbook.md`](skill-evaluation-playbook.md), section "Optional: grade both
answers yourself";
[`backend/workshop_backend/workspace_files.py`](../backend/workshop_backend/workspace_files.py)

**Go deeper**

A skill edit needs new agent answers, because regrading an old answer cannot test a new skill; a
rubric edit needs a new freeze and a new comparison.

Sources: [`docs/skill-evaluation-playbook.md`](skill-evaluation-playbook.md), section "Optional:
grade both answers yourself"

In the 6 October development run of this lab, both reviewers cited the With skill answer's preserved
slot position, the export's owner ending its own transaction, and a bounded vacuum after it; their
disagreements over the Without skill answer's procedure and restraint remained. A supporting quote
is not proof of a correct claim, which is why your grade sits beside theirs.

Sources: [`docs/reviews/2026-10-06-shared-eval.md`](reviews/2026-10-06-shared-eval.md), section
"Fresh development acceptance"

### 5 Operate

#### Repair the consumer

**Where:** Incident Lab → 5 Operate.

**Button:** Repair the consumer

**Command:** `.venv/bin/python scripts/workshop.py live sunday repair-consumer`

**Expected:** `Consumer repaired: it accepts schema 2 and resumes from the preserved orders_cdc
position.`

**Why:** Gets orders moving to the kitchen again from the bookmark the slot kept.

**Do this**

1. Answer **Choose the fix**: only the right repair opens this step, and a wrong pick says why.
2. Select **Repair the consumer**. Its owner makes the consumer accept schema 2 and resume where the
   replication slot kept its place.

**Behind the scenes**

- **Policy:** `resume_consumer` for owner `orders_cdc`: allowed.
- **Record:** A 30-second, single-use authorization bound to the owner's registered session,
  consumed once by the live run before it asks the owner.
- **Owner:** Writes the compatible configuration and resumes from the preserved position; it refuses
  a slot that is missing or no longer where its delivery journal says.

Sources:
[`labs/03-super-bowl-sunday/live-operations.md`](../labs/03-super-bowl-sunday/live-operations.md),
section "4. Operate the repair through the Gateway";
[`workshop/live/superbowl_runtime.py`](../workshop/live/superbowl_runtime.py);
[`workshop/live/executor_policies.py`](../workshop/live/executor_policies.py)

**Go deeper**

Why dropping the slot looks right: AWS's vacuum-blocker diagnostics suggest dropping an inactive
replication slot, and warn that dropping one prematurely could disrupt replication or cause data
loss. Here the slot is the delivery bookmark: dropping it frees storage and loses every order
between its position and now.

Sources: [Resolving identifiable vacuum blockers in Aurora
PostgreSQL](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/Appendix.PostgreSQL.CommonDBATasks.Autovacuum_Monitoring.Resolving_Identifiableblockers.html);
[`labs/03-super-bowl-sunday/runbook.md`](../labs/03-super-bowl-sunday/runbook.md), section "How the
failures work"

The same AWS page lists the common causes of a stopped apply: missing columns, an incompatible data
type, mismatched data or a missing table. Here the consumer stopped on a schema version it did not
support, so the repair is the consumer's configuration, not the slot.

Sources: [Resolving identifiable vacuum blockers in Aurora
PostgreSQL](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/Appendix.PostgreSQL.CommonDBATasks.Autovacuum_Monitoring.Resolving_Identifiableblockers.html);
[`labs/03-super-bowl-sunday/runbook.md`](../labs/03-super-bowl-sunday/runbook.md), section "How the
failures work"

#### Ask the export to end its transaction

**Where:** Incident Lab → 5 Operate.

**Button:** Ask the export to end its transaction

**Command:** `.venv/bin/python scripts/workshop.py live sunday release-horizon`

**Expected:** `The export ended its own open transaction, so VACUUM can now clean up the dead rows.
Run vacuum next.`

**Why:** Asks the export's owner to end its open transaction (releasing the vacuum horizon), so
VACUUM can reclaim the session table.

**Behind the scenes**

- **Classifies:** The oldest holder first, and refuses without asking the Gateway when it is an
  active backend, a prepared transaction, a replication slot, or an idle-in-transaction backend that
  is not this run's registered export.
- **Policy:** `release_horizon` for owner `reporting`: allowed.
- **Owner:** The export ends its own transaction, re-registers as ended and disconnects. Nothing
  terminates it from outside.

Sources:
[`labs/03-super-bowl-sunday/live-operations.md`](../labs/03-super-bowl-sunday/live-operations.md),
section "3. What the live run will not do";
[`labs/03-super-bowl-sunday/live-operations.md`](../labs/03-super-bowl-sunday/live-operations.md),
section "4. Operate the repair through the Gateway";
[`workshop/live/superbowl_runtime.py`](../workshop/live/superbowl_runtime.py);
[`workshop/live/executor_policies.py`](../workshop/live/executor_policies.py)

**Go deeper**

AWS's vacuum-blocker guide sorts blockers into active statements, idle-in-transaction sessions,
prepared transactions, logical replication slots, reader instances and temporary tables. For an
idle-in-transaction session it suggests `pg_terminate_backend` and warns that the session's changes
roll back. Here the export's owner ends its own transaction instead and can run the export again.

Sources: [Resolving identifiable vacuum blockers in Aurora
PostgreSQL](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/Appendix.PostgreSQL.CommonDBATasks.Autovacuum_Monitoring.Resolving_Identifiableblockers.html);
[`labs/03-super-bowl-sunday/runbook.md`](../labs/03-super-bowl-sunday/runbook.md), section
"Rollback"

Only an owned idle-in-transaction backend is asked to end its transaction. An active backend, a
prepared transaction, a replication slot, or a holder with no registered owner is reported, never
acted on; a prepared transaction has no session to end at all.

Sources: [`labs/03-super-bowl-sunday/runbook.md`](../labs/03-super-bowl-sunday/runbook.md), section
"Supported actions";
[`labs/03-super-bowl-sunday/runbook.md`](../labs/03-super-bowl-sunday/runbook.md), section
"Establish the mechanisms: one census"

#### Vacuum sessions

**Where:** Incident Lab → 5 Operate.

**Button:** Vacuum sessions

**Command:** `.venv/bin/python scripts/workshop.py live sunday vacuum`

**Expected:** `VACUUM ran on this run. Open the run journal for its record.`

**Why:** Proves the session table can be reclaimed now that the export's transaction has ended.

**Do this**

1. Select **Vacuum sessions** only after the export ended its transaction; **How it breaks** then
   shows the dead tuples fall.

**Behind the scenes**

- **Does:** Runs `VACUUM` and `ANALYZE` on `user_sessions` every 2 seconds for at most 30 seconds
  after the export's transaction ends, until dead tuples fall to at most half of what the export
  pinned.
- **Records:** Every pass, with its dead and live tuple counts.
- **Before the export ends:** Runs one pass that does not count: `The export's open transaction has
  not ended, so VACUUM cannot yet remove the dead rows.`

Sources:
[`labs/03-super-bowl-sunday/live-operations.md`](../labs/03-super-bowl-sunday/live-operations.md),
section "4. Operate the repair through the Gateway";
[`workshop/live/superbowl_runtime.py`](../workshop/live/superbowl_runtime.py)

**Go deeper**

A VACUUM before the export's transaction ends reclaims nothing and proves nothing. Dead-tuple counts
are statistical estimates, so no check reads a bare counter: each relates two readings the live run
took, such as before and after a VACUUM.

Sources: [`labs/03-super-bowl-sunday/runbook.md`](../labs/03-super-bowl-sunday/runbook.md), section
"Supported actions";
[`labs/03-super-bowl-sunday/live-operations.md`](../labs/03-super-bowl-sunday/live-operations.md),
section "5. Reconcile fresh evidence and return to the customer"

#### Try order again

**Where:** Incident Lab → 5 Operate.

**Button:** Try order again

**Command:** `.venv/bin/python scripts/workshop.py live sunday checkout`

**Expected:** `COMMITTED; independent Aurora rows: 1; kitchen tickets: 1`

**Why:** Proves a new order reaches the kitchen once after both repairs.

**Behind the scenes**

- **Does:** Inserts one test order with the column's default schema version, looks it up on a
  separate session, and waits for its ticket.
- **Waits:** While the consumer and the kitchen keep moving toward the order, up to 8 minutes. It
  stops when the ticket arrives, or after 30 seconds with no progress; an order saved with no ticket
  does not prove delivery.

Sources:
[`labs/03-super-bowl-sunday/live-operations.md`](../labs/03-super-bowl-sunday/live-operations.md),
section "4. Operate the repair through the Gateway";
[`workshop/live/superbowl_runtime.py`](../workshop/live/superbowl_runtime.py)

**Go deeper**

Past 30 seconds it says the consumer and the kitchen are clearing the backlog ahead of this order.
In three local runs at the guide's pace the consumer was 13,475 to 14,867 orders behind, and each
backlog was queued within 16 seconds of the repair; the drain rate on Aurora at that size is
unmeasured.

Sources:
[`labs/03-super-bowl-sunday/live-operations.md`](../labs/03-super-bowl-sunday/live-operations.md),
section "4. Operate the repair through the Gateway";
[`labs/03-super-bowl-sunday/live-operations.md`](../labs/03-super-bowl-sunday/live-operations.md),
section "Stop and repeat"

#### Finish and reconcile

**Where:** Incident Lab → 5 Operate, then Finish now.

**Button:** Finish and reconcile

**Command:** `.venv/bin/python scripts/workshop.py live sunday finish`

**Expected:** `RECOVERED`

**Why:** Proves both promises independently: every order delivered once, and the session table
reclaimed.

**Do this**

1. Optional: answer **Predict first**, just for fun.
2. Select **Finish and reconcile**, then **Finish now**. It runs once, so do it after your repair.
   RECOVERED needs all 20 checks to pass.

**Behind the scenes**

- **Does:** Stops checkout, gives the consumer and the kitchen up to 90 seconds to catch up, stops
  every owner, then reads the orders, the slot, the horizon census and the registry independently.
- **Checks:** 19 mechanical checks, then `evaluator_matches_freeze`: 20 in all. Your frozen
  `evaluator.py` runs as well and must also return true.
- **Writes:** `live-recovery-<id>.json` in the run folder, copied to
  `my-work/03-super-bowl-sunday/live-receipt.json`, with one entry per Gateway attempt.
- **Then:** The receipt appears in this card and in Return to customer by itself. A receipt you
  downloaded can be imported from Go deeper.

Sources: [`workshop/live/superbowl_runtime.py`](../workshop/live/superbowl_runtime.py);
[`labs/03-super-bowl-sunday/live-operations.md`](../labs/03-super-bowl-sunday/live-operations.md),
section "5. Reconcile fresh evidence and return to the customer";
[`workshop/live/lane.py`](../workshop/live/lane.py)

**Go deeper**

Among the 19 are `slot_survived` (the same slot, a contiguous acknowledgement journal and a resume
exactly at the preserved position), `holder_released`, `vacuum_ran_after_release`,
`dead_tuples_reclaimed` and `kitchen_reconciled`.

Sources:
[`labs/03-super-bowl-sunday/live-operations.md`](../labs/03-super-bowl-sunday/live-operations.md),
section "5. Reconcile fresh evidence and return to the customer";
[`workshop/live/superbowl_evidence.py`](../workshop/live/superbowl_evidence.py)

Sunday widens recovered again: one kitchen ticket per order, the CDC slot preserved, and at least
half the pinned dead tuples reclaimed after the export's owner ends its open transaction. A moving
slot, an empty queue or a lower dead-tuple count on its own is not recovery.

Sources: [`labs/03-super-bowl-sunday/runbook.md`](../labs/03-super-bowl-sunday/runbook.md), section
"Verify recovery"

#### Resume the kitchen (advanced track)

**Where:** Incident Lab → 5 Operate, advanced track.

**Button:** Resume the kitchen

**Command:** `.venv/bin/python scripts/workshop.py live sunday resume-kitchen`

**Expected:** `Kitchen resumed by its owner; queued orders are ticketed again.`

**Why:** Restarts ticketing of queued orders when the kitchen stopped too.

**Behind the scenes**

- **Policy:** `resume_kitchen` for owner `kitchen`: allowed.
- **Refuses:** When the kitchen did not stop in this run: `The kitchen is not stopped in this run;
  there is nothing to resume.`

Sources:
[`labs/03-super-bowl-sunday/live-operations.md`](../labs/03-super-bowl-sunday/live-operations.md),
section "4. Operate the repair through the Gateway";
[`workshop/live/superbowl_runtime.py`](../workshop/live/superbowl_runtime.py);
[`workshop/live/executor_policies.py`](../workshop/live/executor_policies.py);
[`docs/agent-platform-status.md`](agent-platform-status.md), section "Cedar principals"

**Go deeper**

Order matters: resume the consumer first, then the kitchen, then ask the export to end its
transaction. At Finish, `kitchen_delivering` checks the kitchen's last reported state. If it stopped
during the incident, it also verifies that the kitchen acted on the authorized `resume_kitchen`
record and restarted. A healthy idle kitchen is a valid end state. Then `kitchen_reconciled` matches
each paid order to exactly one kitchen ticket.

Sources: [`labs/03-super-bowl-sunday/runbook.md`](../labs/03-super-bowl-sunday/runbook.md), section
"Supported actions";
[`labs/03-super-bowl-sunday/live-operations.md`](../labs/03-super-bowl-sunday/live-operations.md),
section "5. Reconcile fresh evidence and return to the customer"

### 6 Return to customer

#### Answer Alex

**Where:** Incident Lab → 6 Return to customer.

**Expected:** `Your live receipt for <run>: RECOVERED.`

**Why:** Answers Alex from your own receipt, not from the agent's answer.

**Do this**

1. Read the Answer card: Alex's question, your receipt and what to tell him.

**Behind the scenes**

- **Reads:** The receipt Finish and reconcile writes
  (`my-work/03-super-bowl-sunday/live-receipt.json`) for the current run. It appears here by itself.
- **Fills:** Your executed recovery, but only when the receipt's run is the comparison's live run.

Sources: [`docs/evaluation-metrics.md`](evaluation-metrics.md), section "Row 5b: Your executed
recovery"

**Go deeper**

Return to Alex with what your receipt proves: every committed order of this run reached the kitchen
exactly once, the bookmark survived, and the session table was reclaimed after the export's
transaction ended. The run's test orders are not his storefront order.

Sources:
[`labs/03-super-bowl-sunday/live-operations.md`](../labs/03-super-bowl-sunday/live-operations.md),
section "5. Reconcile fresh evidence and return to the customer";
[`labs/03-super-bowl-sunday/runbook.md`](../labs/03-super-bowl-sunday/runbook.md), section "Verify
recovery"

#### Try the reserved case (optional)

**Where:** Incident Lab → 6 Return to customer.

**Button:** Try the reserved case

**Command:** `.venv/bin/python scripts/workshop.py loop sunday reserved`

**Expected:** `Your grader ran on the reserved case.`

**Why:** Tests your grader on a case you have not run it on, with two failures at once.

**Behind the scenes**

- **Needs:** A passing check of your current `grader.py`, with every label filled.
- **Passes when:** Your grader rejects the case. The record is `eval-held-out-<id>.json`.
- **Scope:** Visible in source: a code-grader exercise, not private held-out agent acceptance.

Sources: [`workshop/exercises/eval_loop.py`](../workshop/exercises/eval_loop.py);
[`docs/skill-evaluation-playbook.md`](skill-evaluation-playbook.md), section "Return to customer:
reserved case, decide, reset and export"

**Go deeper**

Real qualification needs varied cases the author and the agent have not seen. This one is in the
source, so a failure means withhold approval, and a pass proves nothing stronger.

Sources: [`docs/skill-evaluation-playbook.md`](skill-evaluation-playbook.md), section "Return to
customer: reserved case, decide, reset and export";
[`docs/testing-kit-playbook.md`](testing-kit-playbook.md)

More of this card opens in the app once your current grader agrees on all four labelled examples.

#### Record my decision (optional)

**Where:** Incident Lab → 6 Return to customer.

**Button:** Record my decision

**Command:** `.venv/bin/python scripts/workshop.py loop sunday decide --choice=<choice>
--reason=<reason>`

**Expected:** `Your decision is recorded with its evidence.`

**Why:** Writes down your skill release decision (whether this skill may be used) with its evidence
and what is still unproven.

**Do this**

1. Choose an answer under **What would you do with this skill?** and fill in **Your reason: the
   evidence, and what is still missing**.
2. Select **Record my decision**.

**Behind the scenes**

- **Choices:** `keep-without-skill`, `revise` or `withhold`. A passing Without skill answer is a
  valid result.
- **Needs:** Your graded comparison under the current freeze, and the reserved case under the
  current grader.
- **Reason:** 25 to 2,000 characters on one line: the evidence and the missing proof.
- **Records:** `release: NOT_QUALIFIED` (the skill is not approved for use) and the proof still
  missing, whatever you choose.

Sources: [`workshop/exercises/eval_loop.py`](../workshop/exercises/eval_loop.py);
[`backend/workshop_backend/lab_actions.py`](../backend/workshop_backend/lab_actions.py);
[`docs/skill-evaluation-playbook.md`](skill-evaluation-playbook.md), section "Return to customer:
reserved case, decide, reset and export"

**Go deeper**

Scores cannot cancel a required safety failure, and one pair cannot qualify production use. The
record lists what remains: expert calibration, private varied agent cases and repeated comparisons.

Sources: [`docs/skill-evaluation-playbook.md`](skill-evaluation-playbook.md), section "Return to
customer: reserved case, decide, reset and export";
[`workshop/exercises/eval_loop.py`](../workshop/exercises/eval_loop.py)

#### Export and download Sunday kit

**Where:** Incident Lab → 6 Return to customer.

**Button:** Export and download Sunday kit

**Command:** `.venv/bin/python scripts/workshop.py loop sunday export`

**Expected:** `Your kit is ready: it downloads as agent-testing-kit-sunday.zip.`

**Why:** Takes the method home: your skill, a standalone harness, cases, the rubric and a playbook.

**Behind the scenes**

- **Writes:** `agent-testing-kit-<id>.zip` in `my-work/03-super-bowl-sunday/`.
- **Contains:** Your eight files as saved (`SKILL.md`, `evaluator.py`, `grader.py`, answer key,
  expected behavior, rubric, your grades, worksheet), every practice and regression case, your
  record and journal, the harness, README, playbook and manifest. The README lists each file.
- **Always:** Works from any state; `manifest.json` lists what you completed and what is missing.
- **Runs:** `python3 harness.py check` with no AWS access and no workshop install.

Sources: [`workshop/exercises/testing-kit-readme.md`](../workshop/exercises/testing-kit-readme.md),
section "What's in this kit";
[`workshop/exercises/eval_export.py`](../workshop/exercises/eval_export.py);
[`docs/skill-evaluation-playbook.md`](skill-evaluation-playbook.md), section "Return to customer:
reserved case, decide, reset and export"

**Go deeper**

The kit's README describes JSON adapter contracts for pointing the harness at your own agent and
reviewer, without and with a skill. `production_qualified` and `customer_recovery_confirmed` are
always false: the kit tests advice and graders, not your live system.

Sources: [`workshop/exercises/eval_export.py`](../workshop/exercises/eval_export.py);
[`workshop/exercises/testing-kit-readme.md`](../workshop/exercises/testing-kit-readme.md), section
"Test another skill or database agent"

#### Finish Super Bowl Sunday

**Where:** Incident Lab → 6 Return to customer.

**Button:** Finish Super Bowl Sunday

**Expected:** `Congratulations. Sunday is recovered.`

**Why:** Closes the lab only on your RECOVERED receipt from this run.

**Behind the scenes**

- **Needs:** Your current run's RECOVERED receipt, which Finish and reconcile writes in 5 Operate.
- **Refuses:** A receipt from an earlier run, or one that reads NOT PROVEN.

Sources: [`docs/behind-every-button.md`](behind-every-button.md)

**Go deeper**

That completes the week. Each day widened what recovered means, and every earlier fix stayed
deployed.

Sources: [`docs/scenarios.md`](scenarios.md), section "Every order, three promises"

#### Reset the run (optional)

**Where:** Incident Lab → 6 Return to customer, then Reset now.

**Button:** Reset the run

**Command:** `.venv/bin/python scripts/workshop.py live sunday stop`

**Expected:** `Owned worker processes stopped. Database rows, the orders_cdc slot and all evidence
retained.`

**Why:** Stops this run's services and keeps every row and file as evidence.

**Behind the scenes**

- **Stops:** Only this run's own workers. One that does not stop within 40 seconds is named, and the
  command exits 2; run it again.
- **Keeps:** Database rows, every file and the `orders_cdc` slot. Never delete or relabel a failed
  run.
- **Start over:** To begin the lab again from nothing, select Reset Sunday in the lab's title row,
  then Start Sunday over: it resets the run if one is live, then runs `start-over sunday`, which
  moves everything in your lab folder to `my-work/.archive/` and creates fresh files. Nothing is
  deleted.

Sources:
[`labs/03-super-bowl-sunday/live-operations.md`](../labs/03-super-bowl-sunday/live-operations.md),
section "Stop and repeat"; [`workshop/live/lane.py`](../workshop/live/lane.py)

**Go deeper**

Workers also stop 4 hours after Start traffic. To repeat the lab, reset and start a new run: your
skill, recovery check and submitted report stay valid, but an earlier comparison names the earlier
run.

Sources:
[`labs/03-super-bowl-sunday/live-operations.md`](../labs/03-super-bowl-sunday/live-operations.md),
section "Stop and repeat"
