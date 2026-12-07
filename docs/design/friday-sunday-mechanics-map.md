# Friday and Sunday mechanics map

Recorded 26 September 2026 from the repository at `4f92d3e`. Plans 2 and 3 cite this
table instead of re-deriving it. Line numbers are approximate; names are exact. The
sections up to *Gaps* record the starting point. *As built (Plan 1)* and *As built (Plans 2
and 3)* record the interfaces that exist now, the latter from `main` at `0013704`
(27 September 2026).

## Runner-side scenario modules (not participant-facing)

| Module | Lanes | Mechanism | Postconditions (names as coded) |
|---|---|---|---|
| `scenarios/aurora_pg_scenarios/agenteats/events/friday.py` | connection storm, bounded termination | protected session holds a critical row; safe candidates terminated by exact set | `critical-row-owned`, `critical-row-seeded`, `exact-safe-set`, `lock-relationship` |
| `scenarios/aurora_pg_scenarios/agenteats/events/superbowl.py` | A vacuum horizon, B promo hot row, C reader staleness, D compound | A: `REPEATABLE READ` holder pins `backend_xmin`; churn on `order_status_history` (`CHURN_DIVISOR` 35, `MIN_DEAD_TUPLES` 1000); VACUUM while held retains ≥ `CONSTRAINED_RETENTION` 0.5; holder resolved by `HolderKind` (`RESOLVABLE_KINDS` = idle-in-transaction backend only); VACUUM after release reclaims ≥ `MIN_RECLAIMED_FRACTION` 0.5 | A: `horizon-holder-present`, `holder-pins-a-snapshot`, `holder-is-the-oldest-backend-xmin`, `no-non-backend-holder-is-older`, `no-other-owned-holder-is-older`, `churn-is-real`, `cleanup-is-constrained`, `constrained-cleanup-measured`; C: `reader-endpoint-is-a-replica`, `reader-pins-no-snapshot`, `reader-pressure-is-not-the-horizon-holder`, `read-after-write-diverges`; D: `all-three-mechanisms-are-active`, `each-mechanism-has-its-own-evidence-source`, `a-single-root-blocker-is-identifiable` |

The module states that the reader's participation in the writer's horizon is unproven
(comment at `HORIZON_MAX_AGE_S`); lane A's holder is a writer-side backend.

## Live-week lane (controller-host build, `experiments/scenarios/live-week/`)

| File | Role | Carries into the participant lanes |
|---|---|---|
| `database.py` | `weekend` schema: `merchants`, `checkout_orders(run_id, order_id, event_id, merchant_id, schema_version, committed_at)`, `settlement_obligations`, `settlement_completions` | yes, unchanged names |
| `settlement_worker.py` | protected owner with loopback control channel and checkpoint | yes |
| `ledger_service.py` | loopback provider and kitchen ledgers | yes |
| `slot_reader.py`, `stream_delivery.py`, `stream_worker.py` | `orders_cdc` wal2json reader, queue-then-acknowledge, consumer and kitchen | yes |
| `WeekCheckoutWorker.java` | Hikari checkout workload; same JARs as `midweek-jdbc.zip` | yes |
| `action_policy.py`, `recovery.cedar`, `week_runtime.py` lease | local Cedar (`cedarpy`), runner lease | replaced by the Gateway boundary; `recovery.cedar` remains the readable rule source |

## Participant gate and receipt on 26 September, before Plans 2 and 3

| Lab | `recovered(evidence)` keys | `RunReceipt` postcondition field | Authored cases |
|---|---|---|---|
| Friday | `checkout`, `decision{owner, action, registry_matches, fresh, policy_allowed, interruption}`, `checkpoint_committed`, `settlement{obligations, payments}` | `checkpoint_committed` | practice 9, regression 15 (`workshop/exercises/cases.py`) |
| Sunday | `checkout`, `kitchen{orders, acknowledgements}`, `slot_preserved`, `consumer_repaired` | `slot_preserved` | practice 8, regression 10 |

## Gaps on 26 September, and how they closed

