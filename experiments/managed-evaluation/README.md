# Managed evaluation experiment

Development-account experiment only. Its AWS run is parked, and participants never need it.
It tests whether the backend judges can run as an AgentCore Evaluations code-based evaluator
without changing their contract. The design is
`docs/superpowers/specs/2026-10-03-managed-evaluation-experiment-design.md`, and the
implementation plan that followed it is not kept in this repository.

This experiment is optional maintainer work. Participants use the existing live comparison
and do not need another scorer, scoreboard or AWS deployment to complete the workshop.
Finish the current correctness and capture fixes before any approved experiment run;
additional evaluator candidates and repeated-run studies stay outside the guided session.
The recorded experiment protocol and earlier evidence remain unchanged.

Nothing here runs in a Workshop Studio event. The experiment has its own Runtime
(`agenteats_mee`), role, Cognito pool, image repository and three-day logs, and it adds
temporary Cedar statements for its role only. The rehearsal Runtime, its role, the agent
role's Cedar statements, the rehearsal backend's store and Aurora's configuration and schema
are never changed. Each live incident runs the lab's normal lane on the rehearsal stack's
Code Editor host, so it writes what a participant's run writes: its workload rows in the
rehearsal Aurora, its run folder in the host's workspace and, for Sunday, the `orders_cdc`
slot.

`drive.py <lab>` refuses to start, before parsing its arguments, while `phase0/HALT` exists or
until `discovery-ids.json` records `"ready": true` exactly, which `deploy.py discovery` writes
only once the evaluator and the online configuration are both ready; a missing or malformed
record refuses too. The record can outlive that state: the HALT procedure below disables the
online configuration and leaves `"ready": true`. So, before the incident, the driver makes one
read-only `GetEvaluator` and one `GetOnlineEvaluationConfig` call for the record's
`evaluator_id` and `online_config_id`. The evaluator must be `ACTIVE`. The configuration must
be `ACTIVE` and `ENABLED`; when its Get names a results log group, that group must be the
record's `results_log_group`; and its `dataSourceConfig.cloudWatchLogs.logGroupNames` must
match the experiment Runtime's log group and `aws/spans`. The Runtime log group is the
`RuntimeLogGroup` in `runtime-outputs.json`, which must be
`/aws/bedrock-agentcore/runtimes/<RuntimeId>-DEFAULT`. The configuration must select the
experiment service, sample every session without filters, and use the recorded evaluator
when that optional field is returned. Each refusal says what
to do. The driver then sends nothing to the host until its settings, the checkout's
revision, the account, the experiment Runtime's identity, state and revision, the evaluation
resources, the host instance, the test participant's sign-in, its own backend's readiness,
the reviewer's locked digest and a second check of the checkout all pass. The host check
proves one running instance in the rehearsal cluster's VPC, not specifically the Code Editor
host; the operator's `MEE_HOST_INSTANCE_ID` carries the rest. The driver then binds the lane
by run ID: `start` only where the lab's current run is none, stopped, expired or finished,
with `--expected-run` naming that run, or `none` when there is none. The run ID that a
successful `start` prints (`Live Aurora traffic started: <run>`, `Live Friday traffic
started: <run>`, `Live Sunday traffic started: <run> (...)`, exactly one ID of the lab) is
the driver's proof of ownership. `inject`, the wait and the final `stop` name that run only,
also after any failure, `SIGTERM`, `SIGHUP` or `SIGINT`.

One handler covers `SIGTERM`, `SIGHUP` and `SIGINT` for the driver's whole run. The first
signal stops the work: `SIGTERM` and `SIGHUP` raise `SystemExit`, and `SIGINT` raises
`KeyboardInterrupt`. From then on, and from the moment the incident's own steps end or fail,
every further signal is only recorded, so the status reads and the `stop`, retries included,
run to their end. A signal at any point between `start` and the end of the cleanup leads to
the cleanup; a test delivers `SIGTERM` at every line of the incident and checks it. The
cleanup can still miss a run: if `start` was sent and not refused, the driver got no run ID
from it, and the two status reads described below infer none, the driver stops nothing and
adds no note, and any run `start` created lives until its 45-minute expiry. So after any
failed or interrupted incident, run `status <lab> --json` on the host and stop a run left
there by hand with `live <lab> stop --expected-run <run>`. The requested exit status wins:
once the cleanup has ended, the driver exits with 128 plus the first signal's number. If an
error began the cleanup, or the cleanup failed, the exception that carries it is printed to
standard error first, with a note naming the signal. A signal ignored when the driver starts,
such as `SIGHUP` under `nohup`, stays ignored.

