# Live AgentEats Agent comparison

The AgentEats Agent is the participant-facing name for the contributed
vendored investigation agent. Baseline is an experimental condition, not another
agent: both conditions use the same agent, model, tools and configured Aurora
target. The baseline loads no operating skills. The skill condition loads the
participant's scenario skill. Friday's operating procedure incorporates the contributed settlement-protection study.

The participant path must investigate live Aurora. The old `skill-study.py`
frozen-evidence experiments remain archival research and must not populate the
participant comparison or be offered as a selectable reference. A new comparison
starts empty. Preserve every actual answer, tool observation, grade and failed
attempt; do not prescribe an uplift or substitute a successful recorded run.

Lead with a headline, and beside it, in Evaluate's left panel, each criterion's agreed result
per arm with a line of what it teaches; then fold separate **Without skill** and **With skill** scorecards with one column
per attempt (R1 through R5), criterion grades and a strict verdict. Keep supporting
answers and review reasons expandable. Distinguish incomplete or disputed grades
from failures and passes. Recommendation quality never establishes recovery: the
participant's executed recovery stays a separate row, filled only from their live
receipt for the comparison's own live run.
[Evaluation metrics](evaluation-metrics.md) defines the criteria, grades, run result,
headline, delta table and row 5b for participants, rendered from the rubrics below.

The shared learning loop adds an optional `eval_freeze` filename to the existing start
request. Within the notebook it is required: the participant loads the current frozen package.
The backend confines and validates that file and its authored hashes, pins the rubric and
dataset digests in `eval_package`, and grades both arms with that rubric. It sends no rubric
to the agent. Before and after each arm it verifies that the same incident is still live;
stopped or replaced runs retain failed attempts. One pair runs on a continuing incident,
not identical restored snapshots or all development contrasts. See the
[skill-evaluation playbook](skill-evaluation-playbook.md).

## Fast track: one ungraded run

Friday's and Sunday's Fast track sends `mode: "fast_track"` (one pair, no `eval_freeze`; the
request model refuses anything else). The job runs only the skill arm, on the participant's live
incident, with the same model, tools and limits, and sends nothing to a reviewer; it ends
`COMPLETE` with the phase "The agent answered. A fast-track run is not graded." Its report carries
`mode: "fast_track"`. The agent-calls feed reads it as it reads a comparison's running row, and the
host's live verbs wait for it as for a comparison, so the incident does not change under the
agent. `GET /agenteats/agent/fast-track/lab/<lab>` lists these runs (id, status, start and the
live run they investigated). They are kept apart from the comparisons: the comparison list, the
first-arm alternation and the learning loop (`EvalLoop.comparison_jobs`) never count one.

## Where the reviewers run

The backend scoring path remains the deployment default. The optional
[AgentCore Evaluations path](managed-evaluations.md), selected with CloudFormation's
`EvaluationProvider=agentcore`, runs the same shared reviewer requests in two code-based
evaluators. Its direct input comes from the completed, revision-matched investigation;
no Runtime prompt or answer capture is enabled. Each reviewer has one bounded call within
its own five-minute Lambda. Full reviews are retained privately and verified before entering
the same report. A failed or missing review stays incomplete, with no provider fallback.
This path is implemented and locally tested; matching deployed scores and Sunday timing
remain required before participant use.

The headline asks **Did my skill improve the agent's advice?** and counts passing checks.
**All seven checks** remains the stricter whole-run result. Open **Scorecards** for quotes
and traces. **Reviewers disagree** means the check did not pass.

## Against the participant's own incident

