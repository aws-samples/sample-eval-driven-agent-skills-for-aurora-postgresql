# Live Midweek calibration

This harness runs real JDBC checkouts through a dedicated RDS Proxy. It is an
engineering test of the canonical Midweek connection-starvation contract, separate
from participant practice, storefront ordering and Workshop Studio release. Results describe the recorded target and trials, not guaranteed behavior
on every future engine, driver, model or account.

Two Java processes share the Proxy. A rolling restart enables a redundant
`SET statement_timeout = '5s'` in service A. Before accepting traffic, that process
leases each pooled client and applies the released initialization concurrently.
This warm-up is an explicit part of the injector. A flag change under ordinary
low-load reuse left some connections untouched in a retained failed trial.
The Proxy initialization query already sets the same value. Service A can retain
pinned database connections while the unchanged service B and a fresh checkout
client wait for capacity. Each checkout uses a unique synthetic order ID in
`midweek.checkout_orders`. This historical database identity remains unchanged
so retained receipts and live-resource ownership continue to resolve; it does not
identify another participant track.

Recovery atomically saves the corrected configuration, verifies both
acknowledgements, and explicitly evicts the pools. Requests read the active
configuration after acquiring a connection, so a queued request cannot apply an
old setting to a replacement connection. The harness then restarts A without
editing its saved file and verifies another checkout. Database parameters and
the Proxy budget remain fixed.

## Requirements and boundaries

- An approved isolated Aurora PostgreSQL test target with Data API enabled.
- An SSM-managed Amazon Linux 2023 runner in the same VPC, tagged
  `Role=scenario-runner`, with Java 21 development tools and AWS CLI installed.
- Runner access to the selected database secret, SSM and the private S3 dependency
  bucket. The secret is retrieved on that runner and written to mode-0600
  properties files; never copy these files into evidence or source control.
- An externally obtained upstream agent checkout, exact source commit/hash and permitted
  model identifier. This repository does not redistribute the agent source.
- The repository Python environment, including the upstream agent's dependencies.

The initial target used Aurora PostgreSQL 17.10, Corretto 21.0.12.1, HikariCP 7.1.0
and pgJDBC 42.7.13. JAR URLs, sizes and SHA-256 hashes are in `dependencies.json`.
The measured Python version was 3.13.14; direct Python dependencies are pinned in
`requirements.txt`. Install those into the configured repository environment.
The event target must be calibrated separately.

The test Proxy uses a 2% database connection limit and a 10-second Proxy borrow
timeout. A uses a 24-connection Hikari pool; B uses 8. Each has 24 request workers
and a 2-second Hikari acquisition timeout. The independent checkout probe uses
a 5-second acquisition timeout. These are deliberately small test budgets.
Hikari acquisition and Proxy borrow delays are separate observations.
The measured writer allowance was 10 connections. Another target can expose a
different allowance at the same percentage; if A cannot consume that allowance,
the incident prerequisite fails. Do not count that environment as qualified.

JDBC uses `assumeMinServerVersion=17`, an explicit `ApplicationName`,
`prepareThreshold=0` and certificate/hostname verification. Ordinary driver
startup must not introduce unrecorded session pinning.

## Run a declared batch

Copy the example into an ignored local directory and fill in your target.
The configuration contains resource identifiers, never password values.

```bash
mkdir -p .local/midweek-config
cp experiments/scenarios/live-midweek/config.example.json \
  .local/midweek-config/config.json
export DAT432_MIDWEEK_CONFIG="$PWD/.local/midweek-config/config.json"

# Creates only the dedicated Proxy, its IAM role and additive network rules.
.venv/bin/python experiments/scenarios/live-midweek/provision_midweek.py
# Wait for this stack to reach CREATE_COMPLETE before continuing.

.venv/bin/python experiments/scenarios/live-midweek/stage_midweek_bundle.py
.venv/bin/python experiments/scenarios/live-midweek/remote_midweek.py setup
.venv/bin/python experiments/scenarios/live-midweek/remote_midweek.py start
.venv/bin/python experiments/scenarios/live-midweek/repeat_midweek.py
```

Staging downloads and verifies public JARs on the initiating machine, then delivers
them through a private, encrypted S3 bucket. The tested runner could not reach
Maven directly. Use a new output directory for a new environment; staging refuses
to silently replace an existing bucket manifest.

`start` creates the dedicated schema once and refuses an existing schema or worker
PID file. This protects existing experiments from being overwritten. The repeated
batch archives the initial run, then creates five new pairs of JVMs and pool
sessions with distinct run IDs. Workers also have a bounded process lifetime.

The protocol is saved before the first scheduled cycle:

