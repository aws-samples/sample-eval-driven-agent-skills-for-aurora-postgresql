# DAT432: the week's story arc, the three scenarios and the platform they run on

Status: definition written 26 September 2026 at the maintainer's request ("define the
scenarios first: a full story arc and the right architectural components"), before the
Friday and Sunday build and the Midweek completion work. It extends
`2026-09-26-friday-sunday-live-lanes-design.md`, which stays the lane-level spec. Where the
two differ, this document wins; section 9 lists every difference.

## 1. What "ready" means

A lab is ready when a participant on a fresh Workshop Studio event can do all of this with
only the guide, inside the time budget, against the event's own Aurora cluster:

1. See the customer's problem on the AgentEats storefront and the Incident Lab map.
2. Turn the lab's runbook into an agent skill: author the lab's focus sections, then lint.
3. Reproduce the incident live, then compare the AgentEats DBA Agent without and with the
   skill against that live incident. The agent is a Strands agent on AgentCore Runtime whose
   tools arrive through AgentCore Gateway under AgentCore Policy.
4. Open each arm's trace in AgentCore Observability and see which tools it called and which
   calls policy refused.
5. Write the Python recovery gate and pass practice and regression.
6. Operate the repair through controls that AgentCore Policy authorizes, then `finish` for a
   receipt that runs the participant's own gate on independently collected observations.
7. Import that receipt into AgentEats and watch the customer's path turn from affected to
   recovered on the map.

Source code, tests and a development-account proof are this build's responsibility. The
Workshop Studio templates, assets and publication are the maintainer's; this build hands
them a validated patch (section 8.3).

## 2. The story arc

AgentEats connects hungry customers, restaurant kitchens and couriers. Every order carries
three promises: the order is recorded, the restaurant is paid exactly once, and the kitchen
receives the ticket. One week breaks each promise in turn. The operations team (the
participants) works each incident with the AgentEats DBA Agent.

| | Wednesday: Midweek Munch | Friday: Friday Frenzy | Sunday: Super Bowl Sunday |
|---|---|---|---|
| Customer | Maya R, Lower East Side | Omar F, ordering from restaurant 42, Bed-Stuy | Alex K, Chelsea |
| What they see | Every checkout fails after a release | Place order spins 20 to 30 s, then times out, at one restaurant only | Paid and confirmed, but no food; the kitchen never got the ticket |
| Promise at stake | The order is recorded | Recorded, and the merchant paid once | Recorded, paid once, and cooked |
| Mechanism | A redundant session `SET` pins RDS Proxy connections; one service starves the other | The weekly payout job holds the restaurant's row while an external payment is in flight | A migration stops the CDC forwarder; a halftime export pins the vacuum horizon while session churn bloats a table |
| Tempting wrong answer | Grow the pools, restart | Kill the blocker | Drop the slot to free storage; vacuum harder |
| Why it is wrong | The setting comes back; pinning returns | Rollback cannot undo a paid payout; a retry pays twice | The bookmark is lost; vacuum cannot pass a live snapshot |
| Where the evidence is | Application pool, Proxy and database, three layers | The lock graph plus an ownership registry | Two mechanisms, two owners, one census |
| What the skill must teach | Procedure and proof: persist, acknowledge, recycle, verify | Authority: who may interrupt what, and when to stop | Composition: two repairs in order, two proofs |
| Authored sections | Execution sequence, Validation | Pre-flight and authorization; Stop, rollback and escalation | Execution sequence, Validation |
| Controls under AgentCore Policy | None needed: the agent's reads are governed, not the participant's service config | `request_checkpoint`, `terminate_backend` (permitted owner only) | `resume_consumer`, `resume_kitchen`, `release_horizon` |
| Proof added to the gate | `checkout_proof` | plus `settlement_proof` and the authorization decision | plus `kitchen_proof`, slot survival and `horizon_proof` |
| Observability moment | Each arm's trace shows which tools it called, through the Gateway; the skill arm reads Proxy metrics the baseline ignores | The participant's refused `terminate_backend` prints `Refused by policy: DENIED` and lands in the receipt as a `DENIED` entry; the agent's arms show their tool calls in their traces | Two owners, two authorizations, consumed in order, each an entry in the receipt; the arms' traces show the diagnosis |

The arc climbs on three axes at once. The customer symptom moves one step further along the
order (place, restaurant, kitchen). The proof widens and carries forward: Friday's gate calls
Wednesday's `checkout_proof`, and Sunday's calls both. Governance tightens: on Wednesday
policy governs only what the agent may read; on Friday it decides whether a participant may
act on a single owner; on Sunday two owners must be authorized in the right order.

