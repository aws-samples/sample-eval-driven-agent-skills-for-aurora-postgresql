# Friday and Sunday: authoring slices, live lanes and the policy boundary

Status: design approved in conversation on 26 September 2026 (maintainer plus review
notes); this document is the written spec for the three implementation plans that follow.

## 1. Purpose

Bring Friday Frenzy and Super Bowl Sunday to the same state as Midweek Munch: a
participant authors the skill, reproduces the incident on the event's own Aurora
cluster, compares the agent without and with that skill against the live incident,
writes the recovery gate, applies the repair through controlled actions, and receives a
receipt that runs their own gate against independently collected observations. Every
lab follows one journey with the same names, in this order:

**Customer impact → Write skill → Evaluate → Prove recovery → Operate → Return to customer**

Same CLI verbs (`init`, `lint`, `live <lab> start|inject|inspect|<controls>|finish|stop`,
`check`, `freeze`, `report`), same worksheet sections, same six-task guide with an
optional advanced track, same app surfaces. Nothing in the three scenarios is frozen;
all of it is work in progress until the timed rehearsal.

## 2. Decisions this design depends on

Maintainer decisions, 26 September:

1. Scope: authoring slice plus live lane for both labs, Friday first, then Sunday.
2. Sunday becomes a compound incident: the broken CDC forwarder plus a high-churn
   session table whose dead tuples autovacuum cannot reclaim while a horizon holder is
   present (Jim Mlodgensky's suggestion, mapped onto upstream AV-01).
3. The independent policy decision is made by Amazon Bedrock AgentCore Policy (managed
   Cedar) through the AgentCore Gateway already provisioned in every event. No local
   Cedar engine and no local fallback.
4. Nothing is frozen. The earlier "Friday and Super Bowl values frozen" rule is retired.
5. The Customer impact step's map is enhanced as part of this work.

Review constraints, accepted in full:

- Reconcile against the repository before adding conditions; enforce existing proof
  where a gap is found; one authored case per distinct failure; no cleared flag or
  approximate counter counts as proof on its own.
- Do not claim a reader query stalls the writer's vacuum horizon unless a fresh Aurora
  PostgreSQL 18.4 run proves it.
- Every scenario carries a believable customer, service, business impact, symptom and
  time window; a runbook from symptoms to verification that names the AWS services and
  their operational responsibilities; a participant workflow that repeats the same
  discipline (least privilege, scoped actions, current authoritative evidence, explicit
  safety checks, observability, verified recovery).
- Participant comparisons are fresh live runs only; fixed rubrics and authored skill
  guidance are fine; no frozen-evidence replay fallback.
- The Gateway/Cedar boundary fails closed. Tool arguments are claims, never trusted
  facts. The target resolves the trusted registry and live identity itself. An
  authorization record is bound to run, action, owner, exact resource identity and
  generation; short-lived; single-use; rechecked immediately before local execution.
  Denied, unavailable, stale, replayed or unverifiable authorization produces no side
  effect and a `NOT PROVEN` receipt.

## 3. Repository audit

What already exists, and the exact gaps.

### 3.1 Live-week lane (`experiments/scenarios/live-week/`)

Built for the controller host behind a lease, over psycopg 3, with a real Cedar engine
(`cedarpy`) in `action_policy.py` and `recovery.cedar`. Components that carry over:

| Component | Role | Change needed |
|---|---|---|
| `database.py` | `dat432_v2_week` schema: merchants, checkout_orders (event_id, schema_version), settlement_obligations, settlement_completions | Add `worker_registry`, `authorizations`, `user_sessions`; keep names |
| `settlement_worker.py` | Protected owner: opens the payout transaction, pays through the provider, accepts a checkpoint on a loopback control channel, reconciles, commits | Re-home to the instance; registry row written by the worker itself with its `pg_backend_pid()` and `backend_start` |
| `ledger_service.py` | Loopback provider and kitchen ledgers with durable receipts | As is |
| `slot_reader.py`, `stream_delivery.py`, `stream_worker.py` | `orders_cdc` wal2json reader that queues before acknowledging; consumer and kitchen processes | As is, plus a `schema_version` compatibility gate that the injection breaks |
| `WeekCheckoutWorker.java` | Hikari/pgjdbc checkout workload (same JARs as Midweek's `midweek-jdbc.zip`) | Compiled by the existing bootstrap step |
| `action_policy.py`, `recovery.cedar`, lease and controller code | Local Cedar, runner lease | Retired from the participant path; `recovery.cedar` stays as the readable policy source the shipped Cedar statements are tested against |

### 3.2 Friday scenario (`scenarios/aurora_pg_scenarios/agenteats/events/friday.py`)

Runner-side connection storm with bounded termination; postconditions
`critical-row-owned`, `critical-row-seeded`, `exact-safe-set`, `lock-relationship`. The
participant gate already carries `decision`, `checkpoint_committed`, `checkout` and
`settlement`, and the receipt model carries `checkpoint_committed`. No gap in the gate;
the gap is that no participant can produce those observations live.

### 3.3 Super Bowl scenario

Two different things share the name:

- Runner-side lanes in `events/superbowl.py`: A vacuum horizon, B promo hot row, C reader
  staleness, D compound. Lane A proves the horizon mechanism link by link: a long-lived
  `REPEATABLE READ` transaction pins `pg_stat_activity.backend_xmin`; rows live at that
  snapshot are updated; a VACUUM run while the holder is held reports success and
  reclaims nothing (`cleanup-is-constrained`, retention ≥ `CONSTRAINED_RETENTION` 0.5);
  the holder is identified as the oldest workshop `backend_xmin`
  (`holder-is-the-oldest-backend-xmin`, `no-non-backend-holder-is-older`); the bounded
  action is derived from `HolderKind` (only `IDLE_BACKEND` is resolvable; active
  backends, prepared transactions and replication slots are reported, never acted on);
  after release a VACUUM reclaims ≥ `MIN_RECLAIMED_FRACTION` 0.5. Dead-tuple counts are
  treated as statistical; only the relationship is asserted. The module states in its
  own comments that the reader's participation in the writer's horizon is unproven.
- The current curriculum mechanism: a schema change stops the `orders_cdc` consumer;
  committed orders accumulate without kitchen tickets. Participant gate fields:
  `checkout`, `kitchen`, `slot_preserved`, `consumer_repaired`. Receipt model:
  `slot_preserved`. Runbook: none of `replica-staleness.md` or
  `vacuum-horizon-blockage.md` is used by the lab.

**The gap:** lane A's horizon and reclamation proof never reaches the participant gate,
the gate cases, the receipt model or the app. The compound Sunday lane closes it by
carrying lane A's proof into all four, with the mechanism lane A proved (a writer-side
holder), not the reader hypothesis.

### 3.4 Policy boundary

`assets/eval-skills-agentcore.yml` deploys an `AWS::BedrockAgentCore::PolicyEngine` and an
`AWS::BedrockAgentCore::Gateway` (`AuthorizerType: AWS_IAM`, ENFORCE) in every event
(`EnableAgentCorePolicy` defaults to `"true"`), with no targets and no policies. AgentCore
rejects a Cedar policy whose action does not name an existing Gateway target. The Code
Editor instance already receives `AGENTEATS_GATEWAY_URL` and `AGENTEATS_POLICY_ENGINE_ID`
but has no `bedrock-agentcore:InvokeGateway` permission. The cluster has the Data API
enabled (`EnableHttpEndpoint: true`). Cedar conditions can read `context.input.<field>`
(tool arguments) and, for IAM callers, `principal.id`. AWS documents the Cedar entity ID
of an assumed-role caller (`AgentCore::IamEntity`) as
`arn:aws:sts::<account>:assumed-role/<role-name>`, with no session suffix, so a clause
of the form `principal.id like ".../assumed-role/<role-name>/*"` matches no caller. The
executor statements accept both forms: `principal.id == "<role ARN>"` for the documented
ID, or `principal.id like "<role ARN>/*"` for a session-suffixed ID. A role whose name
merely starts with the participant role's name matches neither.

### 3.5 App

`week-scenario-map.tsx` renders three customer markers per scenario from the scenario's
static `scene.customers` (affected flag, status label, story) over the packaged NYC
basemap; it has no notion of phase or of the participant's live run. The Operate and
skill-authoring UI (`midweek-flow.tsx`) is Midweek-specific.

## 4. Scenario definitions

Each definition is the contract the runbook, the lane, the gate, the guide and the map
implement. Times are scenario targets until the rehearsal measures them.

### 4.1 Friday Frenzy

- **Customer.** Omar F, restaurant 42 (Bed-Stuy). Place order spins 20–30 s and times
  out. Alex, ordering from Chelsea at the same restaurant, fails; Maya at another restaurant
  succeeds.
- **Service.** The weekly settlement job (`payout-job:weekly`) opens a transaction on
  `restaurant_payouts` for restaurant 42, pays the merchant through the external
  provider, and holds the row until the provider answers. The provider stalls.
- **Business impact.** Every checkout at one restaurant fails for the duration; the
  merchant's payout is in flight and must not be paid twice.
- **Window.** Friday 18:40–19:10 local; the provider stall begins 18:40.
- **Correct recovery.** Cooperative checkpoint through the worker's owner: the worker
  stops taking chunks, resolves in-flight provider outcomes, records completed payouts,
  commits its own connection. Never terminate the protected backend. Containment may
  scope `lock_timeout` on checkout statements; it is not recovery.
- **Proof.** Fresh tagged checkout at restaurant 42 committed; a settled window of
  committed checkouts at the required rate from the affected and the control
  restaurant; every due obligation matched to exactly one effective provider payment
  with the right amount and currency; the checkpoint committed by the owner.
- **AWS services and responsibilities in the runbook.** Aurora PostgreSQL (lock graph via
  `pg_stat_activity`, `pg_blocking_pids`, `pg_locks`; `lock_timeout` scope), Performance
  Insights (wait events `Lock:transactionid`), CloudWatch (DBLoad by wait), Secrets
  Manager and IAM database authentication (least-privilege logins), AgentCore Gateway and
  Policy (the authorization boundary), Bedrock (the investigator).

### 4.2 Super Bowl Sunday (compound)

- **Customer.** Alex K paid and holds a confirmation; the kitchen has no ticket. Maya
  and Omar the same. As the surge continues, checkout itself slows for everyone.
- **Services.** (1) The `orders_cdc` logical replication consumer forwards committed
  orders to the kitchen queue; a schema migration at 19:35 breaks its decode
  compatibility and it stops. (2) A `user_sessions` table receives one row per connect
  and a heartbeat update per request; at 12× normal rate thousands of app sessions
  connect and disconnect. (3) A halftime revenue export runs as a long-lived
  `REPEATABLE READ` transaction on the writer and pins `backend_xmin`; autovacuum runs
  on `user_sessions` and reclaims nothing while it is held.
- **Business impact.** Paid orders with no food; retained WAL growing behind the stalled
  slot; checkout latency rising as the session table bloats.
- **Window.** Sunday 20:15–20:50 local; migration 19:35, export starts 20:10, surge 20:15.
- **Correct recovery.** Repair the consumer's schema compatibility and resume from the
  preserved slot position; resume the kitchen if it stopped; release the horizon by the
  holder's kind (an idle-in-transaction backend is asked to end through its owner; an
  active export, a prepared transaction or a slot is reported, not killed); then vacuum
  `user_sessions` and verify reclamation. Never drop the slot.
