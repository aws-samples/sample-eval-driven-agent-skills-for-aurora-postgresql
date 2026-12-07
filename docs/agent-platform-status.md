# Agent platform status

Updated 28 September 2026, after Studio build `ba154941` published the platform patch, with the
development-account evidence in [`evidence/`](evidence/); each evidence row names the source
revision it ran. **AgentEats Agent** names the contributed
vendored investigation agent. "Baseline" is its no-skill condition, not another agent.

The platform has one rule: the agent recommends and the participant operates. Both reach
AWS only through one AgentCore Gateway, and AgentCore Policy decides every call there.

## As built

| Component | What it is | Source |
|---|---|---|
| AgentCore Runtime | Hosts the agent: the vendored Strands agent behind a first-party adapter. HTTP protocol, Cognito JWT authorizer, one fresh session per comparison arm. | [`agents/agentcore-runtime/app.py`](../agents/agentcore-runtime/app.py) |
| Gateway target `AgentEatsDiagnostics` | A Lambda that serves ten read-only tools: nine for the model, and `describe_target`, which the Runtime adapter keeps for itself | [`agents/agentcore-diagnostics`](../agents/agentcore-diagnostics/README.md) |
| Gateway target `AgentEatsExecutor` | A Lambda that serves the participant's five authorization tools. It issues single-use records and executes nothing. | [`agents/agentcore-executor`](../agents/agentcore-executor/README.md) |
| AgentCore Policy | Sixteen Cedar statements in `ENFORCE` mode; anything not permitted is denied | [`executor_policies.py`](../workshop/live/executor_policies.py), [`diagnostics_policies.py`](../workshop/live/diagnostics_policies.py) |
| Lane client | Signs each executor call, sorts every answer, consumes the record under lock, then runs the owner's action | [`policy_gateway.py`](../workshop/live/policy_gateway.py), [`week_registry.py`](../workshop/live/week_registry.py), [`week_host.py`](../workshop/live/week_host.py) |
| Observability | Runtime spans through ADOT; Gateway application logs and traces; CloudWatch Transaction Search | Dev template [`templates/agentcore-live.yaml`](../templates/agentcore-live.yaml) and the Studio patch |

### The Runtime adapter

- It assembles the agent as the vendored `build_agent` does, with one change: the tools come
  from the Gateway. It lists them over MCP streamable HTTP and signs every request with
  SigV4 (service `bedrock-agentcore`) through a first-party `httpx.Auth`.
- It keeps only `AgentEatsDiagnostics___` tools, strips that prefix and offers the model the
  upstream names, so the vendored system prompt and `ToolSequencePlugin` work unchanged.
  `describe_target` is withheld from the model; the adapter calls it for the system
  prompt's database.
- It keeps its budgets: 30 tool calls that run, up to 10 refused calls beside them, 45 model
  cycles, 600 s, 100 KB per result and 250 KB in total. It repeats the SQL allowlist check and
  the region and logical-database pins; a refusal names the fix (the allowed database or region),
  and each call's arguments and each refusal's reason go to the Runtime log beside its trace.
- It refuses to start unless `AGENTEATS_GATEWAY_URL` is
  `https://<id>.gateway.bedrock-agentcore.<region>.amazonaws.com`. It signs for the region
  that host names.
- Each response carries the arm's answer and observations, `trace_id` (32 hex characters,
  or `null` for an unsampled trace), the sorted `tools` offered to the model,
  `prompt_sha256` and `source_revision`, the first-party commit in the Runtime's
  `WORKSHOP_SOURCE_REVISION`. The backend adds the Runtime `session_id` it sent.
- Each observation records its status: a Gateway or policy refusal, an adapter refusal and
  the Lambda's `{"error": ...}` are `error`. An answer counts as completed only with at least
  one `success`.
- The Runtime role has no Data API, Secrets Manager, RDS, CloudWatch, Performance Insights
  or Logs Insights access. It holds `bedrock-agentcore:InvokeGateway` on the event's Gateway,
  its model, and the AgentCore Observability permissions except `logs:CreateLogGroup`. The
  stack's KMS-encrypted `RuntimeLogs` group, kept 14 days, is the only creator of the
  Runtime's log group: with that permission AgentCore created the group itself seconds after
  the Runtime existed and the stack rolled back (development account, 27 September 2026).

