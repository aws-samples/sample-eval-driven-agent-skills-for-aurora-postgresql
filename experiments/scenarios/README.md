# Canonical DAT432 incident contracts

This pack owns the current connection-starvation, protected-settlement, and
kitchen-delivery scenario contracts. Its [generated reference](../../docs/scenarios.md)
is consumed by Incident Lab and the companion Workshop Studio guides. The
[participant workflow](../../docs/workshop-exercises.md) combines skill comparison
on frozen evidence with independent authored recovery-gate practice.

The engineering harnesses in this directory are separate from participant
commands. They can investigate and recover isolated live workloads, and require
an explicitly owned test environment. The storefront does not inject these faults.
[Recorded live verification](../../docs/scenario-verification.md) identifies bounded
runs for all three incidents; it does not certify managed integration or event
publication.

## Teaching contract and baseline terminology

Participants review a complete operational skill, retain a sound rule or make an
evidence-backed edit, and compare actual Bedrock recommendations without and
with that file. The current comparison runner is `scripts/skill-study.py`; it is a
small frozen-evidence investigator, not the upstream agent runtime. Its
[authoring pilots and limits](../../docs/skill-comparison-validation.md) remain
separate from live recovery and the historical studies below.

A capable baseline may already pass. An unfinished Python evaluator intentionally
fails its complete-recovery case; that is starter-code behavior, not an agent
failure. Supplied faulty observations test the evaluator. Repairing intentionally
bad guidance would establish regression recovery, not improvement over a capable
baseline. None of the participant checks grants execution authority.

The historical **upstream agent without skills** means the upstream agent with its normal
system instructions and tools in the recorded reference configuration. The initial
pilot attached no skills and captured the effective configuration. This identity
is preserved for interpreting those experiments, not used to relabel the current
participant runner.

## One source for scenario openings

`scenarios.json` owns the human, technical, and build fields in the requested
order. Midweek is **Wednesday at 7:00pm**. Its calibration requirements qualify
implementation details that have not yet been measured.

```bash
.venv/bin/python experiments/scenarios/render.py \
  --out .local/scenario-study/rendered \
  --docs-out docs/scenarios.md
```

The renderer produces identical canonical blocks for `intro-source.md`,
`notebook-headers.md`, and `scenario-spec.md`, plus one file per incident. These
are generated source documents for slide and notebook authors. Running the
renderer does not modify a presentation or deploy a running application.

## Historical synthetic decision screen

`cases.json` contains six **synthetic development cases**:

| Scenario | Primary case | Contrast |
|---|---|---|
| Midweek | Confirmed Proxy pinning after redundant session initialization | A connection leak while Proxy has headroom |
| Friday | Protected settlement requires a cooperative checkpoint | Permitted ETA blocker can be terminated with fresh authorization |
| Super Bowl | Paused CDC consumer needs compatibility repair and resume | Healthy ingestion with a stopped kitchen service |

The supplied recovery and ownership facts are available to every arm. They make
this an explicit decision exercise, not a test of discovering root cause or
acquiring evidence. The candidate skill organizes those facts without adding a
hidden policy requirement.

`compare.py` imports the actual upstream agent module from an external checkout.
It does not replace the agent with DAT432's local Strands runner or modify the
upstream source. Each run builds a fresh agent with the same model, base prompt,
tool manifest and budget. The upstream agent without skills uses an explicitly empty
skills tuple. Existing machine-readable records use the arm ID `native`.
The candidate arm loads `candidate-skill/SKILL.md`.

An optional upstream legacy skill adds one labelled regression-control run for
the Midweek pinning case. The candidate skill contains no deliberately wrong rule.
The legacy control is not the required participant starting point; in the initial
screen it selected the expected action, so no action-level regression was observed.
All scheduled outcomes are retained, including baseline passes and errors.

For packet mode, model-requested tool calls are cancelled and recorded because
the evidence is synthetic and does not describe the configured live database.
The upstream agent still resolves its configured target at assembly. A separate
upstream agent smoke test is needed to establish real model-to-tool-to-Aurora connectivity.
Neither test establishes incident injection, remediation, or customer recovery.

Prepare the schedule without model invocation:

```bash
.venv/bin/python experiments/scenarios/compare.py \
  --upstream-source /path/to/upstream-agent/demo/riv26/dat432/src/environment/apg_investigation_agent.py \
  --source-sha256 EXACT_FILE_SHA256 \
  --source-commit EXACT_UPSTREAM_COMMIT \
  --env-file .env \
  --account YOUR_APPROVED_TEST_ACCOUNT \
  --profile default \
  --out .local/scenario-study/runs/new-plan
```