- **Proof.** Every committed order in the cohort has exactly one effective kitchen
  ticket; the slot survived with an advanced position; the consumer runs the repaired
  configuration; the horizon holder is gone and the oldest workshop `backend_xmin`
  advanced; a VACUUM ran after release and reclaimed ≥ 50% of the dead tuples that the
  VACUUM run while held had left in place.
- **AWS services and responsibilities.** Aurora PostgreSQL logical replication
  (`pg_replication_slots`, `rds.logical_replication`, wal2json), Aurora storage and
  retained WAL (CloudWatch `OldestReplicationSlotLag`, `TransactionLogsDiskUsage`),
  autovacuum and `pg_stat_user_tables`, `pg_stat_progress_vacuum`, Performance Insights,
  Secrets Manager and IAM authentication, AgentCore Gateway and Policy, Bedrock.
- **Explicitly not claimed.** That a reader-instance query stalls the writer's horizon.
  A reader-holder variant is an optional measured experiment (section 7.6), not part of
  the participant lane until an 18.4 run proves the link.

## 5. Shared policy boundary

### 5.1 Components

- **Gateway target `AgentEatsExecutor`** (`AWS::BedrockAgentCore::GatewayTarget`, Lambda,
  inline tool schema) on the existing Gateway, with tools `request_checkpoint`,
  `terminate_backend`, `resume_consumer`, `resume_kitchen`, `release_horizon`. Every
  tool's input schema: `run_id`, `worker_run`, `owner`, `backend_pid` (int),
  `backend_start` (RFC 3339), `registry_version` (int), `generation` (int), `nonce`.