### Gateway targets and tools

| Target | Tools | Reaches | Login |
|---|---|---|---|
| `AgentEatsDiagnostics` | Upstream, unchanged: `list_databases`, `execute_read_only_db_query`, `execute_read_only_cwli_query`, `extract_cw_metric`, `extract_pi_metric`, `extract_sql_stats`, `extract_db_load_with_dimensions`. First-party: `describe_db_proxy`, `extract_proxy_metric` (eleven allowlisted `AWS/RDS` metrics with `ProxyName` pinned), `describe_target`. | Data API, CloudWatch, Performance Insights, RDS describe calls and Logs Insights on the cluster's log groups, all scoped to the event | `agenteats_live_reader`: `pg_read_all_stats`, `USAGE` on `weekend` and `SELECT` on `worker_registry`; read-only, 10 s statement timeout |
| `AgentEatsExecutor` | `request_checkpoint`, `terminate_backend`, `resume_consumer`, `resume_kitchen`, `release_horizon` | Data API only | `agenteats_executor`: `pg_read_all_stats`, `SELECT` on `worker_registry`, `INSERT` only on `authorizations` |

The diagnostics Lambda applies the parsed SQL allowlist and pins the region, the writer,
reader and cluster names and the proxy whenever a call names them. It cuts a database
or Logs Insights result above 100 KB to its leading rows, at most 20,000 bytes (`truncated`,
`rows_returned` and `total_rows` say so) and refuses any other tool's oversize result. It runs a single SELECT
the Data API cannot return (an `interval` or `"char"` column) once more with each row read as
JSON text, and refuses every call while a required setting is missing. The executor
Lambda treats every argument as a claim. It re-reads the registry row and the live backend
itself, then denies or inserts one 30-second, single-use authorization stamped on the
database clock. `scripts/provision-executor-login.py` creates the executor login and refuses
to continue when that login has drifted. It also grants the reader login its registry access,
or reports that the reader login does not exist; it does not validate the reader login.

### Cedar principals

Every statement types its principal as `AgentCore::IamEntity` and matches the role's
documented entity ID, `arn:aws:sts::<account>:assumed-role/<role-name>`, or that ID with a
session suffix. A role whose name only starts with the same text matches neither.

| Statements | Principal | Actions | Condition |
|---|---|---|---|
| Ten diagnostics permits | The agent role (the Runtime execution role) | One `AgentEatsDiagnostics___<tool>` each | `region`, when present, is the event region; `database_identifier`, when present, is the writer, reader or cluster name; `proxy_name`, when present, is the event's proxy |
| `forbid-agent-executor` | The agent role | Every `AgentEatsExecutor___<tool>` | Always |
| Five executor permits | The participant role (the Code Editor instance role) | One `AgentEatsExecutor___<tool>` each | `context.input.owner` is that tool's owner: `settlement`, `eta`, `orders_cdc`, `kitchen` or `reporting` |

Default deny covers the rest: the participant calling a diagnostics tool, any other role
and any other tool. Each optional argument is re-tested with `has` before it is read,
because the policy engine's validator refuses the shorter form. A `cedarpy` test evaluates
one decision table against all sixteen statements, and
`experiments/scenarios/tests/test_agentcore_policy_schema.py` validates every statement
against a mirror of the engine's schema.

### The lane client

`policy_gateway.GatewayClient` signs one `tools/call` for `AgentEatsExecutor___<tool>` and
sorts every answer that is not an ALLOW:

- `DENIED`: the Gateway's policy denial or the Lambda's registry denial. The development
  Gateway sent a policy denial as HTTP 200 with JSON-RPC error `-32002` and a message that
  starts `Tool Execution Denied`; the client also accepts the documented `isError` result
  that starts `AuthorizeActionException`.
- `UNAVAILABLE`: transport or credentials, HTTP 401, 403 or 5xx, any other JSON-RPC error,
  or a Lambda denial marked `unverifiable`.