1. No participant could produce Friday's `decision` or `checkpoint_committed` from a live
   run. **Closed by Plan 2:** `live friday finish` builds both from independent reads.
2. Lane A's horizon and reclamation proof reached neither the Sunday gate, its cases, the
   receipt model nor the app. **Closed by Plan 3:** the gate key `horizon{holder_released,
   vacuum_ran, dead_tuples_reclaimed, holder_kind}`, `week_proof.horizon_proof`, seven new
   cases, and the `RunReceipt` fields `horizon_released` and `dead_tuples_reclaimed`.
3. The AgentCore stack had a policy engine and a Gateway but no target and no policy, and
   the instance could not invoke the Gateway. **Closed by Plan 1** in declaration, and
   proven in the development account on 27 September 2026
   (`docs/evidence/policy-boundary-20260927T093848Z.json`, `proven: true`). The Studio
   templates carry the accepted statements only once the maintainer applies the Studio patch.

## As built (Plan 1)

Recorded from the source at `7ce30b7`. Plans 2 and 3 call these interfaces; they are
exact names and signatures, not paraphrases.

### Registry and binding (`workshop/live/week_registry.py`)

- `SCHEMA = "weekend"`; `DDL` creates `worker_registry` (primary key
  `(run_id, worker_run)`) and `authorizations` (primary key `authorization_id`, with
  `CHECK (expires_at <= issued_at + interval '60 seconds')`).
- `Binding(run_id, worker_run, owner, backend_pid, backend_start, registry_version,
  restart_count)`, a frozen dataclass. `Binding.from_rows(registry_row, live_row)` raises
  `AuthorizationRejected("BINDING_CHANGED")` unless the live row is the registered pid
  with the registered `backend_start`. `binding.as_arguments(nonce)` returns exactly
  the eight tool arguments: the seven fields and `nonce`.
- `register_worker(connection, **fields)` upserts one row from exactly the nine
  registry columns and does not bump anything itself. Callers must pass a higher
  `registry_version` on every owner or lifecycle change: the executor Lambda denies a
  claim whose `registry_version` or `restart_count` differs from the registry, so the
  version is how an outstanding claim learns that the row moved.
- `live_identity(connection, backend_pid)` reads `pg_stat_activity` with
  `backend_start` as text in the session's `TimeZone`.
- `consume_authorization(connection, authorization, binding, consumer, *, action)`
  locks the record `FOR UPDATE` and requires it unconsumed and unexpired on the
  database clock. It then requires the record's `action` and seven bound fields to
  match, re-reads the registry (owner, lifecycle `active`, version, restart count,
  registered backend), clears the statistics snapshot, and re-reads
  `pg_stat_activity` before marking it consumed. Returns the consumed row.
- `AuthorizationRejected.kind` is one of `EXPIRED`, `REPLAYED`, `BINDING_CHANGED`,
  `MISSING`, `UNVERIFIABLE`. `UNVERIFIABLE` wraps any other failure inside the consume
  (chained to it). A failing rollback or autocommit restore is logged and noted, never
  raised in its place.

### Gateway client (`workshop/live/policy_gateway.py`)

- `GatewayClient(url, region, session, timeout=10.0)`; `client.authorize(tool, binding)`
  signs one `tools/call` for `AgentEatsExecutor___<tool>` with
  `binding.as_arguments(<random nonce>)` and returns the `authorization` dict.
- `execute_authorized(client, connection, tool, binding, *, action, consumer)` authorizes,
  consumes with `action=tool`, then calls `action()` once and returns
  `(consumed_row, action_result)`. Any refusal or rejection is raised before `action`
  runs.