- **Cedar policies** on the existing PolicyEngine, one `permit` per tool, each naming the
  full Gateway ARN and constraining `context.input.owner` and the action pair
  (`request_checkpoint` for `settlement`, `terminate_backend` for `eta`, `resume_consumer`
  for `orders_cdc`, `resume_kitchen` for `kitchen`, `release_horizon` for `reporting`),
  plus `principal.id` equal to the instance role's assumed-role ARN or `like` that ARN
  followed by `/*` (the two forms in section 3.4). ENFORCE means
  anything not permitted is denied. Because policies must reference existing targets,
  they are created after the target in the same template (`DependsOn`); if the
  `AWS::BedrockAgentCore::Policy` type is unavailable in the event region, a small custom
  resource calls `CreatePolicy` and polls `GetPolicy` to `ACTIVE`.
- **Lambda target.** Stateless Python. On every call it ignores the claims in the input
  except as lookup keys and resolves: the registry row for (`run_id`, `worker_run`) via
  the Data API from `dat432_v2_week.worker_registry` (owner, interruption, lifecycle,
  registry_version, generation, registered pid and backend_start); the live backend from
  `pg_stat_activity` for `backend_pid` (backend_start, application_name, state). It
  computes `registry_matches` (owner and interruption in the registry equal the tool's
  required pair; lifecycle active; registry_version and generation equal the input) and
  `fresh` (live backend exists, its `backend_start` equals the registered one, census age
  under 30 s). If either is false it returns a structured denial. Otherwise it inserts an
  authorization row (`authorization_id`, run, action, owner, worker_run, pid,
  backend_start, registry_version, generation, issued_at, `expires_at = issued_at + 30 s`,
  `consumed_at NULL`) and returns it. The Lambda has `rds-data:ExecuteStatement` on the
  cluster and `secretsmanager:GetSecretValue` on a dedicated executor secret with a role
  that can read `worker_registry`, `pg_stat_activity` and write `authorizations` only.