If the lane refuses `start` with "The live run changed", nothing was created and nothing is
stopped. If `start` fails any other way, the driver reads the status twice, 30 s apart, and
stops the current run only when both reads name the same run, it is not the run seen before
`start`, and its ID timestamp is not earlier than the second in which `start` was sent; that
stop is recorded as inferred in `ownership.jsonl`. A `stop` refused because a surviving command
holds the lane's lock ("Another live command is running") is retried with backoff for two
minutes; any other failed read or stop is retried once, and a final failure names the run ID so
the operator can stop it by hand. A cleanup error is attached to the original exception as a
note. A command the driver abandons is cancelled and awaited first. Whether SSM's cancel kills
the lane's Python process, and so releases its command lock, is unverified and must be confirmed
on the host during the first live run. So is the first `start`, which connects to Aurora as the
`participant` user, with `HOME` set so the lanes find `~/.pgpass`.

Accepted residual race: a foreign run created after a failed `start` and before the cleanup's
first status read cannot be told from ours and would be stopped. The experiment accepts this
because one operator uses the rehearsal host.

Before any AWS call, `git rev-parse HEAD` must be `MEE_SOURCE_REVISION`, and
`git status --untracked-files=all` must show no modified, staged, deleted or untracked file
under `backend/`, `workshop/`, `agents/`, `labs/` or `experiments/managed-evaluation/`,
whatever `status.showUntrackedFiles` says. That covers only what git compares. Files git
ignores, through `.gitignore`, `.git/info/exclude` or `core.excludesFile`, are not compared,
with one exception: any `*.so` or `*.pyd` file under those paths refuses, because Python
imports an extension module ahead of a `.py` file of the same name. A tracked file marked
assume-unchanged or skip-worktree (a lowercase or `S` tag in `git ls-files -v`) refuses too,
because `git status` cannot see a change to it. The driver then reads the experiment Runtime
once with `GetAgentRuntime`, for the `RuntimeId` in `runtime-outputs.json`, which must be the
Runtime its `RuntimeArn` names, and requires it to be `READY` with `WORKSHOP_SOURCE_REVISION`
equal to `MEE_SOURCE_REVISION`. The Runtime's variable records the revision it was deployed
with, not the contents of its image.

`main` sets `sys.pycache_prefix` to a fresh temporary directory before the backend is
imported, so the backend loads no stale `__pycache__` bytecode from the checkout; `drive.py`'s
own `guards`, `host_lane` and `deploy`, with the modules `deploy` imports, are imported before
that, with the interpreter's usual cache (see Known limits). The backend the driver imports
must come from this checkout's `backend/`. The source check runs
again once the backend is imported, before anything reaches the host, and once more when the
comparison returns. The backend loads the judges' reviewer, `workshop/skill-study/review.py`,
again for every judge call. The driver checks the file against the SHA-256 that the
`artifacts` map of `workshop/skill-study/lock.json` pins for it, once before the incident and
again at every load, and runs exactly the bytes it checked; a load that does not match fails
that judge call. After the comparison, the report's `skill_sha256` and `rubric_sha256` must be
the digests of the lab's reference skill and rubric at `MEE_SOURCE_REVISION`.

The driver's backend takes the report's `lane_run_id` from the driver, not from the operator's
own workspace: it names the run `start` printed, for that lab only, from the moment the driver
has seen that run establish its incident until cleanup begins, and nothing otherwise. After
the comparison, the report's `lane_run_id` must be that run, and a fresh read-only status
read, recorded as `state_after_comparison`, must still show that run in state `incident`. A
stop by someone else, a second lane, or the 45-minute expiry during a long comparison shows
there.