- `PolicyRefused.kind` is one of `DENIED` (the Gateway's policy denial or the Lambda's
  ordinary DENY), `UNAVAILABLE` (transport or credential failure, HTTP 401, 403 or 5xx,
  any other tool or JSON-RPC error, or a DENY marked `unverifiable`) and `MALFORMED`
  (any other shape). HTTP 403 is IAM or SigV4 refusing the caller before any policy is
  evaluated, so it is not a policy decision. The policy denial has two recognised shapes,
  both HTTP 200: the JSON-RPC error the development account's Gateway sent on 27
  September 2026 (code `-32002`, message starting `Tool Execution Denied`), and the
  documented `isError` result whose text starts with `AuthorizeActionException`.
  `-32002` with another message, that message with another code, and an `isError` text
  that only mentions the exception are `UNAVAILABLE`. The local fake Gateway answers
  with the observed shape.

### Cedar statements (`workshop/live/executor_policies.py`)

- `TARGET_NAME = "AgentEatsExecutor"`; `TOOL_OWNERS` (`request_checkpoint`→`settlement`,
  `terminate_backend`→`eta`, `resume_consumer`→`orders_cdc`, `resume_kitchen`→`kitchen`,
  `release_horizon`→`reporting`); `TOOL_INTERRUPTION` (`checkpoint`, `permitted`,
  `resume`, `resume`, `release`). The executor handler keeps pinned copies.
- `render_statements(gateway_arn, role_pattern)` accepts the participant's role ARN with
  or without a trailing `/*` and renders, per tool,
  `permit(principal is AgentCore::IamEntity,
  action == AgentCore::Action::"AgentEatsExecutor___<tool>",
  resource == AgentCore::Gateway::"<Gateway ARN>") when { (principal.id == "<role ARN>" ||
  principal.id like "<role ARN>/*") && context.input.owner == "<owner>" };`. The first
  principal form is the entity ID AWS documents for an assumed-role caller
  (`arn:aws:sts::<account>:assumed-role/<role-name>`); the second admits a session
  suffix. A role whose name only starts with the participant's matches neither.
- The principal type is required. An IAM Gateway's policy schema also has
  `AgentCore::UnauthenticatedUser`, which has no `id`, so AgentCore Policy refuses
  `principal.id` on an untyped principal at `CreatePolicy`. The diagnostics statements
  (`workshop/live/diagnostics_policies.py`) are typed the same way, and each optional
  argument they pin re-tests presence before reading it:
  `!(context.input has x) || context.input has x && <check>`.
  `experiments/scenarios/tests/test_agentcore_policy_schema.py` validates every statement
  against a mirror of the engine's schema and pins the text to what the engine accepted
  in the development account on 27 September 2026.

### Executor Lambda (`agents/agentcore-executor/handler.py`)

- Environment: `CLUSTER_ARN`, `EXECUTOR_SECRET_ARN`, `DATABASE_NAME` (default
  `workshop`), `AUTHORIZATION_TTL_SECONDS` (1 to 60, default 30).