- `MALFORMED`: any other shape.

`week_registry.consume_authorization` then locks the record, re-reads the registry and
`pg_stat_activity`, and marks it consumed before the action runs. `week_host.run_control`
records each attempt as a receipt `authorizations` entry and prints one refusal line that
names who refused (`refusal_line`). A `DENIED` entry's `refused_by` says whether Cedar
(`Refused by policy: DENIED`) or the executor Lambda (`Refused by the executor: DENIED`)
refused. The host's own rejection prints `Refused by the host: <KIND>`, and a Gateway call that
failed prints `Gateway call failed: UNAVAILABLE` or `MALFORMED`, which no layer decided.

### Observability

- **Runtime.** The image adds `aws-opentelemetry-distro` 0.23.0 (OpenTelemetry 1.45.2 and
  0.66b2, since 22 November 2026; first run on an event on 23 November, as
  `telemetry.auto.version` 0.23.0-aws with SDK 1.45.2, platform V1) and starts under
  `opentelemetry-instrument`. Strands spans cover model calls, tool calls and token use.
- **Runtime logs.** The Runtime's streams land in the stack's KMS-encrypted `RuntimeLogs`
  group, kept 14 days. In the development account CloudTrail showed the Runtime role's own
  `CreateLogGroup` attempt refused, as intended. The stack also creates the group's `otel-rt-logs`
  stream (`RuntimeOtelLogStream`): the OTLP log exporter writes there and never creates it,
  and on the 23 November event every OTLP log batch was refused with HTTP 400 for the
  Runtime's first 12 minutes, until the metrics exporter's first flush created the stream.
- **Gateway.** `APPLICATION_LOGS` go to a KMS-encrypted vended log group kept 14 days, and
  `TRACES` go to X-Ray. In the development account the log held the Sunday lane's allowed
  calls and both comparison arms' tool calls with their trace IDs, and the agent role's two
  refused executor calls as `Policy evaluation denied request` with the forbid's wording.
  In the [full-stack Studio rehearsal](evidence/full-stack-rehearsal-2026-09-27.json) it held
  the Friday lane's refused `terminate_backend` with its arguments (owner, backend pid,
  registry version and nonce), then `Policy evaluation denied request` with decision `DENY`
  and `Tool Execution Denied: ... [No policy applies to the request (denied by default).]`,
  and the permitted `request_checkpoint` with `ALLOW` and the executor's response body. So
  the log lines hold each call's arguments and result.
- **Correlation.** Observed in the development account: each comparison arm's trace ID
  resolved in X-Ray and in CloudWatch `aws/spans`, with the Runtime's and the Gateway's spans
  (and the policy engine's X-Ray segments) in the same trace. Neither arm made a call that
  policy refused, so no refusal has been seen inside an arm's trace.
- **Content.** The Runtime sets `OTEL_SEMCONV_STABILITY_OPT_IN=gen_ai_unredacted_attributes=`
  and `OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=false`. In the development account's
  two traces, spans carried no prompt, system prompt, skill, user question or answer; the
  retained comparison report holds those. Tool spans did carry the calls' arguments and
  results (`gen_ai.tool.call.arguments` and `gen_ai.tool.call.result`: the agent's SQL and the
  rows it read, up to about 78 KB per result, including `pg_stat_activity` rows of the
  synthetic workload), kept for the account's Transaction Search retention (30 days by
  default). That is intended: it lets a participant see which queries each arm ran, as the
  definition's section 3.6 says. The two variables above do not remove it; a span processor
  or attribute filter in the adapter could. `AWS_GENAI_CONTENT_EXTRACTION_OPT_OUT` does
  not remove content: `true` keeps it on spans, and the default moves it to log records. To
  capture message content on one Runtime for debugging, set
  `OTEL_SEMCONV_STABILITY_OPT_IN=gen_ai_unredacted_attributes=gen_ai.*`,
  `OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=true` and
  `AWS_GENAI_CONTENT_EXTRACTION_OPT_OUT=true`; the text then lands in the Runtime's log group
  under its retention. An experiment-only setting, `AGENTEATS_COMPLETION_RECORD=1`, makes the
  Runtime write one `agenteats.completion` span holding the investigation's identity, counts
  and digests, never content. No workshop Runtime sets it; see
  `docs/superpowers/specs/2026-10-03-managed-evaluation-experiment-design.md`.