Each summary in `incidents.jsonl` records `driver_revision`, `runtime_source_revision`,
`report_lane_run_id`, `lane_run_id_match`, `state_after_comparison`, `worktree_clean` (true
only when all three source checks passed), `skill_sha256_match`, `rubric_sha256_match`,
`reviewer_sha256_match` (every judge's load matched the lock) and `refusals`, one message per
failed check. The summary is appended only after the stop, with `lane_stopped` and, when the
stop failed, `lane_stop_error`, so no record leaves out whether its run was stopped. A failed
check then fails the run with a refusal naming every entry of `refusals`; a failed stop is
raised as itself, with the refusals as notes. A comparison interrupted after its summary was
built is still recorded with its stop's outcome. One interrupted before then is not recorded;
its report stays in `comparisons/`. Pass a request ID to `discover.py` only when its summary's
`refusals` is empty and `lane_stopped` is true.

Every `deploy.py` command first requires the caller to be an assumed session of exactly
`MEE_MAINTAINER_ROLE_ARN`, because the archive bucket denies every other principal. `archive`
then writes and reads back `phase0/_probe.json` with the archive key and records
`"probe": "ok"` in `archive-outputs.json`. S3 server access logs for the archive go to a second
bucket in the same stack (`AccessLogsBucket`, prefix `archive/`), encrypted with SSE-S3 because S3
delivers access logs only to such a bucket, and expiring with the archive. Only the maintainer's
role and S3's log delivery reach that bucket. After the probe, `archive` reads the archive's logging
setting back and fails unless it names that bucket and prefix.

Order: `deploy.py check`, `package`, `archive`, `runtime`, `build_image.sh`, `runtime --image-uri`,
`cedar`, `runtime --image-uri --preflight-minutes`, `preflight.py`, `runtime --image-uri`
again to close the window, then `preflight.py --expect-refused`, `participant`, `discovery`,
`drive.py <lab>` and `discover.py`. Once the Runtime exists, `runtime` refuses to run without
`--image-uri "$MEE_IMAGE_URI"`, because an empty image would delete the Runtime and its log
group. Closing the window does not revoke credentials already issued, so
`preflight.py --expect-refused` passes only when all of these hold: its own assumption is
denied with `AccessDenied`; at least one earlier evidence file exists and every earlier
file is readable; every credential set an earlier file recorded has expired; and the
role's `MaxSessionDuration` (IAM's default of one hour; the template does not set it) has
passed since the latest recorded window end, which some earlier file must have recorded.
Each bound carries two minutes of clock skew, so with the default the wait after the
window's end is about 62 minutes. A run killed after it started assuming leaves a file
with `assumed: true`, its window end and no expiry; that window end bounds it. Raw evidence
stays in `.local/managed-evaluation/` and the private archive.

Recovery from a killed `--expect-refused` run: a record with `assumed: true`, no expiry and
no window end makes every later refused check fail as `earlier_unreadable`. Inspect the file.
Confirm with `iam get-role` and CloudTrail `AssumeRole` events for the experiment role that
no assumption succeeded at that time. Move the file out of
`.local/managed-evaluation/phase0/` into a sibling `quarantine/` folder, and never edit it.
Then rerun.

`deploy.py discovery` refuses to start while `phase0/HALT` exists, before any AWS call. It
records its progress in `discovery-ids.json` (mode 0600). Every write replaces the record
atomically: the text goes to a 0600 temporary file in the same folder, is flushed to disk and
is renamed over the record, so a reader sees the old record or the new one, never part of
one. Before each create it saves an intent there (the name, a fresh UUID client token and the
request time) and passes that token to `CreateEvaluator` or `CreateOnlineEvaluationConfig`.
The returned ID is saved next, in the same write as the results log group the create response
names, if any, as `created_results_log_group`. Creation is asynchronous, so it reads
`GetEvaluator` every 10 seconds, for at most 10 minutes, until the evaluator is `ACTIVE`, and
only then creates the online configuration, which it reads the same way until it is `ACTIVE`
and `ENABLED` and its results log group is known.