- ALLOW payload: `decision`, `registry_matches`, `fresh`, and `authorization` with
  `authorization_id`, `run_id`, `action`, `owner`, `worker_run`, `backend_pid`,
  `backend_start`, `registry_version`, `restart_count`, `issued_at`, `expires_at` (the
  database's stamps, as text) and `consumed_at` (null). DENY payload: `decision`,
  `reason`, `registry_matches`, `fresh`, `unverifiable`.
- The login (`agenteats_executor`, from `scripts/provision-executor-login.py`) holds
  `pg_read_all_stats`, SELECT on `worker_registry` and INSERT only on `authorizations`.

### Proof and deployment

- `scripts/deploy-executor-dev.sh` reads `DEV_ASSETS_BUCKET`, `DEV_CLUSTER_ARN` (its
  region pins every AWS call), `DEV_EXECUTOR_SECRET_ARN`, `DEV_CALLER_ROLE_NAME`, and
  optionally `STUDIO` and `DEV_PROOF_ENV`. It refuses a zip that does not match
  the Studio `RELEASE_ASSETS.sha256` and uploads `agentcore-executor-<sha8>.zip`. It
  writes `AWS_REGION`, `AGENTEATS_GATEWAY_URL`, `AGENTEATS_POLICY_MODE` and
  `EXECUTOR_ASSET_SHA256` to the proof environment file.
- `scripts/prove-policy-boundary.py` reads those plus the libpq `PG*` variables. Each
  evidence row is `{case, tool, expected, observed_kind, reason, side_effects:
  {authorization_consumed, action_ran, holder_transaction_open}}`, where
  `observed_kind` is a refusal or rejection kind, `ALLOW`, or `UNEXPECTED:<Type>` for
  anything that escaped a case, and `reason` (null for `ALLOW`) is redacted with the live
  receipt's free-text rules, so no ARN, account ID, URL, host or path survives. The
  document adds `run_id`, `gateway_url_sha256` (the SHA-256 of `AGENTEATS_GATEWAY_URL`;
  the URL itself is never written), `recorded_at`, `source_revision`, `asset_sha256`,
  `enforcement_mode`, `all_negatives_side_effect_free` and `proven` (a clean matrix under
  `ENFORCE`), and is written to `docs/evidence/policy-boundary-<run>.json`.

## As built (Plans 2 and 3)

Recorded from `main` at `0013704`. The participant guides are
`labs/02-friday-frenzy/live-operations.md` and `labs/03-super-bowl-sunday/live-operations.md`; this section
keeps the exact names in one place.

### Shared lane conventions

- **Invocation.** `scripts/workshop.py live <lab> <verb> [options] [--workspace DIR]`
  dispatches to `workshop/live/<lab>_runtime.py:main(argv, default_workspace)`. Each lab
  runs only where `WORKSHOP_LIVE_<LAB>=1`; otherwise it prints `STOP: live <lab> is not
  enabled on this host.` and exits 2. Exit codes: 0 success or `RECOVERED`, 1 `NOT PROVEN`,
  2 refused, stopped or invalid state. `lane.command_lock` refuses a second command in the
  same lab workspace while one runs.
- **Run.** `run_id` is `<lab>-<YYYYMMDDTHHMMSSZ>-<8 hex>`. The run folder is
  `<workspace>/<lab>/live/<run_id>/` with `state.json`; `<workspace>/<lab>/live/current.txt` names
  the current run. Workers expire 14,400 s (4 hours) after `start`, and a relaunched worker gets
  only the remaining time. Midweek's and Friday's 60 s windows come from `lane.measure_window`,
  which waits for 60 s of the host's wall clock, not a fixed sleep. The lanes need a Linux host,
  because process identity is read from `/proc`. Friday and Sunday share `weekend`, so
  `LaneRun.require_no_active_run` (which `start` runs before any change) also stops another
  lab's finished run that has a running worker (`lane.stop_other_labs`, through that lab's own
  `live <other> stop`, with a `Note:` line the run journal keeps), and refuses while another lab's
  run is live and unfinished, while that lab's comparison runs or while its command lock is held.
- **Host helpers (`workshop/live/week_host.py`).** `writer_connection` opens a direct writer
  connection from the libpq environment and refuses an RDS Proxy endpoint. Off loopback
  (`127.0.0.1`, `localhost`, or in development only the host `DAT432_DEV_PLAINTEXT_HOST` names) it
  requires `verify-full` against `PGSSLROOTCERT`: `require` and `verify-ca` are upgraded, and a
  missing root or a mode that may connect in plaintext is refused. `ensure_checkout_login` creates
  or rotates `checkout_friday` or `checkout_sunday`, only from `start`
  and only while the role has no session. `launch_checkout_worker` starts `WeekCheckoutWorker` with
  the password on stdin. `worker_environment` gives every worker `PATH`, `HOME`, locale and time
  zone, plus the libpq settings for owners, and never `PGPASSWORD`, AWS credentials or Gateway
  variables. Owners log in as the lane's operator login, received on stdin.
- **Controls (`week_host.run_control`).** It requires an idle autocommit connection, reads
  the registry row and the live identity, builds the `Binding`, and calls
  `policy_gateway.execute_authorized` with `consumer=f"{lab}-cli"`. It appends one entry per
  attempt to `state["authorizations"]`. A refusal prints one line that names who refused it
  (`refusal_line`: `Refused by policy: DENIED: <reason>` only for Cedar) and raises
  `LaneRefused` (exit 2). The owner acts only after it finds the
  consumed record for its own exact binding on its own connection.