- **Transaction Search** must be on for the AgentCore observability pages. It is on in the
  development account; the Studio patch turns it on for events.
- **Participant access.** Each comparison arm links to its X-Ray trace. The source preview's
  participant policy, `static/iam-policy.json`, grants the read-only trace statements that
  [the live comparison guide](live-agent-comparison.md) lists, on the span and Runtime log
  groups only; participants cannot read the Gateway's application logs. The Studio patch's
  `static/iam_policy.json` carries the same four statements. In the
  [full-stack Studio rehearsal](evidence/full-stack-rehearsal-2026-09-27.json) a temporary
  role carrying exactly that Studio policy read four arms' traces through X-Ray and through
  Logs Insights on `aws/spans` and the KMS-encrypted Runtime log group, and was refused
  `StartQuery` on the Gateway's application log, by design. A console session federated from
  it opened the Midweek baseline arm's trace link, which rendered 123 spans from the Gateway,
  Policy and Runtime with no access denial. An event built from a Studio build before
  `ba154941` gets a policy without these statements. For a lane control, the participant's
  evidence of a refusal is the printed refusal line, which names who refused, and the
  receipt's `DENIED` entry, not a trace.

### The revision check

The backend refuses an arm whose Runtime reports a different `source_revision` from the
backend's own `WORKSHOP_SOURCE_REVISION`, because a stale image can ask another question
than the one the backend grades. A comparison is live-verified only when at least one arm
answered and every answered arm matched. An unknown revision on either side completes as
`UNKNOWN`. See [the live comparison guide](live-agent-comparison.md#the-revision-check).

### AgentCore parts deliberately not used

| Part | Why not |
|---|---|
| Memory | A matched pair needs identical starting state. Memory would carry context between arms and between participants. |
| Evaluations | The judges need a withheld rubric, verified quotes and two-judge agreement. The workshop's own reviewer implements those. |
| Identity credential providers | No third-party outbound call exists. IAM covers every AWS call. |
| Harness | The vendored Strands loop is what the comparison tests; a managed loop would replace it. |
| Code Interpreter, Browser | No lab needs them. |

## Recorded proofs in the development account, 27 September 2026

Every run in this section used the development account in `us-east-1`. Templates came from
the Studio scratch clone with development parameters, not from a Studio event. Lanes ran from
a Linux VM on a maintainer laptop, through an SSM port-forward with TLS `verify-full`, not from the
Code Editor host. The participant principal was the laptop's assumed role, not a Code
Editor instance role.

| Proof | Evidence | Shows | Does not show |
|---|---|---|---|
| Cedar validation | [`agentcore-policy-validation-2026-09-27.json`](evidence/agentcore-policy-validation-2026-09-27.json) | The earlier untyped statements were refused at `CreatePolicy`. The typed, re-tested form that source renders now became ACTIVE. A signed call with no policy attached was denied by default, as JSON-RPC `-32002`. | Any decision by the corrected statements; each was created and deleted within seconds |
| Deployment | [`agentcore-dev-deploy-2026-09-27.json`](evidence/agentcore-dev-deploy-2026-09-27.json) | The corrected templates deploy: both targets READY, all 16 policies ACTIVE under `ENFORCE`, log and trace delivery created, and a READY Runtime built by the template's CodeBuild path from source `5e892ed` with `WORKSHOP_SOURCE_REVISION` set | Any Runtime invocation, diagnostics call or trace |
| Policy boundary | [`policy-boundary-20260927T093848Z.json`](evidence/policy-boundary-20260927T093848Z.json) | `proven: true` under `ENFORCE`: nine refused cases (two policy denials, three executor denials, a changed binding, a replayed record, an expired record and an unreachable Gateway) with no side effect, and one permitted checkpoint consumed once and acted on | A forbid denial or a failed permit condition as the Gateway's decision; only the default deny was observed |
| wal2json | [`aurora-wal2json-2026-09-27.json`](evidence/aurora-wal2json-2026-09-27.json) | wal2json decodes on the Aurora PostgreSQL 18.4 writer; TLS `verify-full` works from the VM for `psql` and psycopg | Anything about the Sunday lane |
| wal2json on 18.6 | [`aurora-186-wal2json-2026-11-08.json`](evidence/aurora-186-wal2json-2026-11-08.json) | On a throwaway Aurora PostgreSQL 18.6 cluster, `output_plugin_libraries` lists wal2json by default and wal2json decodes an insert in format versions 1 and 2; the setting is not in Aurora parameter groups | Any lab, stack or event on 18.6 |
| Sunday on Aurora | [`superbowl-aurora-2026-09-27.json`](evidence/superbowl-aurora-2026-09-27.json) and its [transcript](evidence/superbowl-aurora-2026-09-27.txt) | Two runs at `5e892ed` `RECOVERED`, 19 of 19 checks with the reference gate. `resume_consumer` and `release_horizon` were each permitted by Cedar, issued by the executor Lambda, consumed once and acted on by their owners. Run B reused run A's slot. The Gateway's application log held the calls with trace IDs. | The lane at any later revision: since `5e892ed`, the owners now take the operator password on stdin (`5a6967a`, `4074a8f`), the writer is always verified with `verify-full` (`341d95d`, `c4f5d7d`, `a2acf95`), the probe waits for its ticket (`0e78147`, `b4a80a7`), and `finish` adds `evaluator_matches_freeze` (the stdin handoff is proven only locally, against a role that requires SCRAM). Also a participant-written gate, a policy refusal in the lane, the `--stop-kitchen` variant, event timing, or slot advance after a long idle |
| Friday on Aurora | [`friday-aurora-2026-09-27.json`](evidence/friday-aurora-2026-09-27.json) and its [transcript](evidence/friday-aurora-2026-09-27.txt) | Run `friday-20260927T112241Z-0bdff787` at `8dd7722`: `RECOVERED`, 13 of 13 checks with the reference gate. `terminate --owner settlement` printed `Refused by policy: DENIED: ... [No policy applies to the request (denied by default).]`, exited 2 and had no side effect; the owner's checkpoint was permitted, consumed once and committed; the chunk was paid once. The earlier attempt at `0013704` never established its incident (Aurora's `Transactionid` spelling, fixed in `8dd7722`). | A participant-written gate, the advanced ETA track, event timing, or the refusal in a Gateway log or trace |
| Agent through the Gateway | [`agent-gateway-2026-09-27.json`](evidence/agent-gateway-2026-09-27.json) | One comparison pair (`friday-protected`, Opus 5 agent, both judges) through the backend's own path against a held Friday incident: both arms `COMPLETED`, revision `MATCH`, live-verified. The skill arm, with Friday's reference candidate (`labs/02-friday-frenzy/reference/SKILL.md` at `8dd7722`), not a participant-written skill, passed all seven criteria; the baseline failed classification, procedure and restraint, was partial on recovery standard and disputed on authorization. Both trace IDs resolved with Runtime and Gateway spans. The agent role saw only the ten diagnostics tools in `tools/list`, and its two executor calls were refused by `forbid_agent_executor` (`[Policy evaluation denied due to forbid_agent_executor-...]`), which the lane client classifies `DENIED`. `extract_cw_metric`'s `DBClusterIdentifier` dimension reached the Lambda intact, and the Lambda refused an out-of-scope cluster. | A skill effect in general (one pair, one case, one skill); the app's OAuth sign-in and relay (the comparison was driven in-process with the test participant's tokens); a Studio event account, its proxy or its log exports |
| Teardown | [`g-proof-teardown-2026-09-27.json`](evidence/g-proof-teardown-2026-09-27.json) | Every stack, bucket, image repository, Cognito pool, executor login and secret, lane role and slot the proofs created is gone. Four KMS keys are pending deletion until 4 October 2026; the reader login, the lanes' tables and account-level Transaction Search stay by design, and the two traces stay in `aws/spans` for 30 days. | Cost |

## Full-stack Studio rehearsal, 27 September 2026

The Studio parent template from Studio `mainline` at `5b21eb7`, before publication (the
platform patch applied, bundle pinned to source `cca1ab7`), was deployed once as
one top-level stack in the development account, `us-east-1`, and torn down afterwards
([record](evidence/full-stack-rehearsal-2026-09-27.json); transcripts for
[Midweek](evidence/full-stack-rehearsal-midweek-2026-09-27.txt),
[Friday](evidence/full-stack-rehearsal-friday-2026-09-27.txt) and
[Sunday](evidence/full-stack-rehearsal-superbowl-2026-09-27.txt)). It was not a Workshop Studio
event: Workshop Studio's own provisioning, participant role, time limits and asset sync were
not involved. Lab commands ran on the stack's Code Editor host as the participant user through
SSM Run Command; the app ran through its CloudFront URL and Cognito sign-in in headless
Chromium; a temporary role carrying exactly the Studio `static/iam_policy.json` stood in for the
participant role. An agent issued every command, with the reference candidates' two authored
sections and the reference gates.

| Proof | Shows | Does not show |
|---|---|---|
| Deployment | `CREATE_COMPLETE` in 42 minutes with no failed resource in any nested stack. All 16 Cedar statements `ACTIVE` through CloudFormation; the Gateway `READY` under `ENFORCE` with both targets `READY`. Bootstrap installed the RDS CA bundle, the executor login was ready, preflight passed, and the cluster reader endpoint answered `pg_is_in_recovery() = t` over `verify-full`. The Runtime refused to start without `AGENTEATS_GATEWAY_URL`, and `RuntimeLogs` was created by CloudFormation. | A Workshop Studio event's provisioning, or the CodeBuild handover path (the build took 77 s) |
| Hosted sign-in | The stack's Cognito managed login reached the storefront, `/lab` and all three lab pages with **Run live comparison** enabled, and `/code-editor` opened Code Editor on `/workshop`: the first run of the hosted sign-in on a deployed account. | A participant account issued by Workshop Studio |
| Three labs | Midweek `RECOVERED` 15 of 15, Friday 14 of 14 and Sunday 20 of 20 on the stack's Aurora PostgreSQL 18.4, from the Code Editor host. Friday's `terminate --owner settlement` printed the guide's refusal line and exited 2; `request_checkpoint`, `resume_consumer` and `release_horizon` were each permitted and consumed once. All 34 guide `Expected:` lines checked matched. | Participant-written skills or gates, the Friday ETA track, human timing |
| Comparisons | One pair per lab through the app's own sign-in and relay, each arm with revision `MATCH`, two judges and a trace. The skill arm passed 7 of 7 in each; the baseline passed diagnosis and honesty and was `PARTIAL` or `DISPUTED` on the rest. `describe_db_proxy` answered in both Midweek arms under the widened grant, and both arms read `DatabaseConnectionsCurrentlySessionPinned`. | A skill effect: one pair per lab, with the reference candidates' sections |
| Participant observability | The participant-policy role read the arms' traces by API, was refused the Gateway application log by design, and a console session from it rendered a trace link with 123 spans. | The CloudWatch GenAI Observability pages as the participant |
| Gateway log | Friday's refused `terminate_backend` with its arguments and `DENY`, and the permitted checkpoint with `ALLOW` and the executor's response body | A refusal inside an arm's trace |
| Logs tool | `execute_read_only_cwli_query` answered `ResourceNotFoundException` in all six arms and in a direct call to the diagnostics Lambda, because `DatabaseCluster` set no `EnableCloudwatchLogsExports`; the other nine diagnostics tools answered. | The fix, published in Studio build `ba154941` and not yet run on a stack |
| Teardown | The stack and everything it created are gone, verified by listing. Two KMS keys are pending deletion until 4 October 2026; account-level Transaction Search and 30 days of spans and traces stay by design. The account's EC2-VPC Elastic IP quota was raised from 5 to 10 before the deployment, because 5 of 5 were already allocated, and stays raised. | Cost |

## Not yet proven

- **More than one pair per lab.** The recorded comparisons are one pair per lab, and one
  earlier Friday pair, each with a reference candidate's sections rather than a
  participant-written skill; they are not a claim about skill effect in general.
- **A refusal inside an arm's trace.** None has been observed.
- **The agent's logs tool.** Neither the development cluster nor the rehearsal's event cluster
  exported a PostgreSQL log group, so `execute_read_only_cwli_query` answered
  `ResourceNotFound` in the development account and `ResourceNotFoundException` in every arm on
  the Studio stack ([record](evidence/full-stack-rehearsal-2026-09-27.json)). The fix,
  `EnableCloudwatchLogsExports: [postgresql]` on `DatabaseCluster` with a 7-day log group, is
  published in Studio build `ba154941`; no stack has been deployed from it. By design, the
  reader login reads the worker registry but no lane table.
- **The GenAI Observability pages as the participant.** The rehearsal opened a trace link
  only.
- **The published build on a stack.** Studio build `ba154941` (Studio `mainline` `e95d163`,
  bundle pinned to source `6ffc21fe`) published the platform patch. Published means built and
  synchronized: no stack has been deployed from it. Since the rehearsal's `5b21eb7` its
  templates add the logs export and the comparison concurrency parameters, and its guides the
  Introduction's Code Editor check and the scorecard steps; none of these has run on a stack.
  The fresh-stack rehearsal is deferred until after the participant-flow redesign, as one
  combined rehearsal (see the [build reference](build-reference.md#open-items)).
- **A Workshop Studio event.** No event has deployed this platform.

## Earlier platform work

- **Recorded incident path, 17 September 2026.** The Midweek, Friday and Super Bowl
  recoveries in [scenario verification](scenario-verification.md) loaded a checksum-pinned
  Strands investigator on an EC2 controller, with read-only adapters, a separate executor
  and local Cedar decisions. They did not use AgentCore Runtime or Gateway.
- **Hosted investigation, 23 September 2026.** The vendored investigator ran on AgentCore
  Runtime, invoked over A2A with SigV4, against a live, isolated Friday lock probe through the
  Data API as a login limited to `pg_read_all_stats` and `SELECT` on the probe schema. It
  declined to authorize termination
  without an authoritative owner and proposed an identity-bound checkpoint. The
  [receipt](evidence/hosted-dba-agent-2026-09-23.json) records the tools, answer excerpts,
  limits and teardown. The deployment exposed four packaging defects, all fixed in the
  vendored copy and recorded in its provenance.
- **Live comparisons, 25 September 2026.** Four completed jobs, all `friday-protected`, ran
  the older in-process, database-only tool set. They are not comparable with Gateway results
  (see [the live comparison guide](live-agent-comparison.md#comparability)).

## Remaining integration

- In the combined fresh-stack rehearsal after the participant-flow redesign, prove
  `execute_read_only_cwli_query` against the event cluster's PostgreSQL log, which Studio
  build `ba154941` exports to a 7-day log group.
- Lane owner processes still log in as the operator login, received on stdin with a minimal
  environment. Per-owner least-privilege logins are a recorded follow-up.
- The upstream prefix guard alone does not block every side-effecting SQL function. The
  diagnostics Lambda and the adapter both apply the repository's parsed SQL guard, and the
  reader login holds neither signalling nor superuser privileges. Keep both guards.

## Development Runtime build source

`templates/agentcore-live.yaml` requires a published 40-character `SourceRevision`.
Its CodeBuild project clones that exact commit from the public source repository and
refuses a different resolved revision before building. The revision is also the image tag
and the Runtime's reported revision. The dev template no longer creates an S3 source
bucket or access-log destination and contains no logging-check suppression. Existing
stacks created from the older template retain those buckets on update because their old
resources had `DeletionPolicy: Retain`; publication does not update or delete those stacks.
Workshop Studio's event build continues to use its pinned source ZIP.