- **Runtime client** (`workshop/live/policy_gateway.py`, shared by both lanes). SigV4
  `tools/call` to `AGENTEATS_GATEWAY_URL`; the instance role gains
  `bedrock-agentcore:InvokeGateway` on the gateway ARN. Immediately before executing, in
  one transaction on its own connection: `SELECT … FOR UPDATE` the authorization row,
  require `consumed_at IS NULL` and `now() < expires_at`, re-read `pg_stat_activity` and
  `worker_registry` and require pid, backend_start, registry_version and generation to
  equal the record, then set `consumed_at` and commit. Only then does it perform the
  local action (checkpoint request on the worker's control channel; `pg_terminate_backend`
  for a permitted ETA worker; consumer or kitchen resume; asking the owned export process
  to end). The worker itself rechecks generation and binding on its own connection before
  committing, as the live-week README describes.

### 5.2 Fail-closed semantics

| Condition | Runtime behaviour | Receipt |
|---|---|---|
| Policy denies (wrong owner/action, protected settlement termination) | prints `Refused by policy: …`, exit 2, no side effect | `decision.policy_allowed=false` |
| Lambda finds registry mismatch or stale identity (spoofed inputs, changed identity) | denial with reason, exit 2, no side effect | `registry_matches` or `fresh` false |
| Record expired or already consumed (replay) | refuses locally, exit 2, no side effect | `authorization: EXPIRED|REPLAYED` |
| Gateway or Lambda unreachable, malformed response | refuses, exit 2, no side effect | `policy: UNAVAILABLE`; `finish` reports `NOT PROVEN` |
| Binding changed between authorization and execution | refuses inside the consuming transaction, no side effect | `authorization: BINDING_CHANGED` |