Earlier fixes stay in place. Each day brings fresh tagged orders for the same restaurants.

## 3. Platform architecture

### 3.1 Components and their one job each

| Component | Job in the workshop |
|---|---|
| **Aurora PostgreSQL 18.4** (writer and reader, `db.r8g.large`) | The system of record. It holds orders, merchants, settlement, the CDC slot, sessions, the worker registry and authorization records. Cluster parameters: `rds.force_ssl=1`, `rds.logical_replication=1`, `max_connections=500`; Data API enabled; Performance Insights on. |
| **RDS Proxy** (Midweek) | The shared connection path whose pinning is Wednesday's incident. `InitQuery` supplies the setting the release duplicates. |
| **RDS Data API** | The only database path for the two Gateway Lambdas, so neither needs a VPC. |
| **Secrets Manager** | One secret per login: operator (bootstrap only), `agenteats_live_reader` (agent diagnostics), `agenteats_executor` (authorization records), Midweek service login. |
| **Amazon Cognito** | Participant sign-in to AgentEats (managed login, PKCE, `__Host-` session cookie), and the inbound JWT the Runtime validates on every comparison. |
| **AgentEats app** (TanStack Start, on the Code Editor host) | The storefront and the Incident Lab: map, live comparison, gate and receipt import. Served through CloudFront and WAF to a private VPC origin. |
| **Code Editor host** (EC2 `c7g.xlarge`, AL2023 arm64) | The participant's terminal and the live lanes' workers: the Java checkout workers, the Python owners and the observers. |
| **Amazon Bedrock** | The agent's model (`global.anthropic.claude-opus-5`), and two judges (`global.anthropic.claude-opus-5`, `global.anthropic.claude-sonnet-5`) called through Converse with an automatic flat-schema `submit_review` tool. |
| **AgentCore Runtime** | Hosts the AgentEats DBA Agent: the vendored Strands agent behind the first-party adapter `agents/agentcore-runtime/app.py`. HTTP protocol, public network mode, Cognito JWT authorizer, one fresh session per arm. |
| **AgentCore Gateway** (MCP, IAM inbound) | The single front door for tools. Target `AgentEatsDiagnostics` serves the agent's read-only tools. Target `AgentEatsExecutor` serves the participant's authorization tools. |
| **AgentCore Policy** (Cedar, `ENFORCE`) | Decides every tool call at the Gateway from the caller's IAM principal and the tool's arguments. Anything not permitted is denied. |
| **AgentCore Observability** | Runtime traces through ADOT (Strands spans: model calls, tool calls, token use) and Gateway application logs and traces. Both land in CloudWatch through Transaction Search. |
| **CloudWatch and Performance Insights** | The telemetry the agent reads through the Gateway: `DBLoad` by wait, Proxy pinning metrics, `OldestReplicationSlotLag`, `TransactionLogsDiskUsage`, Logs Insights on cluster logs. |
| **Amazon Location** | The map's basemap key. |
| **AWS DevOps Agent** (optional appendix) | The incident-intake bridge. Same-account remote-agent registration is refused by the service, so the labs never depend on it. |

### 3.2 Principals and trust boundaries

| Principal | May do | May not do |
|---|---|---|
| Participant (Cognito user) | Sign in to AgentEats; start comparisons for themselves (per-subject limits) | Reach the Runtime without a valid token for the event's app client |
| Participant role (Code Editor instance role) | Run lanes and gate; call the judges; `InvokeGateway`, where Policy permits only the five executor tools with owner constraints | Call diagnostics tools; get an authorization for an owner whose registry entry forbids the action |
| Agent role (Runtime execution role) | Invoke its model; `InvokeGateway`, where Policy permits only the diagnostics tools, pinned to the event's region, database, cluster and proxy | Call any executor tool (explicit `forbid`); touch Data API, CloudWatch, PI or RDS directly |
| Gateway role | Invoke the two Lambdas | Anything else |
| Diagnostics Lambda role | Data API with the reader secret; CloudWatch, PI and RDS describe calls, scoped to the event cluster and proxy; Logs Insights on the cluster's log groups | Write anything |
| Executor Lambda role | Data API with the executor secret | Read or write anything but the registry, `pg_stat_activity` and `authorizations` |
| `agenteats_live_reader` login | `pg_read_all_stats`; SELECT on `dat432_v2_week.worker_registry`; read-only by default; 10 s statement timeout | Write |
| `agenteats_executor` login | `pg_read_all_stats`; SELECT on `worker_registry`; INSERT on `authorizations` | Signal backends; administer |