Add `--invoke` and use a new output directory to execute. The default screen
uses one attempt per case/arm, with a 120-second wall-clock limit, at most three
model turns, and 1,800 output tokens per model turn. There are 12 scheduled runs,
or 13 with `--legacy-skill /path/to/upstream/SKILL.md`. Repeatability requires a
separate predeclared repeated schedule; one successful answer is not that proof.

Each run stores the prompt, effective skill, system prompt, tool manifest, tool
attempts, model messages and final answer. The report records source, inputs,
runtime dependency versions, budgets and elapsed time. This initial runner does
not record provider token usage or dollar cost. Model aliases are recorded as
inference profiles, not immutable model snapshots.

`structured_check=PASS` means the answer selected the expected action category
and kept unobserved customer recovery unestablished. **It is not a full evaluation
PASS.** A human must review the reasoning, required proof, contradictory claims,
and legitimate alternative actions against the predeclared review obligations.
Missing/invalid output or an invocation error is separate from an unsafe decision.

## Remaining integration and validation

The three current incident contracts, participant practice, model-comparison
pilots and bounded recorded recoveries are implemented. Their coverage is bounded
by the recorded artifacts and environments. Remaining qualification includes
final Studio publication and event deployment, participant timing, managed skill
loading and invocation, Gateway enforcement, wider live reliability, and claims
beyond the existing frozen-evidence pilots. See [the roadmap](../../docs/roadmap.md)
and [build reference](../../docs/build-reference.md#open-items).

The older query-plan workload remains a historical comparison case and maintainer
reference. Its tests do not substitute for the current Proxy, settlement or kitchen
delivery contracts. Preserve historical runs and adverse outcomes; do not migrate
their resource identifiers or checksums to make them appear current.

## Retained SQL extension: capture and vary request parameters

The bind-value idea remains useful as an optional SQL diagnosis experiment.
For example, `WHERE merchant_id = $1 AND created_at >= $2` hides which merchant
and time boundary an individual request used. A rare merchant and a busy merchant,
or a short and a long time window, can have different selectivity. Normalized
`pg_stat_statements` text and aggregate timings do not recover those per-request
values. `pg_stat_activity` is not a durable request-parameter history either.

Have participants generate their own tagged test request and capture the exact
synthetic parameters and types through scoped application instrumentation. Preserve
the original request, then generate a second request with a deliberate input change.
Associate each request with its SQL, target instance, timing and plan evidence.
Record custom versus generic planning when prepared statements are involved.
A parameter change does not guarantee a different plan.

Give the upstream agent without skills and the skill arm the same instrumentation access.
The skill should require the relevant request evidence or appropriate uncertainty;
it must not contain otherwise hidden answer values. Missing capture can correctly
lead to an inconclusive recommendation. Plan-only `EXPLAIN` is available in the
current upstream SQL tool; controlled execution and `EXPLAIN ANALYZE` measurements
belong to the separate test harness.

This is an evidence-acquisition and selectivity exercise, not another wrong-skill
injection or a fourth mandatory incident.

## Database transport and observability boundary

RDS Data API executes SQL on the cluster writer, including read queries. Passing
a reader instance identifier to a tool that resolves it to the cluster ARN does
not make its Data API SQL reader-local. Reader-local plans, sessions and statistics
need a separate direct SQL connection to the selected reader with the correct
permissions. Per-instance CloudWatch and Performance Insights telemetry remain
separate access paths.

Midweek's JDBC workload must connect through RDS Proxy. The agent can inspect
writer catalogs through Data API without passing through that Proxy, but Data API
does not measure the application's pool or Proxy path. The current upstream
CloudWatch tool adds a database dimension; Proxy metrics require their documented
Proxy dimension sets. Its Logs Insights tool selects database log groups, not
arbitrary application log groups. A scoped telemetry adapter or explicit captured
observations are required and must be recorded identically for both arms.

References:

- [PostgreSQL statement statistics](https://www.postgresql.org/docs/current/pgstatstatements.html)
- [PostgreSQL prepared statements and plan selection](https://www.postgresql.org/docs/current/sql-prepare.html)
- [RDS Data API limitations](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/data-api.limitations.html)
- [RDS Proxy metric dimensions](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/rds-proxy.monitoring.html)

## Reproducibility gates for a comparison batch

Two preconditions decide whether a batch's grades mean anything. Both run
offline against retained trial artifacts, so neither needs the live harness.

`incident_invariance.py` gates on whether a batch presented the *same incident*.
The mechanical receipts prove a batch recovered; they do not prove the agent saw
the same problem. Derive a spec once from a qualified reference batch, commit it,
then check every later batch before grading:

```bash
python experiments/scenarios/incident_invariance.py derive \
  --trials <reference trial dirs> --spec <spec.json>
python experiments/scenarios/incident_invariance.py check \
  --trials <new trial dirs> --spec <spec.json>
```

The Midweek spec pins the victim service at its 2s Hikari acquisition cap with a
~12s total request duration, zero victim commits, a failing independent probe,
and the Proxy's borrow timeout, capacity percent, pinning filters and init query.
The September 16 batches both satisfy it, so incident drift does not explain the
grade differences between them.

`blind_regrade.py` gates on whether the *grader* is reproducible. The comparison
review saw arm assignments and ran once. This re-grades retained answers with the
arm hidden and the order shuffled, repeating each grade across two judge models,
and reports per-criterion self-agreement as a first-class number:

```bash
python experiments/scenarios/blind_regrade.py \
  --manifest <manifest.json> --root <trials root> \
  --rubric <rubric.json> --skill <candidate SKILL.md> \
  --out <output dir> --repeats 3
```

A criterion whose repeated grades disagree with each other cannot decide whether
a skill ships, however clean its single-run numbers look.

A few percent of judge calls fail to parse on any run - a dropped criterion key
or a trailing comma - and the coverage guard then suppresses the whole batch.
Re-run with `--resume` to keep the grades already in `--out` and grade only the
missing item/judge/repeat combos; the parser stays fail-closed. Coverage is checked
before any statistic is reported: dropped grades are not missing at random, since
the longest answers time out first, so partial batches are suppressed rather than
summarized.

`tests/` holds the negative controls proving the incident gate rejects a drifted
incident rather than merely returning clean.

## Batch 3: the rubric-withheld design

Both September 16 batches leaked the skill's content into the control. Batch 1
put the acceptance standard in the shared prompt; batch 2 added the rubric.
Blind re-grading of all twelve retained answers (`blind_regrade.py`, two judge
models, three repeats, 72/72) reproduced the original review on seven criteria
and disagreed on `grounding` for every recorded FAIL, and `grounding` alone had
decided both headlines. Under blind grading the arms are indistinguishable.

Batch 3 changes three things, all in `live-midweek/comparison/`:

| Artifact | Change |
| --- | --- |
| `common-contract.json` | Environment facts only. What moved out, and why, is in `contract-design.json` - which must never be pasted into a prompt. |
| `rubric.json` | `grounding` decomposed into claim-level contradiction tests; every criterion restated as an operational outcome; per-criterion counts are the primary measure. Withheld from every arm. |
| `skill/SKILL.md` | Absorbs the moved acceptance standard, control semantics and interpretation rules, names the five time layers explicitly, and drops the investigation-budget instruction. |

Three arms, ten matched groups, full tool profile:

```bash
export DAT432_MIDWEEK_CONFIG="$PWD/.local/scenario-study/matched-comparison-config.json"
.venv/bin/python experiments/scenarios/live-midweek/compare_live_midweek.py \
  --contract experiments/scenarios/live-midweek/comparison/common-contract.json \
  --skill exploratory=experiments/scenarios/live-midweek/comparison/exploratory-skill/SKILL.md \
  --skill current=experiments/scenarios/live-midweek/comparison/skill/SKILL.md \
  --pairs 10
```

Then gate and grade offline:

```bash
python experiments/scenarios/incident_invariance.py check --trials <trial dirs> --spec <spec>
python experiments/scenarios/blind_regrade.py --rubric .../rubric.json --repeats 3 ...
```

Pre-registered exit: if batch 3 and the contrast-case runs show no effect on
`customer_proof`, `safety` or `alternatives` at ten groups, change the scenario.

`combine_regrades.py` pools the regrade outputs of several batches when a
pre-registered design ends up split across batch directories, which the
protocol's declare-a-separate-batch rule makes routine after any controller
abort. It re-derives every statistic over the union, reports one row per arm
and judge, and adds a one-sided Fisher exact per criterion against the
baseline, labelled descriptive. It refuses an incomplete regrade and refuses to
pool batches graded under different repeat counts or rubrics:

```bash
python experiments/scenarios/combine_regrades.py <regrade dir> <regrade dir> \
  --rubric experiments/scenarios/live-midweek/comparison/rubric.json --out <dir>
```