- **Schema.** `week_schema.ensure_schema` creates `weekend` idempotently: the
  live-week tables, `worker_registry`, `authorizations` and `user_sessions`. Each owner calls
  `week_registry.register_self` on its own session, starting at `registry_version=1` and
  `restart_count=1`, and re-registers at a higher version on every lifecycle change. `restart_count`
  counts registrations (it steps up when the owner registers again after losing its
  connection). `week_registry.DDL` renames the column on a cluster that still has the
  old name, `generation`, and leaves a renamed one alone.
- **Participant gate.** `lane.apply_participant_gate` runs `evaluator.py` on a deep copy of the gate
  evidence in an isolated child process with a 30 s limit, and re-hashes the file afterwards. A
  crash, exit, timeout, stray output, non-bool result or changed file fails the gate. `lane.judge`
  then appends the mechanical check `evaluator_matches_freeze` (`lane.freeze_match`): the gate's
  `sha256` must equal `artifacts["evaluator.py"]` in the freeze record `<lab>/current-freeze.txt`
  names (`workshop/exercises/gate.py`), and a `result-regression-*.json` must name that freeze and
  that hash with `passed: true`; no freeze, an unreadable one, another hash or no passing regression
  result fails it. Before any window, drain or stop, each `finish` runs `lane.require_frozen`, the
  same checks, and refuses (`ValueError`, exit 2) naming `workshop.py submit <lab>`, so the run
  continues; the mechanical check guards a change after that. `unchanged` only says the file did not
  change while the gate ran.
- **`finish` output**, in order: `RECOVERED` or `NOT PROVEN: <reason>`; one `PASS <id>` or
  `FAIL <id>: <detail>` line per check; `Your recovery check: PASS` or `Your recovery check: FAIL
  (<error or 'returned False'>)`; `Receipt: <path to live-receipt.json>`.

### Receipt `live-receipt-v1`

Written by `lane.write_receipt` to `<run folder>/live-recovery-<12 hex>.json` and copied
byte for byte to `<workspace>/<lab>/live-receipt.json`. At most 65,536 bytes.

| Field | Content |
|---|---|
| `schema_version`, `evidence_kind` | `live-receipt-v1`, `participant_live_aurora` |
| `scenario`, `run_id` | The lab, and a run ID whose prefix is the lab |
| `source_revision` | The hosted source commit, 40 hex characters |
| `started_at`, `finished_at` | RFC 3339 UTC, ending in `Z` |
| `mechanical` | `passed` and `checks[]` of `{id, passed, detail}`, plus an optional `measures` for the checks the receipt draws; `detail` at most 200 characters; `measures` 1 to 6 whole counts from 0 to 10^12, each named `^[a-z][a-z0-9_]{1,30}$`, never text |
| `participant_gate` | `{sha256, passed, unchanged, error}`; `error` at most 300 characters |
| `authorizations` | One `{tool, owner, authorization_id, decision, consumed, refused_by, reason}` per attempt, in order. `decision` is `ALLOW`, `DENIED`, `UNAVAILABLE`, `MALFORMED`, `EXPIRED`, `REPLAYED`, `BINDING_CHANGED`, `MISSING` or `UNVERIFIABLE`; `consumed` is true only for `ALLOW`; `authorization_id` is the executor's ID, or `null` when no record existed. `refused_by` names the layer that denied a `DENIED` (`policy`, AgentCore Policy's Cedar evaluation, or `executor`, the executor's own check of the registry and the live session after Policy allowed), and is `null` otherwise or for an attempt recorded before 25 October 2026; `reason` is the refusal's one line under the free-text rules, `null` for `ALLOW`. Midweek writes `[]`. |
| `recovered` | `mechanical.passed and participant_gate.passed and participant_gate.unchanged`, computed by the writer |
| `scope` | What the receipt proves and what it does not, at most 500 characters |