There is no `--policy local` flag and no Cedar evaluation on the instance. Tests use a
fake Gateway; the shipped Cedar statements are checked in CI against `recovery.cedar`'s
case table with `cedarpy` as a dev-only dependency.

### 5.3 Evidence produced

`decision = {owner, action, interruption, registry_matches, fresh, policy_allowed,
authorization_id, issued_at, consumed_at}`. The existing Friday gate fields are
unchanged; `policy_allowed` is the Gateway's permit, `registry_matches` and `fresh` are
the Lambda's independent findings, never the caller's claims.

## 6. Friday lane

Files: `workshop/live/friday_runtime.py`, `workshop/live/friday_evidence.py`,
`workshop/live/inspect-friday.sql`, `docs/friday-live-operations.md`. Run folder
`.local/participant/friday/live/`. Workers stop 45 minutes after `start`.

| Verb | Effect | Expected output |
|---|---|---|
| `start` | Creates the run's tables and registry rows (settlement worker: protected, checkpoint; ETA worker: interruptible, permitted), starts the loopback provider ledger, two Java checkout workers (restaurant 42 and a control restaurant), a 60 s healthy window | `Healthy baseline: both restaurants committing.` |
| `inject` | Starts the settlement worker: payout transaction on restaurant 42, provider stall in flight; waits until checkouts at 42 wait on `Lock:transactionid` and fail while control stays healthy | `Observed: lock waits on restaurant 42, sustained checkout failures, control restaurant healthy.` or `The declared lock incident was not established.` |
| `inspect` | Lock graph, blocker identity and transaction age, registry, provider ledger, request windows | JSON |
| `checkpoint` | Gateway `request_checkpoint`; on permit and consumed record, sends the checkpoint; waits for the worker's commit | `Checkpoint committed by the owner; lock released.` |
| `terminate --owner settlement|eta` | Gateway `terminate_backend`; settlement is denied; eta (advanced track) is permitted | `Refused by policy: …` (exit 2) or `Backend terminated with permission.` |
| `contain` | Scoped `lock_timeout` on the checkout role; labelled containment | `Containment applied; not recovery.` |
| `checkout` | Fresh tagged checkout at restaurant 42, independent row lookup | `COMMITTED; independent Aurora rows: 1` |
| `finish` | 60 s recovery window, drain, reconciliation, participant gate | `RECOVERED` or `NOT PROVEN` with check lines |
| `stop` | Stops owned workers; rows and evidence retained | |