Each read also compares the resource's settings with the request, exactly, with no
normalization. For the evaluator these are its name, description, level, Lambda ARN and Lambda
timeout. For the online configuration they are its name, description, sampling percentage,
filters, service names, log groups, evaluators and execution role. A missing filter list reads
as no filters, so any filter refuses. The description, the Lambda timeout, the evaluators and
the execution role are compared only when the Get returns them, because the service model
marks them optional in its output; any other missing setting refuses. A refusal prints the
expected and the observed value; if they differ only in form, such as a normalized ARN or log
group name, the check needs updating. The results log group is the one the configuration's
Get names. When the Get names none, the one its create returned stands in, and a Get and a
create that name different groups refuse. The record keeps each resource's last status, the
evaluator's `lockedForModification`, the configuration's execution status and failure reason,
`results_log_group` and `results_log_group_source` (`GetOnlineEvaluationConfig`,
`CreateOnlineEvaluationConfig`, or empty when neither named one). It says `"ready": false`
until both resources are ready, and only then `"ready": true` with `ready_at`. A status that
cannot become `ACTIVE` (`CREATE_FAILED`, `UPDATE_FAILED`, `DELETING`, or `ERROR` for the
configuration) or the deadline stops it with that status recorded; after a deadline, a rerun
keeps waiting.

A rerun resumes from the record, and a record that is already ready is refused. A record that
is not a readable JSON object is refused after the read-only identity and target checks every
`deploy.py` command makes, before any create, CloudFormation or evaluation call, and is left
as it is; the message gives the recovery. A rerun first reconciles every intent that has no
ID, which a lost create response leaves behind: it lists every page of evaluators or online
configurations for the exact name `mee_echo` or `mee_echo_online`, adopts a single match,
whose settings every later read checks, refuses two or more, and otherwise retries the create
with the same client token. A create that raises `ConflictException` keeps its intent and
asks for a rerun, which reconciles it the same way. A recorded ID that a Get reports as not
found stops the run: rerun if the resource was created moments ago, otherwise follow the
deletes the message names. Discovery never adopts or deletes anything else, and no message
names a client token.

Reconcile before any retry or delete. If a delete is needed, delete the online configuration
before the evaluator, because an evaluator that an enabled online configuration references is
locked. Resolve every intent that has no ID before removing the record: run
`ListOnlineEvaluationConfigs` for `mee_echo_online` or `ListEvaluators` for `mee_echo`, and
delete whatever it lists. Remove `discovery-ids.json` only once no name it holds as such an
intent is listed. A failed status, a ready record, an adopted resource whose settings differ
and a duplicate name each give the deletes in that order.

`discover.py <request_id>` archives each arm's exported records under its validated name
(`baseline`, `skill` or `<other>`) and writes a summary with no content. A comparison that
names an arm more than once is refused before any query. Its isolation verdict is
structural, not marker-based. Message content is any of the OTel GenAI
attributes `gen_ai.input.messages`, `gen_ai.output.messages`, `gen_ai.system_instructions`,
`gen_ai.prompt` and `gen_ai.completion`; an event named `gen_ai.system.message`,
`gen_ai.user.message`, `gen_ai.assistant.message` or `gen_ai.choice`; or, inside a log-record
`body` at any nesting (stringified JSON included), a `messages`, `content` or `message` field
with a non-empty string or list, or a `role` of system, user or assistant. Tool I/O is
`gen_ai.tool.call.arguments` and `gen_ai.tool.call.result`, a `gen_ai.tool.message` event and
a body `role` of `tool`, and only two contexts turn message content into tool I/O. In a
tool-execution record, the fields where Strands puts the tool's arguments and result (the
`gen_ai.choice` event, `gen_ai.input.messages` and `gen_ai.output.messages`) are tool I/O,
and every other content field stays content; a record is one when its
`gen_ai.operation.name` is `execute_tool`, or, only when it has no operation, when its span
name starts with `execute_tool `. In a tool scope, an entry of an `events` list named
`gen_ai.tool.message` or a body entry with role `tool`, the body's `messages`, `content` and
`message` fields are tool I/O until a nested system, user or assistant role, or a message
event, makes them content again. Tool I/O in shared groups is reported separately under
`tool_io_in_shared_groups`. It is the rehearsal Runtime's documented behaviour
(`docs/agent-platform-status.md`, *Content*), not a violation.