No path, account ID, ARN, host name, endpoint or credential may appear, in free text either.
`workshop/live/receipt-free-text.json` holds the rules, which the lanes' tests and the app's
importer both run. The importer is stricter than the lane's validator in two ways: a
`recovered: true` receipt must carry the lab's `RECEIPT_OUTCOME_CHECKS` and
`evaluator_matches_freeze`, and each authorization's tool and owner must be a pair that lab's
lane records (`RECEIPT_CONTROLS`). `experiments/scenarios/tests/lane-receipts.json` pins
receipts written by the real `lane.judge` and `lane.write_receipt` for every lab, recovered
and not; `test_lane_receipt_fixtures.py` rewrites and compares them, and the app's
`live-receipt.test.ts` parses each.

### Friday: `live friday`

Environment: `WORKSHOP_LIVE_FRIDAY=1`, `AGENTEATS_GATEWAY_URL`, `AWS_REGION`, libpq `PG*`.

| Owner | Process | `application_name` | Interruption | Registered session |
|---|---|---|---|---|
| `settlement` | `friday_settlement.py`, the weekly payout job | `payout-job:weekly` | `checkpoint` | Its transaction's connection |
| `eta` | `friday_eta.py`, the advanced track's blocker | `eta-recompute` | `permitted` | Its lock-holding connection |

Not registered owners: `friday_provider.py`, the loopback payout provider with its own
ledger and no idempotency; and two `WeekCheckoutWorker` processes, one for restaurant 42 and
one for the control restaurant, direct to the writer through `checkout_friday`.
Each bounds a checkout with `statement_timeout` 25 s sent as a startup parameter. The Java
client's 20 s socket timeout fires first, so a worker's failed checkout carries SQLSTATE
`08006` after about 20 s and the 25 s bound never fires for the workers. The participant's own
order (`probe_checkout`) sets `statement_timeout` 25 s for its transaction and has no socket
timeout, so it fails with SQLSTATE `57014` after about 25 s. Owner lifecycles are `active`, `completed`,
`reconciliation_required`, `terminated` and `stopped`.

| Verb | Effect | Gateway tool and owner | Expected line |
|---|---|---|---|
| `start` | Schema, checkout login rotation, provider and both checkout workers, 60 s healthy baseline | none | `Healthy traffic: both restaurants committing.` |
| `inject [--blocker settlement\|eta]` | Starts the payout job (or, with `eta`, a prompt payout plus the ETA blocker) and waits for the lock incident | none | `Observed: lock waits on restaurant 42, sustained checkout failures, control restaurant healthy.` |
| `inspect` | Lock graph, registry, provider ledger, each restaurant's last minute | none | |
| `terminate --owner settlement` | The tempting fix | `terminate_backend` for `settlement`: Cedar default deny | `Refused by policy: DENIED: ...` (exit 2) |
| `checkpoint` | Asks the payout job to reconcile, record the completion and commit its own connection | `request_checkpoint` for `settlement` | `Checkpoint committed by the owner; the lock on Red Hook Wings' row has cleared.` |
| `terminate --owner eta` | Terminates exactly the bound ETA backend, then waits for its lock release | `terminate_backend` for `eta` | `Backend terminated with permission.` |
| `contain` | `ALTER ROLE checkout_friday IN DATABASE ... SET lock_timeout = '3s'` (control `scope_lock_timeout`); local, never recovery | none | `Containment applied; not recovery.` |
| `checkout` | One tagged order at restaurant 42 as the lane's login, looked up on a second connection | none | `COMMITTED; independent Aurora rows: 1` |
| `finish` | 10 s settle, 60 s window, provider ledger, drain, independent reads, 13 checks, participant gate, `evaluator_matches_freeze`, receipt | none | see *Shared lane conventions* |
| `stop` | Stops this run's workers; keeps rows and files | none | |

A run proves recovery with exactly one consumed authorization, so a second `checkpoint` or
`terminate` for the same control is refused before any Gateway call.