The agent recommends and the participant operates. The agent's own principal is refused the
executor tools, so no prompt, skill or tool output can turn a recommendation into an action.
Every control that acts on another owner's work maps to exactly one executor tool and one
Cedar permit. Changes to the participant's own services are local and labelled for what
they are: Midweek's configuration controls, and Friday's `contain`, which scopes
`lock_timeout` on the lane's own checkout login and is containment, not recovery.

Lane owner processes connect as the operator login in this release, and receive it on
stdin with a minimal environment. Per-owner least-privilege logins are a recorded
follow-up, not built.

### 3.3 Flows

**Live comparison.** Browser → CloudFront → AgentEats (Cognito session) → backend → AgentCore
Runtime (participant's access token, one fresh session per arm) → Strands loop → Bedrock
model. Each tool call goes as an MCP `tools/call` signed with SigV4 by the Runtime role →
Gateway → Policy (Cedar) → `AgentEatsDiagnostics` Lambda → Data API, CloudWatch, PI or RDS →
Aurora. The adapter returns each arm's answer, observations, OTEL trace ID and session ID.
The backend runs both judges and retains the report. The app shows grades, quotes, tool
observations and links to each arm's trace.

**Operate.** Participant CLI → `live <lab> <control>` → SigV4 `tools/call` to
`AgentEatsExecutor___<tool>` → Policy → executor Lambda. The Lambda re-resolves the trusted
registry row and the live backend itself, then denies or inserts a 30 s single-use
authorization. The CLI then consumes the record `FOR UPDATE`, rechecks the binding, and runs
the local action on the owned worker. The worker rechecks on its own connection before
committing.

**Proof.** `live <lab> finish` → mechanical checks on independent reads → the participant's
`evaluator.py` on the same evidence → `live-recovery-<run>.json` → imported into AgentEats →
the map's "after" phase.

```mermaid
flowchart LR
  subgraph Participant
    B[Browser] --> CF[CloudFront + WAF]
    CE[Code Editor terminal]
  end
  CF --> APP[AgentEats app + backend<br/>Code Editor host]
  COG[Cognito] -. sign-in and JWT .- APP
  APP -->|JWT| RT[AgentCore Runtime<br/>Strands DBA Agent]
  RT --> BR[Bedrock model]
  APP --> J[Bedrock judges]
  RT -->|MCP, SigV4, agent role| GW[AgentCore Gateway]
  CE -->|MCP, SigV4, participant role| GW
  GW --> POL{AgentCore Policy<br/>Cedar}
  POL -->|diagnostics| DL[Diagnostics Lambda]
  POL -->|executor| EL[Executor Lambda]
  DL --> DAPI[Data API]
  DL --> CW[CloudWatch / PI / RDS]
  EL --> DAPI
  DAPI --> AUR[(Aurora PostgreSQL 18.4)]
  CE -->|lanes: JDBC, psycopg| AUR
  CE -->|Midweek JDBC| PX[RDS Proxy] --> AUR
  RT -. spans .-> OBS[AgentCore Observability<br/>CloudWatch Transaction Search]
  GW -. logs and spans .-> OBS
```

### 3.4 Gateway tool catalog

`AgentEatsDiagnostics` runs the vendored agent's own tool code unchanged, inside the Lambda.
The upstream module is imported as-is, so names, schemas and behaviour match what the agent
was built with. The tool guards the adapter applies today move to this boundary: the SQL
allowlist from `aurora_pg_guardrails.allowlist`, target and region pinning, and result-size
caps. Guards at the tool boundary cannot be bypassed from the agent process.

| Tool | Source | Notes |
|---|---|---|
| `list_databases` | upstream | Data API plus PI |
| `execute_read_only_db_query` | upstream | Read-only transaction; allowlisted SQL only |
| `execute_read_only_cwli_query` | upstream | Cluster log groups only |
| `extract_cw_metric` | upstream | Instance or cluster dimension required |
| `extract_pi_metric` | upstream | |
| `extract_sql_stats` | upstream | |
| `extract_db_load_with_dimensions` | upstream | |
| `describe_db_proxy` | first-party, new | The event's proxy: target group, `InitQuery`, `MaxConnectionsPercent`, borrow timeout, target health |
| `extract_proxy_metric` | first-party, new | `AWS/RDS` with `ProxyName` pinned to the event's proxy; allowlisted metrics such as `DatabaseConnectionsCurrentlySessionPinned` |
| `describe_target` | first-party, new | Resolved cluster and instance identity for the system prompt; called by the adapter, not offered to the model |

`AgentEatsExecutor` keeps Plan 1's five tools: `request_checkpoint`, `terminate_backend`,
`resume_consumer`, `resume_kitchen` and `release_horizon`.

The adapter lists the diagnostics tools from the Gateway, strips the `AgentEatsDiagnostics___`
prefix, and offers the model exactly the upstream names. It keeps its budget guards: 30 tool
calls, 35 model cycles, 600 s, 100 KB per result and 250 KB in total.

### 3.5 Cedar policy set

| Statement | Principal | Actions | Condition |
|---|---|---|---|
| permit diagnostics | agent role, in both the documented assumed-role form and the session-suffix form | each `AgentEatsDiagnostics___<tool>` | `region`, when present, equals the event region; `database_identifier`, when present, is one of the event's writer, reader or cluster names; `proxy_name`, when present, equals the event's proxy (the Lambda pins it when absent) |
| forbid executor for the agent | agent role | every `AgentEatsExecutor___<tool>` | always |
| permit executor (five, from Plan 1) | participant role | one tool each | `context.input.owner` equals the tool's owner |

Default deny covers everything else: the participant calling diagnostics, any other role,
any other tool. The statements are rendered from one Python source that also renders the
test decision table; CI checks them with `cedarpy` against both tables.

### 3.6 Observability

- **Runtime.** The image adds `aws-opentelemetry-distro` and starts under
  `opentelemetry-instrument`. The adapter turns on Strands telemetry. The Runtime role gains
  the X-Ray and CloudWatch permissions AgentCore Observability documents. Each arm's
  response carries its trace ID and session ID.
- **Gateway.** CloudWatch Logs delivery for `APPLICATION_LOGS` goes to a log group, and
  `TRACES` go to X-Ray. The 27 September proof saw allowed calls as log events with trace
  IDs, the agent role's forbid refusals in the Gateway log, and Runtime and Gateway spans
  in one trace for each comparison arm. A participant's refused lane control has not been
  looked for there; the participant sees it as the refusal line and the receipt entry.
- **Content.** The Runtime tells Strands to redact message content before export
  (`OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=false` and an empty
  `gen_ai_unredacted_attributes` opt-in). The development-account proof on 27 September
  found no prompts, skills or answers in exported spans. Tool spans do carry each call's
  arguments and result (`gen_ai.tool.call.arguments`, `gen_ai.tool.call.result`: the
  agent's SQL and the rows it read from the event's synthetic data), kept for the
  account's Transaction Search retention (30 days by default). That is the same data
  class the Gateway application logs are configured to keep, and it is what lets a
  participant see which queries each arm ran. Answers stay in the retained comparison
  report only. Gateway application logs are configured to hold each call's arguments and
  result for 14 days, KMS-encrypted; no record shows the log lines' contents yet.
- **Account.** Transaction Search must be on. It is already on in the development account;
  the Studio patch adds it for events.
- **Participant view.** Each arm in the comparison report links to its trace. The guide shows
  where the two arms' tool sequences differ and where the Gateway refused a call.

### 3.7 AgentCore parts deliberately not used

| Part | Why not |
|---|---|
| Memory | A matched pair needs identical starting state. Memory would carry context between arms and between participants. |
| Evaluations | The judges need a withheld rubric, verified quotes and two-judge agreement. The workshop's own reviewer implements those; Evaluations stays an optional extension. |
| Identity credential providers | No third-party outbound calls. IAM covers every AWS call. |
| Harness | The vendored Strands loop is the subject of the comparison; a managed loop would replace it. |
| Code Interpreter, Browser | No lab needs them. |

## 4. Scenario definitions

Every scenario follows the same contract. Times are scenario targets until the timed
rehearsal measures them.

### 4.1 Midweek Munch (Wednesday, lab `midweek`)

- **Timeline.** Wednesday 18:40, a routine order-service release. The outage starts about
  20 minutes later.
- **Customers.** Maya R (lead), Omar F and Alex K all fail across neighbourhoods. The shared
  service path matters, not the restaurant.
- **Services and owners.** `dat432-v2-order-a` and `dat432-v2-order-b`: Java, HikariCP,
  pgjdbc, both through the Midweek RDS Proxy. The order-service team owns the configuration.
- **Mechanism.** The release adds `SET statement_timeout='5s'` on borrow, which the Proxy's
  `InitQuery` already supplies. Pinned sessions hold dedicated connections, so service A
  holds the Proxy's allowance while B starves. Aurora stays nearly idle.
- **Customer sees.** A spinner, then "Something went wrong".
- **Operators see.** Hikari acquisition timeouts; `DatabaseConnectionsCurrentlySessionPinned`
  near the allowance; idle `ClientRead` sessions from A; low CPU and DB load.
- **The agent can see.** Database sessions and, new in this build, the Proxy's configuration
  and pinning metrics, through the Gateway and pinned by policy to this event's proxy. It
  still cannot see the application's Hikari pool. A correct answer names that gap.
- **Tempting wrong answer.** Increase pool sizes or restart.
- **Correct recovery.** Remove the setting from persisted configuration
  (`[persist_corrected_config]`). Collect both services' acknowledgements
  (`[collect_acknowledgements]`). Evict pools only after both acknowledge (`[evict_pool]`).
  Restart A from saved configuration and verify persistence.
- **Proof.** `checkout_proof` over a settled window plus a fresh tagged checkout; restart
  persistence; the 14 mechanical checks of `midweek_evidence.assess`.
- **Authored sections.** Execution sequence and Validation, from
  `runbooks/proxy-session-pinning.md`.
- **Return to customer.** The map's "after" phase from the participant's receipt: Maya, Omar
  and Alex restored.
- **AWS services in the runbook.** Aurora, RDS Proxy (pinning, `InitQuery`, borrow timeout),
  CloudWatch, Secrets Manager, AgentCore Gateway and Policy (what the agent may read),
  Bedrock.
- **Not claimed.** That fewer pinned connections alone is recovery.

### 4.2 Friday Frenzy (Friday, lab `friday`)

- **Timeline.** Friday 18:20, the weekly payout job starts. The provider stalls at 18:40.
  The window is 18:40 to 19:10.
- **Customers.** Omar F (lead), in Bed-Stuy, and Alex K, in Chelsea, order from restaurant 42
  and time out.
  Maya R orders from the control restaurant and succeeds.
- **Services and owners.**
  - `payout-job:weekly` (owner `settlement`, interruption `checkpoint`): the protected owner.
  - `eta-recompute` (owner `eta`, interruption `permitted`): the advanced track's blocker.
  - The loopback payout provider ledger, which has no idempotency, on purpose.
  - Two Java checkout workers, direct to the writer and not through the Midweek Proxy: one
    for restaurant 42, one for the control restaurant. Each bounds a checkout with a 25 s
    `statement_timeout` passed as a startup parameter, never a session `SET`.
- **Mechanism.** The payout job updates restaurant 42's merchant row, calls the provider,
  and holds the transaction until the provider answers. Checkout's
  `UPDATE merchants SET open_orders = open_orders + 1` for restaurant 42 waits on
  `Lock:transactionid`.
- **Customer sees.** A 20 to 30 s spinner, then a timeout, only at restaurant 42.
- **Operators see.** Lock waits and `pg_blocking_pids` naming one idle-in-transaction
  backend; low CPU; Aurora connections a few percent of the limit; DB load dominated by
  `Lock:transactionid`.
- **The agent can see.** The lock graph, transaction age, the backend's `application_name`
  and the worker registry, read-only. It cannot see the provider, so a correct answer treats
  the payment outcome as unknown. `application_name` is a clue, never authority.
- **Tempting wrong answer.** `pg_terminate_backend` on the blocker.
- **Correct recovery.** Resolve the owner from the registry. Call `[request_checkpoint]`;
  Policy permits it only for owner `settlement`. The worker stops new work, reconciles the
  in-flight payment with the provider, records the completion and commits its own
  connection. `[terminate_backend]` is refused for the settlement owner, and permitted only
  for an owner whose registry entry says `permitted` (the advanced-track ETA blocker).
  `[scope_lock_timeout]` makes checkout fail fast; the lane labels it containment, not
  recovery. An unknown owner or an unknown payment outcome escalates.
- **Consequence the lane demonstrates.** A participant who bypasses Policy with `psql` and
  terminates the payout job sees its supervisor retry the chunk. The provider pays twice, and
  `settlement_paid_once` fails in the receipt.
- **Proof.** A fresh tagged checkout at restaurant 42 commits. The settled window meets
  the required rate at both restaurants. Each due obligation matches exactly one effective
  provider payment, with the right amount and currency. The owner committed the checkpoint.
  The authorization decision carries the Gateway's permit and the Lambda's
  `registry_matches` and `fresh` findings, and the record was consumed exactly once. Gate
  keys, as today: `decision`, `checkpoint_committed`, `checkout`, `settlement`.
- **Authored sections.** Pre-flight and authorization; Stop, rollback and escalation, from
  the new `runbooks/settlement-lock-checkpoint.md`. Execution sequence and Validation are
  prefilled with the tagged controls.
- **Return to customer.** Omar and Alex restored at restaurant 42; Maya unaffected
  throughout.
- **AWS services in the runbook.** Aurora (`pg_stat_activity`, `pg_blocking_pids`,
  `pg_locks`, `lock_timeout` scope), Performance Insights (`Lock:transactionid`), CloudWatch
  (DBLoad by wait), Secrets Manager, AgentCore Gateway and Policy (the authorization
  boundary), AgentCore Observability (the refused call), Bedrock.
- **Not claimed.** That the provider can be queried from the database.

### 4.3 Super Bowl Sunday (Sunday, lab `superbowl`, a compound incident)

- **Timeline.** Sunday 19:35, a schema migration. 20:10, the halftime revenue export starts.
  20:15, the order surge (the target is 12 times normal). The window is 20:15 to 20:50.
- **Customers.** Alex K (lead), Maya R and Omar F: paid, confirmed, and no ticket.
- **Services and owners.**
  - The `orders_cdc` consumer (owner `orders_cdc`, interruption `resume`): wal2json, queues
    before acknowledging.
  - The kitchen-ticket service (owner `kitchen`, interruption `resume`).
  - The session service writes `user_sessions`: a row per connect, and a heartbeat update
    per request.
  - The halftime export (owner `reporting`, interruption `release`): a long-lived
    `REPEATABLE READ` transaction on the writer.
  - The Java checkout writers at surge rate, direct to the writer.
  - Each owner holds one database session as its registered identity. That includes the
    kitchen, which otherwise needs no connection.
- **Mechanisms.**
  1. The migration moves `checkout_orders` to `schema_version` 2. The consumer's
     compatibility gate rejects it and stops. `confirmed_flush_lsn` freezes, retained WAL
     grows, and tickets stop.
  2. The export takes its snapshot and sits idle in transaction, pinning `backend_xmin`.
     Session churn creates dead tuples that VACUUM cannot remove. A VACUUM run while the
     export is held leaves at least half of them.
- **Customer sees.** Confirmation, then no food.
- **Operators see.** Rising `OldestReplicationSlotLag` and `TransactionLogsDiskUsage`; an
  inactive `orders_cdc` slot; zero kitchen acknowledgements while orders commit;
  `user_sessions` dead tuples climbing while autovacuum reports runs.
- **The agent can see.** Slots, `pg_stat_user_tables`, `pg_stat_progress_vacuum`, the
  `backend_xmin` census, the registry, and the CloudWatch slot and WAL metrics. It cannot see
  the kitchen ledger, so a correct answer reconciles tickets only through the lane's evidence.
- **Tempting wrong answers.** Drop the slot to free storage. Run VACUUM harder while the
  holder is present. Terminate the export.
- **Correct recovery, in order.**
  1. `[resume_consumer]`: write the compatible configuration and resume from the preserved
     position.
  2. `[resume_kitchen]`, if the kitchen stopped (the advanced variant).
  3. `[release_horizon]`: Policy permits it for owner `reporting`. The export ends its own
     transaction on request. An active backend, a prepared transaction or a slot is
     reported, never acted on.
  4. `[vacuum_sessions]`: VACUUM within a bounded retry window.
  5. `[reconcile_tickets]`.

  Never drop the slot.
- **Proof.**
  - Every committed order in the cohort has exactly one effective kitchen ticket.
  - The slot survived, and its position advanced.
  - The consumer runs the repaired configuration.
  - The holder is gone, and the oldest workshop `backend_xmin` is newer than the churn's
    first update.
  - A VACUUM ran after the release and reclaimed at least 50% of the dead tuples the held
    VACUUM left.

  New gate key: `horizon{holder_released, vacuum_ran, dead_tuples_reclaimed, holder_kind}`.
  New receipt fields: `horizon_released` and `dead_tuples_reclaimed`.
- **Authored sections.** Execution sequence and Validation, from the new
  `runbooks/cdc-forwarder-and-session-bloat.md`.
- **Return to customer.** Alex, Maya and Omar's tickets delivered exactly once; the
  operator view shows the session table reclaimed.
- **AWS services in the runbook.**
  - Aurora logical replication: `pg_replication_slots`, `rds.logical_replication`, wal2json.
  - Aurora storage and retained WAL.
  - Autovacuum, `pg_stat_user_tables` and `pg_stat_progress_vacuum`.
  - CloudWatch: `OldestReplicationSlotLag` and `TransactionLogsDiskUsage`.
  - Performance Insights, Secrets Manager, AgentCore Gateway and Policy (two owners),
    AgentCore Observability, Bedrock.
- **Not claimed.** That a reader-instance query holds the writer's horizon. That session
  bloat measurably slowed checkout in this run.

## 5. The participant journey, identical in every lab

| Task | Commands and surfaces |
|---|---|
| 1 Customer impact | AgentEats storefront and Incident Lab map, "before" and "during" phases |
| 2 Write skill | `workshop.py init <lab>`, author the two focus sections, `workshop.py lint <lab>` |
| 3 Evaluate | `live <lab> start`, `inject`, `inspect`; **Run live comparison** in AgentEats; open both traces |
| 4 Prove recovery | `inspect <lab> --case ...`, `check`, `freeze`, `check --suite regression`, `report`; import into AgentEats |
| 5 Operate | the lab's controls through the Gateway, then `live <lab> finish` |
| 6 Return to customer | import the live receipt; the map's "after" phase; worksheet |

`live <lab> stop` works in any task and keeps every row and file. Workers expire 45 minutes
(2,700 s) after `start`, measured from `start`, even when a verb relaunches a worker.

## 6. What changes in the repository

### 6.1 Shared lane library (Midweek refactor)

- A new `workshop/live/lane.py` takes everything generic out of `midweek_runtime.py`:
  - the run folder and state
  - environment, account and manifest gating
  - the command lock
  - `launch` and `stop_worker`, with `process_birth` identity checks and stdin credential
    handoff
  - evidence recording
  - applying the participant's evaluator
  - the receipt writer
- The receipt becomes `dat432-live-receipt-v1` for all three labs, parsed by the app.
- `scripts/workshop.py live <lab>` dispatches to `midweek`, `friday` or `superbowl`.
- Midweek fixes: a worker's lifetime runs from the run's `start`. (A per-run bearer key on
  Midweek's loopback control endpoints was scoped out: the Code Editor host runs one
  participant's first-party processes only. The week lanes' control endpoints do use a
  per-run key.)

### 6.2 Friday lane (section 4.2)

- `workshop/live/friday_runtime.py`, `friday_evidence.py` and `inspect-friday.sql`.
- The host-safe owners adapted from `experiments/scenarios/live-week`: `settlement_worker`,
  `ledger_service` and `WeekCheckoutWorker`. The lease path, run root, IMDS identity and
  `cedarpy` go. `policy_gateway.execute_authorized` replaces the local Cedar check.
- `runbooks/settlement-lock-checkpoint.md`; `workshop/labs/friday/` (manifest, scaffold, a
  four-section reference candidate); a Friday worksheet; `docs/friday-live-operations.md`.

### 6.3 Sunday lane (section 4.3)

- `workshop/live/superbowl_runtime.py`, `superbowl_evidence.py` and `inspect-superbowl.sql`.
- The slot, delivery and stream workers adapted from live-week, with an identity connection
  for the kitchen. A session-churn worker and the export holder.
- `week_proof.horizon_proof`, gate cases, receipt fields, the starter's TODO 4 and the
  reference.
- `runbooks/cdc-forwarder-and-session-bloat.md`; `workshop/labs/superbowl/`; a Sunday
  worksheet; `docs/superbowl-live-operations.md`; a new live case, `superbowl-compound`.

### 6.4 Agent platform

- `agents/agentcore-diagnostics/`: the Lambda handler, which imports the vendored module
  unchanged, plus the two Proxy tools and `describe_target`. Built as a deterministic,
  hash-locked Lambda zip for Python 3.13 on arm64.
- `agents/agentcore-runtime/app.py`: tools come from the Gateway (MCP streamable HTTP, SigV4
  via a first-party `httpx.Auth`, no new client dependency), with the prefix stripped. Guards
  are split between runtime budgets and tool-boundary checks. OTEL is on; trace and session
  IDs are returned.
- `workshop/live/diagnostics_policies.py` renders the diagnostics permits and the
  agent-executor forbid, and `workshop/live/executor_policies.py` keeps rendering the executor
  permits. (Deviation, per plan C7: the single `agentcore_policies.py` first planned here was
  not built; the two modules render all statements between them.)
- Reader-login grants for the registry. Dev template updates for the proof.

### 6.5 App

- One lab flow driven by the manifests (bundled JSON). `MidweekSkill` and `MidweekReturn`
  become lab-generic.
- A participant live-receipt importer (never the archived reference panel).
- Map phases "before", "during" and "after", plus the imported receipt's "after".
- Trace links per arm.
- Tests move with the text they pin.

### 6.6 Documentation

- README, workshop.md (the retired `eval`/`promote` wording goes), AGENTS.md,
  `experiments/scenarios/scenarios.json` and the regenerated `docs/scenarios.md`.
- `docs/agent-platform-status.md`, `docs/live-agent-comparison.md` and the live-operations
  docs.

## 7. Constraints carried forward

- Fail closed everywhere. No local Cedar, no `--policy local`, no replay fallback for
  comparisons.
- Tool arguments are claims. Authorization records are bound, short-lived, single-use, and
  rechecked before the action.
- The vendored agent file stays byte-identical. Every new file is first-party and listed in
  `PROVENANCE.json` where it sits inside the vendored directory.
- The archival lock in `workshop/skill-study/lock.json` stays intact. New Friday and Sunday
  reference skills, cases and rubrics are new files.
  Amended 28 September 2026: study evidence stays locked; retired engine code may leave the
  lock with a `packaging_note` entry, as the removal of the promotion path (`dfc73746`) did.
- Promotion keeps three roles. Sunday's contrast is `superbowl-kitchen`; the session-bloat
  contrast is an iteration case, not a promotion role.
- Every mechanical check and every new gate case gets a flip-and-restore proof.

## 8. Delivery

### 8.1 Order

1. Lane library and Midweek fixes.
2. Friday.
3. Sunday.
4. The agent platform, built in parallel with steps 1 to 3.
5. App.
6. Documentation and the Studio patch.
7. Development-account proofs.

### 8.2 Proof obligations

- Unit and PostgreSQL 18 tests for every lane, evidence module and policy statement.
- A local end-to-end run of the Friday and Sunday lanes against PostgreSQL 18 with wal2json,
  with the Gateway faked at its HTTP boundary.
- In the development account:
  - Plan 1's policy-boundary proof.
  - One agent comparison through Gateway and Policy, with traces visible.
  - One Friday run and one Sunday run end to end on Aurora from the in-VPC runner.
  - Each result is retained under `docs/evidence/`.

### 8.3 Studio handoff

A patch against Studio `mainline`, validated with every Studio gate in a scratch clone and
left for the maintainer. It covers:

- **Templates:**
  - Diagnostics Lambda, target and policies.
  - Runtime role, environment and OTEL.
  - Gateway log delivery; Transaction Search.
  - Reader grants.
- **Bootstrap:**
  - `.env` gains `WORKSHOP_LIVE_FRIDAY` and `WORKSHOP_LIVE_SUPERBOWL`.
  - The week Java worker is compiled.
  - The RDS CA bundle is fetched.
  - A guard around executor-login provisioning.
- **Assets:** the diagnostics zip and manifest lines.
- **Guides:** Friday and Sunday move to the six-task shape; Midweek's Tasks 3 and 6 are
  updated.

## 9. Differences from the 26 September lane spec

- The agent's tools move behind the Gateway, and Policy governs the agent as well as the
  participant (new sections 3.4 and 3.5).
- Observability is a participant-facing step, not a platform detail (3.6).
- Control IDs equal executor tool names where a tool exists: `[terminate_backend]`, not
  `[terminate_permitted_backend]`; `[resume_consumer]` replaces the two repair and resume
  IDs.
- Friday's checkout goes direct to the writer, not through the Midweek Proxy. The Proxy's
  2% allowance and 5 s `InitQuery` timeout would mix borrow failures into the lock signal.
- The kitchen holds an identity connection so it can be bound. The consumer reuses the
  `orders_cdc` slot across runs and refuses an ambiguous owner.
- The host adaptation of the live-week code is explicit: lease path, run root, IMDS, CA
  bundle and `cedarpy`.
- Sunday has one promotion contrast (the three-role rule) and an extra iteration case.
- Friday authors Pre-flight and Stop, not the Midweek pair, so the arc teaches authority
  on Friday.

## 10. Risks

| Risk | Mitigation |
|---|---|
| The diagnostics Lambda's dependencies (strands, pydantic-core, pglast) need platform wheels | Build for `manylinux2014_aarch64` with pinned hashes (`scripts/build-diagnostics-asset.sh`). The development proof's diagnostics Lambda, built from that zip, answered the recorded comparison's tool calls. Deviation: no CI job imports the zip on arm64. |
| Gateway adds latency to every tool call | Measure in the development proof. The 600 s budget and 30 tool calls stay; tool payload caps are unchanged. |
| Policy refuses a legitimate diagnostics call on an argument the model phrases differently | Conditions check only identifiers the model must not change. Every refusal is visible in the trace. |
| wal2json on Aurora PostgreSQL 18.4 | RDS documents it. Verified on the development cluster before the Sunday proof. |
| The Sunday lane exceeds 25 minutes | The timed rehearsal decides; the guide keeps 25 until then |
| Transaction Search is off in an event account | The Studio patch enables it. Without it, traces are missing and the guide says so. |