Per arm, `isolation` is `violation` when a message-content field, or one of the answer, skill,
system-prompt or user-prompt markers, appears in a record from `aws/spans` or any group other
than the experiment Runtime's. A marker found there only inside tool I/O fields, such as a
tool result that quotes the answer, is still a violation and halts; the HALT reason labels it
`marker_in_tool_io_only:<name>` instead of `marker:<name>`. Otherwise the verdict is
`isolated` only with positive evidence, and `unverified` when any of it is missing:
- its status is not `COMPLETED`, `ERROR` or `INTERRUPTED`;
- the arm was not queried by both its trace and session IDs (it has no session ID, or its
  missing trace ID left it queried by session ID alone);
- a query window was truncated, or a row came back without `@ptr`;
- a record from a shared group did not parse, or was cut short by the walk's depth limits
  (8 levels of nesting, 4 levels of JSON inside strings; `depth_bounded_by_group`);
- no parsed `aws/spans` record carries the arm's trace ID, exactly, as its top-level
  `traceId` (`spans_records_with_trace` is 0);
- it completed and has no runtime record.

A missing marker never produces `isolated` by itself. The run's verdict is the worst arm's.
`coverage` records how each arm was queried (`trace+session`, `session` or `none`).

The secret scan counts value patterns, never the matches, and, under `secret_keys`,
credential-named keys in every decoded object, never the values. Among the value patterns,
`password_assignment` matches any name ending in `password` or `passwd`, so `PGPASSWORD=`
counts, and `client_secret_assignment` matches names such as `COGNITO_CLIENT_SECRET=`. A key is
split at camelCase boundaries, so `AWSSecretAccessKey` becomes `aws_secret_access_key`; it is
lower-cased, and runs of `-` and whitespace become `_`. It counts when it, or its last dotted
segment, is one of `password`, `passwd`, `secret`, `secret_string`, `secret_key`,
`secret_access_key`, `aws_secret_access_key`, `session_token`, `aws_session_token`,
`security_token`, `api_key`, `apikey`, `access_token`, `refresh_token`, `id_token`,
`auth_token`, `token`, `authorization`, `private_key`, `client_secret`, `credential` or
`credentials`. It also counts when that segment ends with `_secret_access_key`,
`_security_token`, `_session_token`, `_client_secret`, `_access_token`, `_private_key`,
`_secret_key`, `_auth_token`, `_api_key`, `_secret`, `password` or `passwd`. There is no bare
`_token` suffix, so pagination cursors and token counters do not count. A key counts only when
its value is a non-empty string, a number or a non-empty object.

Each arm is judged before its records are archived, so the first arm found in violation
writes `.local/managed-evaluation/phase0/HALT` before its own archive, before any later arm is
queried and before any on-demand `Evaluate` call. The file is created exclusively
(`O_EXCL`, mode 0600) and holds the reason, the request ID and the time, with no content; an
existing file, or a link in its place, is kept and never followed. The run then skips every
on-demand call, prints the instruction to disable the online configuration
(`UpdateOnlineEvaluationConfig executionStatus=DISABLED` on `discovery-ids.json`'s
`online_config_id`), and exits non-zero. It prints that instruction even when a later step
fails, and says HALT `already existed` when this run did not create it. While the file
exists, `drive.py`, `deploy.py discovery` and `discover.py` refuse to start
(`guards.require_no_halt`). The other `deploy.py` commands, `preflight.py` and
`build_image.sh` do not check it, because `deploy.py runtime`, which closes the trust window,
and the teardown must still run during a HALT. Clear it only after the maintainer has reviewed
the cause: move the file to `.local/managed-evaluation/quarantine/`. Never delete it.
Disabling the online configuration leaves `discovery-ids.json` at `"ready": true`, so
`drive.py` reads the configuration before each incident and refuses until it is `ENABLED`
again. Re-enabling it (`UpdateOnlineEvaluationConfig executionStatus=ENABLED`) is the
maintainer's step after that review.