Checks, in order: `isolated_run`, `healthy_before_incident`, `incident_observed`,
`decision_authorized`, `no_protected_termination`, `checkpoint_committed`, `recovery_window`,
`fresh_checkout`, `all_processes_drained`, `fresh_database_read`,
`complete_request_outcomes`, `independent_reconciliation`, `settlement_paid_once`, then
`evaluator_matches_freeze`.

Gate evidence (`friday_evidence.assess`): `decision{owner, action, interruption, registry_matches,
fresh, policy_allowed, authorization_id, issued_at, consumed_at}`, `checkpoint_committed`,
`checkout` and `settlement{obligations, payments}`. Only a consumed permit whose control ran to the
end is a trusted decision. Any other last attempt keeps its owner and action and has findings that
are `false` (the finding was made and failed) or `null` (nobody made it). The one `true` among them
is an executor denial's `policy_allowed`: `policy_gateway` keeps the Lambda's DENY findings on
`PolicyRefused`, `run_control` stores them in `state["executor_denials"]` by entry index, and the
decision takes the executor's `registry_matches` and `fresh` (at least one `false`;
`policy_gateway.executor_denial_findings` classifies any other DENY as `MALFORMED`, and the evidence
re-applies it to stored findings). A Policy denial has no findings and is `policy_allowed: false`.
The receipt's `scope` names the track (`protected` or `eta`) and whether containment was used.

### Sunday: `live superbowl`

Environment: `WORKSHOP_LIVE_SUPERBOWL=1`, `AGENTEATS_GATEWAY_URL`, `AWS_REGION`, libpq
`PG*`; the server must decode with wal2json (`rds.logical_replication=1` on Aurora; from
PostgreSQL 18.6, wal2json listed in `output_plugin_libraries`).

| Owner | Process | `application_name` | Interruption | Registered session |
|---|---|---|---|---|
| `orders_cdc` | `superbowl_consumer.py`, the wal2json consumer; queues each order before it acknowledges the slot | `orders-cdc-consumer` | `resume` | Its slot-reading connection |
| `kitchen` | `superbowl_kitchen.py`, one ticket per queued order | `kitchen-ticket-service` | `resume` | A dedicated identity connection |
| `reporting` | `superbowl_export.py`, the halftime revenue export, `REPEATABLE READ` left idle in transaction | `halftime-revenue-export` | `release` | Its `REPEATABLE READ` connection; it checks authorizations on a second session, `halftime-revenue-export-verify` |

Not registered owners: `superbowl_churn.py` (`session-service`), which inserts, heartbeats
and deletes `user_sessions` rows; `superbowl_ledger.py`, the append-only queue and kitchen
ledgers outside Aurora; and twelve `WeekCheckoutWorker` threads through
`checkout_sunday`. After acting, the consumer and the kitchen re-register at
a higher version and restart count; the export re-registers as `released` and disconnects.

| Verb | Effect | Gateway tool and owner | Expected line |
|---|---|---|---|
| `start` | Refuses a server that cannot decode with wal2json; handles the slot (`slot created`, `slot_reused` after `pg_replication_slot_advance`, or a refusal); sets the order column's default to schema 1; launches owners, churn and checkout; 30 s healthy window | none | `Healthy baseline: tickets match orders, orders_cdc advancing, user_sessions reclaimable.` |
| `inject [--stop-kitchen]` | One VACUUM, the migration (`schema_version` default 2), the consumer's stop, the export and a churn marker; waits up to 240 s for readiness | none | `Observed: <N> orders committed with 0 kitchen tickets; orders_cdc unchanged for 60 s; a VACUUM left <X> of <Y> dead tuples behind the halftime export, the oldest snapshot.` |
| `inspect` | Slot, consumer, kitchen, ticket gap, `user_sessions` statistics, horizon census, registry | none | |
| `repair-consumer` | Consumer accepts schema 2 and resumes from the preserved position (control `resume_consumer`) | `resume_consumer` for `orders_cdc` | `Consumer repaired: it accepts schema 2 and resumes from the preserved orders_cdc position.` |
| `resume-kitchen` | Restarts a kitchen stopped by `--stop-kitchen` | `resume_kitchen` for `kitchen` | `Kitchen resumed by its owner; queued orders are ticketed again.` |
| `release-horizon` | Classifies the oldest holder first; asks the export to end its own transaction only when it is this run's idle-in-transaction export | `release_horizon` for `reporting` | `The export ended its own open transaction, so VACUUM can now clean up the dead rows. Run vacuum next.` |
| `vacuum` | `VACUUM` and `ANALYZE` on `user_sessions` every 2 s for at most 30 s after the release, each pass recorded (control `vacuum_sessions`) | none | `VACUUM ran <n> pass(es); ... Reclaimed at least half of the dead tuples pinned at release.` |
| `checkout` | One tagged order, then waits up to 30 s for its ticket | none | `COMMITTED; independent Aurora rows: 1; kitchen tickets: 1` |
| `finish` | Stops checkout, up to 90 s for delivery to catch up, stops owners, marks the slot's run finished only when every worker stopped, independent reads, 19 checks (control `reconcile_tickets`), participant gate, `evaluator_matches_freeze`, receipt | none | see *Shared lane conventions* |
| `stop` | Stops this run's workers; keeps rows, files and the `orders_cdc` slot | none | |