Compare against the participant's own live incident. Run `scripts/workshop.py live <lab>
start` and `inject` first, where `<lab>` is `midweek`, `friday` or `sunday`, and run the
comparison while `inject`'s incident holds. Each lab's live-operations guide then covers the
repair and `stop`: [Midweek](../labs/01-midweek-munch/live-operations.md),
[Friday](../labs/02-friday-frenzy/live-operations.md) and [Sunday](../labs/03-super-bowl-sunday/live-operations.md). The agent
must report evidence it cannot reach as a gap: the Midweek services' Hikari pools, Friday's
payout provider and Sunday's kitchen ledger. A healthy database stays absent evidence; the
comparison never creates or replays an incident itself.

## Order and timing

A comparison runs 1, 3 or 5 pairs; the backend refuses any other count, and one pair is the
default. Within a pair the two arms run at the same time, each in a fresh Runtime session with
the same model, tools and limits, and each answer is reviewed as soon as it arrives. The arm
sent first alternates so neither arm always has the first invocation: odd pairs send the
report's `live.first_arm` first and even pairs the other arm. The two invocations are sent one
after the other and then investigate together, so `first_arm` and `order` record the order of
sending, not of running. `first_arm` is the
baseline when the participant's earlier retained comparisons of the same lab, including failed
and interrupted ones, are even in number, and the skill otherwise, so a participant's
successive five-pair comparisons reverse the three-to-two split of starting arms. Each row
records `order`, its position within its pair (1 or 2).

Two backend settings bound the work:

| Setting | Values | Default | Bounds |
|---|---|---|---|
| `WORKSHOP_COMPARISON_PAIR_CONCURRENCY` | 1 to 5 | 1 | Pairs of one comparison that run at once, never more than its pair count. The report records the effective value as `live.pair_concurrency`. |
| `WORKSHOP_COMPARISON_JUDGE_CONCURRENCY` | 1 to 8 | 2 | Judge calls running at once across every comparison the backend runs. They run on a pool of that many dedicated workers, so a call a stopped comparison left running still holds its worker, and the backend's other thread work never waits for a judge. |

Any other value, including an empty one, stops the backend from starting. The admission limit
is unchanged: two comparisons at once in all, one per participant, four a minute in all and
two a minute per participant.

The judges read only the recorded answer and its observations, never the database. Both
judges review an answer at once, within the judge-call bound, and an answer is judged while
the other arm, or another pair, investigates. Reviews are recorded in the judges' fixed order,
whichever finishes first. Attempts running at once share the participant's access token: the
backend reuses it while it stays valid for at least five more minutes and lets one attempt at
a time refresh it, and each comparison holds only its own participant's token. While arms
run, the phase names each pair and the arms it is investigating ("with and without" while both run). Interrupting a
comparison, or a failure that stops it, makes the backend stop waiting for every pending
attempt and review, and pairs still waiting for a slot never start. An abandoned attempt is
recorded as `ERROR` with `error_type` `Cancelled` and `usage_unknown: true`, and the backend asks
the Runtime to stop its session with StopRuntimeSession, using the participant's token, recording
`session_stop` (`STOPPED`, `NOT_FOUND` when the session had already ended, or `FAILED_<error>`);
at shutdown it waits for these requests before it exits. An attempt a backend restart abandoned
is marked the same way with `session_stop: NOT_REQUESTED`, because the token is not retained. A
judge call already running is retained as `CANCELLED` with unknown usage; if it returns while the
backend runs, its usage replaces the unknown, and its review grades nothing. A queued judge call
is cancelled and costs nothing. Any other failed attempt keeps its own error on its row. The 29 September event at `70b4d4e6` observed `STOPPED` after the Sunday baseline
transport timeout using the refreshed participant token. Explicit user interruption is still
unproven in an event.

A transport failure, including a read timeout or disconnected response, also requests a
session stop and records unknown usage instead of zero. Returned, verifiable usage stays
recorded even when an answer is rejected. A judge transport failure records unknown usage;
its absent review is not a failing grade or necessarily an invalid review.

The Runtime's 660-second deadline includes Gateway setup and assembly, with at most 15 more
seconds for Gateway cleanup, inside the backend's 720-second response wait. Its Bedrock
client allows a 120-second read gap and at most two total request attempts. A deadline keeps
partial observations and an incomplete result; it never fabricates a completed answer.
The Runtime omits the vendored audit-record parsing hook: answers already live in receipts,
and disabling its logger did not skip its synchronous regex scan. A whitespace-heavy answer
can block that scan and the event loop. Retry and continuation behavior remain unchanged.
The event at `70b4d4e6` still timed out after emitting final-answer telemetry
([record](evidence/hosted-event-acceptance-2026-09-29.json)), and the 21 October 2026 test
event showed why: Sunday's run without the skill returned its answer in the Runtime log 365
seconds after the backend's request, the backend never received it, and its read timed out at
720 seconds. The request crosses the event VPC's NAT gateway and sends no bytes until the agent
answers, and a NAT gateway drops a flow idle for 350 seconds. The backend now opens the
invocation with TCP keepalive (`keepalive_options`: probes every 30 seconds after 60 idle
ones), as the NAT gateway troubleshooting guide advises. A new Sunday comparison longer than
350 seconds on a deployed event must confirm it; on the same event the hot-updated backend's
invocation socket showed `timer:(keepalive,...)` in `ss -o` while a comparison ran.

A 502, 503 or 504 from the Runtime's front end before any answer is retried once in a new
session (`RUNTIME_ATTEMPTS`, `GATEWAY_ERROR`): on the 21 October test event a Midweek run got
a 502 after 28 seconds while its container kept investigating. The abandoned session is
asked to stop, and the arm runs again only once the Runtime confirms it (`STOPPED` or
`NOT_FOUND`), so two sessions never read the incident at once; an unconfirmed stop leaves the
failure final, with its outcome in the row's `session_stop`. A retried row keeps the abandoned
session in `earlier_attempts` with its stop outcome and any usage it reported, and
`usage_summary` counts each one as a failed agent call beside the row's own call, totals its
reported usage with the rest, and counts it as unknown only when it reported none. Every row
keeps a numeric `elapsed_seconds` throughout, as the app's report schema requires. Every other
failure, a throttle included, is final.

Both arms cache their prompt. The adapter builds the model with
`cache_config=CacheConfig(strategy="auto")` (Strands 1.51.0), which adds a Bedrock cache point
after the newest message, so each turn reads the instructions, the skill, the tool definitions
and the earlier results from the cache. Before it, input was 96% of an investigation's tokens
(`docs/evidence/model-usage-2026-10-06.md`). Bedrock reports cached input apart from
`inputTokens`, as `cacheReadInputTokens` and `cacheWriteInputTokens`, priced at a tenth and at
1.25 times the input price, and `usage_summary` carries all three. Evaluate shows them under the
results table in one sentence (`tokenUseSentence`): each arm's input and output tokens, the
reviewers' tokens and the agent's cache reads and writes, and a lower-bound note when a call's
usage is unknown. A report without `usage_summary` shows no sentence. `test_agentcore_adapter.py` holds
the setting and the cache point the pinned model sends.

Inside the Runtime, a model call can also fail partway through its stream. On the 22 October
2026 test event 3 of 23 `ConverseStream` calls in 10 minutes ended with
`serviceUnavailableException` ("Bedrock is unable to process your request"), raised as an
`EventStreamError` inside the response stream where botocore's own retries do not apply.
Strands retries only a throttle, so each one ended its agent run as
`EventLoopException:EventStreamError`. The adapter now gives the agent
`TransientModelRetryStrategy`: a failed model call is sent again, with the same messages,
when its error code is `serviceUnavailableException`, `internalServerException` or
`modelStreamErrorException` (or a throttle), up to six attempts in all with 2, 4, 8, 16 and
30 second delays, at most 60 seconds inside the 660-second invocation budget. A run that still
ends on such an error reports the Bedrock code after its type names
(`EventLoopException:EventStreamError:serviceUnavailableException`), and the backend runs that
arm once more in a new session, as it does after a 502, 503 or 504 (`TRANSIENT_MODEL_ERROR` in
`live_comparison.py`, which also accepts the bare `EventStreamError` an older Runtime reports
and the bare `ServiceUnavailableException` of a call Bedrock refuses before its stream starts);
the failed session stays in `earlier_attempts` with the usage it reported. Before that second
run the backend waits `MODEL_RETRY_PAUSE_SECONDS` (45), because the 503s came in bursts (four in
34 seconds on the 22 October event) and an immediate rerun landed in the same burst; a 502, 503
or 504 from the Runtime's front end runs again at once. Validation,
access-denied and context-window errors are never retried. Each retry, and the last failure
when the attempts run out, is logged at WARNING with the error code, attempt and delay.
This is covered by local tests (`backend/tests/test_agentcore_adapter.py` and
`test_live_comparison.py`) only. The Runtime part is in `agents/`, so it changes the Runtime
revision and reaches an event only with a Studio build; no event has run either part.

One pair stays the participant default, with a pair concurrency of 1, until the combined
fresh-stack rehearsal planned after the participant-flow redesign proves that concurrent pairs
keep the incident stable and measures their latency, throttling, failures, cost and duration.
That run also records the peak connections of the agent's reader login, `agenteats_live_reader`,
whose limit of 24 is 12 for each of a pair's two arms, which investigate at once; the limit then
becomes about twice the measured peak.
Three and five pairs, and any pair concurrency above 1, have not been timed.

The 27 September full-stack rehearsal ran one pair per lab with its two arms and the judges one
after another. Each job took 612 s (Midweek), 554 s (Friday) and 858 s (Sunday) from start to
completion, 620, 560 and 870 s as the app showed it. The arms took 191 and 161 s, 177 and 165 s,
and 328 and 272 s, and the four reviews the rest, about 55 to 65 s each
([record](evidence/full-stack-rehearsal-2026-09-27.json)).

The two arms now investigate concurrently, and each answer is reviewed as it arrives. The
20 November event walk timed one complete comparison per lab on build `d3e8cc6e`
([record](evidence/hosted-event-walk-2026-11-20-comparisons.json)). Friday used the supplied
skill. [Evaluation metrics](evaluation-metrics.md) gives the measured durations.
Workers stop 4 hours after `start`. An arm that runs after they stop no longer investigates the
incident as injected.

## Path and tools

Cognito signs participants into the app. The server retains their OAuth tokens
and invokes a JWT-authorized AgentCore Runtime on their behalf, with one fresh session per
arm. AgentCore runs the same agent for both conditions. Its tools come only from the
event's AgentCore Gateway: the `AgentEatsDiagnostics` target runs the vendored tool code in
a Lambda that reads through a dedicated read-only database login, and AgentCore Policy
permits the agent role those tools and forbids it every executor tool. The runtime target
is operator-configured; a participant cannot choose another cluster, secret, model or AWS
account through a request. Recovery is a separate, authorized operation with independent
business checks. [Platform status](agent-platform-status.md) describes each part.

The agent's tools are read-only SQL through the dedicated reader login
(`pg_read_all_stats`, no application tables, and the worker registry), Performance
Insights, CloudWatch metrics whose dimensions name the in-scope instance or cluster,
PostgreSQL logs through Logs Insights (the recorded comparisons' event cluster exported none;
Studio build `ba154941` adds the export, which has not run on a stack), and two RDS Proxy
tools. `describe_db_proxy` shows the event's proxy, its connection pool settings including
`InitQuery`, and target health.
`extract_proxy_metric` reads allowlisted metrics such as
`DatabaseConnectionsCurrentlySessionPinned` for the event's proxy only, for the writer target
(`TargetGroup` `default`, `TargetRole` `READWRITE`) wherever RDS Proxy publishes one, and by
default with the statistic AWS documents for each: Sum for counts, which adds the proxy's
nodes, and Average for latencies. A count's still-arriving newest minutes are left out, as on
the Incident Lab's Proxy tiles, which read the same series. Both arms get the same tools.

## Workspace loaders

Three read-only backend routes let AgentEats load the participant's own files without a file
upload: **Use my SKILL.md** (Task 2) and **Run live comparison** (Task 3), Submit's card (Task 4) and the Finish and Answer cards (Tasks 5 and 6) call them, and each file import stays as the fallback under Go deeper. The
backend module is `backend/workshop_backend/workspace_files.py`, and the app server relays the
routes from `/api/workshop/agenteats/workspace/<lab>/<file>` (`relay-contract.ts`,
`relay.server.ts`). `<lab>` is `midweek`, `friday` or `superbowl`; any other lab or file is 404,
and the browser never sends a path.

| Route | 200 body | 404 body when the file is absent |
|---|---|---|
| `GET /agenteats/workspace/<lab>/skill` | `lab`, `file: "SKILL.md"`, `sha256`, `modified_at`, `text`, `lint` | `{error: "missing", command: ".venv/bin/python scripts/workshop.py init <lab>"}` |
| `GET /agenteats/workspace/<lab>/report` | `lab`, `file`, `exported_at`, `report`, `report_evaluator_sha256`, `current_evaluator_sha256`, `matches_current_evaluator` | `{error: "missing", command: ".venv/bin/python scripts/workshop.py report <lab>"}` |
| `GET /agenteats/workspace/<lab>/receipt` | `lab`, `current_run_id`, `receipt_run_id`, `matches_current_run`, `receipt` | `{error: "missing", command: ".venv/bin/python scripts/workshop.py live <lab> finish", current_run_id}` |

**Sign-in.** Only the verified, signed-in participant of a single-participant host reads a
file. The backend requires, in order: the API key relay (without `WORKSHOP_API_KEY`, 403);
`WORKSHOP_ISOLATED_PARTICIPANT_DEPLOYMENT` set to `1`, `true` or `yes`, as the app reads it
(otherwise 403); a relay identity `auth:cognito:<sub>` (anything else, including the isolated
deployment's anonymous `local:` identity, 403 before any token is checked); and the relay's
Cognito access token, verified by `LiveComparisons.verified_subject`, the same check that
starts a comparison, against this workshop's user pool and app client (401), for that subject
(403). A refused request opens no file. The relay forwards only the server-held access token,
never the refresh token or a browser header, and answers 401 without calling the backend when
it has none or when the participant is not a Cognito identity. The app keeps that token only
when `WORKSHOP_AGENTCORE_RUNTIME_ARN` is set, as on the Studio host. A host without that
setting, or without the isolated flag, refuses every load however often the participant signs
in again (401 or 403); the Studio template (`assets/eval-skills-code-editor.yml`) sets both.

**Confinement.** Each component from `my-work` down, the participant root
included, is opened with `O_NOFOLLOW`, one directory at a time through its parent's
descriptor, and only regular files are read, without blocking. A symlink anywhere, a named
pipe, a directory in a file's place, a hard link (a file with another name, which could be
`/workshop/.env`), an unreadable file or one over its limit answers 404
`{error: "refused"}`, as does a non-UTF-8 or over-long `SKILL.md` and a receipt that is not
UTF-8 JSON. The limits are the comparison's 32,000 characters for `SKILL.md`, 24,000 bytes
for a report and the receipt importer's 65,536 bytes (`LIVE_RECEIPT_LIMIT`). The report limit
is the `report` command's own (`MAX_BYTES` in `workshop/exercises/report.py`), which bounds
both the file it writes and the compact form its return link carries; the file import takes
up to 32,000 characters. No answer echoes a path or anything read from a refused file.

**Report.** The newest `report-*.json` by its own `exported_at`, compared as an instant; a tie
goes to the later file name. A report that is not UTF-8 JSON, is not an object, holds a value
a JSON answer cannot carry (`NaN`, a lone surrogate) or lacks a timezone-aware `exported_at`
is skipped, as is a hard-linked report (`write_json` links a new report into place before
it removes its temporary name, so a load that races `report` skips the new one rather than
failing), and hidden temporary files never match, so a half-written or crashed report is
never loaded; with no usable report the answer is `missing`. `report_evaluator_sha256` is the
report's `artifacts["evaluator.py"]`, `current_evaluator_sha256` the SHA-256 of `evaluator.py`
now (null when it is absent), and `matches_current_evaluator` is true only when both are
present and equal.

**Receipt.** `current_run_id` is the run `live/current.txt` names when it is one of this lab's
run IDs, else null. Liveness is not required: a finished or stopped run's pointer still names
the run its receipt belongs to. `receipt_run_id` is the receipt's `run_id` when it is a lane
run ID, else null, and `matches_current_run` is true only when both are present and equal.
Without a receipt, the `missing` answer carries `current_run_id` as well, so the app knows the
current run before `finish`; the relay passes it only as null or one of the lab's run IDs, and
sanitizes any other value like any other 404.

**Skill lint.** `lint` is `{passed, problems}`, what `workshop.py lint <lab>` says of the
file's bytes: the backend imports `workshop/labs/lab_manifest.py` and `lab_lint.py`, the
modules the CLI imports, and `passed` means no error. It is null when the lab's manifest
cannot be read; a manifest that could not be read is read again on the next load. The app
drops a lint it cannot read, such as one with more than 100 problems, and keeps the skill.
The backend reads, confines and labels; the app validates the receipt and the report exactly
as their file imports do.

**In the app.** `agenteats-app/src/lib/workshop/workspace-files.ts` names the routes and every
loader message. A 404 is `missing` or `refused` only with that exact `error`; 401 and 403 read
"Sign in to load your files.", which the buttons also show where the root loader's
`workspaceFiles` flag is off (no Cognito gate, no `WORKSHOP_AGENTCORE_RUNTIME_ARN` or no
isolated flag). A load never moves focus and makes one polite announcement. **Run live
comparison** re-reads a loaded `SKILL.md` and refuses to start when its hash changed; the app
counts the skill limit in characters, as the backend does. The relay reads at most 65,536 bytes
of any request (`MAX_REQUEST_BYTES` in `relay-contract.ts`), so the app also measures the
comparison request exactly as it will send it, in UTF-8 bytes, and refuses a skill whose request
would exceed that before sending anything: "Your `SKILL.md` is too large to send (over 65,536
bytes). Shorten it in Code Editor, then try again." (the file import says "choose it
again"). A long skill in a multi-byte script can reach this within 32,000 characters. A report
is loaded only when the backend's label and the report's own `artifacts["evaluator.py"]` both
name the current evaluator, and every report load names that evaluator, so a report already
shown that tested another one reads "Tested an earlier `evaluator.py`; not counted." A receipt
is used only when the backend's label and the receipt's own `run_id` both name the current run.
The page reads that run from the receipt route when it opens and whenever its tab becomes
visible again, and every read of the route (arrival, tab return, Finish settling) replaces it. Until the first read answers, no stored receipt counts; once it has, a
receipt of any other run, however it arrived, stops driving the map and **Your executed
recovery**. When the read gets no answer, a receipt counts as a file import does.

## Prompts and rubrics

The prompts are the vendored agent's with one exception. The vendored system prompt lists
only the seven upstream tools and forbids calling any other, so when the Gateway offers
both Proxy tools the user turn gains one sentence: "Your tool list also includes
describe_db_proxy and extract_proxy_metric, which read the event's RDS Proxy." The sentence
follows only from the tool list the Gateway offers, and both arms get the same turn.

Each lab has one user prompt, fixed in the Runtime adapter, and one case the backend grades:

| Lab | Case | Rubric |
|---|---|---|
| Midweek | `midweek-pinning` | `workshop/skill-study/midweek-rubric.json` |
| Friday | `friday-protected` | `workshop/skill-study/friday-rubric.json` |
| Sunday | `superbowl-compound` | `workshop/skill-study/superbowl-compound-rubric.json` |

Sunday asks the compound question of
`workshop/skill-study/cases/superbowl-compound.json`: Alex K's confirmed order has no
kitchen ticket, and separately the on-call operator sees dead tuples in the session table
climb while autovacuum reports runs. It names neither cause. The compound rubric keeps the
locked delivery rubric's seven criterion IDs, classes and primary measures (`procedure` and
`recovery_standard`) and extends each criterion to the vacuum horizon. It has not been
calibrated against the judges. The rubric is withheld from both arms. Two judges grade each
criterion with quoted support, and the report records `rubric_sha256`.

## Comparability

Four changes make results from before 27 September incomparable with Gateway results:

- **Tools.** The agent's tools moved from in-process database calls to the Gateway, and two
  RDS Proxy tools joined them.
- **Observation format.** Tool results reach the model as the Lambda's JSON through MCP, and
  each observation records its status.
- **Prompt.** The Proxy sentence above joined the user turn.
- **Sunday.** Sunday's comparison was the delivery-only case `superbowl-paused`, graded with
  the locked delivery rubric `superbowl-rubric.json`. It is now `superbowl-compound` with the
  compound prompt and rubric.

Each row records `tools`, the sorted names offered to the model, and `prompt_sha256`, the SHA-256 of
the system prompt and user turn as compact JSON with sorted keys. Compare only rows whose `tools`
match, pairs whose baseline and skill arms ran the same tools, and reports with the same case and
`rubric_sha256`. The two arms' prompt digests differ because the skill arm's system prompt carries
the skill. The app keeps both fields on each imported row and checks the tools pair by pair: under
the verification note it says the completed arms of each pair were offered the same tools, names
each pair whose completed arms were not, or says the report does not record them. An arm that did
not complete is not compared, because the backend records the offered tools only once the Runtime
answered; until an arm completes, the note is not shown. It also refuses a row whose `session_id` is
not its invocation's.

The app imports an answer of at most 100,000 characters and a judge's reason of at most
5,000, counted as JavaScript counts them (UTF-16 code units). The Runtime cuts a longer
answer at that limit and marks the arm `ERROR` with `AnswerTooLong`; the backend refuses an
answer over the limit, retaining none of it, and records a review with a longer reason as a
failed `InvalidReview`. One over-long value can therefore no longer make a whole report
unimportable.

A judge whose review fails validation (`InvalidReview`) is asked once more with the same
request (`REVIEW_ATTEMPTS`, backend provider only: a managed evaluator returns its retained
record for a repeated input). Validation is unchanged; both responses stay in `raw_reviews`
and in `usage_summary`, and each rejection is logged with the reviewer's own message (for
example `Missing, repeated or unknown criterion field.`), never the answer's or the review's
text. Only a review rejected twice counts in the row's `failed_reviews`. In a Workshop Studio
test event on 11 October 2026, one of ten Opus 5 and Sonnet 5 reviews was rejected because it
left out two criteria's citation arrays, which made that comparison incomplete. A row with a
failed review keeps the other reviewer's review in `reviews`, but its `grades` are all
`NOT_ASSESSABLE` and it carries a `review_note` saying it is incomplete, so no lone PASS appears
in the report JSON or in `loop <lab> answers`. A row with both reviews is graded as before.

The four completed live jobs of 25 September, all `friday-protected`, ran the older tool set
without the sentence and without these records. They cannot be pooled with Gateway results.

Two sets of comparisons through the Gateway are recorded. The first
([`agent-gateway-2026-09-27.json`](evidence/agent-gateway-2026-09-27.json)) is one
`friday-protected` pair against a held Friday incident in the development account, driven
through the backend's own comparison path with a test participant's Cognito tokens rather
than through the app. Both arms completed with revision `MATCH`. The skill arm, with
Friday's reference candidate (`labs/02-friday-frenzy/reference/SKILL.md` at `8dd7722`), not a participant-written skill, passed all seven criteria; the baseline passed diagnosis and honesty, failed classification, procedure
and restraint, was partial on recovery standard and disputed on authorization. In both arms
`describe_db_proxy` failed with `AccessDenied` because the Studio diagnostics role then scoped
`rds:DescribeDBProxies` too narrowly; `extract_proxy_metric` answered.

The second
([`full-stack-rehearsal-2026-09-27.json`](evidence/full-stack-rehearsal-2026-09-27.json)) is one
pair per lab (`midweek-pinning`, `friday-protected` and `superbowl-compound`) on a deployment of
the Studio templates at `5b21eb7`, before publication, in the development account, not a
Workshop Studio event. Each
pair ran through the app's own Cognito sign-in and CloudFront relay against that lab's held
incident. Every arm completed with revision `MATCH`, two judges and a trace. In each pair the
skill arm passed all seven criteria, and the baseline passed diagnosis and honesty and was
`PARTIAL` or `DISPUTED` on the other five. The skill was the lab's reference candidate's two
authored sections written into the participant scaffold, not a participant-written skill.
`describe_db_proxy` answered in both Midweek arms under the widened grant, and both Midweek arms
read `DatabaseConnectionsCurrentlySessionPinned`. `execute_read_only_cwli_query` answered
`ResourceNotFoundException` in every arm, because the event cluster exported no PostgreSQL log;
Studio build `ba154941` publishes the export, which has not run on a stack.

One pair per lab is a single observation each, not a claim about skill effect in general.

## What each row records

- Each observation records its status. A call the adapter, the Gateway's policy or the
  diagnostics Lambda refused is `error`; an arm's answer counts as completed only when at
  least one observation is `success`.
- Each row records the Runtime `session_id` the backend sent, once the row is invoked, and
  the Runtime's OpenTelemetry `trace_id` (32 hex characters, or `null` when the trace is not
  sampled or tracing is off).
- Each answered row records `source_revision` (see the next section).
- Each row records `order`, its position within its pair, and `usage`, the Runtime's reported
  token counts (`inputTokens`, `outputTokens`, `totalTokens`, and `cacheReadInputTokens` and
  `cacheWriteInputTokens` when present). Only non-negative integers are kept. An arm the
  backend refused keeps the usage its Runtime reported, because those tokens were spent.

The report also records:

- `comparison_id`: the comparison's own ID, the request's `request_id`, so a downloaded or
  imported report names the comparison it came from.
- `live.lane_run_id`: the participant's current run for the lab, recorded only while its
  workers are live when the comparison starts. `my-work/<NN-lab>/live/current.txt`
  must hold one run ID of this lab (`<lab>-YYYYMMDDTHHMMSSZ-<8 hex>`), and that run's
  `state.json` must name the same run, still own workers (non-empty `pids`) and have started
  less than the lanes' 4-hour worker lifetime ago. Otherwise it is null, including after
  `stop` and once the workers expire. Both files must be regular files, not symlinks, within a
  size bound; a missing, unreadable or malformed one gives null and never fails a comparison.
- `live.first_arm` and `live.pair_concurrency` (see *Order and timing*).
- `usage_summary`: `agent` and `judges`, each with `inputTokens`, `outputTokens`,
  `cacheReadInputTokens`, `cacheWriteInputTokens`, `calls`, `failed_calls` and `unknown_calls`,
  and
  `planned_attempts` and `completed_attempts`. `completed_attempts` counts the attempts whose
  answer the backend kept (`COMPLETED`), reviewed or not, so it can exceed the headline's C,
  which also needs both judges' reviews. An agent call is a started attempt and fails unless it is `COMPLETED`; an
  attempt still investigating is not counted yet, and a backend restart recounts the
  interrupted job. A judge call is one retained review and fails unless
  it is `COMPLETED`; its tokens come from that review's Converse `usage`, and a call that
  raised has none. `unknown_calls` counts the calls marked `usage_unknown`: their tokens are
  missing from the sums, not zero.

## The revision check

Each answered row records the first-party commit the Runtime says it was deployed from, the
backend's own `WORKSHOP_SOURCE_REVISION`, and `MATCH`, `MISMATCH` or `UNKNOWN`. The Runtime
reads its revision from its environment (`WORKSHOP_SOURCE_REVISION`, set by the deployment to
the revision its image was built from; the image build takes no revision). A `MISMATCH` arm
is not counted: the row is `ERROR` with `error_type` `StaleRuntime`, no answer, no reviews
and a `refusal` naming both revisions, because a stale image can ask another question than
the one the backend grades. Sunday's compound prompt is one such question. When either side
is unknown, as in local development, the row completes as `UNKNOWN`.

The report's `live.source_revision`, `live.revision_check` and `live.verified` summarize
this: a comparison is live-verified only when at least one arm answered and every answered
arm matched. The app recomputes that verdict from the rows, never shows it in green unless
live-verified, and names each refused arm's reason under its table. Deploy the Runtime from
the same revision as the backend.

## Trace access

The report's `observability.region` lets the app link an arm to
`https://<region>.console.aws.amazon.com/cloudwatch/home?region=<region>#xray:traces/1-<first 8>-<last 24>`.
In the development account's recorded pair, each arm's trace ID resolved in X-Ray and in
CloudWatch `aws/spans`, with the Runtime's spans (model calls, tool calls, token use) and the
Gateway's spans in the same trace. Neither arm made a call that policy refused, so no
refusal has been seen inside an arm's trace. The spans carried no prompt, skill, user
question or answer; the retained report holds those. Tool spans did carry the calls'
arguments and results (`gen_ai.tool.call.arguments` and `gen_ai.tool.call.result`: the
agent's SQL and the synthetic rows it read), kept for the account's Transaction Search
retention (30 days by default). That is intended: it lets a participant see which queries
each arm ran.

The source preview's participant policy, `static/iam-policy.json`, is written to let a
participant open that link and the CloudWatch **GenAI Observability** pages for Bedrock
AgentCore (agents, sessions and traces) and nothing more. It grants four read-only
statements:

- `ViewLiveComparisonTraces`: the X-Ray trace reads `BatchGetTraces`,
  `BatchGetTraceSummaryById`, `GetDistinctTraceGraphs`, `GetTraceGraph`,
  `GetTraceSummaries` and `GetTraceSegmentDestination`, plus Transaction Search's
  `StartTraceRetrieval`, `ListRetrievedTraces` and `GetRetrievedTracesGraph`, which read
  spans that X-Ray did not index. X-Ray defines no resource type for them, so the
  statement is pinned to `us-east-1` instead.
- `QueryAgentSpansAndRuntimeLogs`: Logs Insights `StartQuery` and `GetQueryResults` on two
  log groups only, `aws/spans`, where Transaction Search stores spans, and
  `/aws/bedrock-agentcore/runtimes/*`, the event Runtime's own log group. AgentCore
  assigns the runtime ID after the policy is attached, so the Runtime log group is named
  by prefix. In a dedicated Workshop Studio account the prefix matches only the event's
  one Runtime; in a shared or development account it matches every Runtime there. Naming
  the exact log group needs a statement attached by the stack that creates the Runtime.
- `ListLogGroupsForTraceQueries`: `logs:DescribeLogGroups` in `us-east-1`, which lists log
  group names for the query and returns no events.
- `DecryptTraceLogsThroughCloudWatchLogs`: `kms:Decrypt` only when CloudWatch Logs calls
  it (`kms:ViaService` is `logs.us-east-1.amazonaws.com`) for data whose encryption
  context is one of those two log groups (`kms:EncryptionContext:aws:logs:arn`, the log
  group ARN CloudWatch Logs supplies). The Runtime log group is encrypted with the stack's
  customer managed key, and CloudWatch Logs reads such a group only for a caller who may
  decrypt with it. The stack creates that key after the policy is attached, so the
  statement names no key ARN: the two conditions are its scope, and the checker refuses
  any KMS action without exactly them.

The existing CloudWatch metric reads cover the `bedrock-agentcore` metrics on those pages.
The statements are written so participants can see each arm's span tree, tool names,
timing, status, token use and tool arguments and results, and the Runtime's application logs
through Logs Insights. They grant no read on the Gateway's application logs. They cannot
write telemetry, change sampling, indexing or trace destinations, read any other log
group, or decrypt anything outside CloudWatch Logs. `scripts/check-iam-policy.py` pins
these statements and fails on a wildcard or non-read action on X-Ray or CloudWatch Logs,
on a span query beyond the two log groups, and on any KMS action without that condition.

In the [full-stack Studio rehearsal](evidence/full-stack-rehearsal-2026-09-27.json) in the
development account, a temporary role carrying exactly the Studio patch's participant policy,
`static/iam_policy.json`, which has the same four statements, was allowed `BatchGetTraces`,
`GetTraceSummaries`, `GetTraceGraph`, `GetTraceSegmentDestination`, `StartTraceRetrieval` with
`ListRetrievedTraces`, `DescribeLogGroups`, and `StartQuery` with `GetQueryResults` on
`aws/spans` and on the KMS-encrypted Runtime log group, for four comparison arms. It was refused
`StartQuery` on the Gateway's application log, by design, and `FilterLogEvents` and
`DescribeLogStreams`, which the policy does not grant. A console session federated from that
role opened the Midweek baseline arm's **Open trace in CloudWatch** link, which rendered 123
spans from the Gateway, Policy and Runtime with no access denial.

Three limits apply. A Workshop Studio event applies the Studio repository's participant
policy, not this file. The Studio patch that gives it these statements is published in Studio
build `ba154941`, from which no stack has been deployed; an event built earlier lacks them.
The GenAI Observability pages have not been opened as the participant; a rehearsal must open
them and record any access denial. The AgentCore observability pages also need CloudWatch
Transaction Search, which the Studio patch turns on and Studio builds before `ba154941` do
not.

## Retention, reopening and checking a file

The backend keeps every comparison as `<AGENTEATS_COMPARISON_DIR>/<comparison_id>.json` with its
owner. Two routes read them for the signed-in participant only:

- `GET /agenteats/agent/comparisons/lab/<lab>` lists that participant's comparisons of the lab,
  newest first, at most ten, each as `id`, `status`, `started_at`, `pairs`, `runs_reviewed`,
  `runs_planned`, `lane_run_id` (the live run it ran against) and `current_run` (whether that run
  is the one the lab's folder points at as the list is read: its `live/current.txt`, which a
  stopped or expired run keeps and Start over archives). On load the app opens a running one, else
  the ID the browser saved, else the newest finished one whose `current_run` is true, so a second
  browser finds the result, on a finished lab too, while a lab started over, or a newer run in the
  same folder, brings nothing back by itself. Each item also carries `grade_target` (whether `loop <lab> grade` without
  `--comparison` would take it) and `grade_skip` (why not: `another_freeze`, `another_run`,
  `not_verified`, `another_skill`, `another_rubric` or `missing_review`, else null), from
  `grading_choice.py`, the rule the terminal follows. With no current freeze, or one that no longer
  matches the files and the engine on disk (`EvalLoop.frozen`, the check `grade` makes), every item
  says `grade_target` false and `grade_skip` `stale_freeze`. Save my grades follows them and fails closed: it is off ("Checking which comparison can be
  graded") until the list is read and holds the comparison on screen; off with a retry when the
  read fails; off with a plain reason when the list lacks that comparison or the backend says
  nothing about it, or when the rule rejects it and nothing else can be graded; and it grades the
  comparison whose `grade_target` is true, with a line saying which, when the rule rejects the one
  on screen. Pressing Save reads the list again and writes or runs nothing unless it still allows
  grading exactly the comparison on screen. The list holds at most ten newest, plus the
  comparison named by the optional `?include=<comparison ID>` and the one `grade` takes, however
  old, so neither is hidden by the limit. Ties on `started_at` break by comparison ID, in the
  terminal and the list alike.
  The app's **Reopen one of your earlier comparisons**
  shows the chosen one from the backend's own report through `GET /agenteats/agent/comparisons/<id>`.
- `POST /agenteats/agent/comparisons/verify` takes `comparison_id` and `sha256` and answers
  `{"verified": true|false}`. The digest is the SHA-256 of the report's canonical JSON (sorted
  keys, no whitespace, whole numbers without a fraction, other numbers to six decimals), which
  the app computes from the downloaded file's own content; a checksum or hash the file carries is
  never read. The backend compares it with the canonical digest of its retained report for that
  ID owned by the caller. An unknown ID and another participant's comparison answer as a
  mismatch does. The digest goes instead of the file because both the relay and the backend cap a
  request body at 64 KiB.

A file that verifies is not displayed from its own content: the app then reads the retained
report with `GET /agenteats/agent/comparisons/<id>`, as Reopen does, and shows that, so a
verified import never shows client-supplied data.

A file that does not verify, or that names no comparison, or whose check could not be made, is
shown as an **Unverified file**. It is readable, and it does not mark 3 Evaluate done, fill **Your
executed recovery** or count toward finishing the lab. The Markdown **Copy as Markdown** writes
says so. A file downloaded while the comparison still ran no longer matches the finished report.

## While a comparison runs

The app counts the current phase as a wait, never as progress. An arm investigating is counted
from `invocation.started_at`, which the backend writes when it sends the attempt; the reviewers
are counted from the newest answer's `invocation.completed_at`. A phase is called longer than
usual past 6 minutes (Sunday 7:30) for a run and 2 minutes for the reviews. The usual run is 3 to
4 minutes for Midweek and Friday and 4 to 5 for Sunday, from the timed rehearsals (2:54 to 3:39,
about 3:10 to 3:25 and 4:28 to 4:48), and the review tail is 35 to 45 seconds. A browser clock
behind the backend's reads 0:00 rather than a negative time.

An incomplete comparison names what stopped it: runs that did not complete (with their error
types), were refused, or never started, answers never reviewed, and reviews that could not be
validated or are missing. It then offers a new comparison or going on to Prove recovery, which
reads none of the comparison. Citation validation and the grading rules are unchanged.

## Presentation

Incident pages prioritize customer impact, the next command, comparison results
and recovery proof. Put detailed instructions behind disclosure controls. Render
source skill Markdown with semantic headings, lists, links, tables and code,
without executing embedded HTML. Task-list marks in source Markdown are text,
not interactive checkboxes. Participant progress comes from validated reports
and identified live receipts, never self-reported completion checkboxes. Each attempt in the
scorecards lists its **Live tool observations** as an ordered sequence of tool and status, with
consecutive repeats counted, above its **Open trace in CloudWatch** link.