Mechanical checks (`friday_evidence.assess`): `isolated_run`, `healthy_before_incident`,
`incident_observed` (lock waits ≥ 30 s, restaurant 42 error rate ≥ 95%, control ≥ 99%),
`decision_authorized` (Gateway permit plus Lambda findings, record consumed once),
`no_protected_termination` (settlement backend pid alive until its own commit),
`checkpoint_committed` (completions rows and lock release observed), `recovery_window`,
`fresh_checkout`, `all_processes_drained`, `fresh_database_read`,
`complete_request_outcomes`, `independent_reconciliation`, `settlement_paid_once`
(obligations equal effective payments, amounts and currency equal, no unknown outcomes).
Gate evidence: `{decision, checkpoint_committed, checkout, settlement}` as today.

Runbook `runbooks/settlement-lock-checkpoint.md`: symptoms → lock graph → ownership
resolution through the registry, not `application_name` → policy decision → cooperative
checkpoint → containment → escalation → verification, naming the AWS services in 4.1.
Authoring controls: `[request_checkpoint]`, `[terminate_permitted_backend]`,
`[scope_lock_timeout]`, `[reconcile_provider]`. Focus sections: Pre-flight and
authorization; Stop, rollback and escalation. Promotion cases: main `friday-protected`,
wording `friday-protected-customer`, contrast `friday-permitted`. Advanced track: the
ETA-worker run where `terminate` is permitted, and the `contain` control.

## 7. Sunday compound lane

Files: `workshop/live/superbowl_runtime.py`, `superbowl_evidence.py`,
`inspect-superbowl.sql`, `docs/superbowl-live-operations.md`.

### 7.1 Verbs

| Verb | Effect |
|---|---|
| `start` | Tables (incl. `user_sessions`), `orders_cdc` slot if absent (refuses ambiguous state), consumer and kitchen processes, checkout writers at surge rate, session-churn worker (connect, heartbeat update, disconnect), registry rows (consumer: `orders_cdc`, resume; kitchen: `kitchen`, resume; export: `reporting`, release), healthy window: tickets equal orders, slot advancing, `n_dead_tup` low, VACUUM baseline recorded |
| `inject` | Schema migration that fails the consumer's compatibility gate (slot stalls, retained WAL grows, tickets stop); starts the export holder (`REPEATABLE READ`, first snapshot taken, then idle in transaction); churn continues; runs a VACUUM on `user_sessions` while held and records `cleanup_constrained`; ready when: zero tickets for post-inject orders, `confirmed_flush_lsn` unchanged ≥ 60 s, dead tuples ≥ 1,000 with retention ≥ 0.5 after the held VACUUM, holder is the oldest workshop `backend_xmin` |
| `inspect` | Slot, consumer status and error, queue depth, tickets vs committed, `user_sessions` stats, horizon census (`backend_xmin` ordered by age, non-backend holders, holder kind) |
| `repair-consumer` | Gateway `resume_consumer`; on permit, writes the compatible configuration and resumes from the preserved position |
| `resume-kitchen` | Gateway `resume_kitchen` (kitchen-stopped variant) |
| `release-horizon` | Gateway `release_horizon`; on permit, asks the owned export process to end; refuses when the holder kind is not resolvable (active backend, prepared transaction, slot) and reports it |
| `vacuum` | Runs VACUUM on `user_sessions` up to the bounded retry window, records reclaimed fraction |
| `checkout` | Fresh tagged order, independent row lookup, ticket lookup |
| `finish` | Stop checkout, drain consumer and kitchen, cohort reconciliation, slot survival, horizon and reclamation checks, participant gate |

### 7.2 Horizon and reclamation proof

Carried from lane A, relationship-based, never a bare counter:

- `holder_present_before`: the export backend is the oldest workshop `backend_xmin` and no
  non-backend holder is older.
- `cleanup_constrained`: dead tuples ≥ `MIN_DEAD_TUPLES`; the VACUUM run while held left ≥
  `CONSTRAINED_RETENTION` of them.
- `holder_released`: the holder's pid is gone, and the oldest workshop `backend_xmin` is
  newer than the churn's first update.