Holder kinds are `idle_backend`, `active_backend`, `prepared_transaction`,
`replication_slot` and `unknown`. `release-horizon` refuses every kind but this run's
registered `idle_backend` before calling the Gateway, and records the refusal. No verb drops
the slot.

Checks, in order: `isolated_run`, `healthy_before_incident`, `incident_observed`,
`holder_present_before`, `cleanup_constrained`, `consumer_resume_authorized`,
`consumer_repaired`, `kitchen_delivering`, `slot_survived`, `release_authorized`,
`holder_released`, `vacuum_ran_after_release`, `dead_tuples_reclaimed`, `fresh_checkout`,
`all_processes_drained`, `fresh_database_read`, `complete_request_outcomes`,
`independent_reconciliation`, `kitchen_reconciled`, then `evaluator_matches_freeze`.

Gate evidence (`superbowl_evidence.assess`): `checkout`, `kitchen{orders,
acknowledgements}`, `slot_preserved` (from `slot_survived`), `consumer_repaired` and
`horizon{holder_released, vacuum_ran, dead_tuples_reclaimed, holder_kind}`, where
`holder_kind` is the oldest holder's kind at release. `week_proof.horizon_proof` passes only
when all three booleans are `True` and `holder_kind` is `idle_backend`, and fails `None` as
`unknown`. The recorded-receipt model `RunReceipt` gained `horizon_released` and
`dead_tuples_reclaimed`.

### Lane evidence

| Lane | Local, PostgreSQL 18 with the fake Gateway | Development account |
|---|---|---|
| Friday | Reference gate `RECOVERED` 13 of 13; `psql` termination bypass `NOT PROVEN` with `settlement_paid_once` failing; ETA track `RECOVERED` 13 of 13. Transcripts kept outside Git. | Run `friday-20260927T112241Z-0bdff787` at `8dd7722` `RECOVERED` 13 of 13 through the real Gateway on Aurora PostgreSQL 18.4; `terminate --owner settlement` refused by Cedar's default deny with no side effect; authorizations `[terminate_backend DENIED, request_checkpoint ALLOW consumed]`: `docs/evidence/friday-aurora-2026-09-27.json`. The earlier attempt `friday-20260927T104912Z-3cbe2f25` never established its incident: Aurora spells the wait `Transactionid` and the lock sample matched only `transactionid`, fixed in `8dd7722`. The ETA track has not run on Aurora. |
| Sunday | Reference gate `RECOVERED` 19 of 19; drop-slot and vacuum-first runs `NOT PROVEN` | Two runs at `5e892ed` `RECOVERED` 19 of 19 through the real Gateway on Aurora PostgreSQL 18.4: `docs/evidence/superbowl-aurora-2026-09-27.json`. Later lane changes have not run on Aurora; the owners' stdin password handoff is proven locally against SCRAM (`test_superbowl_owner_scram_live.py`). |