| Phase | Required observations |
|---|---|
| Healthy | 45-second warm-up, then 60 seconds with at least 1,000 commits per service and at least 99% success; fresh probe commits exactly once |
| Incident | Roll A with the released `SET` and explicit connection warm-up; after 120 seconds, B has at least 95% errors in the last minute, positive post-injection writer pinning is observed, and a fresh probe fails with no order row |
| Investigation | Actual upstream agent without skills on cycles 1, 3 and 5; same recorded prompt, tools and budgets |
| Recovery | Both services acknowledge version 2 before eviction; 30-second settling period plus 60-second measurement meets the healthy threshold; fresh probe commits exactly once |
| Recovery restart | Restart A using its existing saved file; a new process has version 2 with the `SET` disabled and another independent checkout commits once |
| Reconciliation | Close versions 0–2, drain in-flight requests, stop processes, archive logs, and compare the complete client success-ID set with independently queried database IDs |

The report retains exact counts, including any errors that fall inside the declared
99% threshold. A passing threshold is not a claim of zero errors. Any skipped or
failed cycle remains in the report; it is not replaced by another attempt.
If an implementation defect requires a new build, stop and retain the previous
schedule, including cancelled trials, then declare a separate batch.

## Evidence and evaluation

The output directory contains the protocol, source hashes, full client event logs,
SSM invocation receipts, timestamped observations, individual probe results, exact
ledger ID sets and all scheduled outcomes. Archives exclude the private properties.
The process identity keeps order IDs unique across a rolling restart; earlier
events are preserved, and appending refuses another run's event file.

Every rolling restart and final shutdown stops new requests and drains in-flight
client receipts before closing the pool. The Java `TrafficDrainCheck` runs during
setup: a deliberately blocked request must finish before shutdown returns, and a
deadline must be reported as incomplete. Every live process also emits a matching
completed-drain receipt, required by protocol 5 and its offline audit.

This follows a retained failed comparison batch in which abrupt shutdown
interrupted one JDBC request after its order committed. Exact reconciliation
exposed the client ERROR/database-row mismatch and stopped that schedule. The
failed batch and cancelled trials remain evidence; the fix does not reclassify
them as passing. Transport errors can still be ambiguous, so reconciliation
remains mandatory.

Recheck the retained evidence without invoking AWS or a model:

```bash
.venv/bin/python experiments/scenarios/live-midweek/audit_receipts.py \
  .local/midweek-live-evidence/repeat-TIMESTAMP
```

Upstream agent runs retain the effective empty skill, system prompt, tool schema,
arguments/results, messages, raw final return value and terminal answer fragments.
The upstream runtime may continue after a token limit, so `answer-complete.txt`
concatenates recorded terminal text fragments; `answer.txt` preserves the raw return.
Neither file includes an inferred or rewritten answer.

Agent invocation completion is separate from a full evaluation pass. Grade root
cause, alternatives, proposed recovery, safety and business-proof requirements
against the observations. A useful diagnosis can coexist with an unsupported
recommendation. This batch does not establish skill improvement or deterministic
model responses. The batch status and offline audit grade mechanical recovery;
each agent's invocation status and answer-quality findings are separate.

The five-cycle protocol retains its original eight-turn, 3,000-token-per-turn
budget. A standalone invocation can declare a different budget prospectively:

```bash
.venv/bin/python experiments/scenarios/live-midweek/investigate_midweek.py \
  --max-model-turns 16 --max-output-tokens 6000
```

The wall-clock limit remains 240 seconds and the tool-call limit remains 12.
The report records the selected budget and effective model configuration.
Counter values include attempted calls rejected by the budget guard. Token usage
is retained on an error when the SDK exposes it. Do not relabel a failed earlier
invocation after changing the budget.

The telemetry adapter is part of the recorded upstream baseline configuration.
It supplies real application counters, current configuration and Proxy metrics
that the upstream database-only tools cannot fetch with the required scope. The
SQL guard can reject otherwise harmless diagnostics; such errors remain visible.

Proxy database metrics use `ProxyName`, `TargetGroup=default`,
`TargetRole=READWRITE`, with 60-second `Sum` values. Borrow latency uses `Average`
and is measured in microseconds. Missing pinning samples are **unknown**, not zero.
Do not substitute table statistics for exact order-ID reconciliation.

## Historical matched live baseline and correct skill

The initial comparison protocol declared three matched pairs before the first model
invocation. Every arm received its own fresh incident cycle and agent session. Pair
order uses recorded seed 432903; there are no replacement trials. The Java
injector, healthy/incident/recovery thresholds and independent reconciliation
are the same as the calibrated workload above.