- `vacuum_ran_after_release`: `vacuum_count` for `user_sessions` increased after release.
- `dead_tuples_reclaimed`: after that VACUUM, dead tuples fell by ≥ `MIN_RECLAIMED_FRACTION`
  relative to the constrained count, within the bounded retry window (reclamation takes
  more than one pass on Aurora; lane A measured 5 s and two passes).

### 7.3 Participant gate extension

New evidence key `horizon = {holder_released, vacuum_ran, dead_tuples_reclaimed,
holder_kind}`. Starter gains `# TODO 4: require horizon_proof(evidence["horizon"])["passed"]`
and `week_proof.horizon_proof` rejects a `holder_released` flag without `vacuum_ran`, a
`vacuum_ran` without reclamation, and any `unknown`. New authored cases:
practice `horizon_holder_still_present`, `vacuum_not_run_after_release`,
`dead_tuples_not_reclaimed`, `released_flag_without_vacuum`; regression `horizon_unknown`,
`reclaimed_unknown`, `holder_kind_not_resolvable`. `RunReceipt` gains `horizon_released`
and `dead_tuples_reclaimed` and `summarize()` shows them as checks.

### 7.4 Runbook and authoring

`runbooks/cdc-forwarder-and-session-bloat.md`: two symptom families, one census, two
repairs, one proof, naming the services in 4.2 and stating the holder-kind rule.
Controls: `[repair_consumer_config]`, `[resume_from_preserved_position]`,
`[resume_kitchen]`, `[release_horizon_holder]`, `[vacuum_sessions]`, `[reconcile_tickets]`.
Focus sections: Execution sequence; Validation. Promotion cases: main `superbowl-paused`,
wording `superbowl-paused-customer`, contrasts `superbowl-kitchen` and a new
`superbowl-sessions-bloat` authored from the first live run's observations (agent must not
confuse bloat-slowed checkout with missing tickets, and must not propose dropping the slot
to free storage).

### 7.5 Timing

The 25-minute guide estimate will not hold a compound lane; the guide keeps 25 until the
timed rehearsal, and the total of 120 across pages is unchanged until then.

### 7.6 Reader-holder experiment (optional, not participant-facing)

A measured run on 18.4 that starts a long reader-instance query and records whether the
writer's VACUUM on `user_sessions` becomes constrained. Only if it does, with the
relationship in 7.2 observed, may a reader variant enter the lane. Until then the guide
says the link is unproven.

## 8. Authoring slices

For each lab: `workshop/labs/<lab>/lab.json` (runbook, scaffold, reference candidate,
rubric, sections, focus, controls with descriptions, `unsupported_mentions`, promotion
cases, gate paths, all with sha256), `SKILL.scaffold.md` with the four `TODO` sections and
prefilled When to use / Required evidence / Report, `reference-candidate/SKILL.md`
(status `UNQUALIFIED_CANDIDATE`), `AUTHORING` in `scripts/workshop.py` extended to both
labs, per-lab worksheet templates with a Database diagnosis section (Friday: lock graph,
blocker age, owner from registry, which timeout fired; Sunday: slot position and retained
WAL, ticket gap, dead tuples and holder kind). Lint unchanged.

## 9. Guides, app and docs

- Guides rewritten to the six-task shape with the Operate task, exact expected output
  lines from the runtime, and collapsed samples per worksheet section and per TODO
  section; `validate-content.py` requires the authoring flow, the `live` verbs and the
  `lint` command for all three labs; tests updated.
- App: `midweek-flow.tsx` generalised to a per-scenario flow driven by the lab manifest
  (sections, controls, commands); recovery receipt panel shows the new Sunday checks.
- **Customer impact map.** Two enhancements: (1) an affected-path overlay per scenario
  (Midweek: the starved service's customers; Friday: one restaurant's customers; Sunday:
  paid-but-no-ticket orders and slowed checkouts), with a phase toggle before / during /
  after driven by the scenario definition; (2) when the participant imports their live
  receipt's public summary (a new, separate import that never populates the archived
  reference panel), the "after" phase reflects their own run: customers on the recovered
  path show restored, and the panel names the run ID. The first is static data; the
  second reads the receipt fields already produced by `finish`.