Teardown, after the archive is verified, deletes every `dat432-mee-*` stack except
`dat432-mee-archive`, which is retained with its two buckets, key and policies until the archive
expires, and the evaluator resources: the online configuration first, then the evaluator.

## Known limits

- An arm is `isolated` only when an `aws/spans` record carries its 32-hex trace ID as
  top-level `traceId`. AWS documents the field and the rehearsal Runtime's trace IDs were
  found in `aws/spans`, but no raw record has been read; if the live form differs, or the experiment
  Runtime's spans reach only its own log group, every arm is `unverified`, so read one
  archived `aws/spans` record on the first live run.
- On the host, the first live run must confirm that SSM's cancel ends the lane's Python
  process and frees its command lock, and that `start` as `participant` finds `~/.pgpass`. If
  a cleanup `stop` still fails with "Another live command is running" after its two minutes
  of retries, a command the driver cancelled is probably still running: wait for it to end,
  then stop the run by hand.
- In discovery, the first live run must confirm that a retried client token returns the same
  resource, that List shows a resource still `CREATING`, that a not-found read just after a
  create is only a delay, that `GetOnlineEvaluationConfig` returns `outputConfig`
  (`results_log_group_source` shows which call named the group), and that the service
  returns ARNs and log group names exactly as sent. Settings are compared exactly, so a
  refusal there may mean one of these assumptions is wrong: read its expected and observed
  values before deleting anything.
- Discovery and the driver do not compare the online configuration's `rule.sessionConfig`,
  `insights` and `clusteringConfig` or the evaluator's `kmsKeyArn`, because the request sets
  none and the service may fill in defaults. A stale resource that differs only there would
  pass; record their values on the first live run and decide then.
- `deploy.py discovery` accepts any `--service-name` that starts with `agenteats_mee.`, but
  `drive.py` refuses a configuration that does not select exactly `agenteats_mee.DEFAULT`.
  Pass `--service-name agenteats_mee.DEFAULT`.
- `drive.py` imports `guards`, `host_lane` and `deploy` before it sets its private bytecode
  cache, and `discover.py` sets none, so either can load stale `__pycache__` bytecode when a
  source file's modification second and size match an old one. Run both with
  `PYTHONPYCACHEPREFIX="$(mktemp -d)"` in front of the command.
- Right after the online configuration is re-enabled it can read `UPDATING` (or `CREATING`),
  and `drive.py` refuses with the discovery teardown advice. For those two states, wait and
  rerun `drive.py`; tear down only for a failed state.
- A signal that lands while one of the backend's asyncio tasks is running its own code,
  rather than waiting on the Runtime, can skip that Runtime session's stop request. The lane
  is still stopped, but the session may go on investigating until the Runtime ends it; treat
  that comparison's usage as unknown.
- Between the comparison's return and its summary, the driver reads the lane's status over
  SSM, which can take minutes. A signal or an unexpected error in that window still stops the
  run but writes no `incidents.jsonl` row, and the report stays in `comparisons/`; do not
  pass that request ID to `discover.py`, and rerun the incident.
- `state_after_comparison` is read after the judges finish, so the lane must still show
  `incident` then. On Sunday, the incident wait (up to 15 minutes), the comparison (about 15
  minutes in rehearsal) and the judging can approach the workers' 45-minute lifetime; an
  expired lane refuses the incident, never passes it wrongly, so rerun it.
- After the first signal, later signals are only recorded until the cleanup ends, and a
  `stop` against an unreachable host can take over half an hour. `kill -9` is the only faster
  way out; after it, run `status <lab> --json` on the host and stop the run by hand.
- Two design changes are deferred: the driver swaps the backend's module-level
  `read_reviewer` for its checked loader instead of passing the loader in, and `deploy.py`
  keeps the stack commands and discovery's state machine in one file of about 1,150 lines.
  The swap works only while the backend looks the loader up at each judge call, as it does
  now; recheck that after any backend change, or the reviewer check could stop applying
  without an error.