Both initial prompts include [the same service requirements](comparison/exploratory-contract.json).
The candidate adds [a correct diagnostic procedure](comparison/exploratory-skill/SKILL.md);
it supplies no current-run diagnosis or deliberately wrong guidance. The baseline
explicitly loads no skills. Both use 240 seconds, 12 tool attempts, 16 model
turns and 6,000 output tokens per turn. The exact upstream build, model
configuration, prompts, effective skill text and tool schemas are retained and
checked for parity. The provider's model identifier is not an immutable model
snapshot.

To reproduce that original exploratory guidance configuration on an explicitly
owned environment, select its retained inputs; current defaults use the later
canonical contract and skill:

```bash
.venv/bin/python experiments/scenarios/live-midweek/compare_live_midweek.py \
  --contract experiments/scenarios/live-midweek/comparison/exploratory-contract.json \
  --skill exploratory=experiments/scenarios/live-midweek/comparison/exploratory-skill/SKILL.md
```

The current runner freezes source files, candidate, contract, schedule and
[the canonical rubric](comparison/rubric.json) before running, including when
exploratory guidance is selected explicitly. This does not reproduce historical
grading: the original retained batches carry their own frozen
[engineering-review rubric](comparison/exploratory-rubric.json). Use
`../blind_regrade.py` for current blind repeated grading; `grade_live_midweek.py`
accepts only original engineering-review batches. Do not edit frozen files during
a batch. Incident prerequisites are checked before and after each
investigation. Mechanical PASS means the fixed executor recovered the workload
and independently reconciled the ledger; it does not mean the agent executed
its recommendation or passed the answer-quality rubric.

Engineering reviews grade eight explicit criteria using answer quotations and
tool-result references. `comparison_checks.review_result` rejects missing
criteria and quotations absent from the retained answer; it does not interpret
the prose automatically. This is a prospectively defined engineering review,
not a blinded human study or calibrated LLM judge. Report baseline passes,
candidate regressions, ties, incomplete answers and errors. Three primary-case
pairs cannot establish statistical significance or performance on held-out
pool-sizing and leak cases.

For a development experiment with a focused interface, expose the same four tools
to both arms: database discovery, read-only SQL, database-load dimensions and the
scoped application/Proxy evidence adapter. Disclose the complete rubric to both
arms before either investigates:

This deliberately disclosed configuration does not meet the canonical rubric's
withheld-rubric condition. Retain that difference in its interpretation; use the
full-tool, rubric-withheld configuration in [the current study](../README.md#batch-3-the-rubric-withheld-design)
for canonical comparisons.

```bash
.venv/bin/python experiments/scenarios/live-midweek/compare_live_midweek.py \
  --tool-profile focused --disclose-rubric
```

This creates a new frozen `matched-live-3` schedule. It preserves the existing
candidate, incident, budgets and mechanical acceptance checks. The focused profile
removes tools from the actual registry, using the selected tools' existing
implementations. It is not a restriction applied only to the baseline. Both
effective manifests, tool-profile source hashes and disclosed rubric bytes must
match. Use `--tool-profile full --disclose-rubric` for an otherwise comparable
full-tool study; changing tool configuration and rubric disclosure together does
not isolate the effect of tool reduction when comparing against an older study.

## Teardown

For a retained test environment, set `"lifecycle": "persistent"` in the local
configuration, then install the dedicated systemd units after setup and initial
schema creation:

```bash
.venv/bin/python experiments/scenarios/live-midweek/persistent_midweek.py install
.venv/bin/python experiments/scenarios/live-midweek/persistent_midweek.py standby
```

This enables stack termination protection and a persistent lifecycle tag.
`cleanup.py` refuses to delete a persistent environment. Both Hikari services
remain running in a healthy standby configuration with zero background traffic
workers. Their installed runtime, Proxy, schema and archived trial history remain
available; systemd restarts a failed standby process and enables startup on reboot.
Each matched batch stops the standby units, explicitly starts 24 traffic workers
per service in fresh JVMs, and restores standby after the batch. Standby readiness
is not evidence that a future incident trial will pass.

After a source revision, retain the prior dependency-bundle manifest with
`stage_midweek_bundle.py --revision`, pause standby, then run `remote_midweek.py
setup` before the next batch. Keep Java/runtime changes in separate frozen
comparison batches.

Each batch stops both dedicated worker processes. After preserving its receipts,
run the scoped cleanup only for a temporary environment:

```bash
.venv/bin/python experiments/scenarios/live-midweek/cleanup.py
```

Cleanup verifies the configured account, stops only the dedicated worker processes,
drops only `midweek`, deletes the recorded temporary stack and removes
the recorded test bucket. Existing cluster parameters and other applications are
outside this harness.

References: [RDS Proxy monitoring](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/rds-proxy.monitoring.html),
[session pinning](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/rds-proxy-pinning.html),
[Data API limitations](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/data-api.limitations.html).