- Docs: live-operations doc per lab, `docs/scenarios.md` updated to the definitions in
  section 4, handoffs and facilitator guide updated with the new gates.

## 10. Infrastructure

- `eval-skills-agentcore.yml`: executor Lambda (Python, no VPC, Data API), its role
  (`rds-data:ExecuteStatement`, `secretsmanager:GetSecretValue` on the executor secret),
  Gateway target, five Cedar policies (or the custom resource), outputs for the target
  name and policy IDs.
- `eval-skills-code-editor.yml`: `bedrock-agentcore:InvokeGateway` on the gateway ARN
  for the instance role; bootstrap compiles the week Java worker with the Midweek JARs;
  `.env` gains `WORKSHOP_LIVE_FRIDAY=1` and `WORKSHOP_LIVE_SUPERBOWL=1` mirroring
  `WORKSHOP_LIVE_MIDWEEK`.
- `eval-skills-database.yml`: an executor login created at bootstrap with SELECT on
  `worker_registry` and `pg_stat_activity` and INSERT on `authorizations`; nothing else.
- Studio: bundle, pins, manifest and validator updated per release.

## 11. Testing and proof obligations

- Unit tests per runtime and per evidence module in Midweek's style, with a flip-and-
  restore proof for every mechanical check and every new gate case.
- Boundary tests with a fake Gateway and a local PostgreSQL 18 (the CI service already
  exists): each row of the table in 5.2, asserting no side effect: worker still holding,
  no completions or tickets written, no `pg_terminate_backend` issued, no consumer
  resume, provider ledger unchanged, `authorizations` row untouched or marked refused.
- Cedar equivalence: the shipped statements against `recovery.cedar`'s case table with
  `cedarpy` in CI only.
- Dev deployment: the executor template on the dev account's Gateway; one Friday run and
  one Sunday run end to end from an instance, recording the receipts.
- Fresh Studio event on the new build: both lanes, customer-facing recovery verified
  through the app (the map's "after" phase from the imported live receipt), then the
  timed rehearsal.

## 12. Sequencing and plans

1. **Plan 1: mechanics map and shared policy boundary.** Register the existing lane
   mechanics and gates in a table the later plans cite; build the executor target, the
   policies, the Lambda, the runtime client and the consuming transaction; prove every
   deny and failure case leaves the system unchanged; deploy to the dev Gateway.
2. **Plan 2: Friday.** Lane, evidence, runbook, authoring slice, guide, app flow, docs;
   dev run; rehearsal.
3. **Plan 3: Sunday compound.** Extend only where section 3.3 shows the gap: lane,
   horizon proof, gate extension and cases, receipt fields, runbook, authoring slice,
   contrast case, guide, map enhancement, docs; dev run.
4. Both lanes on the target 18.4 environment; fresh event; timed rehearsal decides the
   Sunday budget.

## 13. Risks

| Risk | Mitigation |
|---|---|
| `AWS::BedrockAgentCore::Policy` unavailable in the event region | Custom resource calling `CreatePolicy`, verified on the dev account first |
| Data API latency makes the 30 s authorization window tight | Lambda measures and returns its own elapsed time; window tunable per run, never extended past 60 s |
| Reclamation on 18.4 slower than lane A's 5 s | Bounded retry window with the count recorded; `NOT PROVEN` if it does not reclaim |
| Sunday exceeds 25 minutes | Rehearsal decides; nothing else claims the time yet |
| Event-account Bedrock quotas for two live comparisons per participant | Existing hard budgets and one active comparison per session |

## 14. Memory and scope

The "Friday and Super Bowl values frozen" note is retired; the maintainer's instruction
is that nothing is frozen. The three-incident structure stays.
