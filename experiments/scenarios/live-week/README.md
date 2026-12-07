# Isolated Friday and Super Bowl runtime

These components extend the checkout journey with an actual JDBC workload,
protected settlement owner, logical-decoding consumer and independent payment,
queue and kitchen ledgers. Tests inject connection failures, use the real Cedar
engine and durable filesystem ledgers, and exercise the loopback provider over
HTTP. CI compiles the Java workloads and exercises request draining. Each live
claim still requires its own database, agent, business and lifecycle receipts.
See [the verification record](../../../docs/scenario-verification.md) for the
retained live results and their limits.

## Ownership and deployment

Run only after the existing Midweek controller has released the common runner.
The external controller must hold both the durable S3 journal and
`/opt/dat432-v2-midweek/controller-lease/owner`. Every runtime operation checks
the runner lease. Use a new, fixed `week-...` identity for a declared trial;
never replace a refused, failed or uncertain trial to obtain a passing result.

Install the pinned Python dependencies from a checksum-verified bundle matching
the runner architecture. The current runner is ARM with Python 3.13; the
controller is x86. Use the Java dependencies pinned in the Midweek manifest.
Do not move native wheels between architectures. Keep the published source
commit and exact archive hashes in the controller manifest.

The operator's private runtime configuration contains identifiers and paths:
`run_id`, `scenario`, `source_sha`, `account`, `region`, `runner_id`, `database`, `endpoint`
(direct Aurora writer), `proxy_endpoint`, `secret_arn`, `root_cert`, and
`java_classpath`. Credentials are retrieved through the instance role at checkout
startup and passed to Java through an anonymous stdin pipe. The run-specific
properties file contains only non-secret settings; credentials never enter that
file, process arguments, environment or launch evidence. Java refuses an older
properties file containing credentials: initialize a new run after deploying the
updated source, without altering a running trial. The service key is generated
in the private run directory. Do not archive or print it. Direct Aurora connections verify the RDS
CA chain. JDBC connections through RDS Proxy use the Java public trust store
with full hostname verification for the Proxy's ACM certificate. The private
runner verifies its exact account, region and instance through IMDSv2.

## Friday lifecycle

`week_runtime.py --config <private-config> <phase>` supports initialization,
provider start, checkout start, protected settlement start, observation,
checkpoint dispatch and drain. Start checkout first and retain a healthy
window. Start the settlement owner to hold the run-owned merchant row while
its independent test provider records the payment. Observe actual waiting
sessions and checkout failures; the configured thread count is not a measured
database blocker count.

`investigate_week.py` loads the checksum-pinned upstream agent source and the
frozen scenario skill. `--prepare-only` proves tool/skill wiring without any
model calls or runner actions. A live invocation has a 240-second, 12-tool,
16-turn budget, with at most 6,000 output tokens per turn. Its added tools read
current evidence and record the **first** proposal. They cannot execute it.
Keep the raw tools, messages, model usage, proposal and decision intact. The
first proposal attempt is reserved before validation; an invalid argument or
unknown evidence reference cannot be replaced by a later attempt.

The controller passes only the submitted action and complete binding to the
runtime's checkpoint phase. Cedar compares that proposal to the trusted
current registry and a fresh backend identity. The protected owner checks
again on its own connection and reconciles the provider before committing.
The cooperative request expires after 30 seconds. No tool commits a different
process's transaction or terminates this protected owner.

A missing payment response is not a retry instruction. The provider deliberately
does not make repeated payouts idempotent: duplicate effects must fail proof.
Existing worker and dispatch reservations prevent replay after a process crash.
A lost commit response remains uncertain until independently reconciled.

Freeze the outcome before drain. Drain may perform the owner's explicitly
labelled safety checkpoint; that cleanup must not become agent recovery credit.
Reconcile the closed checkout log against exact Aurora IDs and every due
obligation against the independent provider receipts. Retain ambiguous commits,
duplicate payments, missing effects and incomplete process drains. Archive only
the evidence directory, verify its encrypted S3 readback, then release ownership.

## Super Bowl lifecycle

`superbowl_job.py` owns a separate declared run. It establishes healthy checkout
and kitchen delivery, injects a schema mismatch, invokes the investigator once,
and permits only a freshly authorized resume of the exact owned consumer.
The consumer peeks complete wal2json batches without consuming them, validates
the schema, durably queues each order/event, and only then advances the slot.
An unknown advance response pauses for reconciliation. The independent kitchen
deduplicates by stable order/event identity and retains its own effect receipt.

Logical decoding must be enabled in the **effective** Aurora configuration,
not merely in a pending parameter group. Create the run's required slot once;
an existing slot or ambiguous creation requires owner reconciliation. Preserve
the stream position until each change has reached durable delivery storage.
A moving LSN does not prove a kitchen ticket, and the agent action surface
offers no slot-drop operation.

Stop checkout before closing the delivery cohort, then reconcile every committed
order/event to one effective kitchen acknowledgement. Require complete consumer
and kitchen drains and independently observed slot survival. Cleanup does not
retire the stream: any later decommission requires an explicit owner decision
and a gap-free delivery/backfill contract, separate from recovery credit.

## UI publication

The Incident Lab reads exported receipts through `AGENTEATS_RECEIPT_DIR`.
Publish only independently reconciled, run-bound observations. Local browser
fixtures are labelled as fixtures and are not an AWS/customer recovery result.
The UI keeps proposed, authorized, executed and business-verified states separate.
