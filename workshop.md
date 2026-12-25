# DAT432 AgentEats - facilitator brief

**Build eval-driven skills for Aurora PostgreSQL operations** · Level 400 · 120-minute planning budget.

This is the current participant path: **Midweek Munch**, **Friday Frenzy** and
**Super Bowl Sunday**. Use the [scenario contract](docs/scenarios.md),
[participant exercises](docs/workshop-exercises.md) and companion Workshop Studio
guides at the same published source revision. The [build reference](docs/build-reference.md)
and [platform status](docs/agent-platform-status.md) record deployment and publication
limits; this brief does not establish readiness. Commit IDs in the dated records below name
revisions of the private development history, which is not published.

On 28 November the participant review tightened the handoffs between the investigation,
the practice grader and the live receipt. Sunday receipts identify kitchen tickets with the
wrong event ID even when order and ticket totals match. Return to customer retries the
receipt after a terminal Finish, and Fast track retries an interrupted investigation lookup.
Midweek's Pinned sessions tile keeps the owner's approved copy: a reading from a minute that
began before the recycle, including the minute that spans it, is timestamped before the
recycle. The kit message asks participants to check Downloads. The facilitator's
VPC Block Public Access check uses the account's exclusion setting when explaining a block. The
local Mac rehearsal also exposed an adapter that filled its error pipe before reading its input.
The exported kit now supplies the JSON through a temporary file and reports that error promptly.
An adapter that printed one very long error line also hung the harness, because the scrub of its
stderr is quadratic in the line (74 s for 80 KB); the harness now scrubs only the last 8 KB.

On 26 November the participant-guide audit found that Sunday could offer to end Friday’s
hosted Fast track during setup or repair, and that Live signals could report healthy while
readings were unavailable. The cross-lab notice reads host activity before offering End. Fast track shows where to return
if a sibling has active work, including when the destination already has traffic.
Live signals preserves missing minutes and labels open proxy database connections. The tours,
Help and playbook distinguish advice grades, practice evidence and the final live receipt.
Friday and Sunday put the payment and kitchen records ahead of the worked diagnosis. The next
hosted walk should check the cross-lab notice during Fast track and compare missing readings
with a reported zero before recording new event evidence.

On 27 November the local Fast track checks covered two ways to continue by hand. If the host
refuses to start the investigation, the participant can repair the incident. If an investigation
did start, its answer and Trace stay in Evaluate after it ends and Operate unlocks. Verify both
the answer and the repair button on the next hosted walk. A Stop that lands while the agent
service is admitting the run now records that run, so the page explains the repair refusal; if
the service cannot answer, Stop still ends the job. Local tests only.

On two earlier events Midweek recovered without another complete pinned-sessions reading after
the recycle. Use the checkout receipt to verify recovery when that happens.

On the 26 November event, after Recycle connections at 5:15 PM, Midweek's Pinned sessions tile
kept "394 as of 5:15 PM", which reads as still broken. On Team 1's host `recycled_at` was
22:15:45.87Z, CloudWatch had 394 for every minute 22:05 to 22:15 and sent no sample from 22:16 to
22:35, although the run went on to 22:20. The 30 October records say RDS Proxy published no pinned
count once nothing was pinned. AWS documents "published only if the value is greater than zero"
for the Proxy's latency and connection-setup metrics, not for
`DatabaseConnectionsCurrentlySessionPinned`; the rule here rests on the two events alone. So when
the latest reading's minute began before the run's `recycled_at`, the tile's headline reads "No
reading since the recycle" and under it "Last reading 394 at 5:15 PM, before connections were
recycled." (the reading's own number and local time). The sparkline keeps its history, and
nothing is inferred: a missing minute is never shown as 0. A reading from a minute that begins at
or after the recycle (a restart-only fix that pins again, for example) shows its number normally
and drops both lines. About 15 minutes after the recycle the last reading leaves the 15-minute
window; the headline then stays "No reading since the recycle" with no second line, because there
is nothing to quote, rather than falling back to "No data yet". Only Midweek's Pinned sessions tile does this. The signals answer
(`signals-v3`) carries `recycled_at` for it, null for the other labs and until the pools are
recycled, and null for a stopped or expired run, whose other fields are blank too; the app still
accepts a `signals-v2` answer and reads it as null. Local tests only; no event has shown the new
text.

The labelled fake host records `recycled_at` when Midweek's recycle card runs and sends no pinned
sample from a minute at or after it. `scripts/test-click-through-ui.mjs` holds the assertion that
the Pinned sessions tile then reads the recycle headline and the last reading's line under
Operate; `scripts/fake-lab-relay.test.mjs` holds the host's own behavior, and
`scripts/signal-tiles-render.test.mjs` the as-of time of a run that has not recycled.

Midweek's `:pins` psql help ends its gap sentence the way the tile does: "A gap means there is no
complete reading for that minute." The Studio appendix page `06-psql-toolkit` carries a
bundled-reference section that follows the source at each repin.

In Incident Lab, **Check my skill** uses the saved skill's current lint result.
Return to
**Evaluate** before **Operate** and discuss one grade, including a tie. **Export updated kit** appears
when the live run, receipt, authored files or learning record change. A new run's early export omits
the previous run's receipt. The hub downloads current exports.

In the dark appearance Maya's arriving message is a charcoal row with a light grey edge and a
breathing unread dot on Customer impact's Now card, and an inverted pill on the title row of every
other task; only the pill is inverted (24 November 2026, below). Earlier entries that call the whole
arriving bar inverted describe the build of their date.

The October 1 dependency refresh pins PyJWT 2.15.0 across the host, AgentCore Runtime
and diagnostics Lambda, and urllib3 2.8.0 on the host. It requires rebuilding the source
bundle, Runtime image and diagnostics package together; an existing event does not receive
these changes from a source push alone. Cognito verification still accepts only RS256.

The 1 November dependency refresh answers the Dependabot alerts GitHub reported on the public
repository: the Runtime image and the diagnostics Lambda move to `aws-opentelemetry-distro`
0.22.0, which pins OpenTelemetry 1.45.1 and 0.66b1 (`opentelemetry-api` and the Jaeger
propagator advisories), with `constraints-reinvent-2026.txt` and `requirements-workshop.txt`
on the same release for the host; the parked Midweek experiment's `strands-agents` pin moves
from 1.47.0 to the 1.51.0 the agents already run (two Strands session-storage advisories; the
Runtime never ran 1.47.0); and the five packages build with setuptools 84.2.1. Both hash locks
were recompiled with the commands in their headers. Like the October refresh, it reaches an
event only through a Studio build that rebuilds the source bundle, the Runtime image and the
diagnostics package together.

The last alert, `minimatch` in `agenteats-app` (GHSA-g3hv-75wg-m249, a glob denial of service,
development only), was answered on 6 November. Its vulnerable range is 7.0.0 up to 11.0.1, so
only the 10.2.6 copy under `@typescript-eslint/typescript-estree` was exposed; ESLint's own 3.x
copy is outside it. No typescript-eslint release requires 11 yet (8.72.1 asks for `^10.2.2`), so
an override scoped to `typescript-estree` installs `minimatch` 11.0.5 there and leaves ESLint's
copy alone. `typescript-estree` calls only `minimatch(path, pattern, { dot: true })`, which 11
keeps, and this app's lint never reaches that call. `scripts/dependency-advisories.test.mjs`
fails if a copy in the range returns or an override stops naming one exact version. The override
goes when typescript-eslint requires `minimatch` 11.0.1 or later.

The 15 November dependency refresh answers GHSA-mf5v-w3w3-f6cg: `opentelemetry-api` 1.45.1 and
earlier can spend quadratic time parsing a crafted `traceparent` value that holds an embedded
newline, a value an HTTP header cannot carry. The host's install (`requirements-workshop.txt`,
`constraints-reinvent-2026.txt`) and the diagnostics Lambda's lock move to OpenTelemetry 1.45.2
and its contrib pair 0.66b2; nothing else in either changes. At the time the Runtime image stayed on 1.45.1
(superseded on 22 November 2026: ADOT 0.23.0 pins 1.45.2, see below),
because ADOT 0.22.0 pins that release exactly, no later ADOT is published, and CI runs
`pip check` in the image. ADOT's own move (aws-otel-python-instrumentation pull request 961) was
open on 15 November. Until it ships, the Lambda's lock is compiled without the Runtime lock as
its constraint, from its own earlier pins (`agents/agentcore-diagnostics/requirements.in`); the
Runtime moves, and the constraint returns, with the first ADOT release that pins 1.45.2. Like the
earlier refreshes, this reaches an event only through a Studio build that rebuilds the source
bundle and the diagnostics package.

On 22 November 2026 the Runtime followed. `aws-opentelemetry-distro` 0.23.0 (published 18
November) is the first release that pins `opentelemetry-api` 1.45.2 and contrib 0.66b2; 0.24.0
(20 November) also changes the Runtime's default trace ID generator, so it waits for its own
change. The Runtime lock was recompiled with the command in its header and only the
OpenTelemetry family moved (1.45.1 to 1.45.2, 0.66b1 to 0.66b2); the diagnostics lock compiles
with the Runtime lock as its constraint again and resolves to the same versions it already held.
`test_stable_versions.py` now fails any lock whose `opentelemetry-api` is below 1.45.2. Nothing
has run the new image: it reaches an event only through a Studio build that rebuilds the Runtime
image, and the first fresh event must show the Runtime starting under `opentelemetry-instrument`
with `platformVersion` still V1.

The accepted takeaway is **practical agent skills, an evaluation harness and a reusable playbook
for testing database agents**. The workshop covers these three incidents; replica lag and query plan regression
are outside its lab scope.

## A walk on a test event finds two silent traps, 23 December 2026

A participant walk of all three labs on the build pinned to `11208c57`, by real clicks. It proved
that build's fixes: **Save my grades** saves, no valid SQL was refused, and **Try the reserved
case**, **Record my decision** and the kit's own `harness.py check` work, which no earlier walk had
tried. Starting Sunday over after its workers were killed also works: the run is archived, and the
next one reuses the slot. With skill passed 7 of 7 on the first comparison in each lab, against 3, 2
and 3 of 7 without it, and all three receipts read RECOVERED. Fast track, phone widths and the browser's kit downloads were not tried.

It also found two places where the workshop misled quietly, both fixed here:

- `watch midweek` showed 197 pinned connections while the app and the agent showed 394. RDS Proxy
  publishes the count once per node; `watch` read the largest node, not their sum. It now makes the
  app's own query, a test holds the two queries equal, and a minute still missing a node is left out.
- In Prove recovery, a correct and saved condition with its `# TODO` comment still above it kept
  the step closed, and nothing said why. The card now says that the comment is what it waits for.

`watch` also names the services as the app does, prints `watch sunday` for the third lab, and says
"orders forwarded so far" where "orders queued" read as a backlog.

For the first time the minutes after Midweek's incident were recorded. The customer's order failed
while Pinned sessions still said "No data yet"; it read 394 about 20 seconds later. The line on
Customer impact that says some readings are still on their way covers exactly that moment.

## Midweek's request carries the checkout's own error, 25 December 2026

On the 23 and 25 December test events the agent said Midweek's checkouts fail at the Proxy's 10-second
borrow timeout, and both reviewers passed it. Nearly all of them (24,076 of 24,207 failed orders in four
runs) fail at the checkout service's own pool, after 2 seconds. No agent tool reads that pool and no
reviewer was told, so neither could know. The request both agents receive now quotes the checkout
service's error, as an operator would have it, and the **Which cause** criterion states the fact and
names the mix-up as a Fail.

Graded again with the new criterion, all six Midweek answers of 25 December fail **Which cause** (11 of
12 reviews; a check needs both), so that day's three scores of 7 of 7 with the skill would have been 6. The maintainer
asked for the fix. The retained study rubric (`midweek-rubric.json`) is unchanged. The new request
reaches the agent's Runtime only on an event built from this source, which has yet to run it. In a
replay of that day's recorded observations through the same model and reviewers, the answers with the
skill passed 7 of 7 in six of six with the new request and one of three with the old one.

## Live signals covers the run and keeps its healthy start, 25 December 2026

Test event `e9e04fe4` was the first to run the four signals on one clock, and the owner said they
looked weird: a 5-minute-old run drew three-minute scraps in the middle of a 15-minute track, one
reading alone was a dot, and the rows ended at different places. The clock now covers the run, each
reading is a step as wide as its minute, minutes that can still arrive are striped, and each mark
runs through every row that is by the minute. The owner approved it from a mockup made with that run's readings.

The same look found a fault: **Checkouts failing** began at 100%. The backend read the last 256 KB of
the checkout log, less than a minute of orders on that event, so the healthy minutes before the
incident were never drawn. It now counts each file by minute as it grows, and Friday counts every
launch of a restaurant's checkout worker.

The redraw then ran on the same event in all three labs. Sunday showed one more fault: a healthy slot
lag that reads 0 MB filled its row, because a row's scale followed its own small readings. No scale
is now shorter than 50 connections or 2 MB.

How it breaks also disagreed with Live signals: 197 pinned connections beside 394. Start incident had
recorded a minute in which one of the Proxy's two nodes had reported. That proves pinning, but it is
not the count, so the page no longer quotes it. How the incident is verified did not change.

## Customer impact puts four signals on one clock, 23 December 2026

The second screen of the redesign. The four live signals were cards, two of them below the first
screen, with nothing to say when each one moved. They are now rows on one 15-minute clock, with
numbered marks for Start incident and the customer's order, and a slider that shows any minute.
Beside them, once the customer's order has shown the symptom, one panel answers the two attendees:
**New to this?**, **At work**, with a read-only command for the participant's own systems, and
**Real or staged**. Two lines of the approved mockup were left out because they gave away Operate's
Choose the fix, and its CloudWatch command was corrected to the series the lab reads.
CloudWatch sends the proxy's readings one to three minutes late, so for the first minutes the page
says that some are still on their way. No event has run it; the guide's Customer impact screenshots change with the next Studio build.

## sqlparse moves past an advisory, 23 December 2026

`sqlparse` goes from 0.6.0 to 0.6.1 in every pin and both agent locks, for five moderate alerts about
its PHP output, which nothing here uses. The release also changes how the parser groups tokens, and
the SQL allow list reads those, so its two checks were run under both versions on 2,856 statements
from the tests, evidence and labs, malformed ones included: no decision and no reason changed. It
reaches the agent and the diagnostics function, so it is proven on the next event of a build that
carries it.

## Evaluate asks for a judgement first, 22 December 2026

Two re:Invent attendees shaped this: one found the level right but the background thin, the other
found the workshop gamified and wanted parts to use at work. Evaluate used to open on the
reviewers' score. Now it opens on what both agents checked, call by call, and the repair each one
planned, and asks **Would you run these plans at 2 a.m.?** The reviewers' results open after the
participant grades both plans, or skips. Under the question, **New to this?**, **At work** and
**Real or staged** say what a newcomer needs, what to keep from a run on their own incidents, and
which parts of the lab are staged. The maintainer approved the design from a mockup, and the rule
behind it: the left surface holds what you look at, the right one what you do next.

Tried on 106 distinct retained answers of at least 500 characters: the page showed the plan of 102
and said it found none in 4. An independent review and the browser suites found nine faults in the first
version, fixed before it landed: among them a score left in the progress bar, warnings cut from a
step without a mark, and a question that pushed the grader exercise down the page. No event has run it. The guide's Evaluate steps and
screenshots describe the earlier screen and change with the next Studio build.

## The tests run in parts, 22 December 2026

No check was removed, sampled or shortened. `scripts/run-tests.py` runs every Python test file, in
several processes: all 10,244 tests took 3 min 34 s with six on the maintainer's laptop, where the
repository's 5,358 alone hold 13 min 28 s of work. The three longest browser suites now name their
top-level checks as steps (`agenteats-app/scripts/suite-steps.mjs`), and CI shares each between
three jobs; one CI run before the change took 13 min 21 s for `journey` alone. `npm run test:browser`
runs all nine suites locally, four jobs at a time: 15 jobs passed in 12 min 13 s. Each guard fails when something is left out:
`test_run_tests.py` compares the runner's files with the tracked ones, and `suite-steps.test.mjs`
checks that the parts together run every step and that CI lists every part.

## Vite moves past a critical advisory, 22 December 2026

GHSA-p4f5-76q4-ffq7 (published 16 December) lets a request run code on a Vite development server
that is open to a network, and it failed CI's production audit. No event was exposed: hosts serve
the built app, and `npm run dev` binds this machine. Vite moves from 8.2.4 to 8.2.6 (8.2.5 was
never released), which moves its bundler, Rolldown, from 1.2.5 to 1.2.19. `vite.config.ts` bound a
plain `vite` to every interface and now binds this machine too. Two copies of `semver` also move,
6.3.1 to 6.3.2 and 7.8.5 to 7.8.6, past a moderate one (GHSA-rfgr-cjwv-66j6) in build and lint
tools. `scripts/dependency-advisories.test.mjs` holds each answer.

## A code review and its fixes, 22 December 2026

Eight independent reads covered the app's server and logic, the backend, live lanes, agents,
guardrails, exercises and deploy path, and a ninth read the fixes. Not read: `agenteats/agenteats/`,
most of `scenarios/aurora_pg_scenarios/agenteats/`, `experiments/`, `live_run.py`, `rehearsal.py`
and most of the app's presentation components. Each fix has a test that fails on
the earlier code except four in the app's hooks and controls, which have no test harness: the fast
track poll, the recall of a running command after a reload, the comparison kept on a refusal and
the reset's use of its resend rule. None has run on an event; the app, the lanes and the guardrails reach one only through a Studio build.

- **Save my grades could not work in the app.** Its form asks for the comparison list with
  `?include=<comparison ID>`, and the relay answered 404 to any query, so the form read "The list
  of your comparisons could not be read". Both halves date from 22 November and are in the source the
  re:Invent event ran (`052ba4f9`) and in every build since; the served route shows the 404, and no
  event run recorded trying the form. The browser suites replace the relay, so they passed. The relay now takes that one query, with a well-formed ID, on that one route.
- **Live runs.** Start over after Sunday's workers died no longer leaves the replication slot
  refused for good, and it refuses while any worker still runs, a finished run's included. An interrupted Sunday checkout records its committed order, so Finish does not
  count it as unexpected. A retried Start incident starts its own progress record. Start incident
  refuses a Sunday run whose healthy window never finished. A Friday test order is refused while a
  Sunday run is live, because Sunday's consumer stops for good on another run's order. `stop`
  forgets a worker whose process ID was reused, and still never signals the new process.
- **The SQL allow list reads PostgreSQL's tree for maintenance and SET.** PostgreSQL nests block
  comments and `sqlparse` does not, so `VACUUM /*/**/ t --*/ FULL t` passed as a plain VACUUM. The
  agent's read path already used the tree and was not affected. A timeout must be a whole duration
  from 1 ms, because PostgreSQL rounds `'400us'` to 0. `trim()` is permitted, as the list intended.
- **The testing kit scrubs `evidence/learning-record.json`'s answers, quotes, reasons, decision and
  takeaway**, as it already did in `comparison.json`. The participant's own files, the frozen
  rubric's text included, still travel as they saved them.
- **A status read no longer fails while a command saves.** Commands replace their records, and a
  file replaced between its open and its check has no name left, which the hard-link guard refused.
  Under a constant writer 281 of 1,179 reads failed; now none do. A real hard link is still refused.
- **Own-account deploy.** `teardown --delete-bucket` empties and deletes only a bucket the tool
  created (its `Workshop` tag); before, it emptied any bucket named with `--bucket`. A second
  deploy keeps the first stack's leftovers in its record. The reboot note reads the console output
  boto3 has already decoded.
- **Smaller fixes.** Reset the run never repeats a lost order. A passing Cognito fault no longer
  ends the agent session. Friday's hint lists `decision["action"]`. A form draft stays tied to the
  file version it began on. A refused comparison keeps the earlier one to reopen. Stop fast track
  cannot leave a command slot held. An unanswered first chat message uses no conversation. A
  retried comparison run shows nothing of its first attempt. The lock census counts each session
  once. The Data API client waits past the service's 45-second limit, so a slow statement is not
  sent twice.

What the review found and left is in `docs/build-reference.md` (*Open items*).

## Two development packages move to fixed releases, 7 December 2026

GitHub raised six advisories on two development-only packages in `agenteats-app`, and the
lockfile now answers them. `cross-spawn`, under ESLint, moves from 7.0.6 to 7.1.2 inside ESLint's
own `^7.0.6` with no override (command and argument injection on Windows: GHSA-ghv9-86vm-4v8m,
GHSA-m6qr-m48x-3xhh, GHSA-w3gc-668g-rf8f). `minimatch`, in the copy the `typescript-estree`
override installs, moves from 11.0.5 to 11.0.10, which has the same dependencies (quadratic
compile time, a pattern cache that keeps large expansions, and an `escape()` that matches other
text: GHSA-cf2h-pxjq-68xw, GHSA-hqmv-qgp3-jx75, GHSA-c859-jr93-m5j4). Neither package reaches the
app or an event. `npm audit` reports nothing, and `scripts/dependency-advisories.test.mjs` now
holds all seven answered advisories; it failed on the old lockfile before the change.
typescript-eslint 8.74.0 requires `minimatch ^11.0.1`, so upgrading to it and dropping the
override is the next step, as its own change.

Two CodeQL alerts are dismissed with their reasons. `scripts/provision-executor-login.py` prints
the executor secret's ARN, which CodeQL marks because `create_secret` returned it after receiving
the credentials (a false positive, as it was on 6 November). A leak test hashes a fixture answer
with SHA-256 because the report format stores `answer_sha256`, and that answer holds fake
credentials on purpose (used in tests).

## The public repository starts from one commit of this tree, 7 December 2026

The repository published under `aws-samples` starts from the organization's initial commit and
one commit, `8c529905`, whose tree is the `main` of the earlier development repository on 7
December, so the code, documents and tests carried over unchanged. That earlier history stays
private. Commit ids cited as labels in dated records before 7 December, here and under `docs/`,
name commits in that earlier history.

## Event readiness checks the string setting the SQL guard assumes, 7 December 2026

The SQL guard parses the agent's SQL as PostgreSQL does with `standard_conforming_strings` on.
With it off, a backslash before a quote ends a `'...'` literal for the server but not for the
guard, so the server could run SQL the guard never read. The agent cannot change the setting (the
guard refuses `SET`, `RESET` and `set_config` for it), but nothing checked the server. Event
readiness now runs `SHOW standard_conforming_strings` as the participant and reads
`pg_db_role_setting` for any role or database that sets it; the box is not ready unless the
session reads `on` and nothing sets it. Two Aurora 18 development clusters (18.3 and 18.4) read
`on` from the default, and their role settings (`rdsadmin`, `rdsproxyadmin`,
`agenteats_live_reader`) do not name it. `tests_live/test_readiness_strings_pg18.py`, in the
pg18-psycopg CI job, runs the check's statements as a login role without superuser: a clean server
passes, a setting on another role fails, and a database setting fails and names both causes. A
client can still send the setting when it connects; the workshop's clients do not. The check
reaches an event only through a Studio build, and the first test event of that build must show it
passing.

## Three smaller fixes from the pre-release security scan, 7 December 2026

- The diagnostics Lambda builds its tool catalog, and `scripts/check-diagnostics-package.py` loads
  the package, with unsigned SDK clients. Before, they used placeholder access keys to keep client
  construction away from the credential chain. Unsigned clients need no keys and never look for
  any. `test_agentcore_diagnostics.py` fails if building the catalog looks for credentials. The
  handler reaches an event only through a Studio build that rebuilds the diagnostics package.
- The agent tools' identifier check (`aurora_pg_guardrails/validation.py`) matches the whole
  name with `fullmatch`. With `re.match` and `$`, a name ending in a newline, such as `orders\n`,
  passed, because `$` also matches just before a final newline.
- `experiments/hosted-dba-agent/probe.py` writes the database name in `GRANT CONNECT` and
  `REVOKE CONNECT` as a quoted identifier, with any double quote doubled, so a name read from
  `AURORA_DATABASE` stays one identifier.

## The plan tool's filter value reads the same in both string modes, 7 December 2026

`explain_query_plan` wrote the agent's filter value into the EXPLAIN text with only its quotes
doubled. With `standard_conforming_strings` off, a backslash before a quote ends that literal, so
the server could run a statement other than the one the SQL guard checked; on PostgreSQL 18.6 a
value ending the literal and adding `CREATE TABLE` created the table. A working value must end in
`--` to swallow the template's closing quote, and the guard refuses `--`; Aurora also keeps the
setting on unless a parameter group turns it off, so no workshop path was exposed. (The guard does
not refuse `;` or `/*` inside a value.) The value now goes in as an escape-string literal
(`E'...'`, backslashes and quotes doubled), which reads as the value in both modes and the same way
the guard's parser reads it; a NUL character is refused. `tests_live/test_explain_literal_pg18.py`,
in the pg18-psycopg CI job, runs the tool with the setting on and off: a stored value with quotes
and backslashes matches only its row, a value cannot widen the filter or drop the `LIMIT`, and a
value cannot add a statement. The old quoting fails all three with the setting off.

## The managed evaluation archive logs every request, 7 December 2026

`experiments/managed-evaluation/archive.yaml`, the parked experiment's private evidence archive,
now sends S3 server access logs to a second bucket in the same stack (`AccessLogs`, prefix
`archive/`). That bucket blocks public access, enforces TLS, disables ACLs, keeps versions and
expires on the archive's date. Like the archive, it denies every principal except the maintainer's
role; S3's log delivery, an AWS service principal, is let through (`aws:PrincipalIsAWSService`).
`deploy.py archive` reads the archive's logging setting back after its probe and fails unless it
names that bucket and prefix. It uses SSE-S3 rather than the archive's KMS key because S3 delivers
access logs only to such a bucket. Its policy lets `logging.s3.amazonaws.com` write under
`archive/` for this account only, and the archive waits for that policy before logging starts. The
log bucket does not log itself; its Checkov and Guard entries say so. cfn-lint 1.59.0 and the Guard
rules registry 1.0.2 logging rule pass. The registry's SSL-only rule still fails: it wants one
statement with `Resource: "*"` and no `Sid`, and the archive's policy already denies every non-TLS
request to the bucket and its objects. No stack has been deployed from the new template, so
delivery past the log bucket's deny is unproven: S3 delivers logs hours later, so the first
deployment should list `archive/` in the log bucket a day after it.

## Participant values reach Aurora as bound parameters, 7 December 2026

The storefront (`storefront_service.py`) and the replay store (`workshop_store.py`) used to paste
participant values into SQL text, doubling single quotes, because the scenario runners took only a
string. The pre-release security scan of the source flagged them. That escaping is safe only while
the server keeps `standard_conforming_strings` on: with it off, a backslash before a quote in a
delivery address ends the string literal and the rest of the address runs as SQL. Aurora's default
is on, but a parameter group, a role or a session can turn it off.
`tests_live/test_bound_statements_pg18.py` showed this on PostgreSQL 18.6: the old interpolation
failed with a syntax error inside the address when the setting was off and passed when it was on.

Both runners now take an optional `params` mapping and callers write `%(name)s` placeholders.
`PsycopgRunner` binds through psycopg's `ClientCursor`, which quotes each value for the
connection's own settings and still sends one plain-text statement, so what `pg_stat_activity`,
Database Insights and RDS Proxy see is unchanged: no extended protocol and no prepared
statements. `DataApiRunner` renames each placeholder to `:name` and sends typed values
(`statement_arguments`). In SQL with params it refuses a missing or unused value, a bare `%`, a
placeholder glued to the next word (`%(x)sabc`, which psycopg reads as `%(x)s` then `abc`), any
`:name` text, even in a string literal, which the Data API would take for a placeholder, and any
`::` cast, because the Data API's own placeholder parser is not proven to read `:x::type`; those
statements write `CAST(x AS type)`. Every statement in the two stores binds its values,
including the order lines (one JSON array read with `jsonb_array_elements`), the replay lease
length and the receipt JSON. The reader runner is unchanged; it runs only the integer-keyed
tracker query.

The unit fakes pass every statement through `statement_arguments`, so a statement the Data API
would refuse fails the backend suite, and the checks look for the hostile value in the params and
not in the SQL. The live test, added to the CI job `pg18-psycopg`, places an order whose address
holds quotes, backslashes, `%`, `:x`, `%(x)s` and `$1`, replays it, refuses a changed bag, and
reads it back exactly, then runs a replay claim, lease and receipt the same way. It runs once with
`standard_conforming_strings` on and once off. It replaces the incident stages of the checkout
with a successful result, because they read seeded data and are not under test. It caught one
grammar error the fakes could not (`WITH ORDINALITY` beside a column definition list). The Data
API path is covered by unit tests only: no live Data API run has exercised a bound statement, and
the event host uses psycopg.

## First-party neighbourhood labels on the map, 7 December 2026

The 4 December rebuild from TIGER/Line left the Incident Lab map with the five boroughs and the
surrounding municipalities and no neighbourhood names, so a participant could not tell Chelsea
from the Lower East Side except by the customer's card. The style now draws 34 first-party names
(`agenteats-app/src/lib/map/neighborhoods.ts`): each is a hand-chosen neighbourhood placed at the
crossing of two named TIGER streets, with its coordinates computed from the roads in `nyc.pmtiles`
(no generator is tracked; the test re-derives them) and nothing taken from OpenStreetMap, Google,
Wikipedia, NYC Open Data or any other map or dataset. They were chosen for what the three labs'
cameras show: Lower Manhattan up to Midtown, north and central Brooklyn, and western Queens. The
layer is one `symbol` layer in `styleFor()` in Noto Sans Italic at 12 px, behind the borough names
and above the heat, reusing the palette's Label and Halo colours (no new token), so it follows the
light and dark switch.

Because everything drawn over the canvas is a page element the map cannot see, the component
measures the customer portrait and card, the zoom and locate buttons, the Impact overlay chip, the
credit and the week map's story card and bar on screen, and filters out the names they overlap
(`covered-names.ts`); the card already says the neighbourhood. The filter waits for the style to
load, a run that covers nothing clears what an earlier run hid, and a name cut by the map frame's
own edge counts as covered too. `neighborhoods.test.ts` re-derives every point from the archive's
decoded road geometry, so a drifted point, a street the archive lacks or a layer moved after the
place labels fails; each check was proven red.

The cameras were measured: `docs/map-assets.md` said the labs sat at z12.35, z13.5 and z14.15, but
every lab fits its one lead customer with a 12.8 cap, which gives 12.8 where the map is about 400
px tall or more and 12.0 where it is under about 290 px (the 1440 x 960 guide captures). A glyph
outside the shipped ranges requests a 404 and MapLibre logs a warning and draws it locally, with
no fallback to the SVG city; `docs/map-assets.md` records the probe and what it did not check. The
catalog's `default_viewport` zooms (14.15, 13.5, 12.35) are not read by the map. The three map
images in `docs/media` (Midweek, Friday and Sunday) were recaptured from this build.

## The SQL guard parses with pgparse, not pglast, 4 December 2026

`pglast` is GPL-3.0-or-later, a license the workshop should not ship into participant accounts.
The guard now parses with `pgparse` 1.0.3 (BSD-3-Clause), which wraps libpg_query 17, the
PostgreSQL 17 grammar `pglast` 7.21 used. This replaces the 18 November decision that `pglast`
stays. `allowlist.py` keeps the guard's rules and turns the parser's JSON into node objects
(`parse_sql`, `ast`, `Visitor`), in that one file because the Runtime image, the diagnostics ZIP
and the kit each carry `allowlist.py` alone.

Three things differ from a naive port. libpg_query counts offsets in bytes, so the diagnostics
handler's statement extent is converted to characters (a test cuts a statement holding `é`,
Japanese text and an emoji). The walk keeps `pglast`'s breadth-first order, which some rules
depend on. The parser's scanner is not exposed, so VACUUM, ANALYZE, REINDEX and CREATE INDEX now
refuse the text `U&"` or `U&'` anywhere in the statement, comments and string bodies included,
where the scanner refused it only as a token.

The same 49,132 statements, the repository's own SQL plus adversarial and truncated variants,
went through both guards at every entry point: 126 differ, all containing `U&"` or `U&'`.
102 were allowed and are now refused (a comment holding the opener, or a quoted identifier such
as `"U&'x'"`). 24 were refused and still are, with the Unicode-escape reason in place of a
parser-failure reason (15, a nested comment `sqlparse` splits) or the partial-index reason (9).
No other verdict or reason changed.

A node's fields come from libpg_query's own node definitions, copied into `allowlist.py` between
the `GENERATED NODE SCHEMA` markers with the source distribution's SHA-256
(`scripts/generate-guard-node-schema.py --write pgparse-<version>.tar.gz` regenerates it). Reading
a name that is not a field of the node's class raises `AttributeError`, as `pglast` did. Each walk
of the tree behind `block_reason` and `read_only_block_reason` catches it and returns the
parser-failure reason (`SQL could not be parsed by the PostgreSQL safety parser: ...`), and
`GuardedExecutor` and `ReadOnlyExecutor` raise `SqlBlockedError` with it, so a misspelt field in a
rule refuses the statement. A field the parser leaves out of the JSON still reads as `None`. Every
struct the JSON leaves untagged now has its PostgreSQL class, and a test fails when the installed
`pgparse` is not the version the schema was generated from, or when the
parser returns a field or an untagged struct the schema lacks. The CI job `python`
downloads the `pgparse` source distribution, requires its SHA-256 to be one the diagnostics lock pins,
and runs `scripts/generate-guard-node-schema.py --check`, which fails when the block differs from
what that distribution generates.

## The bundled art and map are first-party or public domain, 4 December 2026

So that the repository can be published as an aws-samples sample with no third-party licence
review, every bundled asset is now either drawn for AgentEats or public domain. The install
page's five illustrations and its stylesheet and markup came from a third-party app builder's
install kit with unconfirmed reuse terms; they are replaced by hand-written SVG drawings (a
phone and a tablet showing the favicon's icon, and three button glyphs) and a new stylesheet,
with the same wording and device handling. The four map markers, which matched the same builder's
reference app byte for byte, are redrawn from SVG sources (`scripts/brand/map-pins/`,
`render-map-pins.mjs`) at the same 96 px size. The Claude logo on Lab 101's two model cards is
replaced by the plain text "Claude" in the same slot; the Amazon Aurora icon stays.

The map (`public/map/nyc.pmtiles`) was OpenStreetMap-derived and so under the ODbL. It is rebuilt
from U.S. Census Bureau TIGER/Line 2026, a U.S. Government work in the public domain, by
`scripts/build-map-tiles.sh`, which pins every download by SHA-256. The new archive is 5.2 MB
against 21.9 MB and keeps the bounding box, z8 to z14 and the offline path. It has no buildings and
no neighbourhood labels (TIGER has neither, and no public-domain source was found; superseded on
7 December 2026: the style draws a first-party label layer, see above), so the style
drops its buildings layer, paints the background as water, and labels only the five boroughs and
the surrounding municipalities; the minor road colour is darker, because streets no longer
contrast with building fills. Attribution is now the credit "U.S. Census Bureau TIGER/Line".
`docs/map-assets.md` records the layers, tool versions and sources;
`THIRD-PARTY-LICENSES.md` no longer carries the ODbL section.

## An ungraded run without the skill is not counted as flipped in the headline, 3 December 2026

On this morning's test event, Sunday's first comparison came back incomplete: one reviewer's
review of the run without the skill could not be validated, so that run had no grade. The
headline still said "7 of 7 checks flipped to Pass with your skill", because the flip rule
counts a run without a grade as not passing. While a review of the run without the skill is
missing and the run with it is reviewed, the headline now reads "7 of 7 checks pass with your
skill. The run without it has no grade yet" (`flipTitle` in `agent-answers.ts`). Only the
headline changes: the check strip and the Trace's cards keep the rule kept on 14 November, the
quote still waits for every run to be reviewed, and a run that the reviewers could not assess
still counts as not passing. The owner chose the headline-only
change on event day.

## A tapped suggestion keeps the typed words in the chat box, 3 December 2026

On the test event of the production build, the customer chat lost words a participant had typed
but not sent: a tapped suggested reply was sent and, once answered, the box was emptied, and an
unanswered suggestion replaced the typed words with itself. A message sent from the box still
leaves it once answered and goes back into it unanswered. A tapped suggestion now leaves the box
as it was when answered, and goes back into it unanswered only when the box is empty.
`test:e2e:chat` (3b) failed on the old code and passes on the new. Typing while the customer
replies is still not taken: the box holds the sent message, read-only, until the answer
(`docs/incident-lab.md`, *Customer chat*).

## A reviewer refused by Bedrock is asked again, 1 December 2026

Events grade comparisons in the backend. A judge call that Bedrock refused with a transient
error (a 503, a 500 or a throttle) got botocore's one retry 0 to 1 second later, and then that
answer had no grades and the participant was told to run the comparison again. The 22 October
event saw such refusals come four in 34 seconds. The backend now makes a refused judge call up to
three more times, after waits drawn between half and all of 15, 30 and 45 seconds, so the last
call comes 45 to 90 seconds after the first refusal and the backends of a room do not call again
in step. Each refused call stays in the job's retained reviews with unknown usage. Prompts,
rubrics, both judges, validation and the one re-ask of a rejected review are unchanged, and the
re-ask is counted apart from these retries. Any other failure is final as before; customer chat
and the managed evaluator are untouched. Local tests only; no event has run it
(`docs/build-reference.md`, *Comparison resilience*).

## Four shorter fine-print lines, 1 December 2026

The 1 December walk of the golden event measured Midweek at 1728 px: body text is 14 px, and on
Evaluate with results 53 percent of the text is 12 px. The maintainer approved shorter wording for
four 12 px notes, with no size, layout or behavior change: Evaluate's line under the grade grid
(44 words to 35) and its review-limits note (35 to 27), Run live comparison's pairs help (31 to
28) and the imported receipt's note (29 to 25). Each keeps its facts: a Partial or a disagreement
does not pass, and Not assessed, a missing review or an error leaves the run incomplete; a pass
needs both reviewers; 3 or 5 pairs are untimed; an imported receipt is shape-checked and never
re-run or substituted. No test or Studio page quotes these lines. The six-size scale is
unchanged. For larger text on a laptop, the Studio guide's Getting started now names browser zoom.
Emulated by page zoom on the walk's own Evaluate and Return pages, a 1280 px laptop at 110 and 125
percent keeps every text whole, and the grade grid scrolls sideways as it already does on narrower
windows. Stage mode (Shift+S) stays the shared-screen setting: emulated the same way, it is clean at
1440 px, but at 1280 px it clips Return to customer's RECOVERED headline and crowds the grade grid's
labels against their cells.

## Event readiness reads VPC Block Public Access, 27 November 2026

`scripts/event_readiness.py` now reads the account's VPC Block Public Access (BPA) for every row
that would otherwise be ✅, in the fleet view and in the single-account form from a laptop. It
makes two Describe calls, `describe_vpc_block_public_access_options` and
`describe_vpc_block_public_access_exclusions`, and nothing else. It never creates or deletes an
exclusion and never changes the mode: if BPA is on, report it to the owner.

BPA is an account-level setting per Region that overrides security groups and network ACLs. Both
participant URLs (Code Editor and AgentEats) are CloudFront distributions with VPC origins to the
private host, and AWS drops CloudFront VPC origin traffic that BPA covers. Under `block-ingress`
the stack completes and the box's own READY record is green, but both URLs are dead unless an
`allow-bidirectional` exclusion covers the host's VPC (an `allow-egress` exclusion does not help).
Egress is NAT only, so `block-ingress` still lets bootstrap, SSM and the host's AWS calls work,
while `block-bidirectional` also cuts bootstrap, SSM and the agent's calls. Aurora, RDS Proxy, the
Lambdas and AgentCore Runtime (PUBLIC network mode) are not affected.

A row reads ❌ `VPC Block Public Access <mode> in <Region> with no exclusion for the workshop VPC`
when the mode is not `off` and no exclusion with mode `allow-bidirectional` in state
`create-complete` or `update-complete` (an exclusion whose mode was changed ends in
`update-complete` and is in force) names the host's VPC. It adds what else is cut for
`block-bidirectional`, and that the account cannot exclude it when `ManagedBy` is
`declarative-policy` or `ExclusionsAllowed` is `not-allowed`. The setting's free-text `Reason` is
printed only in the single-account form, through `shown()`. A row reads ⚠️ when the setting is
changing (`State` `update-in-progress`) and when only a subnet exclusion covers the host (a
replacement host may land in another subnet). An exclusion for the host in `delete-in-progress`,
`delete-complete` or `disable-complete` does not cover it.

Two cases do not fail the row, because BPA is then unknown and the URL probes test both
participant URLs directly. If a Describe call fails (the Ops role's permission for the two calls is
unobserved on a DAT432 event, and a denied read must not mark a working account not ready), the
single form prints `WARN vpc-bpa: cannot read (<code>); the URL probes decide`. If an exclusion for
the host's VPC or subnet is in `create-in-progress`, `update-in-progress`, `create-failed`,
`update-failed` or `disable-in-progress`, it prints
`WARN vpc-bpa: <mode>, exclusion <state>; the URL probes decide`. The fleet row then reads
✅ `READY FOR LAB 1 (VPC BPA unread)` or `(VPC BPA exclusion unsettled)` when the probes pass (still
✅, exit code unchanged), and the probe's own ❌ with `(VPC BPA unread: <code>, cause unknown)` or
`(VPC BPA exclusion <state>, cause unknown)` when one fails. The single form also prints
`ok   vpc-bpa: off (...)` for mode `off` and a `WARN vpc-bpa` line when a VPC exclusion covers the
host. A saved run keeps `VPC Block Public Access` for the red and amber forms and plain READY for
the two ✅ forms, and `--recheck` (no credentials) cannot read BPA. Local tests only.

## Lab 101's goal says only the app writes the receipt, 27 November 2026

Lab 101's first page, **Your goal**, now names each lab's proof in plain words and says the
participant cannot declare it: at the end of the lab the app checks every order and writes the
receipt (`LAB_101_GOAL` in `guide-copy.ts`, pinned by `guides.test.ts`). The lab page's own Your
goal card keeps `GOAL` in `week.ts`, unchanged.

## The store tour is marked seen on the participant's action, and the dim follows a taller viewport, 27 November 2026

Two Low findings from the 25 November wave 1 walk, both in `spotlight.tsx`. The storefront's
Start here tour was marked seen the moment it showed, so a reload or a closed tab before the
participant acted lost it for good. It is now marked seen only when the participant follows the
ringed **Open Incident Lab** (the ring or the card's button), presses **Skip the tour** or
presses Escape once the ring has shown; a click on the dim does nothing. The other tours are
unchanged. The four dim
panels were sized from `window.innerHeight` and the page width at render, so a viewport that grew
afterwards (Safari collapsing its toolbar, a window resize) left an undimmed band at the bottom
whose clicks reached the page (dim 841 px, page 897 px on wave 1). The edge panels are now pinned
to the viewport with CSS (`dimPanels` in `spotlight-rules.ts`), and the card is placed again on
`resize` and `visualViewport` resize. `spotlight-rules.test.ts` holds the helpers' unit tests,
proven red against a mutant that marks every tour and one that sizes the panels from a measured
viewport, and two scans of `spotlight.tsx`'s source, proven red by putting back an effect keyed
on `shown` that marks the tour and by dropping the `shown` check from the marking callback. The
scans read the source; they do not render the component. What the browser does is covered only by
`checkStoreTour` in `storefront-acceptance.mjs`, run by `test:e2e:food`, which has not run yet.

## Sunday's receipt says when the export was never released, 26 November 2026

A Sunday run that repaired only the consumer finished with the export's transaction still open
and no VACUUM. `finish` was right (NOT PROVEN), but the `dead_tuples_reclaimed` row read
"Pinned at the release 0" against a rule of 0, values for a release that never happened. The
check now says **Release did not occur** when the receipt records no release time: its detail
reads "Release did not occur. There is no count at release or post-release VACUUM measurement."
and it carries the count `release_occurred` 0 in place of `dead_at_release` and `limit`. The app
draws "Pinned at the release: Release did not occur" with the rule in a sentence under it ("After
VACUUM, at most half the dead tuples counted at release may remain. This run has no release count
to compare against."). A release that happened keeps its measured count, zero included. A release
that happened with no count recorded fails as not measured ("The export released its transaction.
The lab didn't record the dead-tuple count at release, so it can't verify how much VACUUM
reclaimed."), with no invented value. A release whose request got no reply (outcome unknown)
claims neither a count nor that it did not occur ("The lab couldn't confirm whether the export
released its transaction. Without a confirmed release time, it can't verify cleanup.").
A receipt written before this change still shows its stored 0, because it carries no way to tell
the two apart. Nothing has run this on an event; it reaches one only through a Studio build.

## The kit leak check no longer flags a random record name, 27 November 2026

`test_no_exported_file_holds_a_private_string` failed now and then. The kit's eval records are
named from 12 random hex digits (`eval-<kind>-<12>.json`), and 12 random hex digits are all decimal
about one time in 281, so the check read that name as an AWS account ID. The exported kit text
holds three such names (`eval-calibrate`, `eval-capture`, `eval-freeze`; its `result` name is
fixed), so about 1 export in 94 failed. The check now skips a 12-digit run only when it is the
whole tail of a name the generators write, ending in `.json`: `eval-<kind>-<12>.json` with kind
`capture`, `calibrate`, `freeze`, `compare`, `held-out` or `decide`, and `result-<12>.json` or
`result-<suite>-<12>.json` with suite `practice` or `regression`. An ID in an ARN, a JSON value,
prose, any other file name, a `.jsonl` or `.json.bak` name, or a name with more after the digits is
still flagged, and the test file pins both sides. The kit and the app are unchanged.

## Reset the run after a stopped Fast track shows the restart line, 27 November 2026

After Stop fast track and Reset the run, the lab keeps the old run as a stopped run, so the
investigation still belongs to the current run and 3 Evaluate keeps following it. Start traffic
and Start incident used to give the repair line there ("Repairs and new orders would change the
incident...") although a participant starting a new run is waiting for the earlier investigation.
They now show "The Fast track investigation from your earlier run is still running. You can start
again when it ends." whenever the current run is stopped, finished, expired or absent
(`commandHoldReason`); a live incident keeps the repair line, and the host refusal and the Fast
track button's wording are unchanged. The browser case
`stopThenResetTheRunKeepsTheInvestigation` in `test-fast-track-ui.mjs` drives it with the real
Stop and Reset controls and is part of the Fast track suite.

## A stopped Fast track's agent run holds the whole lab, 27 November 2026

The host holds the lab while the agent's run from Fast track investigates, but the page held only
the current run, so Stop fast track, then Reset the run, then Start traffic was refused with a
pointer to 3 Evaluate that no longer showed the run. Now the page knows that run from the Fast
track list, holds Start traffic, Start incident and a new Fast track up front ("The Fast
track investigation from your earlier run is still running. You can start again when it ends."),
and the host says the same. A new Fast track while it investigates is refused with a 409 ("The
earlier Fast track investigation is still running. You can start Fast track again when it ends.") instead of failing its
agent step after two minutes of retries; the sheet's start is disabled with that line. A failed read
of the list keeps the last one, a run whose detail answers not-found five reads in a row (about 15 s;
a failed read is only a blip) stops holding until a list read made at least 15 s after it was dropped shows it RUNNING again (a first version re-read the list at once, so a run whose detail kept answering 404 was held again within one round trip, about 30 requests a minute), a restarted
job whose agent lookup fails is asked again on the next read, the Trace view is chosen once per run, and the host lines for an inspection, a
sibling lab's start and the agent service's 429 say "the agent's run from Fast track". The
browser scenario `stopFastTrackThenResetHoldsTheLab` in `test-fast-track-ui.mjs` ran green twice
on 27 November 2026 (about 570 s each). It models Start over, which leaves no run and no order of
the old one: an answer that names a run the live run does not is refused by the page, so a scenario
that kept the old run's order read "Waits for your live run to answer" instead of the hold. Not yet
read on a real event.

## Stop fast track leaves the agent's run visible, 26 November 2026

A Workshop Studio event showed Sunday's participant stopping Fast track at step 6 of 15, while
the agent was still investigating. 3 Evaluate then showed nothing running, and 5 Operate refused
Repair the consumer with "Your live comparison is running, and repair-consumer would change the
incident both runs must see", which cleared by itself about 90 seconds later. The refusal is
right (a repair must not change what the run reads) but the page hid the run and the words
described a comparison. Now the page keeps the one ungraded run in view after the stop: Evaluate's
Trace shows it with its calls and "Investigating" and says "When this investigation ends, you can
continue in 5 Operate."; 5 Operate holds its buttons with "Repairs and new orders would change the
incident. Wait for the investigation to finish." and shows a notice, "The Fast track investigation
is still running", that clears when the run ends; the host's refusal for this case reads "Fast
track is still investigating. Running `repair-consumer` now would change the incident. Follow the
investigation in 3 Evaluate and retry the command when it ends." The page follows the run the job named before
the stop, so the hold shows at once, and a read of an earlier run never ends the wait for a
new one. A real two-run comparison keeps its wording. Not yet read on
a real event.

## Start from my step writes the whole line, 24 November 2026

On Friday and Sunday the participant guide asked people to add a requirement that **Start from
my step** did not write. The generated line now ends with it (`STEP_LINE.addition`, one source in
`agenteats-app/src/lib/workshop/eval-forms.ts`). Friday: "Before the checkpoint it must match
the blocker's PID and backend start time to the settlement owner's registry entry and use a fresh
single-use authorization." Sunday: "Separately, it must ask the export's owner to end its
transaction ([release_horizon]) and only after that release run [vacuum_sessions] on
user_sessions." Each demand is stated in the lab's reference `SKILL.md` (Friday lines 27-28, 35-38,
41-42, 46-48; Sunday lines 52-64). Midweek's Validation line is unchanged. The ready hint now
accepts the new words, so a generated line shows "Ready to freeze". An independent review
tightened it: Friday needs the registry (or registration), `single-use` and a `PID` or `backend
start`; Sunday needs `snapshot` or `export`, a form of `release` (the `[release_horizon]` tag
counts) and `vacuum` (so does `[vacuum_sessions]`), so "release the lock, then run VACUUM" no
longer reads ready. The hint names what it checks for in plain words. This wording is the one
with a measured With skill 7 of 7 behind it, one run each on 24 November. The guide's step 2.2
on both pages now says the line "already requires" it (Studio repository, same build).

## Status lines that do not mislead, 24 November 2026

The golden event's bug hunt on build `8a515d84` found four status lines that read as something
they were not. Each is a text or read change only; nothing the agent, the reviewers or the
recovery checks read moved.

- **The comparison's time, split.** The status line read "5:25 so far, reviews usually add 1 to 3
  min, the reviewers are grading", and the maintainer took 5:25 as review time: it was the whole
  comparison. Once the reviewers begin, the live row now says "Reviews 2:46 so far (usually 1 to 3
  min), 0 of 2 answers graded; the agent runs took 2:38" (the clock leads with "Reviews", so the
  row no longer names the reviewers twice), and the task status line says the same in its own
  words. The
  reviews count from the newest answer, so their clock starts near 0:00 and reads longer than
  usual past 240 s; the runs' time is the pair's first start to that answer and never changes.
  The start is the pair's newest answer, taken over every answered row of that pair, so it does
  not jump back when that answer's reviews finish before an older answer's; a later pair's answers
  never move it, and the runs' time never spans two pairs (review fix, same day). While the runs
  investigate nothing changed. A pair being reviewed whose rows carry no answer time (the
  invocation is optional) shows no clock rather than throwing: picking the newest of no times has
  no date. Owner: `docs/build-reference.md` (*The participant journey*).
- **The summary line shows when it started.** "1 comparison, global.anthropic.claude-opus-5,
  Nov 24, 8:45 PM" read the report's `exported_at`, which the backend rewrites as each answer
  arrives, so the time moved from 8:45 to 8:47 for a comparison started at 8:43. It now reads
  "..., started Nov 24, 8:43 PM" from the live run's `started_at` (`comparisonIdentity`); a
  report with no live run says "exported" and its export time.
- **Fast track counts one total.** Its top line read "step 3 of 6" and "step 6 of 6" while the
  agent worked, which reads as finished, then "step 8 of 8" in "Finishing for you", because it
  counted the steps of the current phase. It now counts every step of the lab from the press
  (`fastTrackMarks`): the lab's 14 steps on Friday and 15 on Sunday (`labs/fast-track.json`), so
  the agent's step reads "step 6 of 14" (or "of 15") and the first repair "step 7 of 14". Steps on
  parallel lanes can run together; the line names the agent's step while it runs, since that is
  the one a participant watches for minutes, otherwise the latest running step in plan order. The
  dashes narrow for a long line (`now-marks.ts`: 20 px up to 8 dashes, 12 px up to 12, 8 px
  beyond), so 15 take 176 px (15 x 8 + 14 x 4) and fit a phone's 256 px card (320 less the lab page's
  `px-4` and the card's `p-4` on each side, which `now-marks.test.ts` reads from the source); at
  20 px they would take 356 px.
- **The hub knows a live Fast track.** The hub read only this browser's storage, so a lab whose
  Fast track was running on the host (participants may close the page meanwhile) read "Not
  started" and offered "Start Friday Frenzy". The hub now makes one read of each Fast track lab's
  host job when it opens, from the route the lab's page already follows, with no polling
  (`fast-track-hub.ts`): a running one reads "Fast track running" and a stopped one "Fast track
  stopped" (the lab page's `sessionOf` states), and the next-lab button says "Continue" for it
  (`hubNext`). A deployment without the workspace routes, or a failed read, changes nothing.
  `test-alias-hooks.mjs` now compiles `.tsx` so a test can render a small component
  (the hub's card is rendered in `hub-progress.test.ts`).

## Prove recovery lists the evidence's field names, 24 November 2026

To write `evidence["decision"]["owner"]` a participant had to open the `complete_recovery`
practice record and copy the names by eye (Midweek `configuration.redundant_setting_removed`,
Friday `decision.owner` and the top-level `checkpoint_committed`, Sunday `slot_preserved` and
`horizon.holder_released`). The evaluator.py editor now shows **Fields in this evidence** under
the box: one button per field of that record, each inserting its Python read at the cursor, or
over the selection, and touching no other character. The list is derived from the lab's
`complete_recovery` record, the one **Open the record** shows (read once the case list loads, kept),
never from a solution; a test checks that every `evidence[...]` the three reference evaluators read
is a field it lists. It is a lookup, not the supplied conditions, so it does not make the exercise
assisted. The edit goes in through the browser's own insert, so Undo works; a pointer press returns
to the box, and a key press stays on the button so several fields go in a row, with a visible line
saying where each went (line and column) in one live status that stays mounted and differs on
 every press, and each button is described by what it inserts. Owner: `docs/build-reference.md` (*Prove recovery*).

## The written line after Add this step, 24 November 2026

**Add this step** saves the reference skill's own step, which says more than the short sentence
the questions build, and the card then moved on without showing it. Write skill now shows the step
as the SAVED `SKILL.md` holds it, captioned "Now in your SKILL.md. This is what the agent reads"
(`AddedStep`, `savedLine`), and it stays until the participant leaves the task: above the next step
while one is left, and under the finished card, outside its fold, once every step is written.

The integration run found that a failed save still folded the card to "Step written" with a green
check, and a review found the card's state came from the last Add button's result, not from the
file. It now comes from the file: a step (or Midweek's proofs, which had no such handling at all)
is written only when the last saved text holds it and nothing is saving. While a save runs the card
says so and stays open. An added step in the draft but not the file shows an alert with **Try
again** (disabled while a save runs). When Code Editor saved a newer file the alert sends the
participant to Keep mine or Take Code Editor's, because Try again would loop on a stale base. A
step typed in Your SKILL.md and never added gets a plain note, not an alert. A panel save after a
failed Add folds the card. The line shown is the saved text, so later edits do not appear in it.
`doneState` and `editCardView` carry each path, with a test for each. (The short sentence
"What your step means" was removed on 25 November 2026.) Per lab state
resets because `SkillStep` sits under the lab's keyed fragment (`week-workspace.tsx:1484`).

The final browser run found two more. The written line stayed under the folded card for good and
the Write skill row stayed 717 px tall, so typing the freeze line scrolled the step column by about
199 px (motion suite). The line is now shown whole until the participant starts the next card
(Check my skill pressed or run by itself, its result back, or the lint passed), and then folds into
a closed disclosure, "What the agent reads", under the done row: about 56 px (a 44 px summary and
a 12 px gap) against about 255 px open, computed from the markup. (Superseded on 25 November
2026: the line is a closed disclosure from the save on, and `writtenLineView` and `movedOn` are
gone.) And a
conflict raised two alerts, the panel's banner and the step column's line; the banner beside Keep
mine and Take Code Editor's is now the only one, and the step column's notice is plain text that
points to it (`saveNotice`).

## The flipped check's quote beside the result, 24 November 2026

Evaluate's result (*With your skill the agent passed N of 7 ...*) carries, under the flip count,
the reviewers' quote for one check that flipped to Pass with the skill: the first in the rubric's
order whose With skill answer holds a quoted sentence (a flipped check with none is passed over),
with the check's name, cut at a word past 220 characters, and **Show why**. **Show why** opens
that check's **Why?** panel and moves focus into it (`resultQuote`, `flippedQuote`). Nothing is
fetched, and nothing shows when no check flipped or a planned run is not yet reviewed. Tests
cover the first flipped check lacking a quote, the reviewers disagreeing on either side, an
incomplete comparison and a long quote; the focus move has no DOM test in this repository.

The integration run showed the quote beside a finished comparison while Your guess first still
waited, and Midweek's quote ("Growing the pools would only pin more connections; Aurora has
capacity") ruled out two of the three guesses before the participant made one. The quote now
shows only once the guess sentence is written (`resultQuoteView`, from the browser store the
guess card writes, no request); before that a neutral line says the quote follows the guess. Its
lead now reads "Your skill turned the check **Which cause** to Pass. The reviewers quoted:",
because "Which cause" is a check's name and read as a question.

A held room for the quote was tried so the left panel would not shift, then removed: at 1440x900 it
left 120 to 180 px of blank space between the quote and the table, worse than a shift. In the
normal flow Run already requires a guess, so the quote mounts together with the report and nothing
shifts. Only odd states (Fast track, another browser, cleared storage) show the neutral line
first and shift once when the guess is committed, which is acceptable.

A review found the gate covered only the hero quote. The Why? panels, every grade that opens
evidence (table, check strip, Scorecards), the Trace's reasons, legend and marked sentences, and
the answers dialog all showed reviewer quotes before the guess. They now read one gate
(`guessGate`), and the table says "The reviewers' quotes open after you write your guess." until
then; the grades stay. The gate opens on a committed guess, not three typed words: a picked
option, or a sentence whose box lost focus or got Enter, so a quote no longer appears mid-sentence
(Run keeps its three-word gate).

A second review asked for more. A guess stored by an earlier visit, or the one in the box when Run
is pressed, now counts as committed (a stored sentence was finished then; typing on Evaluate after
a report exists still needs blur, Enter or an option), so the quotes no longer stay locked after
Run. The quote mounts with the report, so it is not announced on its own in the normal flow; the result arrives as a whole and the existing status announces it.
In Write skill, Try again moves focus to the written line only when it saved, the
alert names every unsaved section, the conflict has one alert, and a step lost to Take Code
Editor's says "Code Editor's file does not have this step yet. Add it again."

The final browser run found the quote opening after three typed words with no blur, Enter or pick
(Midweek in one walk, Friday in another, never Sunday). The suspected cause, found by reading the
code and not reproduced in a browser: Your guess first counts as done at three words
(`diagnosis: diagnosisReady(diagnosis)` in `week-workspace.tsx`, the card's done line "Guess
saved"), so it folds after its linger, which differs by lab and by how fast the participant types;
the fold takes the focus from the box, the browser blurs it, and the box's `onBlur` committed the
guess. A blur now counts only while the box is on screen (`blurIsUsers`). The first hypothesis, that
the "typed on this page" flag lived in component state and reset on a re-mount, did not hold: it was
already a module-level map, so a re-mount did not reset it. It was still replaced, because it was
inferred from a live store: the guess store (`guess-store.ts`) now decides "an earlier visit's
guess" once, from a snapshot taken before anything is typed, and a commit is only an option, a
user's blur, Enter or Run. A pure test types key by key, re-reads the store between keystrokes and
reloads, and proves the quote stays gated until an explicit commit.

The browser refuted that first fix: 15 of 15 runs (58 characters at 110 ms a key, three labs, five
each) still leaked, because at the blur the box was in the page and had one layout box, since
Chromium keeps layout boxes for content in a closed `<details>`. The fold itself was the bug, and it
was already on the published build (a0b7d94b, `week-workspace.tsx:904`, `diagnosis:
diagnosisReady(diagnosis)`): Your guess first counted as done at three typed words and folded about
1.6 s later, in the middle of a sentence, so a participant lost the box while typing. The card is
now done only when the guess is saved: **Save my guess** beside the box (enabled at three words),
Enter, a picked option, or a blur of a genuinely visible box (not inside a closed `<details>`, and
visible by `checkVisibility()`). Run opens only after the guess card is done, so the guess is saved
first; Run still saves a guess left in the box. "Guess saved" shows, and the card folds, only then.

## Friday and Sunday open with what changed, 24 November 2026

Customer impact on Friday and Sunday starts with a short card, **What changed since Wednesday**
(`what-changed-card.tsx`, `lab-changes.ts`). Friday: the same six tasks, and Wednesday's fix is
still in place; a weekly payout job pays the restaurants; the payment happens outside the
database, where Aurora cannot see it. Sunday: the same six tasks, and Wednesday's and Friday's
fixes are still in place; two problems at the same time, and fixing one does not fix the other;
Alex will report one of them, and no customer will report the other, so the participant has to
find it (the maintainer chose these words after an independent review of the wording; the last
claim follows from the runbook's symptom list rather than a sentence that says it). The first version said the repair, its order and the proof, which are the answers of
the Choose the fix, Write skill and Finish predictions (an independent review, 24 November), so
the card now says only what is new about the incident. `no-answer-leaks.test.ts` fails when a
line repeats or paraphrases any option of those cards or any Write skill choice, names a repair
tag or a repair word, or orders steps. The card is plain, with nothing to dismiss, and shows
whether or not Lab 101 was done. Midweek has none.

The lab page's goal line (`GOAL` in `week.ts`, shown by `now-goal.tsx` from Customer impact on)
states the correct Finish prediction in all three labs ("Every accepted order committed once",
"each payout is paid once", "Every paid order reaches its kitchen once"). The maintainer kept it on
24 November: the goal says what done looks like, a prediction is never marked right or wrong, and
its lesson is in the wrong options (paid twice, a second ticket). The leak tests do not read
`GOAL` on purpose.

The leak detector (`answer-leaks.ts`) once let "Omar's checkout at one restaurant times out while
another restaurant works" through, because a possessive left an empty word that diluted the
overlap ratio. It now removes possessives and apostrophes, gives every inflection one stem
(resume, resuming and resumed; drop and dropped), reads Evaluate's three guesses as choices, and
matches a short line or option on two shared words. A repair word list per lab (timeout, commit,
settle, reconcile, provider, rollback and owner for Friday; ticket, kitchen, export, reporting,
owner and schema for Sunday, with the existing ones) and the ordering words (once, until, last,
only after beside then and before) are matched as word starts, so "kill" no longer matches
"skill". A scene word that is not a repair stays out on purpose: payment, database, order,
checkout, slot and lock. `no-answer-leaks.test.ts` holds a corpus of nineteen lines that must be
caught, five that must pass, and the list of repair tags against each lab's runbook.

## More facts to read while you wait, 24 November 2026

Midweek keeps two **Did you know?** facts and Friday and Sunday each have six, each checked on
the day against the official page it links (`workshop/labs/did-you-know.json`): PostgreSQL 18, or
the Aurora PostgreSQL or RDS User Guide where Aurora's or the proxy's behaviour is what the fact
is about. Two independent reviews found the first sets wrong or priming. Friday's `FOR KEY SHARE`
fact was backwards (the lock blocks `DELETE` and any `UPDATE` that changes key values, and other
updates do not block it; the row-level lock section of `explicit-locking` says so). The maintainer
then ruled that facts should stay on the labs' own topics, so the rule depends on where a fact
shows:

- **Start incident's wait** (Customer impact, task 1) comes before Write skill's picks, Predict's
  reveal and Operate's Choose the fix. Its facts (the last three of a lab; none for Midweek) may
  state, paraphrase or give the reason for no choice and no prediction, and use no word that
  carries a reason's claim.
- **The Trace** (Evaluate, task 3) comes after Write skill and before Operate. Its facts (the
  first three of a lab, Midweek's two included) may explain the mechanism, and are not held to
  repair words, reasons or reveals; they state no option, pick or guess, and make no wrong fix
  sound right: no unlimited-WAL nudge toward dropping the slot, no locks-released-at-transaction-end
  nudge toward ending the session, no grow, restart or rolled-back wording. The checks match a
  word in any inflection (retry, retried, retries; hold, held).

A third review asked for two changes to Sunday's facts. `restart_lsn` no longer carries the community-only
`max_slot_wal_keep_size` clause: no Aurora page says how Aurora treats that setting, so the fact keeps what is true
on both (the address of the oldest WAL the slot's consumer might still need). The `OldestReplicationSlotLag`
fact now names the replication slot, because "replica" alone reads as Aurora Replica lag.

`did-you-know.test.ts` holds each surface to its rule and catches the facts the reviews rejected;
it also fails on a link outside `/docs/18/` or the Aurora and RDS guides, a forbidden timeout or
a section that names one, and a setting stated without "community PostgreSQL" or "Aurora". The
lexical guard cannot see a bearing that shares few words, so each new fact still needs a human
read against `learning-checks.ts` and `skill-fill.ts`.

Start incident's wait shows a new fact every 25 seconds while the command runs, in a card that
holds the height of its tallest fact (a hidden copy of each fact, made from the card's own
markup; the Trace holds its three the same way), and swaps only the fact's words, so a focused
Hide button or source link keeps focus. Source links name `/docs/18/`, because `/docs/current/`
moves to a newer release.

## One term reworded across documents and imported sources, 24 November 2026

A term the maintainer retired is gone from the tracked tree: ten files (documents, a template
comment and four imported sources) now say "upstream agent", "upstream agent without skills" or
"investigation agent". Meaning, results and code behavior are unchanged. The four imported files
carry new hashes and the reason in their `PROVENANCE.json` entries, the agent source's hash is
followed in the live Midweek example config, and `docs/public-identity-audit.md` records the old
and new hashes. The live agent staging checks the source against its provenance hash, so the next staged
package carries the new bytes.

## The take-home kit stands alone, 24 November 2026

The repository stays private, so the exported testing kit is all a participant keeps. Its README
now leads with what the kit is for and the two checks to run, in plain words (Without skill and
With skill, never arm or baseline), then the file table and the deeper material. The kit gains:

- `evidence/comparison.json`, the lab's best graded comparison: a completed, verified live pair of
  the lab's current run with both reviews on both answers. Of those, the newest *known* to have
  used the kit's own `SKILL.md` (and frozen `rubric.json`) is chosen, then the newest whose hashes
  are unknown, then one known to differ; the file says `skill_changed_since_comparison` and
  `rubric_changed_since_comparison` as `false`, `true` or `null` for unknown (a missing hash is
  never a match, so a participant is not shown an old result as the current one, and not denied
  the evidence either). A comparison made before the participant froze a rubric was graded with
  the lab's standard rubric (`live_comparison.py`, `rubric_text`), not `rubric.json`
  (`eval_package.py` `rubric_source`); comparing the two would report a change that never
  happened, so such a file says `rubric_source: lab_standard_rubric` and `null`. The file holds its
  ID and start time, the agent's model, the hashes of the skill and rubric it used, the seven
  checks with each run's agreed result, both reviewers' grade, reason and exact quotes, and the
  two final answers. It is built field by field in `workshop/exercises/kit_comparison.py`, never
  from a copied record, so no tool output, trace or session ID can reach it. The free text passes
  through `kit_scrub.py`, which removes the shapes listed in its docstring: ARNs, account IDs,
  CloudFront, AWS and `on.aws` hosts, EC2 internal host names, emails, home paths, EC2 and VPC IDs,
  private IPv4 addresses, log group paths, the event names the templates give the cluster,
  instances and functions, and credentials: access keys, session tokens, `X-Amz-*` headers and
  query values, SigV4 and Bearer `Authorization` headers, `aws_secret_access_key`-style settings,
  API keys, JWTs, editor-link tokens and any password (also in a URL). Public IPv4 addresses stay, since
  they look like four-part versions and the workshop's hosts have none. It does not remove a UUID (an order, a
  comparison and an event look alike) or a name it has never seen, so the kit's README tells the
  participant to read the file before sharing it. A record that cannot be read is skipped and
  listed in `manifest.json` (`comparison_skipped`), so an export always works; that includes
  a record that is a link or larger than 16 MiB, which `read_participant_file` returns nothing for. With no usable
  comparison the file is absent and `manifest.json` says `"comparison": null`.
- `guardrails/README.md`: a plain page (`workshop/exercises/kit-guardrails-readme.md`) on what the agent's database login may read,
  how the allow list decides, and where the Runtime and the diagnostics Lambda check a statement.
  `test_kit_comparison_and_leaks.py` pins the allow list's names and refusals the page cites to the code, and the login's numbers to `scripts/provision-live-agent-reader.py`.
- `week/`: `README.md`, which tells the three incidents in plain words (customer, symptom, cause,
  repair in order, what proves recovery, and the lab's own lesson sentence from `LABS`; each fact is from the labs' own cards and
  runbooks, and a test holds the check counts to the cards), and the `runbook.md` and
  `behind-the-incident.md` of all three labs, whichever lab exported the kit.
- `mcp-server/`: a starter MCP server a participant can install and run at home, with its SQL
  allow list, its tests, a README written for the kit (`kit-mcp-readme.md`) and the event's exact
  package pins (`constraints-reinvent-2026.txt`, copied as `constraints.txt`; install with
  `pip install -c constraints.txt -e '.[server,dev]'`). It leaves out `scenario_bridge.py` and its
  test, which call the workshop's scenario code: `server.py` now registers the eight mechanism
  tools only when the bridge imports, and the five tests that read the repository's own files skip, through `require_workshop_repository()`
  in `mcp-server/tests/workshop_repository.py`, only when the repository's `labs/` folder is absent. The default server (`python -m aurora_pg_guardrails.server`) is the advisory one with
  no mutating tool; `create_index` and `run_vacuum` exist only on `build_executor_server()` and
  refuse to run without `AURORA_MCP_ALLOW_MUTATIONS=1`. The README ends with a worked, tested
  way to add one function to the allow list. `constraints.txt` is the lock's pin lines under a
  header that names only files the kit holds (the repository lock itself is unchanged, and has no
  hashes; adding them is a repository-wide decision for the owner), and the README installs pip at
  its pinned version first (`{{pip_version}}` in the page, filled from the lock by `kit_tree.py`,
  so it cannot drift from `constraints.txt`). `server.py` tolerates only the bridge module's own absence
  (`ModuleNotFoundError` named `aurora_pg_guardrails.scenario_bridge`); a bridge that is there and
  broken stops the server (`mcp-server/tests/test_optional_bridge.py`). The README says what
  `recommend_terminate_backend` returns (an approval target, no SQL) and that
  `WORKSHOP_ALLOW_MUTATIONS` is an alias of the mutation switch; a test holds both to the code.

- `agent-config.json` and `agent/`: the real model, nine tools and limits of the workshop agent
  instead of a placeholder, each read where it is set (`kit_tree.py`: the Runtime's
  `APG_MODEL_ID` in `eval-skills-live-agent.yml`, the Runtime's own limit constants, and
  `workshop/labs/tool-labels.json`, which a test holds to the Gateway's tool catalog);
  `agent/tools.md`, with each tool's plain label and what it reads, and the three layers that kept
  the agent read-only (its login, the Runtime's check before the Gateway, the Lambda's own
  checks); and `agent/gateway-tools/`, the diagnostics Lambda's code as reference.

- `examples/`: working Amazon Bedrock adapters for `harness.py run` (`bedrock_agent.py`, which
  answers from a case's evidence with no tools, and `bedrock_reviewer.py`, which grades every
  rubric criterion through one flat tool call and keeps only quotes that are in the answer; a PASS
  with none is an error). Both use boto3's Converse API and the normal AWS credential chain, and
  the kit's README says they need the participant's own Bedrock access and shows the exact
  command. They run with `examples/agent-config.json`, the agent's model with an empty tool list,
  because the harness requires an adapter's reported configuration to equal the one it was
  sent and the example agent has no tools. Their sources are
  `workshop/exercises/kit_examples/`; `test_kit_bedrock_examples.py` checks the contracts with a
  stubbed client and runs the real harness over them. Both build their client in
  `examples/bedrock_client.py` (10 s to connect, 300 s to read as the live comparison does, four
  attempts in `standard` retry mode), because botocore's 60 s default fails a long review. Nothing in the repository calls Bedrock.

- The kit's harness keeps a failed adapter's reason: the row's error holds the last 2 KB of its
  standard error through `kit_scrub.py` (shipped in the kit root), and the last console line says
  how many runs completed and errored and quotes the first error, also on an all-error run or a
  run that stopped early. Before, standard error went to `/dev/null` and a missing Region read
  only "Adapter exited with status 1". An error with no message (`KeyError()`) is recorded by its type
  name, and the summary line never fails on an empty one. `test_kit_adapter_errors.py` runs real
  failing adapters.

- The agent files read their values strictly: the Runtime's `MODEL_TURN_SECONDS` (600, after
  which no new model turn starts) and `AGENT_MAX_TOKENS` (32000) are now named constants in
  `agents/agentcore-runtime/app.py` that `kit_tree.py` reads beside `INVOCATION_SECONDS` (660), and
  `agent/tools.md` states both times. The model must be one literal `APG_MODEL_ID`; a `!Ref` or a
  second setting stops the export. A test holds it to the code editor template's
  `WORKSHOP_AGENT_MODEL_ID` and to the backend's default.
- The kit README no longer names `init`, which the kit does not have; the week page defines the
  terms the labs teach where they first appear; and a development export's guardrails page says
  plainly that no source revision was recorded.

The leak test builds every secret-shaped fixture (JWT, access keys, token, URL password) from
  pieces at run time, so no scanner reads a literal in the repository as a real secret; the values
  the scrub sees are unchanged.

A leak test builds a kit from a comparison record whose tool output holds an ARN, an account ID,
CloudFront and RDS host names, a token, an email and home paths, and fails when any appears in
any file of the ZIP. It covers every file of the ZIP, the starter server and the agent folder included. It was shown red by exporting a raw invocation field, then green.

## Save states and the guess gate in the browser suites, 25 November 2026

The walk holds the step card's save states (saved, failed, retries out, the file changed, saving,
typing without Add, Save in the panel, Try again and its focus, Take Code Editor's, Midweek's
proofs and both unsaved sections named) and Evaluate's guess gate (nothing of the reviewers before
a committed guess, a stored or Run-committed guess opening the quote, three words not committing,
and the quote mounting in the normal flow). The quote's sentence is inside the answers the page
shows, so only the reasons and the marks are gated; a conflict raises one alert beside Keep mine and
Take Code Editor's. See `docs/build-reference.md` (*The save states and the guess gate in the
walk*).

## The guess card and the motion check in the browser suites, 25 November 2026

The walk types a sentence into the guess box key by key (110 ms a key, 3.5 s idle after it) on all
three labs: the box stays visible and focused, the card stays open, the waiting line holds and no
quote shows until the guess is saved with Save my guess or Enter. The walk, the journey, the
click-through and the motion suites save the guess before Run, because Run sits in the next card,
which stays hidden until then. The motion check's Write skill snap (a tile 25 px shorter in one
frame, on a busy machine) came from the card's body being empty for a frame or two while the last
step saved; the card now holds the form's room until the saved line arrives. See
`docs/build-reference.md` (*The guess card in the walk and the motion check*).

## Scanner findings in the templates carry written reasons, 25 November 2026

Per-resource `Metadata` in the six `deploy/templates/eval-skills-*.yml` templates (not the main
template) now holds `checkov.skip` and `guard.SuppressedRules` entries for findings the workshop
accepts or that do not apply, each with its reason beside it. No property, condition, parameter
or output changed: a script loaded every template before and after with a CloudFormation-aware
loader and found only the added `Metadata` keys. `deploy/templates/README.md` (*Static analysis
suppressions*) lists what is suppressed and why. cfn-lint 1.59.0 reports the same on both
versions. A re-scan of a published build is what confirms a scanner honors an entry.

## Fewer small words on three Incident Lab screens, 25 November 2026

A live event measured three screens at 1440x841 with more than half their words under 14 px:
Sunday's Write skill on arrival (410 words, 55 percent), Midweek's Return to customer (317 words,
63 percent) and Evaluate while a comparison runs (364 words). The maintainer approved three
display-only changes, none of which touches what the AgentEats Agent reads or what is graded.
Write skill shows Your SKILL.md's text at 14 px and shows each step once: the card's "What your
step means" is gone (the left pane already shows the pick live, and the tour stop "Your line, as
you decide" now rings that line); the runbook's words, the saved line ("What the agent reads", the
Validation echo too) are closed disclosures; and the worked example folds by itself at the first
pick. Return to customer keeps the outcome panels and "Every check: N of N passed" and puts the
check tiles behind a disclosure, closed when all passed and open, failures first, when any failed.
Evaluate's Trace explainer is two plain sentences at 14 px and still says that a difference between
two runs is not proof of a skill effect. The bytes Add this step and Add to my skill write are
pinned by a hash per lab (`skill-fill.test.ts`, taken on `main` before the change). Owner:
`docs/incident-lab.md`, `docs/build-reference.md` (*Write skill*). The Studio guide's lines that
name the removed text are listed for the maintainer.

## The clarity pass in the browser suites, 24 November 2026

The integration of the six clarity branches now has browser assertions for what it changed. The
Did you know? card keeps one height across its facts and across Hide and Show on Start incident's
wait and on the Trace; focus on **Hide** survives a new fact (a fake clock jumps the 25 s); Start
incident's fact is absent on Midweek, after the command ends and inside its record; **Show why**
moves focus into the Why panel; the added step's written line shows only after a save that worked
and its alert after one that failed, found the file changed or ran out of retries (the fake relay
has a `saveFault` switch for it); and Friday's and Sunday's What changed card says its six lines.
Each assertion was proven red once against a plant, then the plant was removed. One finding for the
lab-story branch: after a failed save the card folds to **Step written** and the alert sits inside
that folded row, so a participant does not see it. Details are in `docs/build-reference.md`
(*The clarity pass's browser checks*). The walk's early-freeze check also expected Friday's and
Sunday's line to read "add" after **Start from my step**; the rubric-line branch now writes the
guide's requirement into it, so every lab reads "ready", and the walk says so.

## The wrap check finds Write skill's views, 24 November 2026

The walk's early-wrap check looked for Write skill's two views (Your SKILL.md, Runbook) as radios,
but they are pressed buttons, so it skipped them without a word and had never read them. It now
finds them by `data-skill-view` through the same `panelViews` helper as the page-size check, and a
view or choice the page does not show fails the walk naming it. Proven red: a planted narrow
sentence in the Runbook view failed `midweek skill: text wraps early`, and a missing locator
failed `the Your SKILL.md choice is shown`. The shipped UI had no early wraps in those views.
Details are in `docs/build-reference.md` (*The wrap check*).

## One notification per customer event, 24 November 2026

On the 24 November event, at 1440x900 on Customer impact, three notices told the same customer
failure at once (Omar on Friday, Alex on Sunday): the header pill, the arriving card on the Now
card, and the storefront's "From the storefront" note, which sat bottom-left over the card's
**Reply** until dismissed. The note for a failed order is now not raised while the Now card is on
screen. On another task, or with the map band folded on a phone, it is the only signal and is
raised as before; a recovery note is never held back. Details are in `docs/incident-lab.md`
(*The customer messages first*, *One notification per customer event*).

## Maya's arriving message on the dark Now card, 24 November 2026

In the dark appearance the row that announces Maya's message on Customer impact's Now card was
inverted to a light surface with black words, which the maintainer found a stark white block. It
is now a charcoal surface (`tile`) inside a light grey edge (`ink-3`), with light words, and its
unread dot breathes slowly (opacity and size, no shake), standing still under reduced motion. The
white pill on the title row, and the light appearance, are unchanged. The `focus-on-ink` colour,
which only the old row used, is gone. Details are in `DESIGN.md` (*Customer message*), and
`test:e2e:chat` (7l) holds the edge, the words' contrast and the dot's motion. A review the same
day checked the row's edge against the card's rounded corner at 1440x900 (it sits clear of it) and
gave **Reply** a visible hover on the row, since its old hover fill was the row's own colour.

## The Incident Lab page holds still, 24 November 2026

A real mouse wheel on a live event scrolled Evaluate's *What your skill changed* (scorecards
open, 1440x900) to a black screen: the document was 3,721 px tall in a 757 px window. The
panel's `sr-only` captions are absolutely positioned and the scrolling panel was not a
positioning context, so they escaped its clipping. Every scrolling panel of the lab is now a
positioning context (`relative`), the page holds at the window's height from 1024 px, and below
1024 px it scrolls as a document as before. `test:e2e:walk` measures it on every task and view,
and `design-contract.test.ts` fails on a scroller with no positioning class. Details are in
`docs/build-reference.md` (*The page holds still from 1024 px*).

A review the same day widened the guard: sideways scrollers (`overflow-x-auto`, in tables, the
check strip, receipts and code boxes) are positioning contexts too, the walk also measures the
page's width and that neither column scrolls sideways, and it fails when a view or the scorecards
it expects are missing (Write skill's views are buttons, which the older wrap check, reading them
as radios, silently skipped). The class test accepts a position class only of the scroller's own
variant, reads single-quoted strings, ignores comments and fails on a vacuous scan. A walk-time
check also fails on any absolutely positioned element that escapes a clipping box, `overflow-hidden`
included, so that kind needs no class rule.

## Audit fixes in the documents, 23 November 2026

An independent audit of 23 November found these in the source documents. Each was checked
against the code first.

- The playbook named `--comparison-id`; the flag is `--comparison`
  (`workshop/exercises/eval_loop.py`). No other file names the old flag except this file's
  15 November entry, which records its removal.
- The playbook filed **Freeze my rubric** and `loop <lab> freeze` under Evaluate. The app has
  freezing in 2 Write skill, so the freeze step now sits at the end of the Write skill section
  and the Evaluate heading reads "Evaluate: run the agent, check the grader".
- The evaluation metrics page showed a "Yes." headline with rules for Yes, Mixed and No. The app
  prints the counts alone, led by "Mixed result. " only when some checks improved and others
  worsened, or "Not yet: C of P runs reviewed." while incomplete
  (`skill-comparison.ts`, `checkSummary`). The renderer now says exactly that.
- The same page said the criteria are copied from "the rubrics the judges read" and gave each
  lab's rubric hash as the one the judges graded with. A participant's run is graded with their
  frozen rubric, which holds the line they wrote, so its `rubric_sha256` differs. The renderer
  says so in the introduction, the hash paragraph and each lab's line.
- The Studio page on building your own evaluation framework says the lab's `eval/` folder holds
  Midweek's `recorded-responses.json`. That is true (`labs/01-midweek-munch/eval/`); the kit does
  not hold it, and the page does not say it does. No change.
- `labs/03-super-bowl-sunday/live-operations.md` kept a 40-minute budget; the guide's time box is
  35 minutes (`README.md`). Its "19 of 19" is the local guide-pace record at that revision, and
  now says the receipt holds 20 checks. The Stuck? lines in the three lab READMEs named the
  Customer impact link, which leaves once Start incident is pressed; they name the title row's
  **Reset Midweek**, **Reset Friday** or **Reset Sunday**, then **Reset the run**.
- The Sunday stuck-line read "usually takes often 10 to 15 minutes"; it now reads "often takes".
- No source document names `completion_record.py` as the receipt writer, and none says
  "Talk to Maya" is the only way into the chat: `docs/incident-lab.md` describes the card's
  arrival row with **Reply to Maya** as well as the chip. Those two guide findings are Studio only.

Studio pages that embed the changed source documents: `01-evaluation-metrics` (rendered from
`docs/evaluation-metrics.md`) and `02-skill-evaluation-playbook` (from
`docs/skill-evaluation-playbook.md`). Re-embed both at the next repin.

## Fixes from the 23 November event walk, 23 November 2026

The walk of build `74e84734` (source `e85f99cb`) on a fresh event recovered all three labs with
With skill 7 of 7 (Studio `NEXT_BUILD.md`, *Walk records cited by the source*). The maintainer
asked for every finding, and the fixes deferred before it, to be fixed for the next event.

- **The Runtime's OTLP log stream exists from the start.** The event's live-agent template and
  the development template create `otel-rt-logs` in the Runtime's log group
  (`RuntimeOtelLogStream`). The OTLP log exporter writes there and never creates it; on the walk
  every OTLP log batch was refused with HTTP 400 from 18:18 to 18:30 UTC, CloudTrail shows the
  metrics exporter creating the stream at the second the refusals stopped, and Midweek's two
  runs kept 7 and 12 OTLP log records against 404 to 1,195 for later runs. Spans were not
  affected. The walk also ran ADOT 0.23.0 for the first time on an event (spans with
  `telemetry.auto.version` 0.23.0-aws, SDK 1.45.2, platform V1), closing that open item.

- **Your week so far no longer credits the solution's recovery check.** After a Fast track the
  hub, Copy summary and Download summary said "Rejected 23 incomplete fixes" under the
  participant's recovery check and counted it in "incomplete fixes your recovery checks
  rejected", while the same run's *Your evidence, together* said the solution supplied it. They
  now use the Evidence trail's rule, count only the participant's own checks, and treat a record
  they cannot read as unknown, never as the participant's.

- **Customer chat and the practice record.** A reply that arrives while the chat is minimized
  is in view when it is shown again; the arriving bar is inverted in the dark appearance, so it
  is not missed; a reload keeps the conversation for the same lab, stage and run, and a
  conversation the backend lost starts again instead of trapping the participant. Prove
  recovery's practice record box grows with the window (`clamp(18rem, 70dvh, 48rem)`), so a
  Midweek record shows whole on a laptop. The build reference's "fixed 176 px scroll padding"
  was stale: it was removed on 8 October (`08179bf2`).

- **The advanced tracks' start cards give one route per state.** Friday's *Start the ETA
  incident* and Sunday's *Start incident and stop the kitchen* said "Reset the run first if this
  run has an incident" while the disabled button said to Start traffic for a new run. They now
  say: after a finished run, select Start traffic; if the run already has an incident, Reset the
  run first, then Start traffic.

- **A contained or resumed advanced repair shows done.** Contain checkouts and Resume the
  kitchen show a green check once they ran on this run; they stay optional and count toward
  nothing.

- **Customer impact's stepper line no longer goes blank between the repair and Finish.** It
  keeps the dated failure ("Restaurant timeout at incident start"; Sunday "at start") from the
  order after the repair on, in all three labs.

- **A stopped Fast track offers a new one.** The card of a Fast track that stopped at NOT PROVEN
  offers **Fast track a new run** beside Go to 1 Customer impact.

- **A Start over typed in the terminal clears "Guess saved".** The page forgets the saved guess
  when the run journal lists a Start over record it has not read (record names, not clocks).

- **A freeze made by hand after a Fast track is warned about when it goes stale.** The warning
  is hidden only for a freeze made before the Fast track's receipt.

- **The agent's vacuum settings read passes again.** Since `8385e8a6` (22 November) the allow
  list refused the Sunday agent's `pg_settings` read naming `log_autovacuum_min_duration`, which
  builds before it allowed: the name was on no list, and the autovacuum family matches by prefix.
  It is now listed by exact name (no `log` family: `log_directory` and `log_filename` are
  sensitive). A well-shaped read naming a setting on no list is refused with a message that names
  it (at most five names, each cut to 63 characters) instead of the shape message, which had told
  the agent its `WHERE` was malformed; a sensitive name keeps the sensitive refusal.

- **Five read functions the agent called are admitted** (maintainer's decision, 23 November):
  `regexp_replace`, `clock_timestamp`, `pg_get_expr`, `pg_get_userbyid` and
  `txid_current_snapshot`, each with its lab as source. They decode or rewrite values the agent
  can already read and have no side effect; `txid_current`, which assigns a transaction ID, stays
  refused, and so do the credential catalogs, now with `pg_user_mapping` beside
  `pg_user_mappings`. The agent's SQL runs through the Data API with `continueAfterTimeout=False`
  set explicitly, so the 45-second call limit stops it. Refusals by older rules still happen
  (the agent keeps finding unlisted functions); the golden event's bar is that none comes from a
  rule added since the last walked build.

- **Midweek's rubric line uses plain names** (maintainer's decision, 23 November). *Start from my
  Validation* rewrites the reference Validation's two shapes, "committing one uniquely tagged
  checkout" and "after/before closing ... and draining requests", as "committing one test order"
  and "... and letting in-flight orders finish" when it builds the line the reviewers grade;
  other sentences stay exactly as the participant wrote them. The participant's saved
  Validation, which the agent reads, keeps the runbook's words. The first run with this line
  needs a new 7 of 7 on a fresh event.

- **Customer impact's tick waits for the confirmed incident** (maintainer's decision, 23
  November). *Next: Write skill*, offered while Start incident still runs, no longer ticks step
  1 at once; the tick comes when the incident is confirmed on the current run, also when the
  participant never returns to Customer impact, and, when Next is pressed, from the run's
  confirmed receipt where the incident read never arrives; leaving by the stepper still needs the
  confirmed incident. When two steps finish a render apart, the screen reader hears only the
  later one while its completion still plays (`completionToMark`), so a receipt that finishes
  both announces *Operate done*.

- **Fast track runs on the host** (maintainer's decision, 23 November). A browser froze a hidden
  tab's timers, so a fast track whose tab was hidden stopped until it was shown (17 minutes on the
  10 November event), and the app and guide told participants to keep the tab in front. The
  backend now runs the job with the page's former steps, rules and values, and the page only
  starts, reads, stops and retries it: a hidden or closed page no longer stops it, and the card
  says the run goes on in the background. Two independent reviews found and closed a reset that did
  not stop the job, two presses making two jobs, a retry that reset the participant's run, unordered
  saves and lingering credentials. Built with local tests and the fake host; the golden event is
  its first host.

- **A graded comparison's Trace no longer mentions Fast track** (23 November). The line shown
  before a run's first call ended with "Fast track itself keeps running without it" in both
  places, so a normal comparison told the participant about a feature they were not using. The
  comparison's line now stops after "The Trace updates while this tab is open."; only the Fast
  track card keeps the added sentence (`NO_CALLS_YET_FAST_TRACK` in `trace.ts`, held by
  `trace.test.ts`).

- **"Test order" in Midweek's and Friday's graded text** (maintainer's decision, 24 November).
  The runbooks, the solution skills, Friday's starter, Midweek's hints and both labs' expected
  behavior said "uniquely tagged checkout" (and Midweek's solution "draining requests"), which
  the reviewers read in the frozen rubric. They now say "test order" and "letting in-flight
  orders finish", the words Start from my Validation already writes; the skill hint for
  Midweek's fresh-order proof accepts "test order" beside the older words. The manifests' pins
  for the changed runbooks, Friday's starter and both solutions are updated. With skill 7 of 7 is
  to be shown again in both labs on a fresh run before publication.

- **The queued freeze says it waits for this page** (24 November, seen on the event). Pressed
  before the capture, Freeze my rubric froze six minutes after the capture, when the page came
  back to the front: the records it waits for are read only while the page is visible, which
  keeps a hidden page's requests at none. Its line now says it freezes once the incident is
  captured and this page is in front.

- **The automatic capture waits for a busy lab instead of failing** (23 November). On a real
  event the page sent `loop-capture` while the order Start incident tries again still held the
  lab (the failed attempt shows about 6 seconds before the command ends), the backend answered
  409 busy, and the page said "The capture did not finish." with a Capture this incident row.
  An automatic run refused only as busy is now sent again every 2 seconds, at most 60 times (two
  minutes), as a new request; meanwhile the card reads as running with no message, and after the
  limit or on any other refusal it shows the refusal as before. The wait ends early only when
  the relay is gone or the run's automatic key is no longer the one that fired (the capture's
  key goes once it is saved; a check's changes with its file): a transient "Reading your
  records…" and the card the participant has in view do not end it, and the busy refusal such a
  wait leaves behind is not shown (`shownRefusal`). Only automatic runs wait: a
  participant's own press, and a lost answer (Retry, same request ID), are unchanged
  (`auto-retry.ts`, `use-relay-run.ts`). The fake host holds the lab for the first order after
  the incident (`retryOrderHoldMs`), and the click-through suite asserts the refused capture
  completes by itself.

## Audit fixes in the code, 23 November 2026

Findings of the independent audit of 23 November, each fixed with a test written first.

- **A NUL hides the rest of a statement (C1).** `block_reason` and `read_only_block_reason` now
  refuse any C0 control character except tab, line feed, vertical tab, form feed and carriage
  return, and DEL, before any parse (the parser reads a C string). The 306 distinct statements
  found in the recorded runs and the labs' files (the 280 of the earlier measurement and the
  labs' 40, overlapping) get the same decision from both functions as before.
- **A lone reviewer's grades (C2).** When one reviewer's review is invalid the backend leaves the
  row's grades at `NOT_ASSESSABLE` and sets `review_note`, instead of copying the other
  reviewer's grades, a PASS included. The retained review stays in `reviews`. The app's importer
  accepts that row and still accepts a report written before. Rows with both reviews are graded
  as before. The pinned report fixture and its digest were rewritten. The skill-study tools
  (`scripts/skill-study.py`, `workshop/skill-study/`) are unchanged: their verifiers already
  flag a missing judge, and their recorded candidates would stop verifying.
- **Kit manifest (C3, C4).** `completed.live_receipt` is true only for a RECOVERED receipt, and
  `live_receipt_verdict` records RECOVERED, NOT PROVEN or UNKNOWN (null without a receipt). The
  kit README and `KIT_CONTENTS` no longer say the reviewers grade against
  `expected-behavior.json`; they read the rubric, the answer and the tool observations.
- **Sunday's Finish run again.** It refuses as Midweek's and Friday's do, once the drain stopped
  every worker, and says nothing was sent again.
- **One definition of the Midweek incident.** Start incident and Finish count the same rows,
  through helpers in `midweek_evidence.py` (the checkout service's requests that began and ended
  inside the window, positive numeric pinning samples, this run's failed test order sent inside
  the window). No recorded evidence fixture changed its verdict.
- **The executor Lambda zip is hash-pinned** like the diagnostics zip: `ExecutorCodeSha256`,
  `ExecutorCodeCheck`, the parent template's parameter, the own-account build's pins and the dev
  deploy script. The Studio scripts (`set-source-pins.py`, `bundle_templates.py`,
  `validate-content.py`) write and check it once the pinned template declares it.
- **Regression suites keep no positive case, by decision.** The practice suite holds each lab's
  complete-recovery cases and `submit` runs it first, so an always-False recovery check stops at
  practice, before a freeze. `test_a_check_that_always_returns_false_fails_submit_at_practice`
  holds that for the three labs. Adding regression cases would change the counts the guide cites.

## Lows left by the iPad and phone fixes, 22 November 2026

The residual risks of the section below, closed with tests. No grading, rubric or receipt rule
changed. Browser results, by build: clickthrough, motion, chat and journey passed on the build
before the review fixes; the walk passed on a later build (367 s) and food on the final app build
(62 s, red without the strip's route-change fold). `npm test`, typecheck, lint and prettier were
rerun on the final source; the walk was not rerun after the last two source edits (the store
tour's ref and the hint's matching).

- **Start incident's clock after a reload.** The run whose try the page made itself is kept per
  lab in the tab's `sessionStorage` (`pageTriedRun`), so a reload during that try keeps counting
  the whole step; a new tab falls back to the order's own clock.
- **Crossing 1024 px.** The hook that swaps the step column and the panel in one column
  (`use-one-column.ts`) keeps the focus, typing position and inner scrolls of what moves, and
  zeroes the entrance animations of the moved nodes for 1.5 s (entrance classes only, so a live
  dot keeps running). The walk's rotation check holds all of it, with a probe animation.
- **Phone worked examples.** Prove recovery's example is a folded row on a phone, so its first
  card starts in the first screen at 390 x 844 (it started 1,142 to 1,266 px down, measured on
  22 November before the fix; the walk's bound holds it now). An example follows the screen
  across 640 px only until it has first been on screen, and never opens or folds under a reader.
  The walk opens Prove recovery on a phone page, and Evaluate's grader example on a second phone
  page once the comparison is on screen; its row sits below the first card, as it always did.
- **The rubric hint.** On Friday and Sunday the "Add ..." hint clears once the line holds the
  addition's key terms as whole words, none negated in their own part of the clause ("must not
  skip the registration check" counts as asking for it). The generated line and grading are
  unchanged.
- **The storefront tour on a phone.** The page opens the one-line strip for the tour, marks the
  tour seen only once its stop has shown, and folds the strip when the tour ends and on a route
  change.
- **Friday's ETA route.** The live status carries `blocker` (`settlement` or `eta`, read from the
  run's `state.json` once `inject` established the incident), and `etaRun` prefers it, so a page
  that loads after the inject left the journal's newest records takes the ETA route, also for Try
  order again; the page's copies of settled commands are kept per lab.
- Documented in `docs/build-reference.md` (*One column*, the worked examples, the ETA track, the
  rubric line, the storefront strip) and `docs/incident-lab.md`. No open item closed.

## Three Low risks in the backend and the terminal, 22 November 2026

`live midweek checkout` now exits 1 for an order that did not commit, as Friday's does, so its
journal record reads `not_passed` instead of `done`; the line it prints is unchanged, and the
page already read the order, not the exit code (Sunday's order command still exits 0 whatever its
tickets). `loop <lab> grade` with no `--comparison` grades the newest comparison whose answers
both have both reviews and prints which one it graded and which newer one it passed over; a named
comparison with a missing review is still refused. `GET .../check-results` answers the newest
`check` result as before and adds `submit`, the newest `submit` result (null before one exists),
and Prove recovery's evaluator view marks each new case from it, opens New cases when one failed
and says that Submit ran on an earlier evaluator.py when it did. The fake host's `submit` writes
both results, and a suite can name `failingSubmitCase` to fail one new case, or add a comparison ID to
`host.shortReviews` to leave one review missing. Save my grades follows the terminal's rule: the
retained list carries `grade_target` and `grade_skip` for each comparison, from
`grading_choice.py`, the one rule `loop <lab> grade` follows too (the current freeze and run, a
verified pair of the current `SKILL.md` and rubric, the newest with every review, ties broken by
comparison ID). Both answers follows those fields and fails closed. Save my grades is off, saying
"Checking which comparison can be graded.", until the list is read and holds the comparison on
screen; off with a Try again button when the read fails; off with a plain reason when the list
lacks that comparison (the page asks for it by `?include=`, so the ten-comparison limit cannot hide
it, and the backend always adds the comparison `grade` takes) or says nothing about it. When the
comparison on screen has something against it (`missing_review`, `another_skill`,
`another_rubric`, `another_freeze`, `another_run`, `not_verified` or `stale_freeze`), the page
switches to the comparison the backend names, reads its report from the backend and says "Grading
the comparison from ... The comparison from ... cannot be graded: it used a different SKILL.md."
(or the reason that applies); with none to name it says why in plain words and offers no grade
form; a missing review with nothing else to grade keeps the page's own message. Pressing Save
reads the list again and writes nothing, and runs nothing, unless it still allows grading exactly
the comparison on screen, so a SKILL.md edit, a re-freeze or a new run while the answers are open
cannot send an old choice. The click-through suite holds each of these, including the ID Save
sends. When Submit ran on an earlier evaluator.py, each row under New cases says so.
A bad `submit` result file leaves the practice view whole, with `submit` null.

The grade rule judges the freeze by `EvalLoop.frozen`, the check `grade` makes, on what is on disk
now (the rubric files, the captured data and run, the engine and proof digests), with every
participant file read without following a link, and a file that cannot be read or parsed (a deeply
nested one included) reads as no current freeze. With no current freeze, or one that no longer
matches, every retained item says `grade_target` false and `grade_skip` `stale_freeze`; an engine
change after a freeze is held by a parity test. Each `eval-*.json` record is written under a
temporary name, synced and renamed to its own (never linked, since every reader refuses a file with
two names), with the folder synced, so a crash leaves no record or one whole one, and the next
record removes a leftover temporary file.
`live midweek checkout` exits 1 only through the journal and the backend's accepted codes: no lane
or agent reads that exit code.

## CI pins and text that needs Git history, 22 November 2026

CI first installed an exact JDK: `actions/setup-java` at a commit SHA with Temurin `21.0.13+9`, in
the two jobs that compile Java (`python` and `pg18-psycopg`), each followed by a step that reads
`JAVA_RUNTIME_VERSION` back from the installed JDK's `release` file, so a respin cannot pass. Both PostgreSQL 18.6 references in `pg18-psycopg` (the service image and
the `docker run` image) carry the multi-arch index digest of the `postgres:18.6` tag as read from
Docker Hub's registry API on 22 November. `test_dependency_lock.py` now fails on an action pinned
by anything but a commit, on a PostgreSQL image pinned by tag, on a JDK given as a range, and on a
job that needs Java without the pinned step; each was proven red first. Temurin `21.0.13.1+2`, a respin of the
same release, was seen and deliberately not taken. (The hosts' JDK pin and the switch of CI to
Corretto came later the same day; see the next section.) Text that cited a commit,
a tag or a CI run to be read from the present history (the own-account page, the measurement
write-ups, the scenario verification page, two documentation notes) now cites files and tests, so
it stays true if one commit made from the same tree replaces the history. The CloudWatch graph
link's exact shape is pinned in `console-links.test.ts` for each lab; the console's side of that
undocumented form remains an open item in `docs/build-reference.md`.

## The SQL allow list takes no computed setting name, 22 November 2026

Two items from the open list after 16 November are closed, in
`mcp-server/aurora_pg_guardrails/allowlist.py`. `current_setting` now takes only a plain string (`'x'`, `('x')` or `'x'::text`)
that is on a list of the settings the labs read, the connection, timeout, replication, autovacuum,
version and logging settings in their psqlrc files, the agent's diagnostics and the repository's
own queries; a name from a subquery, `VALUES`, `COALESCE`, `lower(...)` or a `varchar(n)` cast
is refused, and the refusal lists the permitted settings. `set_config` stays refused in every
spelling. `pg_file_settings`, `pg_hba_file_rules` and `pg_ident_file_mappings` are refused by the
relation PostgreSQL resolves, whatever the schema, quoting, case or Unicode escape. `VACUUM`,
`ANALYZE`, `REINDEX` and `CREATE INDEX` refuse any Unicode-escaped identifier or string (the
scanner's `UIDENT` and `USCONST`), and take their target from the tree, so `VACUUM
U&"pg\005fauthid"` is refused and a quoted or schema-qualified catalog still is. `pg_settings`
is admitted only as a filtered read: the only item of its SELECT, or joined with a condition on
its `name` that really filters it (an ON condition counts in an inner join, or on the side an
outer join null-extends), with `name = 'x'`, `name IN (...)` or `name LIKE 'autovacuum%'` terms
(AND or OR) whose names are on the permitted list or in the autovacuum family. Unfiltered, in a
subselect's FROM, filtered by a computed name or by `ILIKE`, `NOT`, `<>` or a prefix outside the
family, it is refused. The agent's own reads pass, among them the join of `pg_stat_activity` to
`pg_settings ON s.name = 'statement_timeout'` that an earlier study run sent; the list gained the
settings those runs and the psqlrc files ask for. The 280 distinct statements found in the
recorded runs, and the 40 in the labs' files, get the same decision as before the change.
An independent review of the staged change then closed more. Aliases are compared exactly as
the parser gives them, so a filter on `s` no longer counts for `"S"`, and a column alias list on
`pg_settings s(a, name)` removes the credit. A name's case folds by ASCII letters only, so a
Kelvin sign is not a `k`. A plain name is a `text` or `name` cast, `pg_catalog`-qualified or not,
never `public.text`. `SHOW` takes the same list as `current_setting`, and `primary_conninfo`,
`recovery_end_command`, `log_directory`, `log_filename`, `unix_socket_directories`,
`external_pid_file`, `ssl_crl_dir`, `archive_library`, `promote_trigger_file` and
`stats_temp_directory` joined the sensitive settings. A `VACUUM` or `ANALYZE` with no table,
which runs over the system catalogs too, is refused; no lab, skill or recorded run sends one.
`shared_preload_libraries`, `max_wal_senders`, `log_statement`, `wal_keep_size`, `max_wal_size`,
`maintenance_work_mem` and `checkpoint_timeout` appear in no lab file, skill, agent prompt or
recorded statement. `output_plugin_libraries` is read only by `live superbowl start`
(`workshop/live/superbowl_observe.py`), which connects from the host and does not pass the
guardrail. The change reaches an event only through a fresh build.

## Host image and JDK pinned, 22 November 2026

The Code Editor host no longer resolves its image from the `latest` SSM alias. The editor
template's `HostImage` Mappings name Amazon Linux 2023 release 2023.12.20261120 by image ID, in
us-east-1 (`ami-04af8b6fff5606f81`) and us-west-2 (`ami-0a63bc26aeb544e31`), arm64. There is no
x86_64 fallback for the editor: the Code Editor archive and all six instance types the launcher
tries are Graviton. The controller host (x86_64, kernel 6.1: `ami-062caee4b7b602eb0` and
`ami-01ab13b0503264adc`) and the scenario runner in `templates/aurora-serverless-v2.yaml` pin the
same release. The release's locked repository holds `java-21-amazon-corretto-devel`
21.0.13.1.2-1.amzn2023.1 (`JAVA_RUNTIME_VERSION` `21.0.13.1+2-LTS`), which the bootstrap and the
controller now install by exact version and read back, failing the stack when the release, the
package or the `release` file differs. Readiness records the running image ID and the JDK and
fails on either mismatch. CI installs the same build (`distribution: corretto`, `21.0.13.1.2`),
replacing Temurin; `test_host_image_pins.py` holds every copy and was proven red first. The
Studio bundle is stale; the next event must prove the host boots from the pinned image, the
read-backs pass and readiness is READY. A host hot-updated from this source onto an event
that booted from an older image reads `host image` FAIL by design, so only a fresh event is
proof. The refresh procedure is in `docs/build-reference.md`
(*Host image and JDK*).

## iPad portrait, the store tour, the rubric hint and Start incident's clock, 22 November 2026

Four Low findings from the 22 November walk. On an iPad in portrait the task card sat below the
panel (Friday's Next about 2,270 px down); below 1024 px the steps now come first in the page
itself, for Tab and screen readers too, and the current action starts on the first screen
(Midweek Operate at 834 x 1194 moved from 1,062 to 358 px, Friday Prove recovery from 2,748 to
777). On a phone, Prove recovery's current card started about 1,140 to 1,270 px down, below
the task's own heading and worked example (fixed the same day, below). The storefront's first-visit tour now points at **Open
Incident Lab** ("Open the Incident Lab to start. The prepared order here is an optional warm-up
that fills your bag."), as Getting started says. On Friday and Sunday the hint after **Start from
my step** names what the guide asks to add ("Add that the answer must match the owner's
registration and use a single-use authorization, then freeze."; "Add the snapshot release before
VACUUM, then freeze.") in neutral ink, instead of "Nothing more to write"; the generated line,
the rubric and grading are unchanged. During Start incident's last part, the folded row's clock
counts the whole step ("1:35 so far, usually 1 to 2 min, trying Alex's order again, which can wait
up to 8 min") for the try the page makes itself; a try pressed later keeps the order's own clock.
A reload during that try keeps the whole-step clock (below).

## Directions that hold on an iPad, 22 November 2026

Below 1024 px the Incident Lab is one column, yet about thirty cards, Help lines and card texts
told the participant to look "on the left" or "on the right" ("Select Create my files on the left
first", "fix grader.py in the panel on the left", "Left: what Maya sees now. Right: your goal").
Each now names the thing by its on-screen heading instead ("Select Create my files in Your
SKILL.md first", "fix grader.py", "Now shows what Maya sees. Your goal is RECOVERED"), and the
metrics page says **What your skill changed** in Evaluate rather than Evaluate's left panel. A new
placement rule in `design-contract.test.ts` fails when participant text places a thing by side
again. No rubric, receipt or grading text changed.

## The metrics and psql pages in Studio, 22 November 2026

`AGENTS.md` told maintainers to re-render the Studio copies of the evaluation-metrics and psql
toolkit pages with `--studio-out <page>`. The renderers write the whole page with no participant
header and no `bundled-reference` markers, so following that would have erased each page's
summary and expander, and Studio's validator accepted a page without markers. `AGENTS.md` and both
renderers' help now say to render to a scratch path and update the Studio page only between its
markers, and Studio's `validate-content.py` refuses a bundled reference page without them.

## Checking event accounts without claiming them, 22 November 2026

DAT410, DAT416 and DAT432 now check event accounts the same way, so a facilitator can confirm
100 or more accounts before the room opens without opening any of them by hand, and without
taking an account a participant would get. The reader uses only each account's Ops credentials.
It never joins the event or calls Workshop Studio, and its sign-in check only confirms that
AgentEats' `/login` redirects to the sign-in page.

1. Provision the event. Studio's **Teams** table shows each account's deployment state without
   any credentials.
2. For each team, select **Access AWS account**, then **Ops role**, and copy the bash block into
   its own file ending in `.env` in a folder outside both repositories. There is no bulk export.
   Add the Region on its own line: the copied block has no final newline, so write
   `printf '\nAWS_DEFAULT_REGION=us-east-1\n' >> <file>.env`, not `echo ... >>`. Run
   `chmod 600` on every file; the reader refuses a folder holding a file others can read.
3. Run `uv run scripts/event_readiness.py --accounts <folder>`. Add `--live` only before doors
   open: it runs the checks again on each box through SSM, up to 180 seconds each, 8 accounts at
   a time. The Ops role must be able to run `cloudformation:DescribeStacks` and
   `cloudformation:DescribeStackEvents`, because every account's newest root stack is read.
4. Read one row per account and the last line, "N of M ready". The root stack is read for every
   account and decides first: ❌ setup failed: with CloudFormation's first failure
   (`<resource>: <reason>`, the earliest of the current operation across the root and its
   nested stacks, cut at 120 characters), for a `FAILED` or
   `ROLLBACK` status even beside a READY record; ⚠️ setup still running (status) for a READY
   record on `CREATE_IN_PROGRESS`, `UPDATE_IN_PROGRESS` or `UPDATE_COMPLETE_CLEANUP_IN_PROGRESS`;
   ⚠️ setup not complete (status) for any other unfinished status; ⚠️ cannot read: with the
   error code, when the stack cannot be read; ⚠️ no workshop stack in this Region, or ⚠️ no
   record (no workshop stack in this Region) when there is no record either. A failing record
   still reads ❌ beside a running stack. Only a `CREATE_COMPLETE`, `UPDATE_COMPLETE` or
   `IMPORT_COMPLETE` root lets the record decide: ✅ `READY FOR LAB 1`, only when AWS received the record after the stack's current
   form began (else ⚠️ no record (the newest record predates this stack)), it comes from the
   editor host the stack's `EditorInstanceId` output names (else ⚠️ no record (the newest record is
   from another instance), ❌ Code Editor instance not running, or ⚠️ cannot read:
   NoEditorInstanceIdOutput when no output names it) and the browser path
   also answers (below), after VPC Block Public Access leaves CloudFront a path (below). After any
   in-place stack update the box's record is refreshed only by `--live` (before doors open) or an
   association rerun, so amber "predates this stack" rows after an update mean run `--live`, not
   broken accounts; ❌ the first check that failed; ⚠️ STALE for a record older than 24 hours
   (`--max-age-hours`); ⚠️ no record with the stack's status (also for an unfinished root with no
   record); ⚠️ lab in progress (Lab N), not
   rechecked; ⚠️ cannot read with the error code and the file's name (for example
   `DuplicateKey`, `MalformedRecord` or `ExpiredToken`). A second file for an account already
   listed reads ⚠️ same account as the first file by name, and is not ready; `--live` runs only
   for the first file. A record that reads ✅ is
   then checked from the laptop with two GETs that need no token: AgentEats' `/login` must
   redirect to the Cognito sign-in, else ❌ storefront does not answer (why), and the Code
   Editor's `/healthz` must answer JSON, else ❌ Code Editor does not answer (why), where why is
   `HTTP <status>`, `timeout`, `TLS error` or `no usable AgentEatsURL` (`no usable CodeEditorURL` for the
   editor). Each probe attempt ends within 20 s even when DNS or a read blocks. The Ops role also
   needs `ec2:DescribeInstances`, and an empty stack status reads ⚠️ setup not complete (no status). The single-account
   form (no `--accounts`) runs the same two checks on a ready record. The reader keeps only the
   editor's domain and prints no URL. DAT432 has no unauthenticated page that reaches Aurora
   through CloudFront, so the database rests on the box's record. The
   reader exits 0 only when every row is ✅, 1 otherwise and 2 for a usage error.
   Before the browser probes, a ready row's VPC Block Public Access is read (read-only): ❌ VPC Block
   Public Access <mode> in <Region> with no exclusion for the workshop VPC (CloudFront cannot reach
   the participant URLs; report it to the owner, never create an exclusion or change the mode),
   ⚠️ VPC Block Public Access is changing, or ⚠️ VPC Block Public Access with only a subnet
   exclusion. A read that fails or an exclusion not yet settled does not fail the row: the probes
   decide, and a pass reads ✅ READY FOR LAB 1 (VPC BPA unread) or (VPC BPA exclusion unsettled).
   The Ops role also needs
   `ec2:DescribeVpcBlockPublicAccessOptions` and `ec2:DescribeVpcBlockPublicAccessExclusions`.
5. Replace or repair every account that is not ✅ before participants join.
6. The day before, run the sweep once more with the run saved and the event's Teams CSV beside it
   (download it from Workshop Studio, then `chmod 600` it: it holds each team's join URL):
   `uv run scripts/event_readiness.py --accounts <folder> --live --save $HOME/dat432-event/<event>.json --teams $HOME/dat432-event/<event>-teams.csv`.
   Keep one saved file and one Teams CSV per event: a recheck flags every account of any other
   event as ⚠️ not a team of this event. The CSV is read and checked before any account is read
   (a CSV wider than 0600 is refused with `chmod 600`, so a bad file wastes no sweep), and
   `--save` creates its folder (mode 0700) before any account is read. The saved
   file is readable by you only and holds each account's ID, Region, status, verdict, record time,
   stack status and the two CloudFront hostnames, with no credential, token, URL, file name or
   team row. Its statuses are words with no icon, and a failing box check is saved only as
   `the box's record is not ready`, never the check's name. Keep it outside both repositories. The file is written only after the table, so a
   failed save leaves the table on screen and exits 1. With `--teams` the table also reads
   ⚠️ not a team of this event for an account the CSV lacks, ⚠️ not in this run (<team>) for a team
   whose account was not read, and ⚠️ no AWS account in the Teams CSV (<team>) for a team with a
   blank account; an account ID that lost its leading zeros is zero-filled to 12 digits.
7. In the morning, before doors open, recheck without any credentials, with the same two files:
   `uv run scripts/event_readiness.py --recheck $HOME/dat432-event/<event>.json --teams $HOME/dat432-event/<event>-teams.csv`.
   It needs no
   `.env` files and no AWS login; it probes the saved storefront and Code Editor hostnames again
   and reads only the CSV's "AWS account ID" and "Team name" columns. A row that is not ✅ reads
   ⚠️ saved run STALE (<age>); run --accounts when the saved run is older than 24 hours
   (`--max-age-hours`), ⚠️ not a team of this event for a saved account that is not in the CSV,
   ⚠️ not in the saved run (<team>) for a team that is not in the saved run,
   ⚠️ no AWS account in the Teams CSV (<team>) for a team with a blank account,
   ⚠️ not ready at the
   saved run (<status>), ⚠️ cannot read: MalformedSavedRun for a ready entry with no real record
   time or one in the future, ⚠️ STALE (<age>) when that account's own record is older than the limit
   by now (a record 23 hours old at the save reads stale 2 hours later, so after a long gap run
   a fresh `--accounts --live` first), or ❌ storefront or Code Editor does not answer (<why>). A
   saved file with a repeated JSON key, an account that is not exactly 12 digits or an entry that
   is not an object is refused (exit 2, naming only the file). Run
   `--accounts` again for any account the recheck flags, because the recheck reads no stack and
   no record. A saved file with a key missing or added, a value of the wrong type, or that is not a
   regular file (a pipe or folder) is refused the same way, and `--max-age-hours` takes at most 72.
   A failing box check reads ⚠️ not ready at the saved run (the box's record is not ready), as in
   DAT410 and DAT416. Exit 0 only when every row is ✅ and there is at least one.
8. During the session, run it without `--live`: a box with a lab in progress is never rechecked.
9. Delete the folder, the saved file and the CSV afterwards.

The box-side words changed so the three workshops print the same refusal: "lab in progress (Lab
2)", naming the newest lab whose run may be live, or "lab in progress (lab state unreadable:
OSError)" when a run cannot be read. Until the next DAT432 test event, two things are unproven on
DAT432: that an Ops-role read and `--live` leave an unjoined account unclaimed, and how long
`--live` takes per box (`docs/build-reference.md`, open items).

## Friday's advanced ETA track and the Help lines, 22 November 2026

The 22 November walk found that Friday's advanced ETA track dead-ended in Operate. After the
permitted termination ("Backend terminated with permission."), the main card kept offering the
payout job's refused termination, and Try order again and Finish and reconcile never appeared,
though `workshop.py live friday checkout` and `finish` in the terminal gave a RECOVERED 14 of 14
receipt naming the advanced track. Operate now follows the run: a run whose journal records a
finished `inject --blocker eta` offers Terminate the ETA recompute, then Try order again, then
Finish and reconcile, with Contain checkouts optional and the settlement steps hidden. The real
event's journal records that inject with the run's own `run_id`, which is what the page reads.
The Return to customer Help lines named an authorization history the Answer card does not show
and a "Your run view" no screen draws; they now point at **Your recovery receipt**, **Your live
recovery receipt** (Receipt checks, Authorization decisions) and the map's **Your run** and
**Illustrated story**, and a test fails when a Help line names a control or heading no component
or card draws. Covered by `do-next-eta.test.ts`, `stuck-lines.test.ts` and the walk suite.

## Prove recovery and Return to customer, 22 November 2026

The same walk found two smaller defects, now fixed. After a passing practice check, saving a
changed `evaluator.py` left the folded **Check the practice cases** row claiming the cases had
passed, with no visible **Check my recovery check**. The row, the evaluator panel's summary and
the Do next bar now compare the check result's `evaluator_sha256` with the saved file's digest:
for a file the last check did not run on, the row reopens, says the practice cases have not been
checked for the evaluator.py you saved, and offers the button. One consequence: after **Use the
solution** replaces `evaluator.py`, **Check my recovery check** comes before **Submit**, as the
guide's "Save, check and submit" says. Return to customer offered a fold named **Inspect the
recovery receipt** that opened an empty reference panel in build words under the participant's
own receipt. The reference now shows only when a reference run is published, under **Compare with
a reference run**. `practice-cases.test.ts`, `do-next.test.ts` and the click-through,
participant-loop and scenarios browser suites hold both, against the fake host.

## Fast track stopped NOT PROVEN, 22 November 2026

On an event of source `cb3593d8` a Sunday Fast track ended NOT PROVEN and the card said so, but
the rest of the screen did not. The title row kept "Fast-tracking" with its breathing dot, the run
pill read "Run live" for up to 15 seconds after Finish had stopped the run, and the page stayed on
3 Evaluate, so **How it breaks**' NOT PROVEN receipt sat one click away on 5 Operate. A stopped
session now reads "Fast track stopped" in the title row, with no dot. The page rereads the live
run when any Fast track command is sent or settles, so the pill follows Finish at once. When Finish
stops Fast track NOT PROVEN, 5 Operate opens beside the card, once, and only on the page that
sent that Finish: a reload during Finish, or after the stop, stays on the step its address names.
`test:e2e:fasttrack` holds all three behaviors against the fake host
(`scripts/fake-lab-relay.mjs`) only. The unit tests hold the shape of the reread key and the
browser suite holds the wiring. Not yet shown on an event: whether the real host's live-run read
already reports `finished` when the Finish job reports `completed`, to be checked on the next
event walk.

## Fast track hands over a kit that passes its first check, 22 November 2026

On the 22 November event walk a Friday Fast track ended RECOVERED 14 of 14, but the exported
kit's first offline check, `python3 harness.py check`, read "3 of 4 cases agreed" and exited 1
(Sunday's kit read 2 of 4). Fast track wrote the skill step and the recovery check but never
`grader.py`, so the kit carried the starter grader. Fast track now applies the solution grader
(`solution-grader`) unless Check my grader already passed for the saved `grader.py`, and waits
while the learning record or the file is unread, so a grader the participant checked is never
overwritten; a record the host says does not exist yet counts as read, with no check, so a lab
with no loop command run still gets the solution grader. Like the skill step and the recovery
check, the grader replaces the participant's file unless its own check already passed; the
sheet says so and names the `<name>.before-solution-<id>` copy it saves first. Since 752ae8f5 the Prove recovery row counts as checked only for the evaluator.py a
practice check ran on, so Fast track also runs Check my recovery check after applying the
solution's, skipping it only when no solution write is newer than the last passed check. Fast
track still does not run Check my grader, which needs the participant's own labels; Evaluate says
so on a lab that supplied the grader, and the kit manifest keeps `grader_check` false. The
Fast-tracked note and Key takeaways name the grader when the solution wrote it.

"Your evidence, together" said all three were in hand ("your skill was compared, your recovery
check passed") after a Fast track. It now reads the Fast track credit: "Agent ran once, not
graded" for 3 Evaluate and "The solution's recovery check" for 4 Prove recovery, with no proof
tick, and a summary that says what produced them. The Fast track panel marks a row "already done"
only if it was done when the run began (the session keeps that snapshot), and shows the keep-the-
tab line only while a step runs. Proof: `test_fast_track_kit.py` builds the kit from the three
solution commands and runs both offline checks (4 of 4 and exit 0, against 3 of 4 and 2 of 4
without the grader step), the unit tests hold the rules, and `test:e2e:fasttrack`, `walk` and
`clickthrough` pass on a fresh build against the fake host. Not shown on an event: a kit from a
real Fast track. The Studio guide's Friday and Sunday "Short on time?" lines and the Wrap-up need
to say that Fast track writes the skill step, grader and recovery check from the solutions, so the
kit's `python3 harness.py check` agrees on all four examples.

## Guide and Fast track follow-up, 21 November 2026

When Finish returns a failed recovery receipt, the open Fast track panel shows that run's
failed checks and next step. **How it breaks** gives the finished verdict. The confirmation
for a new run lists its investigation, repairs, retried order and Finish, including when the
previous run reached those steps. These changes address two findings from the walk below.
The Studio checklist keeps the live checks for the next published build.

The generated evaluation metrics reference now records the complete comparisons timed in
that walk. Midweek took 295 seconds, Friday took 281 seconds with the supplied skill, and
Sunday took 401 seconds. Those observations cover the investigations and their reviews.
They are recorded in `docs/evidence/hosted-event-walk-2026-11-20-comparisons.json`, and the
metrics test fails when the page's numbers differ from it. First-time participant authoring
and end-to-end workshop timing remain to be measured.

## Event walk on the published build, 20 November 2026

A participant walk of all three labs on a Workshop Studio event of the published build (source
`01ed82e2`), in a headed browser with real clicks. The full record is in the Studio repository's
`NEXT_BUILD.md` (*Walk records cited by the source*).

- **Three labs recovered.** Midweek passed 15 of 15 receipt checks, Friday 14 of 14 and Sunday 20
  of 20. One comparison each: With skill 7 of 7 in all three, Without skill 2, 2 and 1 of 7. Each
  lab's testing kit ran its two checks on a laptop without AWS. These are one run each on one
  event, not a measured skill effect.
- **Friday's reworded solution skill held.** `solution friday` applied the `fb2502c8` wording and
  the comparison's With skill run passed 7 of 7, so that open item is closed.
- **A Fast track that ends NOT PROVEN keeps its line.** The walk held a second read-only
  `REPEATABLE READ` snapshot from a plain `psql` in the terminal during Sunday's Fast track. The
  lab's own `psql` session would not hold one that long: it ends an idle transaction after 60
  seconds. VACUUM used its 30-second window without reclaiming half, and Finish wrote NOT
  PROVEN, 19 of 20. The card kept "Finish and reconcile did not prove recovery. Open 5
  Operate to read its receipt." after 87 seconds and after a reload. After **Stop fast track and
  carry on by hand**, Operate named the failed checks and Start traffic as the next step, the
  customer answer said not to call it fixed, and the simulated customer asked what had been
  checked. A second Fast track then recovered the lab on a new run, 20 of 20.
- **Two findings on this build, addressed in the 21 November follow-up.** While the stopped
  Fast track sheet is open, 5 Operate shows no receipt, so the card's line points at something
  the page hides. On a second Fast track the confirm dialog lists four steps and leaves out the
  agent's run, the three repairs and the retried order, which the track then runs.
- **The event host ran Node `v22.23.5`**, the version CI runs. Its `psql` client is 18.7 against
  the 18.6 engine.
- **The guide gains a before and after for each lab** in the optional operator toolkit: which
  psql shortcuts to run during the incident and again after the repairs, and which field moves.
  They were read on this event. Two results a written example would have got wrong: most of
  Midweek's idle sessions remain after the repair (394, then 383), and Sunday's slot reads
  `active` `f` both times, because the consumer reads it in short calls.

## Lab reference drops its links to the source repository, 20 November 2026

The Lab reference's last card, **Go deeper**, linked seven documents in the source repository
on GitHub. A participant cannot open that repository, so each link answered 404. The card is
gone, with its anchor (`#links`), and the reference keeps eleven cards. A participant's copy of
the source is the archive on the event host, which the guide's Wrap-up shows how to save. A
test now fails if any screen links to the repository (`product.test.ts`), and the journey suite
checks the reference page for such a link. Each task's own **Go deeper** in Help is unchanged.

## The agent's retired working name leaves the tracked files, 20 November 2026

An earlier working name for the workshop's agent was still in ten tracked files: as the `actor`
label in six Midweek records of 27 August, in a service name in the 27 September rehearsal
record, in a `deploy/` path that has since moved (two files) and in one review note. They now
read `agent`, `eval-skills-agent` and `deploy/agent-a2a/Dockerfile`. Each file differs from its
previous bytes only by that replacement, so recorded calls, outputs, results and grades are
unchanged, and the files the Runtime is built from have the same hashes as before.
`docs/public-identity-audit.md` lists every previous and new hash. No lab, page, command or
result changes.

How the repository's earlier history is handled before it is public is open. The maintainer
ruled out a new repository on 20 November; what any answer has to respect is in
`docs/build-reference.md`, *Open items*.

## Fast track keeps a NOT PROVEN Finish's line, 19 November 2026

CI on `087763a0` failed two tests that had passed locally.

- **Fast track lost Finish's NOT PROVEN line.** After a NOT PROVEN Finish the run reads finished
  and not recovered, which Customer impact rightly shows as a run to start again. Fast track
  judged its setup steps against that run too: Start incident read not done, and because it
  comes before Finish on the live steps, Finish read "waiting". The card then dropped "Finish
  and reconcile did not prove recovery. Open 5 Operate to read its receipt." and, after its
  45-second grace, would have said Place the order first. Whether the page read the drained run
  before or after Finish's own result decided it: the browser case failed once on CI and passed
  on a rerun of the same commit, and locally it failed in 1 of 30 runs with answers delayed at
  random. Setup steps now stay done once the repairs begin, which happens only after setup is
  done. A unit test holds the drained run, and `test:e2e:fasttrack` answers Customer impact's
  read 1.5 seconds late so the page always reads it; both fail without the fix. A RECOVERED
  Finish was never affected.
- **A test relied on pytest 9.1.1.** `test_sunday_unanswered_release_retry.py` removed a
  monkeypatched method by hand, which pytest 9.2.0 rejects when it undoes the patch; it now puts
  the method back through monkeypatch. CI had installed the newest pytest, ruff and mypy, because
  the constraints file locked the runtime packages only.
- **Every Python tool is pinned now (owner's decision, 19 November).** The constraints file adds
  the development and CI tools at the versions CI ran green that day (pytest 9.2.0, mypy 2.4.1,
  pre-commit 4.7.0, cfn-lint's dependencies), with ruff at the pre-commit hook's 0.16.1. CI's
  live-week and cfn-lint installs now read it too. None of these reach an event host, which
  installs only `requirements-workshop.txt`. `test_dependency_lock.py` fails on a package
  installed without a pin or at another version. On its first run it still found nine drifted
  tools on this laptop (pre-commit 4.6.1 among them), after pytest, mypy and their dependencies
  had already been matched to CI by hand.
- **CI's Python and Node are exact too.** `setup-python` and `setup-node` asked for "3.13" and
  "22", so each run took the newest patch: Node moved from 22.23.4 on 18 November to 22.23.5 on
  19 November without a change here. `.python-version` (3.13.18, what an event host's readiness
  record read on 11 November and the owner kept on 12 November) and `.nvmrc` (22.23.5, a Node
  security release of 11 November that CI already ran green) now name them, CI reads both files,
  and the checks fail on another release. The event host still installs `nodejs22` and `python3.13`
  from its AMI's locked repository and checks only the Node major, so its exact Node is not
  observed.

## Publication audit fixes, 19 November 2026

A publication audit of the source repository found participant-facing and notice gaps. Changed:

- **Teardown.** The README ran `deploy.py` directly, which exits 126 because the script is not
  executable. It now runs `.venv/bin/python deploy/own-account/deploy.py teardown --region
  us-east-1 --delete-bucket`, after telling the reader to use the Region they deployed in.
- **Event archive.** `docs/run-in-your-own-account.md` gives `unzip eval-skills-source.zip -d
  agenteats-source` so the shell launchers keep their executable bits, and says the import makes
  a new local commit while the Studio source manifest records the original revision.
- **Standalone guide.** `docs/workshop-exercises.md` no longer asks for a **Load learning record**
  button, which does not exist: **Run live comparison** reads the saved learning record. It also
  no longer asks for a second manual checkout after **Start incident**, which the app retries and
  captures by itself; the terminal commands keep the explicit retry. The playbook says the same.
- **Lab READMEs.** Each checkpoint now follows `status <lab>` (next action and deadline,
  `live <lab> inspect` when the state cannot be read, the reset instruction after a passed
  deadline, the receipt for `NOT PROVEN`, Return to customer for `RECOVERED`) instead of
  resetting any run that is not `finished`.
- **Small edits.** README Fast track and receipt wording, the README's Validation text and
  CONTRIBUTING (CI's constraints and live-week requirements, pre-commit installed first, the
  package loop stops at the first failure, the browser suites named by CI's matrix); START_HERE
  says what participants author; the Friday study README's provenance sentence and its hash in
  `PROVENANCE.json`.
- **Notices.** `THIRD-PARTY-LICENSES.md` no longer calls the five install-page illustrations
  first-party: it records where they came from (the authoring platform's install kit, vendored in
  `699b05ab`, moved unchanged in `ffd5c317`, two device images edited in `00b89a35`) and marks
  their reuse terms unconfirmed. It no longer says `npm ls` or `npm audit` reproduce licenses.

Stays open: the `pmtiles` 4.5.0 package ships no license file and the repository holds no copy of
the Protomaps text, so the notice says it must be added from the upstream license; the
maintainer adds it.

Closed out by the owner on 19 November 2026 as non-blocking for the workshop, with no action
taken: confirming revocation of the historical preview OAuth client secret, whether to publish
existing history or a clean-history repository, the reuse permission for the install
illustrations, and the corresponding source for the `pglast` build in the diagnostics ZIP. The
diagnostics build script and every built asset are unchanged.

## Interrupted repairs end NOT PROVEN, 19 November 2026

Three ways a repair can be interrupted had no command that recovers them (`docs/build-reference.md`,
*Open items*): a Midweek or Friday Finish run again after it stopped the workers, a Sunday
consumer that faults after its one authorized resume, and a Sunday release whose reply is lost.
None was seen on an event. Each reproduced locally (a raw connection error, a refusal with no
next step, and a retry that overwrote the release record and blamed the owner) and now ends in
an explicit NOT PROVEN that sends nothing again and keeps the run's records. This is a
mitigation; each full fix needs a design decision, listed in the build reference.

**For facilitators.** A participant who sees NOT PROVEN with "Nothing was sent again" has an
intact run. Do not have them run Finish or the repair again. They run `live <lab> start` for a
fresh run; if they also want a fresh skill and recovery check, `start-over <lab>` moves their
work, this run's records included, to `my-work/.archive/` and deletes nothing. Keep the run
folder if you want to look at it afterwards. The healthy path is unchanged: no new restart or
confirmation.

- **A paused consumer or unavailable kitchen after its resume (candidate review, pass 2).** A late
  failed acknowledgment can pause the consumer after earlier ones succeeded; when the last orders
  were already queued and ticketed, Finish still gave RECOVERED, and a resumed kitchen left
  unavailable passed too. Now one rule decides which states after a resume are a fault. The
  consumer and the kitchen each fail their check with the status in its detail, Finish names the
  fault with the same next step, and no second resume is sent.

- **A retried release that was never answered (candidate review, pass 2).** The release attempt
  used to be marked unanswered only after the census and registry reads succeeded. When the owner
  timed out and the first follow-up read also failed, nothing was recorded, and a retry asked for
  a second authorization and sent a second release. The run now saves `reply_not_received` and a
  `dispatched_at` time before the request leaves; a retry, even after reopening the run, only reads
  the records again and ends NOT PROVEN with the next step. A reply cut off in the middle counts as
  an unknown outcome too; a refused connection still never reached the owner and can be retried.

- **Sunday release: an unknown dispatch outcome (final copy pass).** The release messages, the
  `holder_released` detail and the Finish note said the export's owner "never answered the
  request", which reads as if the request was sent. The run saves its dispatch marker before the
  request leaves, so the marker alone cannot show that the owner received or acted on it. Every
  one now says the lab couldn't confirm whether the export released its transaction. The owner accepts NOT PROVEN when the
  process stops between the marker and the send: the first authorization is kept, reopening allows
  read-only reconciliation and nothing is resent. Wording only; behavior is unchanged.

- **Waterfall: a paused Sunday consumer (final copy pass).** How it breaks said the slot's
  delivery position (`confirmed_flush_lsn`) "has stopped moving" for any consumer in
  `observe.STUCK`, and had no case for `UNCERTAIN`, so a consumer that paused after a failed
  acknowledgment read "The slot keeps the change for the consumer." The row now says "The
  consumer paused. Its last slot advance is unconfirmed." for it, and the stall text appears only
  when the lane established the incident (the slot seen unchanged), the consumer has not used
  its authorized resume and it is in `STUCK`, so a consumer that faults again after its resume
  claims no stall, and releasing the export first does not hide one (a review of the first rule,
  which also required the run to be still in the incident, found that gap). The order and ticket rows keep what they recorded; `STUCK` is unchanged.

## Sunday's ledger, retried usage and Midweek's proxy reading, 19 November 2026

- **Sunday kitchen card (final copy pass).** The Resume kitchen card said `kitchen_delivering`
  passes only when the kitchen never stopped or its consumed `resume_kitchen` record restarted it,
  which reads as if a healthy idle kitchen needed a resume. It now says what the check does: at
  Finish it reads the kitchen's last reported state; only a kitchen that stopped during the incident
  must also show it acted on the authorized resume and restarted. A healthy idle kitchen is a valid
  end state, and `kitchen_reconciled` then matches each paid order to one ticket. Copy only.
- **Sunday's queue writer.** `AppendLedger._append` called `os.write` once and ignored its count,
  so a short write still returned a receipt and the consumer advanced its slot past an order the
  queue file could not parse. A receipt now means the whole line is written and synced; a failed
  write rolls back, a failed sync stops the ledger until reopened, and reopening sets an
  interrupted final line aside in a `.torn-<offset>` sidecar, so redelivery records it once.
  A review of the candidate added three opening rules, each reproduced first: a complete header
  of another run or kind is refused before the file changes; the sidecar's directory is synced
  before the ledger is cut; and the ledger and its directory are synced before any receipt is
  read, so a row written after a failed sync and a failed rollback is not returned unsynced. The
  owner kept the sidecar rule: for an order from an earlier writer, a kitchen ticket can show it
  reached the kitchen, and the full Sunday receipt still needs its queue evidence.
  Tests use a fake `os.write` and a fake slot: 80 of 160 bytes then success, 80 bytes then an
  error, no progress, a failed sync, and reopen and replay, each asserting the file's bytes, the
  parsed lines, the acknowledgements and one kitchen ticket per order.
- **Usage of a retried investigation.** `usage_summary` totalled only a row's final attempt and
  counted every earlier one as unknown, so 30 input tokens on a failed attempt and 70 on its retry
  read 70 with one unknown call. Each attempt's reported usage is now totalled once, and an earlier
  attempt is unknown only when it reported none, as older reports did.
- **Midweek's proxy reading after a repair.** Since `c38dbbef` a settled borrow-latency minute
  with no datapoint was `missing`, so `scripts/observe-midweek-proxy.py` exited 2 "incomplete ...
  repeat" after every repair: on the 18 November event RDS Proxy published no borrow latency while
  all 394 connections were pinned and after Finish stopped traffic. Such a minute now reads
  `not_published` with its own note, "no borrow latency reported for N settled minute(s). It is
  not a measured 0.", which names no earlier event, and the reading
  completes; the allowance, which publishes every minute, still counts a missing minute as
  incomplete. This supersedes the 18 November rule below that only the pinned count may go
  unpublished. The Studio Solutions page's sentence about this script changes only with the
  repin that ships it.

## Evaluation states that say only what happened, 19 November 2026

An external review of `e098f815` found three places where the Incident Lab showed more than the
evidence held, and the owner's queue of 18 November had four more. Each reproduced on the
unchanged code in a test that fails there and passes now.

- **Friday Fast track, Try terminating.** Fast track counted any recorded result as the expected
  refusal, so a Gateway 503 read as a demonstrated policy denial and the run went on to the
  checkpoint. Operate and Fast track now share one check (`refusedOnRun`): only the denial the
  card expects, recorded on the current run, completes the step; a failure, no result or an
  earlier run's denial leaves it failed with Try that step again.
- **Your week so far.** The recap took the newest finished comparison with the same skill hash
  before asking whether the run was fast-tracked, so a graded run A's 5 of 7 to 7 of 7 showed
  beside a fast-tracked run B's receipt, in the export and the week's totals too. A comparison
  now counts only when it belongs to the current run (the backend's `current_run`, checked against
  the receipt's run and the report's `lane_run_id` wherever they name one), and the list is read
  again before it attaches; run A's
  stays under Reopen.
- **Start over during the recap load.** When the lab's run changed while its row was read, only the
  grade was dropped, so the row still said Fast-tracked and RECOVERED 14 of 14 for the superseded
  run. The loader now discards the whole row (receipt, Fast track state, checker report) and reads
  it again once; a run that keeps changing shows the row as unread.
- **Evaluate's arm phases.** An arm whose investigation failed, or whose answer missed a review,
  read graded with nothing graded. Graded now needs both reviews of every planned answer;
  otherwise the arm reads investigation failed, incomplete review, not run, or reviewing while a
  review can still arrive, and the tracker, Trace and live row count only fully reviewed answers.
  The tracker and Trace say Investigation failed where they said Did not finish.
- **Queued on 18 November.** Customer impact's stepper line names the customer's failure only
  once the run has seen it; a finished row's live region announces its result ("Try order again
  finished. COMMITTED."); Return to customer's cards each count their own step; and Friday's
  Evaluate pointers ask the participant to read the writer's waits over the incident's window,
  follow the blocked checkout in the lock graph and name the owner from the registry, instead of
  stating which waits dominate.
- **Browser coverage of the three behaviors above, fake host only.** `test:e2e:fasttrack` now
  reproduces Friday's Gateway 503 on Try terminating (the step stays failed, no checkpoint, no
  automatic second try, the retry that gets this run's denial moves on), a NOT PROVEN Finish
  (fast track stops, Operate keeps the failed checks and the Start traffic next step, also after
  a Finish run again and a reload; the terminal's `live <lab> start` and `start-over <lab>` lines
  are not journaled, so the page cannot show them) and Sunday's order with two kitchen tickets
  (fast track and Operate say it does not prove delivery, and a retry places a new order). This
  is local evidence on a labelled fake host, not a live run. `test:e2e:clickthrough` also
  walks Friday's week row from a graded run A to a fast-tracked run B on a host that names a new
  run at every start: the card, its Markdown and Return's row show Fast-tracked and B's receipt
  with none of A's grades, and a Start over during the read, whose stale run B answer is delivered after the reset, leaves the row empty.
- **The stepper's recovered Customer impact line.** The line showed the same failure text, for
  example "Checkout failed", whether the customer was failing or had recovered. After recovery
  it now keeps the failure and dates it: "Checkout failed at incident start", "Restaurant
  timeout at incident start" and, for Sunday, "Kitchen not notified at start" (short form
  "<failure> at start" in every lab), while a failing customer keeps the plain label. Sunday's
  full line dropped "incident" on the owner's decision after the walk found its six full
  results too wide for one row at 1280 px; "No ticket at start" stays the fallback if it ever
  measures too wide again. `test:e2e:walk` on Node 22 passes with the full lines on one row at
  1280 px, the short lines at 1180 px and the existing fit at 1024 px, and now checks that the
  visible Customer impact result carries the time. The Now card and the return receipt are
  unchanged.
- **Friday's wait names in the Start incident card and the runbook.** Start incident's Go deeper
  and the runbook's Database Insights row said which waits dominate. Both now ask what the
  writer's wait profile showed during this run, then send the participant from the blocked
  checkout to its blocker and the blocker's registered owner, and keep `Lock:Transactionid` and
  `Lock:Tuple` as an example of what an open transaction holding a row lock can look like. The
  scenario's dated observations are unchanged. The lab manifest's runbook hash moved with the
  runbook.
- **Midweek's Start incident card asks for Maya's error.** Go deeper presented the 2,000 ms Hikari
  timeout as the result. It now asks the participant to read the failed request's error and
  connection-acquisition time: for Maya's checkout, the `error` of her entry in `probes` in the
  run's `state.json`, which for a Hikari timeout names how long it waited (her probe records
  `acquire_ms` as -1 when no connection was acquired), and for the service's own orders `message`
  and `acquire_ms`, the wait even for a failed request, in `events-b.jsonl`. A Hikari acquisition timeout means the checkout worker could not get a
  connection from its pool; the pinned-session evidence says why.
- **Friday's skill asks for the waits this run showed.** The scaffold and the supplied solution
  (`labs/02-friday-frenzy/SKILL.scaffold.md`, `reference/SKILL.md`) required `Lock:transactionid`
  for the first waiter and `Lock:tuple` behind it. Required evidence now asks for the wait events
  observed in this run, the blocker from `pg_blocking_pids()` and its row in
  `weekend.worker_registry` by exact pid and backend start time. The two names are examples of what
  an open transaction holding a row lock can look like, and a source that shows no wait name is
  reported as showing none. Lint checks structure and tags only, so a skill naming one, both or
  neither example passes it, and the reviewers' rubric never named a wait, so scoring needed no
  change. `test_required_evidence_asks_for_the_observed_waits_blocker_and_registry_identity` and
  `test_lint_passes_a_skill_whose_observed_waits_name_one_or_neither_example` hold both; the
  manifest pins for the two files are updated.

## The own-account route leaves the October tag, 19 November 2026

`docs/run-in-your-own-account.md` told a reader with a clone to check out
`own-account-2026-10-30` (source `87aa229c`) before deploying. `deploy.py` packages the templates
in the checkout, and that revision's Code Editor template still answered CloudFormation through
`cfnresponse`, which prints the whole response, so a deploy of it today writes the Code Editor
token, the AgentEats password and the database password to a log group that outlives the stack
(fixed in `784378fa`, *Keep secrets out of the SecretReader's log*, 9 November 2026; no tag
contains the fix). The page now deploys `main` or a reviewed later commit and gives a one-line
check of the template `deploy.py` will upload (`SecretReaderLogs` exists only in fixed templates),
which the event-archive route runs too; the tag stays only as the source of the October
measurements. The cleanup note names affected stacks by template revision, including later
deployments of the tag, and says how to find a stack's revision. What a fixed revision has proven
is stated as it stands: no deploy-to-teardown run of a fixed revision through `deploy.py` is
recorded, so there is no new tested tag. The nearest evidence, own-account stacks of `576002be`
reaching `CREATE_COMPLETE` with readiness `ready` in both Regions on 10 November 2026, is recorded
only in the Studio repository's `NEXT_BUILD.md`, so the public page does not cite it.
`deploy/own-account/tests/test_deploy_page.py` runs the page's own check against this checkout's
template and a synthetic pre-fix template, and fails if any fenced step names the October tag,
however it selects it. Its five checks of the page fail on the previous page; its synthetic cases
pass on both.

## Fixes from the guide review, 18 November 2026

A page-by-page review of the Studio guide against source `9943bed3` asked for source fixes. This
pass makes them in the source, and an independent read of the changes found five more, fixed below.
It is proven locally only: the tests named below, the nine browser suites against the fake lab host,
and a `psql` 18 run of `:pins`. No event has run it, and no Studio build carries it yet: the guide's
page and diagram edits of the same day (Studio `834674e`) still pin `9943bed3`. The guide quotes the
pinned bundle, so its copies of the coach guardrails, the metrics page, the playbook and the psql
page change only when a new bundle is pinned.

- **Where to work.** `START_HERE.md` says the labs run in the Incident Lab, and Code Editor is
  optional: for the coding coach, terminal commands or direct SQL inspection.
- **The coach runs no check.** `workshop/coach/CLAUDE.md` already gave every check to the
  participant, yet listed `lint <lab>` among the coach's own commands. The coach may run only
  `status` and `inspect --case`, and explains the results the participant's runs produced
  (`test_the_coach_may_run_no_check_the_participant_runs`).
- **Midweek's metric readers read the writer target.** `:pins` and
  `scripts/observe-midweek-proxy.py` used ProxyName alone, which also counts another target; `:pins`
  asked for Maximum over a rolling ten minutes. Both now ask as Live signals, the agent and
  Midweek's runtime do: Sum (Average for borrow latency), one-minute periods, the writer target's
  TargetGroup and TargetRole, and the event's `AWS_REGION`, which the script now requires instead of
  assuming `us-east-1`. Both read Live signals' window: 15 whole minutes, the newest the current
  one. The script reports each minute as observed, still arriving, missing or, for the pinned count
  only, not published, and a pinned series with no datapoint at all as `NOT_PUBLISHED`, never as
  observed. Like Live signals, it also reads each Sum's `SampleCount`: a newest minute holding fewer
  Proxy-node samples than the window's fullest is still arriving, not observed, and a window with
  nothing settled claims no silence. On the 30 October 2026 test event RDS Proxy published no pinned
  count once nothing was pinned. Live signals no longer shows such a minute as 0 (the zero-fill was
  removed in `9714df11`); the script keeps it as no datapoint, never 0, and does not call
  CloudWatch's answer incomplete for it. The maintainer is asked to confirm that rule. The
  CloudWatch console link graphs the pinned count and the Proxy's connections behind its pin ratio
  for the writer target too, and the reviewers' pointer names those dimensions.
  `test_the_midweek_metric_readers_ask_for_the_agents_series` holds both readers and the
  console link to `proxy_tools` and Live signals' window.
- **Friday's worked example states its money.** "12500 USD" read as twelve thousand dollars. It now
  reads USD 125.00 (12,500 minor units); the case still stores `amount_minor` 12500.
- **Friday names no wait event it did not observe.** How it breaks and the symptom check said every
  Omar order waited on `Lock:Transactionid`. A waiter can wait on the holder's transaction ID or on
  the row's tuple lock, and the order's facts record neither. Both now say the order waits behind
  the row lock its blocker holds, and keep the observed SQLSTATE. Start incident's progress line
  reads "Checkouts wait for the held row's lock for 30 seconds". Friday's card text in
  `actions.json` stays: it names both waits, the first waiter's on the transaction ID and the rest
  on the tuple lock.
- **Sunday's order after the repairs proves delivery only with one ticket.** Operate's **Try order
  again** folded as done on any committed order, because its done test read Customer impact's card,
  where an order with no ticket is the symptom. Now a committed order with no kitchen ticket (or
  with two) stays open and red, and an order the page cannot read yet stays open as not recorded.
  Operate now hands its fresh read of the run's orders to the lab, as a reload would: the cards had
  judged Operate's order against the order Customer impact last read, which `test:e2e:walk` caught
  once an unread Sunday order stopped counting as done. Its line says the order was saved but not
  delivered, that one more try places a new test order, and that a second order with no ticket needs
  Help, then Stuck?, before **Finish and reconcile**. Fast track stops at the same step with **Try
  that step again**. While the order waits, its line says it is waiting for the kitchen ticket while
  the backlog moves, and the wait reads against the app's 8-minute limit
  (`APP_TICKET_WAIT_SECONDS`), not the 30 seconds without progress that end it. Finish still needs a
  recorded order after the repairs with one row and one ticket, and never rewrites an earlier order.
  Once two orders after the repairs have fallen short, Operate shows **Finish and reconcile** beside
  the open order (`orderFellShort`, `guidedPlan`), so a run that never delivers still ends in a NOT
  PROVEN receipt. Not after one: the receipt passes only with an order after both repairs that got
  its ticket (`superbowl_evidence._fresh_checkout`), and Finish ends the run, so finishing after a
  slow kitchen's single miss would cost a new run. The first version of this fix hid Finish while
  the order card stayed open, and the second showed it after one miss; `test:e2e:fasttrack` now
  checks both with orders that never get a ticket. Two tickets, or a ticket count the order did not
  record, fall short as well, with their own line. The card finds its order among the run's last
  orders, from the lab's work read as well as Customer impact's, so a later Customer impact order
  does not reopen it and an older read does not hide it. A reload keeps Fast track stopped at that
  order and places none; only **Try that step again** places the next (`test:e2e:fasttrack`, with
  the fake host's `ticketlessAfterRepair`). The fake host's Sunday order command now exits 0
  whatever its tickets, as `superbowl_runtime.main` does, and `test:e2e:journey` answers Sunday's
  customer route with the order of each order command its journal records, as a real host does: its
  Operate checks had run with no order at all, which a page now reads as not recorded.
- **The metrics page describes one pair.** In the Incident Lab only 1 can be chosen under Comparison
  pairs, and the backend refuses a learning comparison of any other size. The page no longer offers
  1, 3 or 5 pairs, and no longer estimates 3- and 5-pair durations from the 27 September rehearsal's
  single runs, which ran one after another. No whole comparison has been timed.
- **The playbook's timing.** The 120-minute schedule is planning guidance until a timed participant
  rehearsal.
- **The audit accepts no advisory.** On 18 November 2026 `npm audit --omit=dev` stopped reporting
  picomatch GHSA-fc5q-39xc-vjpf with the lockfile unchanged, and `npm run audit:prod` failed, as
  it should, on an accepted advisory no longer reported. Its entry and the open item are gone.
- **`pglast` stays (maintainer, 18 November 2026).** The agent's read-only guard keeps parsing SQL
  with `pglast` (GPL-3.0-or-later): this is a workshop sample, and `THIRD-PARTY-LICENSES.md` lists
  it. The open item asking for a license check is closed. Superseded on 4 December 2026: the guard parses with `pgparse`.

## The walk's open items closed, 16 November 2026

The 16 November walks left open items in the [build reference](docs/build-reference.md). The
maintainer asked for them to be fixed without waiting for another event, so this pass is proven
locally: unit tests, the Python packages' suites, and the nine browser suites against the fake
lab host. The app, backend, lab and CLI changes reach an existing event by a hot update and are
then checked there; the SQL allow list (`agents/`, `mcp-server/`) reaches an event only through a
fresh build.

- **The SQL allow list.** The Medium and three Lows the 15 November review left are closed.
  Relation names, and the setting a `current_setting` call reads, now come from the parse tree, so
  `U&"pg\005fauthid"` and `current_setting(('data_directory'))` are refused by name. A statement
  over 10,000 characters is refused before any rule scans it. The Runtime hook refuses a `sql`
  argument that is not text as one refused call. `EXPLAIN ANALYZE` is refused at the agent's
  boundary with the tool's reason, so it counts among the refusals. A parse that raises is
  refused. The live runs' hooks make the same checks. Replaying the 380 recorded agent statements
  gave the same decisions as before.
- **The live runs.** A live comparison is refused while a command holds the lab's lock, and the
  lock waits briefly and always rewrites its name. A Finish stopped by SIGTERM clears its mark,
  ignores a second SIGTERM while it cleans up, and writes its STOP line to the journal. A run whose
  recorded workers no longer run reads as stopped, in the lane and in the backend, so a host
  restart no longer leaves it live for hours. Sunday records its slot's ledger before it creates
  or advances the slot. `current.txt` and `current-freeze.txt` are written atomically.
- **The participant CLI.** `loop <lab> grade` and `answers` use the lab's current run and take
  `--comparison ID`, and **Save my grades** passes the comparison the page shows. `init` and
  `start-over` name all eight files. `lint` skips warnings on lines the starter prefilled and the
  participant has not changed, and still lints a skill when the starter cannot be read.
- **Evaluate and the records.** A saved comparison opens only when it belongs to the current run;
  earlier ones stay under *Reopen one of your earlier comparisons*. After a Start over typed in the
  terminal, the page drops its copies of records the new journal no longer lists. That was not
  the whole cause: the 17 November check below found the page also keeps the lab's recovery check
  report in the browser and read it again only on arrival, after Submit, on Operate and after its
  own save of `evaluator.py`, so Prove recovery stayed done and the lab's row kept counting the
  archived report's rejected fixes, the row even after a reload. The page now reads the report
  again when its polled journal or `evaluator.py` changes, and lets go of a report the workspace
  no longer holds (`test:e2e:clickthrough` plays the Start over with the page open). The quote
  box shows a saved quote without its Markdown markers when the answer takes that form.
- **Fast track follows the records** (the maintainer's decision of 16 November). The
  fast-tracked note and Key takeaways read one credit: they say the workshop's solution wrote a
  file only when the journal shows a solution command wrote it, and say when the agent's one run
  did not answer. While fast track runs, its card and the Trace say "with the skill" and **With
  skill**, because a skill that already passed Check my skill is the participant's own. Your week
  so far counts runs per graded lab when a lab was fast-tracked, and Evaluate's warning about an
  earlier freeze is hidden once fast track finished the lab with a receipt.
- **The customer chat.** The incident's conversation closes by itself once the run has a
  receipt, RECOVERED or NOT PROVEN, and the task column keeps room under the open sheet. A reply
  the participant already sent is not offered again. At 1280x720, 1024x768 and on a phone the
  sheet's content had outgrown its 26rem or 48dvh height, and its header with Minimize and Close
  scrolled out of sight for good. The sheet is now up to 28rem, or the screen less 2.5rem; its log
  gives way to its controls, and a sheet shorter than its content scrolls as a whole. On a laptop
  under 841 px tall the taller sheet covers the task's action and Minimize frees it: the
  maintainer chose that over a shorter sheet that would hide the conversation or the replies.
- **Smaller fixes.** Live signals waits only while Midweek's latest pinned reading is the earlier
  run's. A tour returns keyboard focus to where it was. An open file tab shows a missing file as
  missing, and **Create my files** is the filled action while a task's file is missing. The
  stepper measures again when the text size changes. Code names stay whole in the policy and
  receipt tables. A tip opens on pointer movement, not on a page that changes under a resting
  pointer, and stays closed after Escape until the pointer leaves. **Reset** waits, and says so,
  while Start incident or another customer command runs, as the host refuses a reset then
  anyway.
- **The Wrap-up page copies the source archive with `cp -f`**, because a second `cp` failed with
  "Permission denied" on the read-only copy the first one left (Studio, `content/50-wrap-up`).
- **The production audit accepts one advisory it cannot fix** (17 November). CI's
  `npm run audit:prod` failed on picomatch GHSA-fc5q-39xc-vjpf, which no release fixes yet;
  picomatch runs only while the app is built. `scripts/audit-prod.mjs` accepts that advisory by
  ID with its reason and exit condition, still fails on any other high or critical one, and fails
  once the accepted one is no longer reported (build reference, *Open items*).
- **The agent's name in GenAI Observability** (the maintainer's decision of 17 November). The
  Runtime is named `AgentEats_Agent_<WorkshopId>` instead of `ae_<WorkshopId>`: GenAI
  Observability listed the agent by the Runtime's name, `ae_<id>`, on the 10 November walk.
  The host's permission to read the Runtime for readiness follows the name, and
  `test_event_readiness_template.py` holds the two together. The editor template accepts a
  `WorkshopId` of at most 32 characters (both callers pass 9), so the name stays within the
  Runtime's 48. A new Runtime name reaches only a fresh event; it is not yet seen on one.

On the evening of 16 November (19:20 to 19:45 Eastern), on the existing test event at source
`00aac598`, **Save my grades** worked on Midweek and Sunday; Midweek finished from Prove recovery,
RECOVERED with 15 of 15 checks, and its bar held still when Finish's row turned finished (518
samples); a Diagnostic SQL query ran in `workshop.py psql midweek` over TLS; Help took focus and
returned it; and the Wrap-up `cp` gave 1,909 files. The same session reproduced the earlier run's
comparison on Evaluate in all three labs, and Prove recovery left done after a terminal Start
over, both fixed above.

On 17 November (00:12 to 00:45 Eastern) the same host was updated in place to the app, backend,
labs and CLI of `9f92f595`, and checked by real clicks in a browser at 1728x897. Friday's
Evaluate, with no run after a Start over, showed no earlier comparison (Midweek's and Sunday's
stored comparisons were already their current runs', so they did not test the change). Help's
table of refused calls kept each code name on one line in its 464 px panel. A live Fast track of
Friday from the start finished RECOVERED with 14 of 14 checks: the card and the Trace said the
agent runs with the skill under **With skill**; Omar's message arrived during the agent's run;
the open chat sheet was 448 px with Close, the message box and three replies in reach; a reply
already sent was not offered again; the sheet closed by itself at the receipt; and the
Fast-tracked note, Key takeaways and the stepper all said the skill step and the recovery check
were the solution's. `start-over friday` named all eight files. It then showed the browser-held
report above, fixed afterwards in source and not yet seen fixed on an event. Not checked there:
the chat at 1280x720 and 1024x768 (the window was full screen; `test:e2e:chat` covers both),
Reset while Start incident runs, **Save my grades** on a reopened comparison, Live signals after
a Midweek reset, `psql --inspect` during a comparison, and the bar after a hands-on Finish on
Friday and Sunday.

Read and decided without a change: every way Reset's hold ends is bounded (the host stops a
command at its time limit and reads an orphaned one as unknown, the request times out after 20 s,
and a failed read retries), and Your week so far's "the agent ran once with the skill, not graded"
is true for any fast-tracked run. A failed checkout keeps exiting 0 on Midweek and 1 on Friday for
now, because changing Midweek changes its journal records and Studio's `terminal-expected.json`.
(Superseded on 22 November 2026: `live midweek checkout` now exits 1 for an order that did not
commit, so its journal record reads `not_passed`; Studio's `terminal-expected.json` line 2 still
says "Midweek's failed retry 0".)
The maintainer accepted for re:Invent that fast track stops while its tab is hidden and that
Customer impact's tick shows at Start incident, and left Midweek's **Start from my Validation**
wording until after it. What stays open is in the build reference.

## Walked on a test event, 16 November 2026

A fresh test event of the published build (source `87992ff1`) was walked as a participant in the
maintainer's browser, following the revised Studio guide pages that were not yet published. Friday
and Sunday went first, to test their new rubric-line wording, then Midweek:

| Lab | Comparison | Recovery check | Receipt |
|---|---|---|---|
| Friday Frenzy | 7 of 7 with skill, 2 without | 9 practice and 17 new cases passed | RECOVERED, 14 of 14 checks |
| Super Bowl Sunday | 7 of 7 with skill, 3 without | 12 practice and 13 new cases passed | RECOVERED, 20 of 20 checks |
| Midweek Munch | 7 of 7 with skill, 2 without | 7 practice and 9 new cases passed | RECOVERED, 15 of 15 checks |

One run of each by a walker who knew the app: another run will differ, and a first-time
participant will take longer than the 12 to 13 minutes each took. The check that reads the rubric
line passed with the skill each time (Friday's Permission, Sunday's Repair order, Midweek's Proof),
and the reviewers quoted the new wording. On the same build the read tool refused `SELECT
(1).pg_sleep(1)` and `EXPLAIN (ANALYZE) SELECT txid_current()` while a plain `SELECT` passed, and
**Save my grades** wrote `response-grades.json` with the earlier file kept beside it.

The same day every lab's terminal path was typed in Code Editor after `start-over`, with the
files edited by hand, and recovered: Friday and Sunday with a second comparison each (7 of 7 with
the skill again, under blunter rubric lines written in `rubric.json`), Midweek without one. Each
command printed the guide's line with the expected exit code. `psql` on the host was 18.6 against
an 18.6 server over TLS, and the coding coach answered as its page describes. The terminal pass
found that Sunday's starter `grader.py` did not import `horizon_proof`, which the right condition
calls (fixed below).

The walk found that a recovery check written by hand stays held while a `# TODO` comment remains
(`todosOpen` in `recovery-todos.ts`): the guide had stopped saying to replace the comments, and now
says so again. The other findings are open items in the [build reference](docs/build-reference.md).

### What the walk changed, 16 November

- **The evaluator box shows where its code sits.** The read-only lines that enclose the editable
  region (`def recovered`, `try:`) show dimmed above the box, found by a scanner that skips
  strings and comments, and the box starts at 4 rows instead of 10. The graded file is unchanged.
- **One name per thing.** Sunday's How it breaks chart and receipt both say **Pinned at the
  release** and **VACUUM after the release**; every closing card says **Back to the week**; Lab
  101's Runbook card no longer says on call; the starters' and solutions' docstrings say
  "Participant recovery check", which changed their digests in `lab.json` and the lane receipts.
- **Check my skill shows its result.** Its row reads `PASS lint.` once the saved skill passes
  lint, pressed or not, so the guide's "if its row is still open" still holds.
- **Waits read as ranges.** Start incident's row gives each lab's range (3 to 4, 2 to 4 and 1 to
  2 minutes) and calls a run late only past the top of it (240, 240 and 120 s). The comparison
  row's clock keeps counting once reviewing begins, and says reviews usually add 1 to 3 minutes;
  the tracker's review bar fills against 180 s and reads long past 240 s (it was 75 and 120 s,
  short of the 3 to 4 minutes the 12 and 15 November walks measured for grading).
- **Smaller fixes.** After "Correct." the card says the condition is in `evaluator.py` but not
  saved until **Add to evaluator.py**; the Trace's empty state says it updates while its tab is
  in front; the kit README says why `production_qualified` and `customer_recovery_confirmed` are
  always false; the Lab reference's find box reads text typed before the page loaded; **Save my
  grades** shows why it cannot grade when a review is missing and says to run the comparison
  again.
- **Sunday's starter imports `horizon_proof`**, and a test fails when any supplied condition calls
  a proof its starter does not import.
- **The terminal colours results.** On a terminal, lint, the recovery check's per-case lines and
  Finish's lines colour a leading PASS or RECOVERED green and FAIL or NOT PROVEN red, by the rule
  `watch` uses (`NO_COLOR` and piped output stay plain). Only `watch` takes `--plain`.
- **The customer chat says what it is.** Its sheet opens with "A sample chat with a simulated
  customer, played by an AI model. It is not a support bot, nothing here is graded, and it changes
  nothing in your lab. Messages are not stored beyond this page."
- **Flipped and Improved stay.** The check strip's **Flipped** reads one answer pair and the
  table's **Improved** compares pass counts; with one comparison they mark the same checks. The
  maintainer kept both words, and the metrics page, Midweek's Evaluate deep dive and the
  facilitator guide now say so.

## The SQL allow list takes PostgreSQL's reading, 15 November 2026

A review of the agent's read boundary found three ways a statement passed the SQL allow list
(`mcp-server/aurora_pg_guardrails/allowlist.py`) at source `ff2b6f09`. Each came from reading
the statement's text, or sqlparse's tokens, where PostgreSQL reads something else:

| Spelling | What PostgreSQL does | Why it passed |
|---|---|---|
| `SELECT (1).pg_advisory_lock` and `SELECT s.pg_advisory_lock FROM generate_series(1, 1) AS s` | Runs `pg_advisory_lock(1)`: `(x).f` is `f(x)`, and `alias.f` is `f(alias)` when the alias is a function in FROM that returns one value | The function rules looked for `f(` in the text and for call nodes in the tree. These spellings have neither |
| `EXPLAIN(ANALYZE) SELECT txid_current()` and `SELECT(1) vacuum, nextval('s')` | Runs the read | With no space before the parenthesis sqlparse does not see the keyword, so the statement was checked as ANALYZE or VACUUM, which skips the function list |
| `SELECT 'a\'; DELETE FROM orders; SELECT 'b'` | Runs three statements | sqlparse reads the backslash as escaping the quote, so it saw one string |

The first two reached the agent's `execute_read_only_db_query`. Both checks passed them, and
the diagnostics Lambda's handler, run with stubbed AWS clients, sent them on to the Data API's
read-only transaction, which refuses neither a session-level advisory lock nor ending a
session. The third passed `block_reason`, the only check `GuardedExecutor` makes. The read-only
agent's second check refuses its writing forms.

One measurement, on a local PostgreSQL 18.6 with `max_connections` 500, as a login created the
way `scripts/provision-live-agent-reader.py` creates the agent's, inside a read-only
transaction: `SELECT count((k).pg_advisory_lock) FROM generate_series(1, 2000000) AS s(k)` ran
for 0.21 s, ended in "out of shared memory" and left 57,424 session-level advisory locks. Until
that session closed, every INSERT failed, a SELECT failed in any session that had not yet opened
its table, new connections failed, and a superuser could not end the session. The same
spellings ended and cancelled other sessions of the same login. Through `ts_stat`, which runs
the query text it is handed, they changed a session setting and wrote a logical message. None
of this was run on Aurora or on an event, and none of the 279 statements in the saved runs
uses these spellings.

The allow list now takes three things from PostgreSQL's parse tree:

- **How many statements.** More than one is a batch, whatever sqlparse counted.
- **Which statement.** The type PostgreSQL gives the statement decides which rules apply. A
  read, or an EXPLAIN, whose tree writes or locks rows is refused, and EXPLAIN takes only a read.
- **Which calls.** A field of an expression, `(x).f`, is refused whatever `f` is; a subscript and
  `(row).*` pass. A name qualified by a function item in FROM must be one of that item's
  columns. The check does not follow scope, so when two items share an alias the name must be a
  column of both. An item PostgreSQL would name by itself, such as `FROM COALESCE(7)` or `ROWS
  FROM` of several functions, needs an alias. Only `generate_series` and `unnest` are taken to
  name their column after the item (`g.g`), because PostgreSQL names the column after a
  function's single named OUT parameter when it has one; any other function item needs a column
  list, `AS s(k)`. `aurora_replica_status()` returns a row, so its columns pass.

A table, subquery, VALUES or CTE alias is left alone. Its row reaches only a function that takes
a row, and on PostgreSQL 18.6 the two volatile ones (`pg_restore_relation_stats` and
`pg_restore_attribute_stats`) fail on one argument.

The cost is three kinds of read that passed before and are refused now, each with a message
that says how to write it: a field of a row, as in `(aurora_replica_status()).server_id` or
`(pg_stat_activity).pid`; a statement that uses one alias for a table in one scope and a
function item in another; and `alias.alias` on a function other than those two with no column
list, as in `SELECT n.n FROM now() AS n`. None of the 1,325 saved statements is one of them.

Proof, all local:

- Of the 48 statements the review cites, `block_reason` alone now refuses 42. The other six are
  three that the login's privileges stop (*Open items* in the build reference), two that
  PostgreSQL itself cannot run as a call, and one plain count that is a read. The review's nine
  statements that must pass, pass both checks.
- The 1,325 distinct statements in the repository's tests, its fixed diagnostic queries and the
  saved runs keep the verdict they had. None changed.
- Every read the allow list's own tests refuse was rewritten so that its first keyword touches a
  parenthesis, which gave 405 rewrites that PostgreSQL parses. The fix passes none, and
  `test_no_refused_read_passes_once_its_keyword_touches_a_parenthesis` holds that. The module at
  `ff2b6f09` passes 86 of them.
- Sixteen guards were each removed in turn, and a test in `test_allowlist.py` failed each
  time: collecting field calls, refusing a listed function as a field, reporting alias calls,
  reporting an unnamed FROM item, keeping only the columns two same-named items share, trusting
  two functions to name their column, the ordinality column, the row-returning exemption and
  its limit to items that all return rows, adopting PostgreSQL's statement type, counting
  PostgreSQL's statements, refusing a statement with no leading keyword, refusing a SET, CREATE
  INDEX or REINDEX the two parsers read differently, the write check under a read and under
  EXPLAIN, and EXPLAIN's query type.
- An independent reader found a statement the first version of the fix still passed: one alias
  used for two function items, the outer one declaring a column named after the function. It
  held an advisory lock and ended a session on PostgreSQL 18.6. The shared-alias rule above
  closes it.

The allow list ships in the diagnostics Lambda's ZIP and in the Runtime image, so an event gets
the fix only from a Studio build that rebuilds both. An event on a build of `ff2b6f09` or
earlier carries the three gaps.

## Walked on a test event, 15 November 2026

The maintainer's test event of 14 November (published source `6afd11b4`) had its app replaced by
hand with `c321f3c0`'s, together with Friday's three psql files, and was walked as a participant
on 15 November: by the guide, in a headed browser at 1440 by 900, with real clicks, after the
maintainer signed in. The backend, the agent and the recovery check engine on the host were the
published ones. Every lab recovered and every comparison reached 7 of 7 with the skill:

| Lab | Comparison | Recovery check | Receipt |
|---|---|---|---|
| Midweek Munch | 7 of 7 with skill, 2 without, in 4 min 48 s | 7 practice and 9 new cases passed | RECOVERED, 15 of 15 checks |
| Friday Frenzy | 7 of 7 with skill, 2 without, in 4 min 43 s | 9 practice and 17 new cases passed | RECOVERED, 14 of 14 checks |
| Super Bowl Sunday | 7 of 7 with skill, 1 without | 12 practice and 13 new cases passed | RECOVERED, 20 of 20 checks |

One run of each, on one event: another run will differ. A second Midweek run, made to film the
Trace, gave the same counts and recovered again. Your week so far read 3 of 3 incidents
recovered, 21 of 21 agent checks with the skills (5 without) and 61 of 61 incomplete fixes
rejected. The table counts every case the check passed, whether it had to accept a complete fix
or reject an incomplete one. Your week so far counts only the rejections: 15, 23 and 23, of
which 6, 6 and 10 are practice cases. No page raised an error.

- **The new screen on a real run.** The progress bar showed a result under each finished step
  ("Checkout failed", "Lint passed", "7 of 7 with skill, 2 without", "Rejected 15 incomplete
  fixes", "RECOVERED, 15 of 15"). The check strip held **Reviewers disagree** and **Partial**
  cells. The Trace listed a row per call, the newest open. Midweek's customer message arrived
  about 2.5 minutes after Start incident, as a pill beside the lab's title; Friday's showed as
  the same pill.
- **The recovery check under load.** With a comparison running on the host, Check my recovery
  check took 1.9 to 2.4 s and Submit 2.8 to 3.4 s, for 7 to 17 cases, in all three labs.
- **Friday's psql shortcuts.** With 16 checkouts waiting, `:rowlocks` listed the table's relation
  locks, all granted, one granted `tuple` lock, the first waiter's, and 15 `tuple` locks not
  granted. `:lockgraph` showed the first waiter on `Transactionid` behind the payout job and the
  rest on `Tuple` behind the checkouts ahead of them.
- **The console links.** During the walk, in an automated browser tab, the CloudWatch pages
  stopped at "Unable to load content", so the data was read as the participant role by API: the
  pinned-sessions metric had its datapoints, Database Insights answered and the agent's span
  log group existed. Later that day the three pages were seen in the maintainer's Chrome,
  signed in as the participant role, each drawn within about 20 s. GenAI Observability listed
  the agent with 8 sessions and 8 traces. Database Insights showed the writer's load with its
  lock waits on top. The pinned-sessions metric graphed both Midweek runs.

What the walk found is in `docs/build-reference.md` (*Open items*); none of it stopped a
participant. The full record, the timings and the guide's retaken captures are in the Studio
repository's `NEXT_BUILD.md`. Local evidence, not in Git:
`.local/test-captures/2026-11-15-event-walk/`.

## The lab says more in less room, 14 November 2026

The maintainer approved five changes to the Incident Lab from clickable prototypes on
14 November. Each was built in its own worktree, and an independent reviewer read that first
version before it landed. The fixes made in answer to those reviews, and the five changes that
followed (the flip rule kept as it was, the self-fitting stepper, the two fast-track lines and
the pill's own slot), were pushed on 15 November with no independent reader. They were read
after the push; *Read again, 15 November* below says what that found.

**The Trace lists each call as one row.** A run's tool calls were one tall card each, so one or
two showed at a time; a real run makes 21 to 29. Each call is now a row: the time into the run,
the tool's plain label, a short line that tells it from its neighbours (the metric's name or the
start of the SQL) and the word Error when it failed. Selecting a row opens that call's card under
it. While a run investigates, its newest call is listed first and open by itself, until the
participant opens or closes a row of that run; a run that has ended lists its calls in order,
folded. The Trace states once that it only lists what each run did.

The prototype first lined the two runs up and named where "the runs part". That was built from
the fake host's scripted runs. On the two saved Midweek comparisons both runs read the pinned
sessions metric, and two runs without any skill first differed at their second call, so the view
marks no difference between the runs. For the same reason the tag on a call only one run made
now reads **Not in the other run**, and its choice **Only calls the other run did not make**
(they read "Only with skill" and "Only calls that differ"): by that rule two runs without a skill
tag a call of each other too. The skill's effect shows in the answer and its grades, not in which
calls the agent made.

**A finished card's row keeps its result.** Only a few folded rows said what happened (Start
traffic, the order, Check my grader). Every finished card's row now carries its result at the
right edge, in every task of the three labs: the card's own result line cut to its first
sentence, read from the participant's own record. For a live command that is the current run's
record only, so a row never shows another run's result, and a command that did not pass or a
record that is missing shows nothing. Finish and the Answer card show the receipt: RECOVERED with
its checks in green, or NOT PROVEN in red. Operate's and Customer impact's rows stay when the
status read is slow or fails (they then read the newest recorded run, and none from before a
Start over), and Friday's refused
termination still folds to
"Refused by policy, as expected". The new words are "Guess saved" for the guess; every other row
uses wording the card already had. This closes the open item on folded rows.

**All seven checks show at once.** What your skill changed showed two of the seven checks
before scrolling. A strip above the table now shows every check in one row: its grade without
and with the skill, in the table's own words and colours, and the table's change word under it.
Choosing a check opens its reviewers' quotes, as choosing a result in the table does. The strip
and the table read the same rows, so they cannot disagree, and the strip adds no claim of its
own. A chip grid that repeated the checks was removed from this view on 8 November; the strip
brings the at-a-glance view back in one row, by the maintainer's decision of 14 November.

The strip, the headline and the Trace count a flipped check by one rule (`flippedToPass`): the
run without the skill did not pass the check and the run with it did. That is the rule the lab
has always used. A stricter one was tried on 14 November, which did not count a run without the
skill that could not be assessed, and was taken back the same day at the maintainer's word: it
changes nothing about the With skill result or the receipt, but on the one saved live pair whose
run without the skill could not be assessed (of 740 saved graded pairs) it turned "7 of 7 checks
flipped" into "No check flipped" beside a skill that passed every check.

**The lab's header is one row, and the stepper names each result.** The lab's title and promise
took two lines of large type above the stepper on every task. They now share one row with the
run clock and the controls, which gives every task about 55 px more height at 1280 px. Under
each done step the stepper names its result: the customer's failed state, Lint passed, the
comparison's counts ("7 of 7 with skill, 2 without"), "Rejected 15 incomplete fixes",
"RECOVERED, 15 of 15" in green, and the lab complete. Each comes from the participant's own
record of the current run; a step that is not done, a record that cannot be read and a
comparison from an earlier run show nothing. A fast-tracked Friday or Sunday credits nothing to
the participant that fast track did for them, and nothing to fast track that the participant
did. Write skill and Prove recovery read "From the solution" ("Solution" in the short form)
when the saved file is the copy fast track wrote from the workshop's solution: its hash is the
one the run journal recorded for that solution command. Fast track skips a step the participant
already took by hand, so a skill they wrote and checked before fast-tracking still reads "Lint
passed", and a file edited afterwards is theirs again. Where the records cannot say (the
file's hash is unread, or the journal as read no longer reaches back to the solution command)
the step shows no line. Evaluate reads "Agent ran once, not
graded" ("Not graded") when fast track's one run of the agent answered, and "Agent did not
answer" ("No answer") when it ended without an answer; nobody grades it either way. Operate
still names the run's own receipt. A facilitator can read where a participant is, and what they
got, from the bar alone.

The lines need room, and participants bring 13 to 16 inch laptops, tablets and phones. Measured
with all six steps done, the full lines fit one row from 1280 px in all three labs and would run
20 to 176 px over between 1180 and 1024 px. So each line has a short form with the same numbers
("7 with, 2 without", "15 rejected", "RECOVERED", "Complete"), and the bar fits itself to the
width it has: it measures its own row and shows the full lines when they fit, the short ones
when they do not, and the names alone when even those would run past it. It measures again,
from the full lines, whenever a line arrives, a step's state or the open step changes, the bar's
width changes or Stage mode is switched, so it widens as readily as it narrows. That holds for any
window, font, lab or count, and in Stage mode, whose larger type ran the full lines 19 px past
the bar at 1280 px. Measured on Sunday, whose words are the longest: short lines from 1024 to
1279 px and full lines from 1280 px; in Stage mode names at 1024 and 1080 px, short lines from
1180 px and full lines from 1440 px. The full result is always the step's tooltip and in its
accessible name. On a phone or a tablet held upright, where the bar folds to the open step, that
step's own result sits beside "Step n of 6". The lab walk checks the bar at 1280, 1180 and
1024 px, plain and in Stage mode, and the phone layout. At those widths the stylesheet's own
breakpoints already choose the form, so the walk also squeezes the bar itself on a 1440 px
window, to a width only the short lines fit and then one only the names fit, and lets it go:
each time the bar must come to rest on the widest form it has room for.

On a panel narrower than the check strip needs (a window under about 1250 px), the strip
scrolls sideways inside its own box, so no title or grade word is cut; from 1280 px it fits.
The lab walk checks that too, at 1280 and 1024 px.

**The customer's message no longer floats over the task.** The arriving message was a bar fixed
at the lower right, and at 1728x841 it covered part of the task column's Next button; a
minimized chat stayed there too. The message now arrives in the page. On Customer impact it is a
row on the customer's card, with the opening in full and **Reply to Maya**. On every other task
it is a pill on the lab's title row, in a slot of its own between the promise and the controls.
The slot is always there from 1024 px, so the header is the same size with and without the pill,
nothing moves when it arrives or is dismissed (checked at 1024, 1280 and 1440 px), and the
promise stays in view. Where the slot is narrow the pill is the customer's picture alone
(Sunday at 1280 px): pressing it opens the chat, and Esc on it dismisses the message. With room
it adds a dismiss control (from an 84 px slot) and "Maya sent a message". An earlier
form of 14 November drew the pill over the promise, which hid the promise for most of a lab from
anyone who left the message unread; it was replaced the same day. Minimizing the open chat returns it to the
card's chip or the pill as **Talk to Maya**, with an unread dot once the customer has answered;
on a task with no such place it closes. Once the run has a receipt the complaint is no longer
shown as unread. Only the open sheet still floats, which the participant opened and can close.
This closes the open item on the arriving bar. Everything else about the chat is as it was.

### Read again, 15 November

Three reviewers who had not written the code read the pushed commit (`6f614f03`). Two of them
then read the answers to their own findings, over four rounds, until a read came back with
nothing to change; each earlier round found something the one before it had got wrong. What
changed:

- **Fast track on the stepper.** The bar took "fast-tracked" as proof of who wrote a file. Fast
  track skips a step the participant already took by hand, so a skill they wrote and checked
  before fast-tracking read "From the solution", and a fast track whose run of the agent ended
  without an answer read "Agent ran once". The lines now come from the records: the saved
  file's hash against the hash the journal recorded for the solution command, and the run's own
  row.
- **The stepper's measuring.** The bar never widened again when the open step changed, and a
  reviewer read its two measuring effects as able to settle on the names alone when a result
  arrived while the short lines showed. One measuring step (`fitStep`) now starts from the full
  lines after every change. The first browser check written
  for it passed on a build with the bug put back, because the stylesheet's breakpoints choose
  the form at the walk's widths; the walk now squeezes the bar itself.
- **The chat.** Esc pressed anywhere while the chat was minimized closed the hidden sheet, which
  removed its pill and moved focus. Esc now closes the sheet only while it shows. The pill's
  dismiss control shows from an 84 px slot (it was 92 px).
- **Three smaller ones.** The check strip kept a column pressed after a new comparison replaced
  the run its quotes were of. Fast track's Trace kept rows open after its run ended. Customer
  impact's rows blanked on a failed read where Operate's stayed.
- **Finished rows after a Start over.** With the status unreadable, a row could show the results
  of a run that a Start over typed in the terminal had moved away, because the page keeps the
  records of the commands it ran. The row's fallback now stops at a Start over that ran.

One finding was turned down, and a second reviewer agreed: a minimized chat is not closed when
Return to customer is opened, because that would lose its pill for the rest of the lab. One
change was written, read and set aside: a rule for dropping the page's own copies of journal
records, because every card and fast track read through that merge and the event walks are
close. `docs/build-reference.md` (*Open items*) records it, with the two decisions this left
for the owner: the Fast-tracked note's wording, and Evaluate counting as done when fast track's
run did not answer.

Every new test was run with its bug put back, and failed: the unit tests for
the fast-track lines, the measuring step, the pressed column and the row fallback, the chat
suite for Esc while minimized and for the pill's forms, and the lab walk for a bar that skips
the short lines, one that never widens, and one that does not measure when a step is opened.
The nine browser suites pass on the result. The journey suite passed when run by itself: in
the full run one of its recovery check cases was stopped at the engine's 10 s limit, which the
case's own record names. *The recovery check's time limit, 15 November* below has the cause.

### The recovery check's time limit, 15 November

In that full run, `submit midweek` on the solution's recovery check reported six of seven
practice cases. The seventh read `Timeout: Authored Python ran longer than 10 s`. The code had
not run. The laptop's system log shows about 20 new processes a second until 02:04:45 and no more
than 7 a second for the next 15 seconds, and nothing at all from the seventh case's Python before
its limit expired. The next sandboxed check to start anywhere on the laptop, nine seconds later,
spread its 24 logged sandbox denials over 2.3 s instead of the usual 15 ms. What stalled the
launches was not established: a Spotlight indexing burst and the laptop's management and
endpoint-security agents were active in those seconds, and a second agent was running its own
suites.

The limit is counted from the spawn, so the time a host takes to start the sandbox and the
interpreter is charged to the participant's code. These are single measurements, on the
maintainer's laptop and in an Amazon Linux 2023 container with bubblewrap held to 4 CPUs; an
event host will differ. A case takes about 0.12 s on the laptop and 0.07 s in the container, and
the solution's own code is about 0.01 s of that. With three times as many busy processes as
CPUs the laptop's slowest case took 0.45 s and the container's 3.1 s, of which the code was
0.01 s. Processor load alone did not reproduce a 10 s case.

A change that counts the participant's code instead is written and was not landed. The parent
passes `gate_child.py` a descriptor, the runner writes the second it starts the participant's
file to it and closes it before that file runs, and a child that outlives the limit is given
back the time its launch took, up to 30 s from the spawn. Code the host never started is
reported as that, not as slow code.

It was set aside on 15 November, before the event walks, for three reasons. It changes the
runner behind `check`, `submit`, the grader, the take-home kit and the live run's `finish`,
which decides RECOVERED, to close a case seen once, on a laptop. Three of its versions had a
defect that its own tests did not show. The first wrote the mark where the participant's code
could rewrite it and lengthen the wait (an independent reviewer). The second made every check
depend on the new descriptor, so on a host that did not pass it on every check would have
failed (found while comparing it with the committed engine). The guard written for that left
the descriptor open to the participant's code when the write failed (another independent
reviewer); that is fixed, and the fix has had no reader. And no event host had run it.

What the comparison showed: 158 calls, every case of the three labs with the solution check and
with the starter check and twelve kinds of report, gave the same results through the committed
engine and the changed one as it stood before its last fix, on the laptop under Seatbelt and
under bubblewrap in an Amazon Linux 2023 container (median 0.14 s and 0.07 s a call through both;
a loop at a 1 s limit is stopped 0.06 s later by the changed one). Later the same day the
comparison ran on a test event's idle Code Editor host, with the patch's last fix: the same 158
results, 0.065 s a call through both engines, and its stalled-launch, forged-mark and
dropped-mark cases passed there. The patch, its tests, the comparison and the reviewer's notes
are in `.local/held/2026-11-15-recovery-check-time-limit/`, and `docs/build-reference.md` (*Open
items*) says what it needs before it lands. Until then a correct recovery check that reads
`Timeout: Authored Python ran longer than 10 s` on a stalled host passes when it is run again.
The measurements and the log extract of the stall are in
`.local/test-captures/2026-11-15-journey-timeout/`: local evidence, not an event host.

### The browser suites beside a CPU stress run, 15 November

The nine-suite run on this code went red on three suites and green on six. Another job on the
same laptop, a different repository's test loop, started one busy loop per CPU core at about
06:33. The five suites that ran before it passed at their usual times. Scenarios was running when
it began and failed a minute later, food then took 536 s instead of 60 to 104, and journey and
induction failed. The failing steps were replayed under that load. Headless Chromium draws the
lab's map in software (SwiftShader), and with every core busy one redraw of the map held the
page's main thread for 24 s (one measurement; 314 s for a later redraw, as the load grew).
Nothing else on the page runs meanwhile:

- **Induction.** Run again under the load, the suite failed at the same step. The read of a
  running command, due every 2 s, was sent 24 s late. In two of three replays Start incident
  became the step 30.7 s after the command ended (27.6 s in the third), against the suite's
  30 s wait. No request was lost: the read before it was answered within 30 ms.
- **Scenarios.** A click on the progress bar's Return to customer link, which lays the map out
  again, was not taken within 30 s.
- **Journey.** The suites scan 400 ms after an appearance change, for colours that ease for
  150 ms. Under the load 30 transitions were still running at 400 ms after each of five
  changes, so a scan that starts then can read the progress bar's labels mid-change. The
  replay's own scans found nothing: this failure was not reproduced, only its condition.

The replays show these steps blocked the same way under that load. None of the three failures
was profiled when it happened, and none points to a defect in the product; a browser with a GPU
draws the map there. The suites were not changed: no wait a suite could reasonably hold
outlasts a redraw of minutes.
Later the same day, with the stress loops gone, the six suites that owed a result on this code
passed on the same laptop: click-through (171 s), induction (57 s), scenarios (224 s), journey
(760 s), lab walk (371 s) and fast track (240 s). Lab walk and fast track run the real `submit`,
and their first pass was on code that still held the time-limit change, so they were run again
without it. `AGENTS.md` (*Validation*, pitfalls) now says to run the browser suites on an idle
machine. Evidence: `.local/test-captures/2026-11-15-suites-under-cpu-stress/`.

### The recovery check's memory bound and Sunday's proof helper, 15 November

On Linux the child that runs `recovered()` (`workshop/live/gate_child.py`, shared by `check`,
`submit`, the grader, the take-home kit and the live run's `finish`) now bounds data to 768 MiB
and address space to 1.5 GiB, up from 256 MiB and 512 MiB. Midweek's evidence lists every order
ID twice, so the child's memory grows with the run. A run's services stop four hours after
Start traffic (`lane.WORKER_LIFETIME_SECONDS`). The 15 November walk accepted 92,326 orders in a
lab that took 33 minutes with its captures, so traffic ran at 2,800 orders a minute or more,
and four hours hold 670,000 or more.

The first estimate of the need was wrong. On the maintainer's laptop the child's resident memory
reached 257 MiB at 400,000 orders, which suggested the old bound would stop a correct check
after about two hours. macOS reports resident memory, which is not the quantity `RLIMIT_DATA`
bounds, and the cause of the gap was not measured. In CI on Linux, where the bound applies, a
600,000-order run fitted the old 256 MiB data bound. Whether a full four-hour run fits it was
not measured, so the raised bound is margin for one, not a fix for a failure anyone saw. A
Linux-only test runs the solution on 800,000 orders, a round figure above that, under the new
bound and through the same child the live run uses. It first shows that the same run in a plain
child bound to 64 MiB runs out of memory, so a data bound takes effect there. The data bound stays
under 1 GiB, so a 1 GiB allocation still fails. macOS still has no memory hard limit.

`kitchen_proof` in `backend/workshop_backend/week_proof.py` tested each event identity against
every earlier one. It now keeps a set, with the same results: the old and the new function
gave the same value or the same error on 400,000 generated inputs. On the maintainer's laptop
the old code took between 21 and 27 s at 60,000 orders in three measurements, against
`finish`'s 30 s limit, and the new code takes about 0.3 s.

### Save my grades and Read the answers work again, 15 November

`loop <lab> grade` (**Save my grades**) and `loop <lab> answers` have raised `AttributeError`
since 31 October, when `d4f19e90` removed the `--comparison-id` option and left two lines
reading it. Both now read the comparison without it. No earlier entry in this file mentions
Save my grades.

With the crash gone, two older behaviours of `grade` could be reached, and both are changed:

- **A comparison with a missing review.** When a reviewer's output fails citation validation,
  the answer keeps one review. `grade` then recorded that one reviewer's grades as the row's.
  It now refuses and records nothing: "The With skill answer has a missing review: both AI
  reviewers must review each answer before your grades can be saved. Keep this comparison and
  run a new one." The app already shows such a comparison as incomplete, with no counts.
  `answers` still prints both answers, as the page does.
- **A newer comparison that ended in error.** `grade` and `answers` took the newest comparison
  for the frozen rubric whatever its state, so a newer one that stopped hid an older complete
  one. They now take the newest complete, verified pair, and refuse as before when there is
  none.

Sunday's **Start incident** (`live sunday inject`) now refuses a run whose healthy traffic check
failed at start, as Friday's does: "This run's healthy traffic check failed. Stop it and start
again." Before, the incident could be started on such a run and `finish` failed it later.

The two grade changes have tests in all three labs, and the Sunday change has one for Sunday.
Each test was run with its change undone, and failed. None of this was run against an event;
what is left is in *Open items* of the build reference.

### The journey suite's find waits for the page, 15 November

The journey suite's Diagnostic SQL check typed into the Lab reference's find box straight after
loading the page, and on 15 November it timed out in CI on Sunday's query. Against a local
production build, a find typed as soon as the box exists was applied in 1 of 15 tries: the text
stays in the box, the page does not filter by it, and typing the same text again does nothing.
The check now clears the box before each attempt and types until the find's status line names
the text, then waits for the expected query (`findUntilShown` in
`scripts/test-participant-loop.mjs`), for all three finds that follow a load. Typed straight
after the load, that was applied 15 of 15 times, and 15 of 15 with the browser's CPU slowed six
times. What a participant would see is an open item in the build reference.

### An outside audit, 15 November

A second agent audited the pinned app, the working app, the guide and the deck. Each finding
acted on here was first checked against the code, and the lock finding against PostgreSQL 18.6.

- **Help by keyboard.** The Help sheet stays mounted while it is closed, so the dialog library
  never moved focus for it. Enter on Help left focus on the page, the first Tab then closed the
  sheet, and closing it left focus on the page body. The sheet now moves focus to its first
  control when it opens, so Tab and Shift+Tab both stay inside, and gives it back to the control
  that opened it, Help or a card's See the command link. The click-through suite opens Help
  with Enter, presses Shift+Tab, tabs to a closed fold, opens it, and checks where Esc and the
  Close button leave focus.
- **Friday's `:rowlocks`.** The shortcut and its comment in `inspect.sql` promised the row locks
  on this run's merchant rows. The query lists locks on the `merchants` table. With one checkout
  waiting, every row it returns is granted: the holder's row lock lives in the row, and the
  first waiter waits on the holder's transaction ID, which belongs to no table. The comment and
  the help row now say so and point to `:lockgraph`, the query shows `locktype`, and the live
  test asserts the table's relation locks, that the transaction-ID wait is absent, and that the
  lock graph names the holder's pid.
- **Sunday's Reclamation text.** It said the receipt's measured VACUUM, not `n_dead_tup`, proves
  the space came back. The receipt reads that same estimate (at least 1,000 at the release, no
  more than half of it after a later VACUUM) and `vacuum_count`. The text says so, and that
  VACUUM frees the space for reuse inside the table.
- **Midweek's Session waits text.** It listed `DatabaseConnectionsBorrowLatency` under "To count
  pins". That metric is a time in microseconds; the text now says which metric counts and which
  times.
- **The psql guard.** The Reference said a participant's session never shows up in what the
  agent reads. `psql <lab>` refuses to start while a comparison runs, but a session opened
  earlier stays connected until it has sat idle for 20 minutes. The text now says to type `\q`
  before starting a comparison.
- **Your commands.** Help said each button runs one command. Seven cards in each lab have none:
  the comparison, the forms and the editors. The lead now says a step with a terminal
  equivalent shows its command.

Not changed here: the seven Go deeper links and the deck's closing QR answer 404 until the
repository is public; the Fast-tracked note and a fast track with no answer stay with the owner
(`docs/build-reference.md`, *Open items*); the review's "about a minute" needs timings from an
event. The guide's matching edits wait, uncommitted, in the Studio repository.

## Diagnostic SQL and room to write the recovery check, 14 November 2026

The Lab reference's **Diagnose the live run** card now teaches each lab's diagnostic queries.
It asks the incident's question, then shows each query from the lab's `inspect.sql` at the line it
starts on: Midweek's session waits and committed orders, Friday's lock graph and owner binding,
Sunday's slot position, oldest transaction and reclamation. Beside each is what to compare in the
result, a documentation link and the `psql <lab>` shortcut that reads the same rows. Participants
run the queries only through the read-only `psql <lab>` session, or all at once with
`psql <lab> --inspect`. Both refuse to start while a comparison runs, so a new session never
appears in what the agent reads. A bare `psql -f` command no longer appears on the page. Five
jump links sit under the
Reference's find box. Each Skills row links to its lab's queries.

Prove recovery's editor now starts at the top of its panel. The rest of `evaluator.py` and
**How this file is saved and run** fold under it. **Widen the editor** sets the task column aside
from 1024 px wide, and **Show the task** brings it back, keeping the draft. The worked example
still comes before the exercise. This came from a proposed redesign, reviewed on 14 November. The
build left out its "action first" order, a box restating each lab's part of the skill (wrong for
Friday and Sunday) and a bare `psql` command. Comparing a complete and an incomplete practice
record, and a Help link to the queries, wait for the maintainer's call. Retake the three
`*-4-prove-recovery.jpg` guide captures before the next publication.

The internal testers' DAT432 notes from the 3 November event are all acted on. The
`application_name` clue against the registry owner was addressed on 7 November in Friday's How it
breaks. Friday's owner-binding query now adds to it. The missing Sunday lesson led to the
separate delivery and cleanup evidence. Worked-example reading is the facilitator's first cut when
late. A tester who could not follow the start met a Getting started page that was rewritten after
their run. The deck's setup handoff is left for the deck pass. Retime Lab 1, 33 minutes for one
tester, on the next fresh event.

## A refusal line names who refused, 12 November 2026

Every refused owner control printed `Refused by policy: <KIND>: <reason>`, even when the Gateway
call failed (`UNAVAILABLE`) and no layer decided. The app then counted any refusal as the one a
card expects: with the Gateway returning HTTP 503, **Try terminating the payout job** folded to
"Refused by policy, as expected", said AgentCore Policy had refused it, and Do next moved on to
the checkpoint. `week_host.refusal_line` now prints who refused: `Refused by policy: DENIED` for
Cedar only, `Refused by the executor: DENIED`, `Refused by the host: <KIND>` for the host's own
check of the registry or the authorization, and `Gateway call failed: UNAVAILABLE` or
`MALFORMED`. The run journal keeps all four (`REFUSAL_PREFIXES`). A card counts as refused as
expected only when the line begins with the refuser and kind its own expected line names, so a
failed call keeps its own line and the card stays open to try again (`test_week_host.py`,
`test_run_journal.py`, `action-results.test.ts`, `do-next.test.ts`). The journey suite's
Operate records had given Try terminating an exit 0 with no refusal, which no host writes; they
now carry the card's refusal line and exit 2, as the fake host's do. Cedar's line is unchanged,
so the guide's captures and Friday's expected line still hold.

## Fixes from the 12 November event walk

The maintainer's fresh event (source `383aa54f`) was walked as a participant on 12 November 2026.
Every lab recovered and every comparison reached 7 of 7 with the skill. These fixes answer what
the walk found; the full record is in the Studio repository's `NEXT_BUILD.md`.

- **The incident's chat no longer dead-ends on Return to customer.** Left folded during the
  incident and expanded on Return to customer, it kept posting to the incident's conversation,
  which the backend stops serving at Finish, and showed "Maya is not available right now." with
  no box. Expanded there now, it opens the Return conversation. A message the backend no longer
  takes closes the incident's conversation with "This conversation ended with the incident." and
  a **Talk to Maya** button (`test:e2e:chat` section 9).
- **The incident's notice holds one height from its first second.** On Write skill it grew from
  two lines to three and a bar when Start incident's record arrived, about 12 seconds after the
  press, and two of the walker's clicks on Write skill's choices missed. It now keeps the wait
  row's room from the start (`test:e2e:motion`, with the fake host's new `recordAfterMs`).
- **What Freeze my rubric saved stays as saved while it waits for the capture.** Pressed early, it
  saves at once and freezes at the capture, but the line stayed editable and an edit made in that
  wait was dropped (on Sunday a retype was lost). The line, Start from, the expected behavior and
  the review box are now locked until the freeze is done, and the wait says so (`test:e2e:walk`).
- **A finished lab's earlier tasks point to Return to customer.** After Finish, Customer impact
  offered **Next: Write skill**. Every earlier task of a finished lab now offers Return to
  customer, where Continue is (`do-next.test.ts`).
- **Check my grader's folded row keeps its result.** It folds 0.6 s after it agrees, and its row
  said nothing, so "Your grader agrees with all 4 examples." was gone before a participant could
  read it. The row now carries it, as Prove recovery's checks do (`test:e2e:clickthrough`).

## The testing kit's harness checks Python and counts its cases, 12 November 2026

The 12 November event walk found two gaps in `harness.py` (`workshop/exercises/portable_harness.py`).
On macOS's built-in Python 3.9.6 it stopped with an `ImportError` traceback. It now checks the
interpreter before any import that needs 3.11 and exits with status 2 and one line on stderr:
`harness.py needs Python 3.11 or later, but this is Python 3.9.6.` And `check` now says how many
cases agreed: `Saved result-<id>.json. 16 of 16 cases agreed. No production qualification or
customer recovery is inferred.` It counts the rows that passed, so a failing run reads, for
example, `14 of 16 cases agreed.` The `run` command prints the old line. `test_testing_kit.py`
holds both.

## The Runtime stays on V1 until AWS retires it, 11 November 2026

The maintainer decided that the AgentEats Agent's Runtime stays on AgentCore platform V1, with no
V2 trial, until AWS announces an end for V1. This replaces the 3 November plan to move once a
comparison pair passed on V2 at a fresh event. Nothing deploys differently. The three Runtime
templates already set `PlatformVersion: V1`, `test_runtime_platform_version.py` holds them, and
no script creates or updates a Runtime through the API.

The maintainer also approved one Runtime check for DAT410, DAT416 and DAT432, with the same
line text in all three. It runs only in the facilitator's readiness record (the box's record,
`--live` and `--accounts`), never in a gate that can fail the stack or in a lab command. Only a
Runtime that is READY and confirmed on V1 is ready. On another platform the line gives the fix.
A stack update changes the Runtime only when the template's value changes. Under a template that
already sets V1, as every build since 3 November does, the Runtime was changed outside
CloudFormation and the maintainer decides. Under an older template without the property,
updating the stack with `eval-skills-live-agent.yml` moves the Runtime to V1 in place. No command
here sends `UpdateAgentRuntime` with V1, because that call replaces the whole Runtime
configuration and one built by hand could drop its authorizer. A version that could not be read
(a missing field, a failed call or no Runtime ARN) is not V1, and neither is a check that
crashed or ran out of time. On an event created after 12 November the V1 line proves the pin
took, because a Runtime created without the property gets V2 from that date.
`test_event_readiness.py` holds the lines, and `test_event_readiness_template.py` holds that
only the two detached recordings run the script.

## Two test events walked, 10 November 2026

Build `8e96c46c` (source `72d45c6e`) ran on two Workshop Studio test events, one in `us-east-1`
and one in `us-west-2`. Both were walked as a participant with real clicks, one participant per
account. Both hosts read READY FOR LAB 1 with all 19 readiness checks ok: Aurora PostgreSQL 18.6,
Runtime V1, wal2json, the Cedar deny, Proxy targets `AVAILABLE`, coding coach 2.1.311, a
`model warm-up:` line for each model and no bootstrap retry.

| Region | Lab | Path | Receipt | With skill | Without skill |
|---|---|---|---|---|---|
| us-east-1 | Midweek | hands-on | RECOVERED, 15 of 15 | 7 of 7 | 2 of 7 |
| us-east-1 | Friday | hands-on | RECOVERED, 14 of 14 | 7 of 7 | 2 of 7 |
| us-east-1 | Sunday | hands-on | RECOVERED, 20 of 20 | 7 of 7 | 4 of 7 |
| us-east-1 | Friday | fast track, after Start Friday over | RECOVERED, 14 of 14 | not graded | not run |
| us-east-1 | Sunday | fast track, after Start Sunday over | RECOVERED, 20 of 20 | not graded | not run |
| us-west-2 | Midweek | hands-on, supplied conditions | RECOVERED, 15 of 15 | 7 of 7 | 1 of 7 |
| us-west-2 | Friday | fast track | RECOVERED, 14 of 14 | not graded | not run |
| us-west-2 | Sunday | fast track | RECOVERED, 20 of 20 | not graded | not run |
| us-west-2 | Friday | hands-on, after Start Friday over, Use the solution | RECOVERED, 14 of 14 | 7 of 7 | 2 of 7 |
| us-west-2 | Sunday | hands-on, after Start Sunday over, supplied conditions | RECOVERED, 20 of 20 | 7 of 7 | 4 of 7 |

Each fast track took 7 to 8.5 minutes. Every comparison report carries `live.metrics_since`
equal to its own run's start, `revision_check` `MATCH` and `usage_summary`. Agent runs took 146
to 334 seconds, and each read between 70 thousand and 640 thousand cached input tokens, so prompt
caching holds; the reviewers' calls read none from the cache. One comparison per lab cost $7.11
in one Region and $8.55 in the other at list price, against $17.90 uncached on 6 October
(`docs/evidence/model-usage-2026-11-10.md`). Priced without the cache the same tokens would
have cost $12.82 and $16.03, so caching took a bit under half off; the rest of the difference
is fewer tokens than in October. Each figure is one measurement, and the same lab differed
between the two events, so it is not an estimate of a run's cost. The own-account page's cost
table (`docs/run-in-your-own-account.md`, *What one run costs*) and `README.md` now show these
measurements beside October's, which stays the figure to budget for. This is
hosted-event evidence for one participant per account. No walk has put two participants on one
host, and every duration is still an agent's, not a person's.

As the participant's console role, in both accounts, the CloudWatch metrics chart, Database
Insights (Friday's Lock Analysis), GenAI Observability and each run's trace opened with data. The
blank chart and the Enable Transaction Search prompt a tester reported on 9 November were not
reproduced. The participant policy has not changed since 29 October, so the likely cause is a
console tab signed in to another account; that is a reading, not a reproduction. Two changes
follow. The Studio participant policy gains nine read-only actions that the console's pages called
and were refused (one showed as a red error on X-Ray's Transaction Search setting, the rest as
empty panels); it applies to events provisioned after the next publication. And the Observability
popover now ends on one line naming the role the console shows at its top right (the next
section).

Also checked on the events:

- **Reset the run** with the incident live stopped Midweek's run in about 10 seconds, and a new
  run started healthy with Maya's order confirmed. While Start incident was still running the
  reset was refused, with the reason.
- **A deleted `evaluator.py`** was named by `status midweek`; after a reload, Prove recovery
  offered **Create my files**, which put back the starter byte for byte.
- **A wrong grader condition** agreed with 2 of 4 examples and said why; the right one passed.
- **The executor Lambda's encrypted log group** was written during Sunday's repairs in both
  accounts.
- **Fast track's Trace** was sampled every 3 seconds on a third fast track (Friday,
  `us-west-2`), after an earlier reading suggested it showed no calls for two minutes. The
  agent's first call was on screen within 9 seconds of ending. The panel stood still only while
  its browser tab was hidden, since a hidden page waits instead of reading (`createPoller`), and
  it caught up when the tab was shown.
- **Fast track stops in a hidden tab.** The browser page drives a fast track: it reads each
  step's result, then starts the next. A fifth fast track (Friday, `us-east-1`) had its tab
  hidden 20 seconds after the press and kept hidden for 17 minutes. The page's timers stopped
  about a minute after it was hidden, the run stayed on Start the incident for the whole 17
  minutes, and it carried on when the tab was shown again. An earlier note here said a fast
  track finishes with its tab hidden; that rested on one step that ended inside the first
  minute, and it was wrong. Chrome slows or freezes the timers of a background tab, and how
  soon depends on the browser's settings; this was one browser. Fast track's sheet and its
  card now say "Keep this tab in front while it runs. In a background tab your browser pauses
  fast track." (`FAST_TRACK_TAB_NOTE`). The page still drives the run; that is an open item.
  The stalled run itself lost nothing: read later that day, it had finished RECOVERED, 14 of
  14 checks.
- **The customer chat:** the message arrived about 2 minutes 40 seconds after Start incident,
  replies took 4 to 5 seconds, a request for the root cause and an off-topic request were
  declined, the fourth message ended the chat, and with RECOVERED the customer pushed back on
  "trust me" and accepted a checkable claim.

Three defects were found and fixed, each in a section below: the next card, the chat's idle
connection, and `status <lab>`, which told a participant whose incident had not been started to
"wait for inject". What the walk found and did not fix is in
`docs/build-reference.md`, *Open items*; none blocks a participant. Not done on these events: a
`NOT PROVEN` receipt for the chat's pushback, the chat at 1280x720 and in the light appearance,
Code Editor's terminal path for a whole lab, Friday's ETA track, a second browser on Evaluate, and
the screenshot retakes.

## The console links say which role to expect, 10 November 2026

A tester's CloudWatch chart was blank and GenAI Observability offered Enable Transaction Search
(9 November). On both 10 November test events the same links, opened as the participant's console
role, showed every view with data. The links open in whichever account the browser's console
session holds, so the likely cause is a console tab signed in to another AWS account; that is a
reading, not a reproduction. The Observability popover now ends on one line
(`CONSOLE_ACCOUNT_NOTE` in `lib/workshop/console-links.ts`): when a view is empty, check the
console's top right. In a Workshop Studio event it reads `WSParticipantRole/Participant`; in an
own-account run it names the account the stack was deployed to; if it shows another, sign out
and open the console again for the right account. The app cannot tell an event from an
own-account run, so the line covers both and does not mention the Event Dashboard (its first
wording, pushed the same day, named only the event's role and sent an own-account reader to a
dashboard they do not have). The sign-in notice above it still names the Event Dashboard; that
is an open item.
`test:e2e:clickthrough` reads the line after the three links. Details:
`docs/build-reference.md` (**Observability**).

## `status` names Start incident, 10 November 2026

On the event walk, `status midweek` on a run whose incident had not been started said "the
incident is not established yet; wait for inject to observe it", though nothing was running to
wait for. The live status has one state for a run with traffic and no incident, whether or not
Start incident was pressed, so the line now names the action: "Start incident (or live <lab>
inject) starts it and takes a few minutes". `test_live_status_cli.py` failed on the old wording
and passes now.

## A step that opens again folds again, 10 November 2026

CI's journey suite failed once, on `f13f43c4` (a copy change): after the run changed, Operate's
Finish card had not come back 30 seconds later. The page learns a changed run from two reads,
the live run and the journal, which answer a few milliseconds apart. Between them the finished
repair steps read as not done, and the first one opens, on a zero-delay timer. When the second
answer finished that step again before its opening was drawn, the card's fold had already been
considered with the card still folded, so nothing armed it. The card stayed open and kept its
hold on the fold (`holdFold`), so the step after it, Finish, was not drawn until the plan changed
again or the page was reloaded: a task with no way on. A card could stay open this way since the
fold arrived (8 October); it began to hold back the next step when the next step started waiting
for the fold above it (9 November). `GuidedTile`'s fold effect now also runs when the card opens
or folds, so a finished card that is open always has its fold armed.

It needs a step to read done, not done and done again within a few milliseconds, which happens
when the run and its repair records both changed since the page last read them: a tab returned
to after the steps ran in another tab or in Code Editor's terminal. No event walk met it.
Measured on one laptop against the fake host, with each of the two answers held back by a random
0 to 12 ms: without the fix, 26 of 124 run changes left Finish undrawn; with it, 0 of 155. At the
fake host's own timing it did not show in 246 changes, which is why no local run caught it. These
are counts from one machine; another host's timing gives other rates. `test:e2e:journey` now
changes the run 25 times with both answers held back (`checkRunChangeKeepsFinish`). It failed on
a build without the fix in 3 of 3 runs, at the first or second change, and passes with it.

## The next card waits for a running command, 10 November 2026

On a Workshop Studio event (us-west-2), Place Maya's order showed while Start traffic was still
running, and its button moved 92, 99 and 168 px before it came to rest, 2.7 s in all. The status
poll reports the run started about 1.9 s before Start traffic's own request returns, so the plan
held two current cards: the running Start traffic and the order below it. The fake host answered
at once, so no suite saw the two states apart. `guidedPlan` now keeps the steps after a running
command hidden until it is done, unless the participant has gone on from it (Start incident and
the live comparison, which fold to a live row). The existing choreography then opens the next card
once the finished one has lingered and folded. Other tasks do not show the order of events:
their next card turns current in the same plan change as the finished one. The fake host takes
`settleAfterMs`, which shows an action's effect in the live status at once and answers its
request later, and `test:e2e:motion` holds the order's button still from its first frame. It
failed on `72d45c6e` (the button moved 163 px, 3.7 s in) and passes now. The Reset the run link
is unchanged: under the steps from the status poll's first reading, and it moves nothing above it.

## Skills lead with the skill's name, and the reference is grouped, 10 November 2026

The owner found the Skills page titled each card with the lab and never named the skill. Each
row now leads with the skill's `name` and `description` from the scaffold's front matter (the
read Write skill uses, `skillIdentity`), with the day, the lab and what you write beneath. The
opened row puts what you write first, folds the five prefilled sections into one line that names
them, drops the lab goal that the description replaces and shows the note about writing and
comparing once instead of in every row. **Lab reference** keeps its twelve cards, anchors and
search, now under three headings (Do the next thing, Understand a result, Look something up),
with shorter one-line descriptions and one introduction in the terminal card. No pinned text
changed. `scripts/test-participant-loop.mjs` and `scripts/scenario-story-acceptance.mjs` expect
the new section order and the prefilled fold. Owner decision open: the file card still says
"Your scaffold".

## The customer messages first, 10 November 2026

Customer impact's chat is ready only once the incident is confirmed, 3 to 4 minutes after Start
incident, by which time the app has moved the participant to Write skill, which has no Now card
and so no chip. Most participants would never have seen the first chat. The owner decided that the
customer messages the participant: when the chat becomes ready for the run, a small bar (picture,
name, unread dot, the first words of the opening) arrives by itself at the lower right on any task.
It never opens itself, takes focus or makes a sound, is announced once to screen readers, selecting
it opens the same sheet as the chip, and closing it keeps it away for the run. Return to customer
has no notice; its chip stays the only way in. The chip stays on the Now card and the sheet and
conversation are now shared (`CustomerChatProvider`). Details: `docs/incident-lab.md`, *Customer
chat*, and `docs/build-reference.md`, *Customer chat*.

## The customer chat survives an idle connection, 10 November 2026

On the 10 November event a participant chatted with Maya in Customer impact and, twenty minutes
later in Return to customer with a RECOVERED receipt, got "Maya is not available right now." on
the first message, with no way to try again. The backend journal showed `customer chat model
failed: ConnectionClosedError`. The chat keeps one pooled Bedrock client and made one attempt; the
host's NAT gateway resets a connection idle for 350 seconds, so the first message after a gap
failed every time. `BedrockChatModel.reply` now calls again once on `ConnectionClosedError`, inside
the same 7 second deadline; throttles and timeouts are still not retried. In the app an unanswered
message no longer ends the conversation: the message goes back in the box, the conversation stays,
and a retry works, until three in a row go unanswered. New tests: two in
`backend/tests/test_customer_chat.py` (a retried drop, a double drop that uses no turn) and a
throttle that is not retried, four reducer tests, and a rewritten step in `test:e2e:chat`.
Details: `docs/incident-lab.md`, *Customer chat*, and
`docs/build-reference.md`, *Customer chat*.

## Write skill holds still when the incident is confirmed, 10 November 2026

A side review of the chat work found one more control moving under the pointer. While Start
incident runs, Write skill and Evaluate show the incident's status in a notice above their steps.
At the confirmation, three to four minutes in, the notice shrank and then left, and the answers the
participant was picking moved up 173 px. The notice now keeps the tallest height it has had on that
task and ends on a closing line, "Incident captured on this run.", until the participant leaves the
task. `test:e2e:motion` watches an answer across the confirmation; it failed on the build before
and passes now.

## Customer chat prototype, 10 November 2026

The owner asked on 9 November that participants be able to chat with Maya, Omar and Alex, "like a
simulation". Decisions: build a prototype now behind a switch that is off by default
(`WORKSHOP_CUSTOMER_CHAT=1`), in both Customer impact and Return to customer, with suggested replies
and a free-text box, optional and never blocking a step, and short. After trying it on the
`us-west-2` own-account stack the owner turned it on for events ("a lightweight non-blocking
thing"): the host's setup template now sets the switch. The owner also asked for the sheet at the
lower right, looking like a real messenger with the customer's picture and no outlines, a
Minimize that folds it to a small bar, and the chip on the top right corner of the customer's card. The customer is Claude
Sonnet 5 through the backend and knows only what a customer sees. In Return it accepts a fix only
beside a RECOVERED receipt and something checkable, and pushes back on NOT PROVEN or a bare claim.
At most four messages, 280 characters and two-sentence replies. Details: `docs/incident-lab.md`,
*Customer chat*, and `docs/build-reference.md`, *Customer chat*.

## A deleted shipped file comes back, 9 November 2026

On an event host `/workshop` is a zip unpacked with no Git history, so a participant who deleted a
shipped file (a lab's runbook or manifest, a recovery check case) could not get it back. The
maintainer decided that bootstrap keeps the checksummed source archive read-only outside
`/workshop` and `init` restores from it. Bootstrap now installs the verified archive at
`/opt/eval-skills/` (root-owned, mode 444, in a root-owned folder) and records its path, pin and
release in `.env`; `init` verifies it only when a file is missing, and refuses one from another
release. `init <lab>` puts back only the missing files of the lab's folder and the shared
`workshop/` files its commands import, never overwrites a file, never touches `my-work/`, refuses
an archive with a wrong checksum or an unsafe path, and `status` names the missing file. Proof is
local tests only; a real host has not run it. The Studio facilitator guide's sentence that
`/workshop` has no Git history and that nothing is to be copied from `reference/` needs a
matching edit. Details: `docs/build-reference.md`, *Restoring a deleted shipped file*.

## The agent's metric reads start at the run, 9 November 2026

On the 8 November event the Without skill answers in Friday and Sunday (comparisons `281f2b46`
and `fd364437`) cited Midweek's Proxy pinning, which sat inside the metric tools' 24-hour default
window, while both With skill answers set it aside. That lowers the Without skill score and
inflates the skill's measured effect in the later labs. The maintainer chose to bound the agent's
metric tools to the current run. A comparison now reads the start of the lab's most recent run
(the one `current.txt` points at, live or not, while its `state.json` names it and it began less
than a day ago if it has ended) and sends it to the Runtime. The Runtime keeps every windowed
tool's `start_time` at or after it, for both arms of every pair alike, and the request tells the
agent in one fixed sentence that its metric and log reads start at the run, so the prompt digest
of bounded comparisons changes. The report records the start as `live.metrics_since` (`lane_run_id`
still names only a live run); a lab with no pointer, a foreign or unreadable state, or an ended
run older than a day is not bounded, and the backend log says which of the three cases each
comparison was. Cumulative SQL views such as `pg_stat_statements` still include earlier labs'
activity; only the windowed tools are bounded. Every earlier comparison result was measured with
the 24-hour window. The bound is proven by local tests only; the next event walk must show With
skill still 7 of 7 in all three labs, Friday's Without skill answer free of Midweek's pinning, and
the same window in both arms' tool calls. The Runtime image, the backend and the source bundle
change; the diagnostics Lambda package and the templates do not. Details: `docs/build-reference.md`, *Metric
window*.

## Controls hold still under the pointer, 9 November 2026

During the 9 November walks, buttons moved just before or after a click, so a second click
landed somewhere else. Measured in Chrome and by the browser suites: Lab 101's Next and Back moved between slides, the next
step's button jumped while the finished card above it folded, a wrong answer in Write skill or
Validation pushed the rows below it down (proofs 4, 5 and 7 were picked by mistake), and Choose
the fix's button moved 58 px when its feedback appeared. Each now holds still. Lab 101 keeps one
height. The next card opens after the finished card above it has settled. Feedback sits in room
held for its longest wording. Example cards keep the state the participant left them in, and a
trap scrolls into view only on a pick. The Worked example card gained the same gap above it as
every other card, at the maintainer's request. `scripts/stable-controls-acceptance.mjs` follows
each control frame by frame in `test:e2e:motion` and `test:e2e:walk`, and it failed on the
previous build at every place listed. All eight browser suites pass on `83251aca`.

A long run (Start incident, Run live comparison) used to stay open as a tall card while the
participant went on below it, and fold 350 px when it ended minutes later, moving the Next bar
and, in Evaluate, the grader's choices. At the maintainer's choice, such a card now folds to a
one-line live row the moment it is pressed, and that row becomes the finished row at the same
height. The new checks failed on `83251aca` (the bar after Start incident moved 348 px, the
grader choice 346 px) and pass now. The bar after Finish is not yet checked: the fake host moves
on before it shows.

Three side reviews of the live row changed it the same afternoon:

- The fold hid the timer as soon as Run or Start incident was pressed. The row now leads with
  it, against the usual time: "1:12 so far, usually about 3 min, step 2 of 5: …", "2:14 so far,
  usually 3 to 4 min, both runs are investigating, 0 of 2 answers graded".
- Start incident and Finish reveal a Predict first answer when they end, usually while the
  participant is on the next task (the old 1.6 s glimpse was too short to read anyway). The
  finished row now shows "Compare with your prediction" until it is opened, kept in this browser
  so leaving the task or reloading keeps it. It does not open by itself, which would move the bar
  below it. A first version lost the pointer when the participant came back from another task;
  `test:e2e:motion` failed on it there.
- A participant who opened the row to watch would still see the bar jump when the result arrived
  inside it. An open run row now never grows shorter and holds unseen room for its reveal until
  it is closed; `test:e2e:motion` opens both rows mid-run and holds the bar and the grader still.
  Those checks found four more movers before they passed: the row's title wrapped beside the long
  clock line (12 px taller while live); the line's full length widened the column, which scrolled
  16 px sideways and sprang back at the finish; Chrome anchored the scroll to content inside the
  held row and scrolled the column 67 px when the tracker gave way to the result; and Reset the
  run left when the incident was confirmed, lifting the Next bar 60 px, whether the row was open
  or not. The title now keeps its width and the line takes only the room left, the held box takes
  no scroll anchor and contains its first margin, and the Reset the run link now leaves when Start
  incident is pressed and returns only if the start fails (the title row's Reset stays).

## Secrets stay out of the SecretReader's log, 9 November 2026

The Workshop Studio content scan of build 0b87c333 found the Code Editor stack's `SecretReader`
Lambda passing its error text to `cfnresponse.send` as the physical resource ID, not the reason, so
a failed read showed only "See the details in CloudWatch Log Stream". Checking that call showed a
worse problem. AWS's `cfnresponse` prints every response body, `Data` included. Each deploy
therefore wrote the Code Editor token (also the origin-verify header and the API key), the
AgentEats password and the database password in plaintext to a log group that never expired and
outlived the stack. The development account held four such groups, all from stacks already
deleted, so no credential in them still opened anything.

The function now answers CloudFormation itself and logs nothing it reads. A failed read names its
error in the reason, an update or delete keeps the physical ID, and the log group belongs to the
stack, which deletes it at teardown. `experiments/scenarios/tests/test_secret_reader.py` runs
the inline code with stub boto3 and AWS's documented `cfnresponse`. All five of its tests fail on
the previous template. `docs/run-in-your-own-account.md` tells anyone who deployed earlier to delete
that log group. The four groups in the development account were deleted the same day.

The log was not the only place a stack reader could find the database password. It is also in the
Code Editor host's cfn-init metadata, which CloudFormation returns to stack readers. More to the
point, the `CodeEditorURL` output opens a shell whose role reads the database secret. Reading the
own-account stack therefore means access to the whole workshop. The own-account guide now says so
(*Who can reach the workshop*). The maintainer chose to change this after re:Invent in one piece,
recorded as an open item in `docs/build-reference.md`.

## One paste to sign in, 9 November 2026

Testers on the 9 November event (build f4215c3f) typed the words AgentEatsUsername and
AgentEatsPassword into the sign-in form and got "Incorrect username or password": the guide said
"Enter `AgentEatsUsername` in Username", the screenshot labelled the fields with those names, and
Event outputs described them only as Cognito's username and password. The theme did not cause
it; it changed presentation only, and correct values signed in on it the same day. Now the app
sends Cognito's `login_hint`, the username from the same secret the sign-in association sets the
password from (`AGENTEATS_SIGN_IN_USERNAME`, kept across bootstrap reruns), so managed login opens
with Username filled and the participant pastes only the password. Event outputs say to type the
value, not its name, and to paste the password from its copy icon. New passwords leave out the
look-alikes 0, O, 1, I and l for anyone reading one off a second screen. The guide's Getting
started, its screenshot labels and Troubleshooting were rewritten the same day (Studio 86a0667).

## The executor login and the reader endpoint are required, 9 November 2026

Bootstrap used to warn and carry on when `provision-executor-login.py` failed or when the reader
endpoint did not answer as a replica, so an event could come up with Friday and Sunday unusable
and the stack green. The maintainer decided to retry and then fail. Each step now retries a bounded
number of times (executor login 3 attempts, reader endpoint 6) and then signals FAILURE with a
reason that names it; the readiness record already treated both as failures, and the executor
record is written as `failed` before the stack fails. `experiments/scenarios/tests/
test_bootstrap_required_steps.py` runs both blocks under bash with stub commands. A real deploy has
not yet exercised the retry or the failure path.

## The Aurora cluster names its storage type, 9 November 2026

The database template set no `StorageType`, so the cluster took whatever AWS defaults to. It now
sets `aurora` (Aurora Standard), which is today's behaviour, so nothing about cost or behaviour
changes; a future default change cannot move the workshop to I/O-Optimized (`aurora-iopt1`).
The CloudFormation reference lists `aurora | aurora-iopt1` as the valid values, `aurora` as the
default, and the update as "No interruption". `experiments/scenarios/tests/
test_database_storage_type.py` pins it. A real deploy has not yet read the setting back with
`describe-db-clusters`.

## Transaction Search waits out a pending switch, 9 November 2026

The `Custom::TransactionSearch` handler called `UpdateTraceSegmentDestination` as soon as the
destination was not CloudWatch Logs. X-Ray refuses that while a switch is PENDING ("Updates are
not allowed while the current status is PENDING"), which a retry of the stack or a console toggle
just before it can cause. The handler now reads the destination until its status leaves PENDING,
bounded by the Lambda's remaining time, then switches only if it is not CloudWatch Logs, and still
waits for ACTIVE afterwards. `experiments/scenarios/tests/test_transaction_search_handler.py` runs
the template's inline source against a stub X-Ray that refuses updates while PENDING. No real
deploy has raced a pending switch yet. The same commit corrects the date in the entry below:
the unencrypted log groups were flagged in the 29 October health pass.

## Every AgentCore log group is encrypted, 9 November 2026

The 29 October health pass flagged two AgentCore log groups with no KMS key: the executor
Lambda's and the Transaction Search Lambda's. Both now use the stack's `LogsKey`, and its policy
admits CloudWatch Logs for exactly those two log group ARNs beside the two it already named.
`experiments/scenarios/tests/test_agentcore_log_encryption.py` fails when a log group in the
template has no key or an ARN the key policy does not admit. Adding a key to an existing log group
updates it in place; a real deploy has not yet shown that.

## Host setup survives a reboot, 9 November 2026

The own-account proof of source `126ed524` deployed in us-west-2 but rolled back in us-east-1:
the development account's own State Manager association (`AWS-RunPatchBaseline`, Install,
targeting every instance, run as each new instance comes online) patched the new Code Editor
host 27 seconds after it started and rebooted it 171 seconds in, 3 minutes into its 20-minute
setup. The bootstrap's trap read the killed build as a failure, and the stack rolled back after
45 minutes with only "Bootstrap failed near line 467". The us-west-2 host received the same
association but had nothing to install. Event accounts have no such association; company
accounts often run one, usually as a Quick Setup patch policy.

Setup now runs as the systemd unit `eval-skills-setup.service`, written and started by user
data, which runs again on every boot until the bootstrap writes its ready marker. Neither trap
signals while the host shuts down, the bootstrap's log is appended, and when setup spanned more
than one boot the ready signal says so. `deploy.py check` warns about patch associations that
run at launch, and a deploy whose host setup fails reads the host's console and names the reboot
and the association. `experiments/scenarios/tests/test_host_setup_resumes.py` runs both traps
and the ready signal under bash with stub commands; its six tests fail on the previous template.
The proof of this change deploys both Regions again, with a reboot forced into us-east-1's setup.

A host whose setup has finished also survives a reboot: the us-west-2 proof host, rebooted after
Midweek's Finish, was back on Systems Manager in 64 seconds with all five services active, and its
readiness record passed every check but one. That one, the coding coach, had failed since setup:
`scripts/install-coding-coach.sh` ran its Bedrock preflight with `AWS_REGION` defaulting to
us-east-1, and a us-west-2 host's role allows the inference profiles only in its own Region, so
every us-west-2 box, an event in the fallback Region included, read NOT READY. The bootstrap now
passes the stack's Region, the script reads it from the instance metadata otherwise and fails
rather than guess, and the coach's profile exports it. Run on that host with its Region, the
preflight answered.

## Participant pages, 8 November 2026

A read-only audit of what a participant reads on GitHub found pages that disagreed with the
workshop's plain names. The Sunday pages taught `superbowl` in every command, though
participants type `sunday`, and three live-run messages still printed `superbowl` (the worker
lifetime, the authorization limit and a psql pointer); all now use `sunday`. Lab READMEs and
participant docs say solution and starter skill where they said reference and scaffold, Without
skill where they said baseline, live run where they said lane, and result where they said
verdict. Midweek's README ends like Friday's and Sunday's, without the paragraph that called its
operating guide outside a 30-minute target, and `docs/workshop-exercises.md` names the real
Midweek operating guide. Run IDs, folders and file names keep `superbowl`.

## Fresh test event and Midweek's skill wording, 8 November 2026

The maintainer's fresh test event `51f6812f` (build `870e55cd`, source `b2539b38`) read
`READY FOR LAB 1`, 19 of 19, and was walked with real clicks. All three labs recovered: Midweek
2 of 7 checks without the skill and 6 of 7 with it, Finish 15 of 15; Friday 2 and 7 of 7, 14 of
14; Sunday 1 and 7 of 7, 20 of 20. The morning's fixes held: the Proxy tiles read 394 beside 394,
a stale tile shows its time, no lab flashed "Run stopped" after Finish, and Midweek's Finish
released the Proxy's connections (the writer went from 396 to 2).

Midweek's miss was Which cause (`classification`): Claude Opus 5 gave Pass and Claude Sonnet 5
gave Partial, citing the answer's "Idle database sessions prove no leak and authorize no
termination", which reads as ruling a leak out. The 7 November rubric fails exactly that. The
agent took the sentence from the Pre-flight section of the scaffold and the solution skill,
"Idle database sessions alone prove no leak and authorize no termination", and dropped "alone",
which flips its meaning; with "alone", both reviewers passed the same claim in the 7 November
calibration (`midweek-near-miss`, four reviews). Both skills now say "Idle database sessions
alone neither prove nor rule out a leak, and they never authorize termination", the rubric's
own rule, which keeps its meaning when shortened, and `lab.json` pins their new hashes. The
runbook already said idle sessions prove neither. Repeated Midweek comparisons on a test event
are still owed before the change counts as proven.

The same answer put the Proxy at 197 connections while the live tiles showed 394. RDS Proxy
publishes each metric once per node, and the agent's `extract_proxy_metric` averaged the two
nodes' samples; the tiles add them, as AWS documents for these counts, and the writer itself
held 396 connections, so 394 was right. A plain Sum over the proxy alone would not have been
right either: its `MaxDatabaseConnectionsAllowed` read 788, above the 400 that
`MaxConnectionsPercent` 80 allows of the writer's 500, because it also counts another target.
The tool now reads the writer target (`TargetGroup` `default`, `TargetRole` `READWRITE`) with
the statistic AWS documents for each metric (Sum for counts, Average for latencies), refuses a
period other than a minute for a current count, and leaves out a count's newest minutes whose
node samples are still arriving, as the tiles do. The Proxy tiles read the same writer-target
series, and a test holds the two queries and the minute rule equal. The next event should
show the agent and the tiles on one number, with the allowance near 394.

## Editor launcher on a brand-new account, 8 November 2026

A fresh Mosaic event account failed its editor stack: the launcher's first instance ended with
`Client.InvalidKMSKey.InvalidState` because the account had never made an encrypted volume and
EBS created its `aws/ebs` key in the same second. DAT432's launch template encrypts the same way,
so its stacks were exposed too; recycled accounts already have the key, which is why earlier
events passed. The launcher now treats that end like a capacity shortage, moving to the next
option after 15 seconds, and fails naming the key after three such ends. The change came from the
Mosaic session, which copies this canonical launcher byte for byte.

## End-to-end walk and its fixes, 8 November 2026

The maintainer's test event `c78d902f` (build `fbe00bcd`, Aurora 18.6) was walked with real clicks,
no fast track and no solution buttons. All three labs recovered: Midweek 2 of 7 checks without
the skill and 7 of 7 with it, Finish 15 of 15; Friday 2 and 7 of 7, 14 of 14, with Policy refusing
the terminate; Sunday 1 and 7 of 7, 20 of 20. Every recovery check ran in the sandbox on the
event's Amazon Linux host. The walk's findings were fixed:

- Live signals. The Proxy tiles read a half-delivered minute (197 beside 394 pinned); they now
  read each minute's sample count and leave a minute that is still arriving unknown. Each tile
  says when its headline was taken once it is three minutes old, the page reads the tiles every
  30 seconds, and Sunday's write-ahead log tile no longer promises growth it cannot show (64 MB
  steps on Aurora 18.6).
- Finish no longer reads as a stopped run between stopping the services and writing the receipt,
  which had unchecked Customer impact, put the pre-incident sentence over the tiles and left
  Start traffic open mid-Finish.
- Midweek's stop releases the 394 idle connections RDS Proxy kept on the writer (500 allowed)
  through Friday and Sunday, and only those. On the event the release freed 394 and a new Midweek
  run then started healthy through the Proxy.
- The Incident Lab stops interrupting. The grader, recovery-check and rubric tours and Key
  takeaways open only from their own buttons (the grader tour had swallowed the first pick in all
  three labs); a tour card sits beside what it explains; the prediction note and choice pills no
  longer move the button under the pointer. Each thing shows once: the running comparison on
  Evaluate, the seven checks in its result, and grader.py's next step (Add to grader.py is gone;
  Save or Check my grader saves it). Observability's trigger is an outlined button, so a task's
  Next is its one filled action; the console links inside stay orange pills, as the maintainer
  asked on 28 October. Next to Operate stays unfilled while the comparison holds the repairs.
- Copy. Once a Write skill step is right, its card shows the line Add this step writes, in the
  runbook's words, so nothing changes on Add (the plain questions stay); hints say test
  order, not tagged; the live run is named by its start time and the receipt's finish time is
  fixed-format; Sunday's consumer reads "moving again", not ADVANCED; Submit's hidden cases are
  "new cases"; Written and right proof picks are no longer green; the guess clue waits behind
  Show a clue.
- Open, for the maintainer: the agent's metric tools read 24 hours back, so later labs' Without
  skill answers cited Midweek's pinning (`docs/build-reference.md`, Open items).

## AgentEats sign-in theme, 8 November 2026

The hosted Cognito sign-in wore Cognito's default blue look. It now wears AgentEats' dark theme:
a black page, a dark card with the AgentEats logo, orange buttons, links and focus ring, and the
app's favicon. The template carries only the values that differ from Cognito's defaults; each
colour is the app's own dark token (`test_sign_in_branding.py`). It was applied first to the
8 November test event's pool, where Cognito merged it into the full document and rendered it.

## Event readiness on the 8 November test event

The first fresh event from build `fbe00bcd` (source `dadb1fbd`) recorded every check `ok` except
sign-in, which read "not configured" although `/login` sent the browser to Cognito. The app answers
with a lower-case `location` header and the record looked it up as `Location`. The check now reads
header names in lower case; run on that event's box, it read `READY FOR LAB 1` with all 19 checks,
including Aurora 18.6, wal2json and the bootstrap's gates (the sandbox probe among them).

## Aurora PostgreSQL 18.6, 8 November 2026

The event engine moves from Aurora PostgreSQL 18.4 to 18.6, the September 2026 minor that
answers its CVEs. Both supported Regions offer it in family `aurora-postgresql18`, so the
parameter group is unchanged. From 18.6 a server decodes only with the plugins in
`output_plugin_libraries`. A throwaway 18.6 cluster showed that Aurora lists wal2json there by
default, that wal2json decodes in format versions 1 and 2, and that the setting cannot be put in a
parameter group (`docs/evidence/aurora-186-wal2json-2026-11-08.json`). CI's PostgreSQL service
moves from the floating `postgres:18` tag to `postgres:18.6`. No lab, stack or event has run on
18.6. Every earlier live result is from 18.4, so the 12 November dry run is the first walk on
the new engine.

## Recovery-check sandbox on Amazon Linux, 8 November 2026

The sandbox probe ran on Amazon Linux 2023 packages for the first time: release
2023.12.20261012, with bubblewrap 0.12.0 and python3.13 3.13.15 from its repository, on an
Amazon Linux kernel (6.18.41, aarch64), as a non-root user through a virtualenv. All seven Linux
checks passed. That was a Finch container with `/proc` unmasked, not an EC2 host started from
the event AMI, so the event box is still unproven. With `/proc` masked, as containers have it by
default, bubblewrap cannot mount procfs and the probe failed. It used to name only the failing
check. It now also prints bubblewrap's own message and the fixed word
`PythonSandboxUnavailable`, and the editor template's failure reason reports that word, so a
stack that fails on the sandbox says so. The published build `aa7cadf2` (source `7b2719e1`)
has the probe without these messages; they reach events with the next Studio build.

## Guide audit and participant feedback, 7 November 2026

The linked Midweek implementation note now distinguishes the 450-client pool, the nominal
400-backend ceiling and the observed Proxy allowance. It makes no guarantee of 100 free direct
connections and points to the source-owned infrastructure template.

The companion Studio guides now use AgentEats as the single main working surface. The six
tasks have short numbered actions with their expected evidence. The terminal is an optional
fallback sharing the same files and run, and it cannot run the live comparison. The five
animated diagrams and coach GIF retain their visuals, with explanations of what to watch,
the operating decision and the limits of the illustrated evidence.

Friday's app now explains **From blocker to owner** in How it breaks. It distinguishes the
client-supplied `application_name` from the registry binding on PID and backend start time.
This explanation does not claim a current authorization. Sunday's guide requires separate
delivery and cleanup evidence and asks participants to reject either one-sided repair.

Two participant reports informed the review. One reports 94 minutes with section times that
sum to 94. The other reports 380 elapsed minutes and 300 minutes of breaks, but section times
sum to 157 rather than 80. Preserve the discrepancy. Neither report identifies the exact
source/build or establishes timing for this revised Python-authoring path. The first report
omits Sunday's lesson, and the second names only delivery, which motivates the clearer
compound-incident explanation without asserting that either participant missed a repair.

The Studio `GUIDE_AUDIT.md` records page coverage, source traces and verification. Local
command rehearsal used an isolated workspace without AWS or database calls. A fresh event,
updated screenshots and a timed unfamiliar-participant run remain separate acceptance work.

## Audit corrections, 7 November 2026

Friday now reconciles the same provider receipt across the obligation, Aurora completion and
owner checkpoint, with missing and wrong-receipt regressions. Midweek's skill preserves
uncertainty about application leaks and pool sizing when only database idle state is available.
Current advice rubrics are separate from the archived study rubrics; reviewer calibration uses
the existing live grading code and retains errors, disputes and negative examples.
The metrics pages reproduce those frozen rubrics verbatim, including their raw grade codes;
the surrounding explanation uses the participant-facing labels.

Authored Python uses one fail-closed OS sandbox in practice, Submit, Finish, focused grading and
the exported kit. Bootstrap and CI test the boundary before participant work. The Prove recovery
editor is now the default; supplied conditions remain explicitly assisted help. The timed
rehearsal protocol uses the current 4-hour worker lifetime and separates optional activities.
Caching acceptance keeps passing baselines, ties and regressions. Human timing is still owed;
no machine run closes that requirement. See `docs/build-reference.md` for precise evidence and
remaining live acceptance.

The [correction record](docs/evidence/audit-corrections-2026-11-07.md) retains both Bedrock
calibration batches, including disputes and malformed reviews. Browser CI now runs directly on
the disposable Ubuntu runner so it can test the same Python isolation without broad Docker
capabilities. Studio upload checks prove S3 bytes only; release completion also requires static
URL synchronization and verification of the successful build selected for events.

## Prompt caching and the token line, 6 November 2026

The AgentEats Agent now caches its prompt on both runs of a comparison
(`CacheConfig(strategy="auto")` in `agents/agentcore-runtime/app.py`), because input was 96% of
an investigation's tokens. Evaluate shows each finished comparison's token use under the results
table: each run's input and output, the reviewers' tokens and the agent's cache reads and writes. The point
is the lesson the 6 October numbers taught: a skill changes the advice, not necessarily the cost.
Each lab's Evaluate step has an optional deep dive on how the comparison runs (one model, nine
tools, 660 seconds, two reviewers) and what the line means. The 12 November dry run decides
whether caching stays. Require observed cache reuse, both runs inside the limit and no new
errors. Review every changed criterion and its evidence for correctness. Retain every pair,
including a 7 of 7 Without skill result, a tie, a regression or an incomplete run. Neither a
weak baseline nor a particular score difference is an acceptance condition. Evaluate's
screenshots need retaking there.

## What a run costs, 6 November 2026

Re:Invent 2025 attendees found an agent on a database "very expensive" and asked about cost. The
own-account page (`docs/run-in-your-own-account.md`, *What one run costs*) now gives list prices
in us-east-1: about $0.86 an hour while the stack exists, and about $17.90 of model calls for one
comparison per lab, measured on a deployed stack on 6 October
(`docs/evidence/model-usage-2026-10-06.md`). A three-hour run is about $20.50, mostly model calls.
It names the levers the stack has: teardown, one pair per comparison and global inference. It
names the agent's prompt caching, turned on the same day and not yet measured on an event. *Aurora Standard or Aurora I/O-Optimized*
says the cluster runs on Aurora Standard and sets out the trade-off: AWS's rule is I/O-Optimized at
25% or more of Aurora spend, and for these instances that is about 830,000 I/O requests an hour
(about 23% of Aurora cost), not yet measured. An event account costs participants nothing, so the
Workshop Studio guide only links the page.

## CI runners pinned to Ubuntu 24.04, 6 November 2026

GitHub moved `ubuntu-latest` from Ubuntu 24.04 to 26.04 between 3 and 6 November. Every browser
job then failed before its tests: the jobs run in Playwright's Ubuntu 24.04 image, the 26.04
host's Python could not load `ssl` there, and pip could not reach PyPI. Every job now names
`ubuntu-24.04`, the image of the last green run on 3 November, and `test_ci_runners.py` fails on
`ubuntu-latest` or on a container job whose host release differs from its container's. Moving to
26.04 is a separate, deliberate upgrade, together with a matching Playwright image.

## Event readiness record, 6 November 2026

Each box now records whether it is ready for the day, so a facilitator can check every account
before the room opens. The box records itself after sign-in, and records the reason when setup or
sign-in fails. Nothing is shown to participants. From a laptop, put each account's Ops credential
block (facilitator console, Teams > Access AWS account (Ops role) > copy) in its own file under
`.local/readiness-accounts/`, add an `AWS_DEFAULT_REGION` line, `chmod 600` each file, and run:

```bash
uv run scripts/event_readiness.py --accounts .local/readiness-accounts
```

It prints one row per account: ✅ `READY FOR LAB 1`; ❌ and the first failing check, or ❌ setup
failed with CloudFormation's reason when a failed stack left no record (a rollback deletes the
record with its log group); or ⚠️ for a record older than 24 hours, an account with no record and
no failed stack, or credentials that could not be read. It exits 0 only when every row is ✅. Before doors open, add
`--live` to run the checks again on each box through SSM. The checks open database sessions that
a lab's agent could see, so a box with a lab in progress is left alone and its row reads ⚠️ lab
in progress, not rechecked; during the session, run it without `--live`. Delete the credential
files after use. `docs/build-reference.md` (*Workshop Studio stacks*) lists the checks; its open items list
what the 12 November dry run must prove.

The RDS Proxy check reads the Proxy's status and the health of each instance target, not its
CloudWatch metrics. AWS says some Proxy metrics may not appear until the Proxy's first
connection, and a box records itself before anyone starts Midweek's traffic, so a metrics check
could have turned every fresh account red. A separate check must read the writer's
`CPUUtilization`, which Aurora publishes every minute, so CloudWatch is still proven readable.

## Agent instructions, 3 November 2026

`AGENTS.md` had grown to 178 KB by collecting every feature description. Claude Code loaded all of
it into every session, and Codex, which reads 32 KiB of `AGENTS.md` text by default, never saw the
scenarios, validation or open items. It now holds only rules, layout, commands and which document
owns which fact (18 KB). Its reference sections moved word for word to `docs/build-reference.md`:
the live-run rules, the shared eval loop, the participant journey, the three scenarios, the
platform, the Studio stacks, the current state and the open items. `reference.test.ts` reads the
journey, CLI and scenario sections there. `CLAUDE.md` only imports `AGENTS.md`;
`test_agent_instructions.py` holds `AGENTS.md` to 24 KiB (32 KiB with `agenteats-app/AGENTS.md`),
checks every path the instruction files name, and fails when a tracked instruction file points at
a file Git ignores. Personal instructions go in `.claude/CLAUDE.md`, which Git ignores.

## Runtime platform pinned to V1, 3 November 2026

AgentCore Runtime V2 becomes the default for new runtimes on 12 November 2026, so every event
built after that date would have run the agent on a platform no DAT432 run has used. The three
Runtime templates now set `PlatformVersion: V1`, `test_runtime_platform_version.py` fails on a
Runtime without it, and CI lints with cfn-lint 1.59.0, since releases before 1.58.0 reject the
property. V2 waits for a comparison pair on a fresh event (see the build reference's open items).
Under the same version rules (stable releases only, pinned exactly), the coding coach installs
Claude Code 2.1.311, the release on its stable channel that day, instead of npm's latest tag, and
is ready only when that exact release answers; `test_coding_coach.py` fails on any other. Two
guards hold the rest: `agenteats-app/scripts/stable-versions.test.mjs` fails on any npm
pre-release that no stable parent pins, except the one named exception, Nitro `3.0.260610-beta`
(Nitro 3 has no usable stable release; every test event ran it), and `test_stable_versions.py`
allows only OpenTelemetry's contrib packages, at the exact pair of each lock's stable API.

## Public readiness, 3 November 2026

A review before the repository goes public removed the last internal tool names, an internal
document link, the upstream study's internal package name and four digits of the development
account (each recorded in `docs/public-identity-audit.md`), fixed 22 broken links, and gave
readers outside an event a way in: `README.md` now states the Regions, that the stack bills by the
hour until teardown, and the teardown command, and `START_HERE.md` and each lab's README point to
the own-account path and the participant exercises. `THIRD-PARTY-LICENSES.md` no longer lists
`@protomaps/basemaps` as a declared dependency, and `.gitignore` covers every `.env.*`, SSH keys,
`.pgpass`, infrastructure state and browser-test output.

The maintainer then chose to drop the twelve implementation plans under `docs/superpowers/plans/`
and the September release-readiness record from the tree; the seven design specs stay, and
the removed files are not kept in this repository. `THIRD-PARTY-LICENSES.md` now lists the Python
packages that are not permissively licensed (`pglast` under GPL-3.0-or-later, `psycopg` under
LGPL-3.0, `certifi` under MPL-2.0), and the install mockups show the AgentEats icon where they
showed an unrelated game icon. It also reproduces the full MapLibre GL JS and SIL Open Font
License texts with the Noto copyright line, and names the owners of the Claude and Amazon Aurora
marks that Lab 101 shows.

## Walk decisions, 1 November 2026

A newcomer walk of the three labs on 31 October left seven findings that touched the maintainer's
designs. The maintainer settled them on 1 November; each is in the app, with its tests.

- **Evaluate asks one question.** The diagnosis is the only question before Run live comparison;
  the "Which of the seven checks will your skill improve?" prediction is gone. The symptom
  prediction and Choose the fix stay.
- **Worked examples fold once begun.** Each exercise's worked example is open until the
  participant saves the exercise's first TODO with its right condition, then folds to its row, so
  Prove recovery's first TODO is no longer below the fold on later visits.
- **Tours wait for a touch.** grader.py's and the recovery check's introduction tours open on the
  first click or focus inside their exercise, never by themselves over the comparison's Trace.
  The press that opens a tour chooses nothing, so the tour still comes before the exercise.
- **The freeze wait is visible.** Freeze my rubric pressed before the capture shows how long it
  has waited and links to 1 Customer impact, where the capture runs.
- **Return opens on the answer.** The Answer card arrives open on the first visit to Return after
  each run's receipt, and folded on later visits.
- **Advanced tracks come after the core.** Friday's ETA track and Sunday's stopped-kitchen track
  show only once the lab has recovered once, from any run; a new run after Reset keeps them, and
  the browser remembers it in case the recovery falls out of the journal's newest records.
- **Midweek's check 2 is Which cause.** Its rubric sentence is about telling connection-path
  causes apart, not ownership; Friday and Sunday keep Who owns it.

A second walk the same night covered what the first had not reached (Friday's and Sunday's Prove
recovery and Return to customer, Sunday's Evaluate). Fixed from it:

- **Freeze my rubric keeps its form across tasks.** Its line and review tick lived only in the
  card, which unmounts while another task is open, so a participant who looked at Evaluate and
  came back found the tick cleared, the line back at the saved TODO and Freeze disabled. The
  unsaved form is now kept in the browser against the saved file's version.
- **The capture no longer depends on Customer impact being open.** A participant who went on to
  Write skill while Start incident verified the incident, as the guide says, could leave the order
  tried again unread: its command answered as already finished, Customer impact stopped reading,
  and the capture never ran, so an early Freeze my rubric waited and Run live comparison said
  "Freeze your rubric in 2 Write skill first." until they opened Customer impact. Customer impact
  now reads the run once more after each command it sends, whichever task is open, until that
  read lands. Found on the fake host, whose commands answer at once; a real host's first answer
  is usually "running", which is likely why no event showed it.

- From 1024 px the storefront's order note takes the bottom corner with no action under it: over
  the panel in Customer impact, Operate and Return (it had covered Operate's Next), over the steps
  where the panel is an editor with Save at its foot.
- Run live comparison's card gives each lab's usual run time, the same as the status line, and
  about a minute for the reviews, instead of an unmeasured "About 10 minutes". Friday's guide says
  Start incident takes two to four minutes, as the app does.
- Finish's note says "Submit first" (it said "again" to a participant who never submitted) and
  that a press without a passing Submit refuses and changes nothing; its confirmation says the
  services stop, not drain.
- Grade the answers labels its grades in words ("Not confirmed: I could not tell"), More about
  this run names the frozen criterion by its check title, and Record my decision says why it has
  no "use it" choice.
- Check my recovery check and Submit keep their result sentence on the folded row, and the
  learning loop's capture, freeze, grade, reserved case, decision and kit say what they did
  instead of the file they saved, which stays under See the command.
- Sunday's horizon condition no longer reads "0 as old or older", and its slot card calls the
  slot the delivery bookmark.

- A receipt check's detail now gives its evidence instead of repeating its label, in the app and
  in `finish`'s `PASS` lines (the maintainer's request): "Owner checkpoint committed: owner
  checkpoint committed after the authorized request: yes" is now "after the authorized request:
  yes; 1 of 1 obligations recorded complete; lock release observed: yes", a fresh read gives how
  long after the last drain and the recovery window it was taken, Sunday's slot names the
  preserved LSN, and a permit count is singular for one. Twelve details changed across the three
  lanes (`*_evidence.py`, and `lane.freeze_match` for every lab); the pinned receipts were
  rewritten; recorded evidence keeps the words it was recorded with.

## Second test event walk, 1 November 2026

The published build (`8351e4db`, source `d7ecd934`) was walked the same way on a second test
event (`a7c7ee03`, 72 hours) from 20:12 UTC, each lab on fresh files: Midweek, Friday and Sunday
RECOVERED 15 of 15, 14 of 14 and 20 of 20; comparisons 2 of 7 without the skill and 7 of 7 with
it in every lab, every review accepted; `submit` 9, 15 and 13 regression cases; Friday's
terminate refused by Cedar. The three changes of the first walk held on real AWS: grader.py gave
the panel back once Check my grader agreed, Run live comparison was never pressable while a
comparison ran, and the Trace read each run's calls from `aws/spans` under ADOT 0.22.0 with the
status line and the Did you know card above the scrolling lanes area. The intro path was taken as
a fresh participant with guides on: Lab 101's five pages and five stops, every task introduction
and its tour, the storefront's Start here ring. After Lab 101's tour is taken to its end, Customer
impact's introduction does not open (it is marked seen as the tour begins); after Start the lab
it opens at once. The tour's stops cover the same page, so nothing goes unsaid; the maintainer
decides whether the two paths should match.

One defect, found on Sunday's second and third runs and fixed in the source: a Freeze my rubric
pressed while Start incident ran never froze by itself. The queued freeze was sent the moment the
capture landed, while the capture command still held the lab's files, so the backend answered
409, the request was forgotten and nothing retried; the card asked for a freeze again and
Evaluate said "Freeze your rubric in 2 Write skill first". Every first run that day froze by
itself (166, 101 and 31 seconds after the press); the second runs met the capture's own lock
twice. Now every press queues and the queue clears only once the relay accepts a freeze: a refused
send is sent again after 3 seconds as a new request, up to 100 times, with the reason under the
wait line; any other refusal gives the press back at once with its reason; a lost answer is sent
again with the same request ID (`usePendingFreeze`, `freezeStep`, `isBusyRefusal`). The fake host
can refuse one action once (`refuseOnce`) and the walk suite freezes through a busy refusal and
stops on a lasting one. Not exercised on the event: Fast track, the ETA track's `contain` and `terminate-eta`,
the storefront's prepared order through the strip, a second participant, the Bedrock and NAT retry
paths; one scripted run per lab, machine timing only.

## Test event walk, 1 November 2026

A script walked all three labs through the Incident Lab's buttons on a Workshop Studio test event
built from Studio build `c961f79c` (source `3f932809`), signed in through Cognito, in a headless
Chromium at 1440x900, with the guided cards and no solution button: Midweek, Friday and Sunday
ended RECOVERED 15 of 15, 14 of 14 and 20 of 20, and the comparisons passed 4, 2 and 3 of 7 checks
without the skill and 7 of 7 with it (one pair each; about 5, 5 and 7.5 minutes). Each of the six
things the fake host alone had shown held on real AWS:

- The incident is captured while the participant is in Write skill: Freeze my rubric pressed
  early, with the wait line and its link to Customer impact, froze by itself 111, 156 and 76 s
  later, with Customer impact never opened (journal: one `loop capture`, one `loop freeze`, in that
  order, each once).
- The first press in grader.py's and the recovery check's exercise opened their tour and chose
  nothing; the next press picked, in every lab.
- Return to customer arrived open on the Answer card after each receipt and folded on the next
  visit.
- Friday's and Sunday's advanced tracks were absent before the receipt, present after it (in
  Customer impact and Operate) and still present in a new run started from the optional Start
  traffic row; after a receipt the Reset sheet's Reset the run is disabled, since nothing is live.
- The receipt's details read as evidence on real counts, in the app and in the host's receipt
  (for example "after the authorized request: yes; 1 of 1 obligations recorded complete; lock
  release observed: yes" and "108486 dead tuples pinned until the export's transaction ended; best
  VACUUM after it left 630 in 1 pass").
- Freeze my rubric's line and review tick survived a look at Evaluate and back, in every lab.

Changed from the walk:

- **grader.py gives the panel back.** The walk came back to Evaluate after the comparison and
  found What your skill changed behind grader.py, which the grader card had opened for its
  condition. A grader.py the card opened (`openedBy` in `use-py-editors.ts`) now returns the panel
  once Check my grader agrees, and when the comparison ends: the Trace while it runs, the result
  after it. A file with unsaved changes, or an editor the participant chose in the switch or with
  Edit grader.py yourself, stays. The walk suite checks the hand-back after Check my grader.

- **The Trace shows the investigation.** Each investigating run lists every call it has made,
  newest first and unfolded, in a lanes area that scrolls under the status line and the Did you
  know card, so the newest step and the fact stay in view together (the body followed its end
  before, which put the steps out of view); the earlier calls were folded under a count.
- **Run never offers a second comparison.** On Sunday the walk went Evaluate, Prove recovery,
  Evaluate while the comparison ran, with a second tab of the lab open, and Evaluate then showed
  Run live comparison as the step to take while the backend's comparison was running (no error;
  a reload adopted it). An instrumented repeat on a new Friday run, with the same second tab and
  task flips, kept the comparison, so the cause is open. A page holding no running comparison
  now looks at the lab's retained list every 5 seconds while the run could hold one and adopts
  the one it finds, wherever it was started (`RUNNING_LOOK_MS`); the click-through suite starts
  one on the host behind an idle page and sees it adopted.

## Plain names, 31 October 2026

The maintainer asked for names a newcomer understands at once. Every change below is in what
participants read; the agent's tools, the three skills, the rubrics and the recorded comparisons
are unchanged, so recorded results stay valid.

- **The agent's tools.** The Trace, its thinking line, Scorecards and `watch` show a plain label
  ("Run a read-only SQL query") beside each raw tool name (`workshop/labs/tool-labels.json`).
  The raw name stays, because participants search CloudWatch by it.
- **The seven checks.** Short shared titles lead (Diagnosis, Who owns it, Permission,
  Repair order, Proof, Restraint, Honesty; `workshop/labs/check-titles.json`; Midweek's check 2
  reads Which cause from 1 November), with the lab's rubric sentence, which the reviewers grade,
  as the second line. The metrics page leads with them too.
- **The receipt.** Each check leads with a plain label (`workshop/labs/receipt-checks.json`, per
  lab) beside its ID, and `finish` prints `PASS <id> (<label>): <detail>`.
- **Midweek's services.** The menu app service and the checkout service, never service A or B;
  `--services` takes `menu`, `checkout` or `both`, and still parses `a`, `b` and `ab`.
- **The CLI.** `loop` says `answers --run without|with`, `check-grader`, `grade`, `reserved` and
  `keep-without-skill`, as the app's buttons do; `sunday` works wherever `superbowl` did, and the
  CLI's command hints print it. Old words still parse; `--help` lists only the new ones.
- **The host.** The AgentEats Agent's A2A service is the unit `eval-skills-agent` with
  `AGENTEATS_AGENT_*` settings, built from `deploy/agent-a2a/`; the old name has no alias, so a
  Studio build must carry the template.
- **From a newcomer walk of the three labs.** Evaluate's grader card says how `grader.py` differs
  from the recovery check; Check my grader, Check my recovery check and Submit read as sentences,
  with the file names under See the command; the proof helpers the choices use are glossed and
  Choose the fix's options read alike; Friday's and Sunday's Write skill say what an owner is;
  Sunday's third question names its condition; Midweek's `[evict_pool]` step says Recycle
  connections does it; task introductions count tasks; the rubric card says what a rubric is and
  puts its Read it beside the review box; the editors say "Saved in your lab files"; the
  comparison's sentence no longer opens with Yes or No; and card sources no longer cite design
  specs, `AGENTS.md` or the app's own source.

Local tests and fake-host browser runs only. Guide screenshots and deck slides that show these
screens are stale until retaken on a real event; the Studio repository's `NEXT_BUILD.md` lists
them and the choice of event.

## Pinned sessions after the repair, 30 October 2026

On a finished Midweek run the Live signals tile Pinned sessions kept reading 394 with a flat
line, after a receipt of 15 of 15. The event's CloudWatch explained it: RDS Proxy publishes
`DatabaseConnectionsCurrentlySessionPinned` only while a session is pinned (22 datapoints in 300
minutes, never a zero), so once the repair unpinned everything the metric went silent, and the
tile shows the last point in its 15-minute window. The backend (`workspace_signals.py`) now treats
a minute of the run with no datapoint as zero for that one metric (`absent_means_zero`), except
the newest four minutes, which stay unknown while CloudWatch may still deliver them
(`SILENT_SLOTS`), so the tile falls to 0 a few minutes after the repair and never dips during the
incident on delivery lag alone. The other tiles' metrics across the three labs (Proxy and writer
connections, CPU, slot lag, WAL) publish every minute on the same event, so they need no such
rule; the WAL metric's -1 values appear only before the slot exists and were already no point.
Unit tests cover the rule; no event has shown it.
Superseded: the zero-fill rule (`absent_means_zero`, `SILENT_SLOTS`) is no longer in
`workspace_signals.py` (removed in `9714df11`); missing minutes are gaps and the tile shows the last
measured value.

## Console sign-in gate, 30 October 2026

A tester on a test event opened a CloudWatch link from Observability before signing in to the AWS
console and landed on the console's sign-in page, although the popover had led with the sign-in
sentence since 28 October. The sentence is now a notice that gates the links
(`components/ops/console-links.tsx`, `lib/workshop/console-links.ts`): "Sign in to the AWS console
first." with the Event Dashboard step, an outlined **Open the Event Dashboard** button, and the
checkbox **I have signed in to the AWS console**, kept in this browser; until it is ticked the three
pills are inert with no href, so a click cannot reach a sign-in page. The same tick governs every
other console link in the app, each run's trace in Scorecards and the answers and Friday's log
group under Evaluate's Go deeper, which are the one shared `ConsoleLink` (`console-link.tsx`); a
gated link pressed outside the popover opens the compact step under itself. With the notice the
popover grew past the column's bottom edge on a laptop screen, so it now opens below or above its
button, wherever the room is, capped at that room and scrolling inside; the clickthrough suite
checks it fits at 1440x900 and 1280x600 in How it breaks, Live signals and What your skill
changed. The Studio guide's Getting
started page gains a line about the tick with the next repin, and the deck's Observability capture
(slide 19) is retaken after this ships, from the local app against the fake host, which draws the
same popover. Unit tests and the clickthrough suite cover the gate; no event has shown it.

## Fresh-browser fixes, 30 October 2026

An agent walked all three labs through the app's buttons on a test event (source `573a2384`),
answering the guided writing cards with a wrong pick first, with a fresh browser for every step.
Every lab ended RECOVERED and every card behaved, and two gaps showed that only a second browser,
or one whose storage was cleared, meets: the stepper's Write skill never ticked, because its lint
evidence lived only in the browser that loaded the skill; and Evaluate said "No live comparison
yet" over a finished comparison, because the page opened only a running one or the ID the browser
had saved. Both are fixed in the app: on arrival every browser takes the saved `SKILL.md` as the
loaded skill, with the lint the read returned, whatever it kept (`arrivalSkill`,
`use-loaded-skill.ts`), and the comparison opener falls back to the newest finished comparison
of the run the lab folder points at (`comparisonToOpen`, `retained-comparisons.ts`; the backend's
list now says `lane_run_id` and `current_run` for each item, keyed on the folder's
`live/current.txt`, which a stopped or expired run keeps and Start over archives, so a finished
lab still shows its result in a second browser while a lab started over, or a newer run in the
same folder, brings no old result back by itself); a stopped or interrupted one is left to Reopen.
Unit tests cover both; the browser suites ran against the built app; no event has run them yet.
Two observations from the same walk are still open: "Add this step" took about 30 seconds to
accept the click on Friday's and Sunday's single-step cards under Playwright (24 ms on Midweek),
and Finish and reconcile runs 85 seconds on Midweek with no usual-time line, so a participant may
press it again (the host refuses the second press).

## Health pass, 29 October 2026

A review of both repositories against their own rules, with every check CI runs and four
read-only reviews (backend, app, infrastructure, docs). What changed, each in its own commit:

- `seroval`, TanStack Start's hydration serializer, moves from 1.6.9 to 1.7.5 in the app's
  lockfile: two script-injection advisories (GHSA-9wx9-5pv9-3349, GHSA-f86p-h4j2-7qgj) were
  below `audit:prod`'s high-severity floor, so CI never flagged them.
- A judge reply whose grade is not a string (a list, as the October malformed replies were) is
  retained as `InvalidReview` and retried once, like any other rejected review; it had raised
  `TypeError` past `retained_review` and ended as a bare `ERROR` with no retry
  (`judging.py`, with a test).
- The app says **Finish and reconcile** wherever it named the step as "finish": How it breaks'
  not-proven lines, the Finish card's two notes, the receipt-import note, the Do next bar and
  Operate's introduction. `AGENTS.md` quotes the changed note.
- `lib/workshop/curriculum.ts`, 1,602 lines of the retired replay curriculum kept alive by one
  constant, is gone; `agent-name.ts` holds `AGENT_NAME`, `AGENT_ROLE` and `AGENT_LABEL`. Its three
  tests of the dead data went with it; `product.test.ts`, `skill-versions.test.ts` and
  `scenario.test.ts` keep their product rules. Seven unreferenced exports and `card-slots.tsx`
  (one dead component) are removed.
- Docs corrected against the code: both Regions in `AGENTS.md`'s plumbing section (zones, WAF,
  `cfn-lint`, the Studio gate list with `cfn-guard`); the skills have seven sections, not four
  (`scenarios.json`, re-rendered); the Diagnostics target serves ten tools of which the model
  calls nine; Midweek's lab README lists the current six tasks instead of the retired notebook
  panels; the Friday and Sunday runbooks say "live run", not "lane" (their `lab.json` hashes
  re-pinned).

Flagged, not changed (the maintainer's call): Midweek's and Friday's `finish` stop the services
before judging and exit without a receipt when a worker outlives its 40 s drain, unlike Sunday's;
`lane._run_evaluator` duplicates `authored.run_authored`; bootstrap warns rather than fails when
the executor login cannot be provisioned; the title-row buttons are 36 px tall against
`DESIGN.md`'s 44; two AgentCore log groups have no KMS key.

## Run AgentEats in your own account

Run AgentEats in your own account: [docs/run-in-your-own-account.md](docs/run-in-your-own-account.md) has the steps, the measured build time and the teardown. It is self-service: facilitators do not support it, and Studio events never use it.

Open until the repository is public (the maintainer's note of 30 October 2026, so it is not
forgotten closer to the event): the page's clone step and `deploy.py check`'s remote-readability
warning were proven only against a local mirror, because GitHub answered the pinned link with 404
while the repository was private, and the Rubric scan in Workshop Studio flags that link as broken
on every build for the same reason. Once the repository is public: run `deploy.py check` from a
fresh clone of the GitHub URL at a revision that passes the page's template check (never the tag
`own-account-2026-10-30`, whose Code Editor template logs secrets; see *The own-account route
leaves the October tag, 19 November 2026*), add that to the page, open the pinned link signed
out, and confirm the Rubric scan of the next Studio build no longer shows the finding. Do not
change the link to make the finding go away. A new tested tag needs a full deploy, readiness and
teardown of a revision with the fix, recorded like the October proofs.

## Shared eval loop, 6 October 2026

The [skill-evaluation playbook](docs/skill-evaluation-playbook.md) covers all three labs.
Participants capture observations, review the expected behavior prefilled from the runbook,
write one rubric criterion, freeze them, run a fresh AgentCore comparison using that rubric, and
calibrate a focused grader while the agent runs; the grader judges business records, not answers,
so it is not part of the freeze. Midweek teaches exact evidence; Friday adds permission; Sunday
adds repair order. The two model reviewers
receive the rubric; neither agent arm does. Human assessments retain exact supporting quotes and
disagreements beside the model grades. Changed packages invalidate old reviews; a changed skill
needs a new agent run.

A reserved compound business-evidence check is source-visible, not private held-out agent
acceptance. The skill release decision remains NOT_QUALIFIED (not approved for use) pending expert calibration, varied
private agent cases and measured repeated trials. The agent recommends and the participant
operates; the existing full recovery check and independent receipt remain authoritative.
All six operating stages stay available in every lab. No learning record changes the map.

The 35/20/35 lab allocations remain planning targets; the combined path still needs a timed
human rehearsal. Local tests are not deployed Aurora proof. `test:e2e:clickthrough` drives Midweek
from Start traffic to **Export and download Midweek kit** against `scripts/fake-lab-relay.mjs`, an in-memory
host in the backend's shapes for each of the three labs, then finishes each lab on one shared
host in turn and checks that **Your week so far** fills on the hub and in Return to customer; it
is browser acceptance, not a live run. `test:e2e:walk` walks Midweek, Friday and Sunday from Start traffic to Finish against the
same host, doing whichever step each task offers, and fails at any task that shows no current
step and no way on; with `AGENTEATS_GUIDE_SHOTS` set it also saves the screens the Studio
guides show, which `npm run shots:compare` holds against an earlier set pixel by pixel (in
Chromium, so no image library). `npm run dev:lab` serves all three labs locally against it, with
comparisons that finish after 45 seconds and the report the workshop's own `submit` writes over
each lab's solution. The Incident Lab shows
one step at a time: a finished step stays open to be read (about 0.6 seconds, or 1.6 when it
reveals a Predict first answer or a fix's outcome), then its tile eases down to a one-line row on
an ease-out curve while the next step unfolds, and every other change of a step's height eases
too. A change of height starts easing in the frame that saw it (`use-smooth-height.ts` sets the
ease's start time), so a busy page never holds a tile at its old height and then leaps. Its
controls and loaded results stay mounted as it folds or reopens.
A step done in Code Editor shows the check that finishes it beside
it, every required step of a task is offered even once the task counts as done (the freeze after
the skill checks out), and the next task arrives below the last step. `test:e2e:motion` checks
Midweek's Customer impact and Write skill against the same fake relay with animations on: no
painted frame snaps or blinks, no ease waits two frames to start, and every press reaches the
host. Two reads of one paint count as one frame even when the page's animation clock moved a
fraction of a millisecond between them, so a step's first frame of easing is never judged as a
snap; that miscount, with eases that waited, made the suite fail on CI's first attempt. Earlier recorded Midweek results
and their DISPUTED answer remain in the [historical review](docs/reviews/2026-10-05-midweek-result.md).

The [10 October source review](docs/reviews/2026-10-10-source-review.md) records the fixes and
local evidence. A supported rubric freeze that cannot be read keeps Write skill incomplete;
an incident stopped during comparison gives a plain-language refusal. Cognito's 15-second
deadline includes response bodies, with a 1 MiB cap, so sign-in can recover from a stalled read.
The agent's read-only SQL boundary checks the parsed PostgreSQL tree: statement types,
including when a statement starts with comments, and any write beneath a read. Maintenance and session changes remain participant actions.
The diagnostics Lambda must be replaced with the rebuilt ZIP to deploy that boundary fix.

The take-home deliverable is `loop <lab> export`: an immutable ZIP of the participant's
skill, standalone Python evaluation harness, business and agent cases, frozen rubric,
learning evidence and [reusable testing playbook](docs/testing-kit-playbook.md). Exactly what
it holds is one list, `KIT_CONTENTS` in `workshop/exercises/eval_export.py`: the participant's
eight files as saved, the files the workshop always builds and the evidence once its step
happened (the freeze, the graded comparison, the journal, the live receipt). The export refuses any file
the list does not name, and the kit README's What's in this kit table is held to it.
It exports at any point in the lab; its `manifest.json` lists the stages completed and those still
missing.
Friday and Sunday offer **Fast track** in the lab's title row
(`docs/superpowers/specs/2026-10-15-fast-track-design.md`), for a participant who has done
Midweek and is short on time. One press: Fast track runs the lab up to one live run of the
agent with the solution skill, not graded, shown in the Trace, then goes on by itself with Submit and
the repairs through Finish and reconcile. A failed setup step is run again by itself, twice at most
(after stopping a run it started), with one line on the card until that step is done; policy
refusals and repairs are never run again by themselves. No task introduction opens while it runs. The runner (`fast-track.ts`, `use-fast-track.ts`,
`use-fast-track-runner.ts`) derives each step from the records its card reads or from the step's
own command, so a step done by hand is skipped, a reload resumes and nothing is sent twice. The
backend runs the agent once (`mode: "fast_track"` on the comparison route, skill arm only, no
reviewer) and lists those runs apart (`GET /agenteats/agent/fast-track/lab/<lab>`), so nothing
counts one as a comparison. It replaces only `SKILL.md` and `evaluator.py` (`solution-skill`,
`solution-evaluator`, each saving the file first) and leaves the rubric and `grader.py` alone.
Return to customer, Your week so far and the kit's `fast_tracked` mark the lab. On the 16 October
2026 event Friday took 7 min 18 s and Sunday 6 min 54 s from no run, so the sheet and guide say
about 10 minutes for each, with room for a slower agent run. `test:e2e:fasttrack` drives both to
the receipt against the fake host, with a reload while the agent investigates.
Wherever a participant waits, a **progress tracker** shows each step's time: how long a finished
step took, how long the running one has run against its usual time or the lab's limit, with a
bar that never counts down, and a step's usual time before it starts. It covers fast track's
steps (with a line of about how long is left, as a range), Start incident's stages, the live
comparison's two runs and Operate's repair order, where Sunday's consumer repair also counts the
orders still without a kitchen ticket and how soon the kitchen catches up. The agent's run is
measured against the range the status line gives, never one run's time.
The Reference page describes every step as the app's buttons do it, with the operating and
learning commands folded as terminal equivalents in every lab. Participants
keep the captured incident active through comparison; after a pause they capture a fresh run.
The Skills catalog opens Write skill in every lab; report instructions use `submit`, and
the return page describes recovery from the current run and receipt. Select Finish
while that recovered receipt is current, then stop the run.
It runs outside the workshop checkout with Python 3.11 or later. The business checks
need no AWS access; agent comparisons use explicit adapters for the participant's own
agent and reviewers. Failed attempts and disputes remain visible; the export grants
no production qualification or authority to repair a database.

The [6 October development acceptance](docs/evidence/shared-eval-aurora-2026-10-06.json)
completed all three frozen-rubric comparisons and recovered the same runs with 15/15, 14/14
and 20/20 checks. All three kits passed outside the checkout and downloaded with verified
hashes. Friday ETA and Sunday stopped-kitchen also recovered on Aurora. Inputs were maintainer
reference candidates and provisional labels; no participant authorship or human timing is claimed.

## What we are building

AgentEats promises more than a database write: the order must commit, the
restaurant's payment must be protected, and the kitchen must receive its ticket.
One food-delivery week tests all three promises.

The AgentEats Agent is the workshop role: investigate, explain, propose and
verify within explicit authority. Participants act as the operations team. They place a
healthy order, investigate three customer symptoms, compare actual model recommendations
against their own live incident, write small recovery checks and operate the repair. A
correct diagnosis still needs an authorized operating procedure. A successful command
still needs independent business proof.

Use the actual storefront, food photography and fictional customer scenes in the
app. These scenes illustrate the incident; they are not footage of a live outage
or evidence that a participant repaired one. The map keeps the selected customer
and never turns green because a model score or imported practice report improved.

## One participant loop, three incidents

The concrete takeaway is: **I can turn an incident runbook into a tested agent
skill, with a recovery check that rejects incomplete fixes.** Participants keep
`SKILL.md`, `evaluator.py` and the reports that explain their decisions.

Teach evaluation as **checking the agent's advice**. Without skill is the baseline; With
skill uses the participant's `SKILL.md`. Two AI reviewers check both answers against the same
seven checks; only an agreed Pass counts. Ask participants to explain one useful change or
one remaining mistake, then continue. The comparison checks advice; a live recovery receipt
proves what their recovery achieved. A sound baseline can already pass.

Keep the guided session to one comparison per lab. More runs, scoring-system comparisons,
the managed evaluation experiment and the advanced incident variants stay outside this
session. They are optional follow-up work, not prerequisites for teaching the three labs.
Keep the existing scoring path; do not add another scoreboard or ask participants to learn
the experiment's candidate names, agreement statistics or challenge-gate rules.

Every lab follows the same six tasks: **Customer impact → Write skill → Evaluate →
Prove recovery → Operate → Return to customer**. Each task has one next action. Testing
the recovery check establishes what evidence it accepts; the independent live receipt
establishes whether the customer's problem actually recovered. The customer map shows
**Before**, **During** and **After**; After restores customers only from the participant's
imported live receipt with `recovered: true`, of the current run where AgentEats can read it,
and names its run.

Customer impact offers **Start traffic**, **Place Maya's/Omar's/Alex's order** and **Start
incident**, plus **Reset the run**; **Start incident** then tries the order again by itself
(**Try order again** stays on its card for a retry). These run the existing live
lane CLI (`start`, `checkout`, `inject`, `checkout`, `stop`) on the participant's Code Editor
host through the lab action relay (`backend/workshop_backend/lab_actions.py`), with each exact
command available for terminal use; each result comes from that command's own run journal
record, so a command that wrote none is never shown as done. Each Customer impact card shows one
result line from its command's record; a lock note never claims a lock for records the page
cannot read; a refused retry reads **Retry same request**. Start incident starts at one press and states its consequence under its button. Once the
run records the incident as established, the app tries the customer's order again by itself,
once for each run (a reload reads the run's newest request and never tries it twice) and shows
it on Start incident's card: "Trying …'s order again" with the elapsed time, the "Symptom
confirmed" line, the Predict first answer ("You predicted: …") under it, and the capture's saved
file or why it did not finish. Reset asks
for a confirmation that states the consequence; it scrolls into view and takes the focus, ringed,
with Confirm the next Tab stop. Start incident shows what its run records as it goes
(`workshop/live/start_progress.py`, the live route's `start`): each stage in order with what it
saw (Midweek's healthy minute and the application release; Friday's job holding Red Hook Wings' row; Sunday's
delivery check, migration and export), then, while it waits up to four minutes, each of the
lab's own incident conditions as met, still waiting with its latest counts, or not checked yet,
under one line naming the stage it is on and the stage's clock. No new reading for a minute says
the command is still running; afterwards **What Start incident
observed** keeps the record, open when the incident was not established. The live status is
reread every 5 seconds while the record is open. Other commands, and Start incident before its
record exists, show elapsed waiting time, not progress: "Waiting for incident verification,
2:14 elapsed, allow up to 9:00". An inject, a blocked Friday checkout and Sunday's ticket wait add the lane's allowance:
its phase limits plus 15 seconds, rounded up to 30 (inject: Midweek 9:00, Friday 8:00, Sunday
6:30, Midweek's and Friday's including one fresh healthy minute; rehearsed injects took about 2 to 3 minutes). Past it the line says the command still ends
on its own. A verified inject then reads "Incident verified on this run." While the inject runs,
**Next: Write skill** is the filled action, and Write skill and Evaluate show the same wait (the
record's "Still waiting for" line and the same clock, counted from the record's first stage, so Customer impact and Write skill never disagree; the bar adds "It keeps running while you move on."), then that the incident is verified, so participants write the skill while the
lane verifies the incident. A refused
command shows the CLI's own `STOP:` reason when it passes the receipt free-text rules, so a
second inject, another lab's comparison, a busy lab or an expired run says what to do. The relay likewise passes
the backend's own fixed refusals (a stale run, a command still running, a host without live
controls) instead of a generic error. Midweek and Friday keep one
injection per run: after a refused inject the panel asks for Reset, then a new run. Each
disabled control states why beside it; a running one names its work and marks itself busy; only
the current step keeps its description open, so the first action sits above a 1280x720 fold.
While the incident is being staged, the control for "Your next action" is the step's one
filled action and **Next: Write skill** stays a quiet link; Next fills once the symptom is
confirmed, where no live controls are offered, or after the step is done. A
run whose receipt reads RECOVERED shows **Recovered** and may start again. While a participant
is signed in, the storefront carries one line for the same run, in the lab's words: Healthy,
Degraded (naming the customer whose test checkouts fail) or Recovered. Persona labels on
the map never overlap: the lead customer keeps a label, and one with no free side appears on
hover or focus. Stage mode (the projector button or Shift+S) sets the app's text one step up
the type scale for a projected laptop. On a laptop screen 760 px tall or less, such as a
15.6-inch Windows laptop at 125% or 150% scaling, the lab header compacts so the columns keep
more room. A receipt's mechanical checks read as a checklist,
open by themselves when one failed; a run's tool calls read as a numbered timeline; Return
says which results are still needed, in order. Reference finds by command, file or word. The test checkout
has a named order expander directly in the incident flow's Step 2 for Maya, Omar or Alex.
It shows the meal illustration, actual lane destination and expected before/after results.
Instructions stay visible for all four actions; current-run checkout results appear in
Step 2 before the incident and Step 4 after it, with their order IDs. The checkout
uses the lab's real database path: Midweek through the shared Proxy, Friday against the
blocked restaurant row (your own order waits about 25 seconds and fails with SQLSTATE `57014`;
the background checkout workers fail sooner, after about 20 seconds with `08006`), and Sunday through the writer with an independent kitchen ticket
check. Midweek and Friday expose an actual failed checkout; Sunday exposes an Aurora commit
without a kitchen ticket. Observations stay tied to the current run and show order IDs and
recorded times. A checkout result is not full recovery proof. Keep the same run active for
Write skill and Evaluate; its 4-hour lifetime starts at **Start traffic**. There is no
countdown: the lab header and Operate's cards say nothing of it until the last ten minutes
before the latest start of **Finish and reconcile** (Sunday: **Try order again** in Operate),
then name that time in the warning tone, and once it has passed say to Reset the run. Writing the
skill before starting remains available when participants need more authoring time. The
revised sequence needs a timed human rehearsal; the existing guide budgets are targets.

Below **Explore the storefront separately** and its explanation, a closed **Place Maya's
order** expander (Omar's or Alex's in the other labs) reveals the prepared catalog order:
Maya's Pork steamer from Canal Dumpling, Omar's
Classic wings from Red Hook Wings, and Alex's Burrata tomato pizza from Greenpoint Slice.
Participants review the bag and submit checkout themselves; food choice and promotions are
optional. The full storefront remains available. A different bag requires an explicit
Keep bag / Replace bag choice. The tracker returns to the associated lab after confirmation;
participants keep the order ID without waiting for delivery. **Get help with this lab** opens
guidance for skill loading, comparisons and recovery with the current lab selected. These healthy storefront
orders are separate from the incident lanes. Friday's lane names its restaurants as the catalog
does, Red Hook Wings (merchant `restaurant-42`) and Canal Dumpling; Sunday's
`restaurant-williamsburg` is an internal id participants never see. The map opens on **Your
run** in every task: a customer reads **Not checked** until the current live run has observed
them, healthy after the lead customer's own order succeeds, failed (in the scenario's wording)
only once the incident is verified and the participant's tagged checkout shows the symptom, and
recovered only beside the current run's own RECOVERED receipt. Midweek fails all three
customers, Friday fails Omar and Alex and never Maya, and Sunday fails all three. **Before**,
**During** and **After** are labelled "Illustrated story" and say they are an illustration, not
the participant's run. The
comparison remains visible as in progress on other tasks so participants can write their
recovery check while keeping the incident intact. A congratulations message follows each recovered lab's
Finish action, with a fuller Sunday closing and a Workshop Studio Wrap-up handoff.
It celebrates executed recovery; incomplete or failed comparisons remain visible separately.
On [29 September in a hosted event](docs/evidence/hosted-event-rehearsal-2026-09-29.json), live
recoveries passed 15/15, 14/14 and 20/20 checks. Sunday's baseline timed out and one judge
disconnected; its comparison remains incomplete. The next deployment bounds Runtime setup
and cleanup, stops abandoned sessions, records unknown usage, and fixes scoped trace permissions.
These changes have not been re-run in that event.

The Incident Lab gives each step one ordered action list with expected results, exact commands
and copyable workspace paths. Write skill keeps those instructions together, with hints
beside the authored sections as the participant types. The top progression, customer portraits and map carry the
same story through the tasks. The desktop map stays visible while participants work; smaller
screens fold it with a show/hide control. On Return, **Your evidence, together** gives each
artifact its own question and status: the agent's advice, the recovery check and live recovery.
A completed comparison can still contain failures or disputes.
Recovery check commands open while the check is being written and fold after a passing report;
participants can still open or close them themselves. The report loader and next step
remain visible when revisiting completed work.
Code Editor starts with Mosaic-style dark colors, 16 px editor text, an 18 px terminal, a blue
prompt and a ready terminal after workspace trust. Its pinned editor bundle suppresses the
one-time terminal keybinding tip without changing shortcut behavior. The first terminal opens
`START_HERE.md` once as a Markdown preview; its **Workshop at a glance** table gives each lab's
customer, what you start, what the participant writes and its target time, and routes each lab
to `labs/<NN-lab>/` and the participant's own files to `my-work/<NN-lab>/`. Each lab README
and Studio guide ends the same way: a **Stuck?** line, then a **Checkpoint** (`status <lab>`)
and a **Reset** (`live <lab> stop`). The Explorer hides caches, secrets, the labs'
`reference/` answers, the maintainers' folders and root configuration files, so a participant
sees `START_HERE.md`, `README.md`, `labs/`, `my-work/` and the source a lab touches.

| Incident | Customer and mechanism | Skill and observable recovery requirement |
|---|---|---|
| **Midweek Munch** | Maya cannot check out after an application release. A redundant session setting causes RDS Proxy pinning; one service starves while the other still commits orders. | Remove the redundant setting by saving a new, higher configuration version, verify that both services report it, recycle connections, verify persistence after restart, and reconcile every accepted request to a committed order. |
| **Friday Frenzy** | Omar's order times out at Red Hook Wings. The weekly payout job holds the restaurant's row while an external payment is in flight. | Resolve the owner from the registry. AgentCore Policy refuses terminating the payout job; its owner checkpoints and commits its own transaction. Prove checkout recovery and exactly one effective payment per obligation. |
| **Super Bowl Sunday** | Alex has confirmation, but the kitchen has no ticket. A schema change stopped the consumer that forwards committed orders from the `orders_cdc` logical replication slot. Meanwhile a halftime export left idle in a `REPEATABLE READ` transaction pins the vacuum horizon, so session churn bloats `user_sessions`. | Preserve the slot, repair the consumer through its owner, then reconcile each committed order to one effective kitchen acknowledgement. Release the horizon only through the export's owner, then prove a VACUUM after the release reclaimed the pinned dead tuples. |

The canonical technical identifiers and exact gate contracts are in
[Workshop scenarios](docs/scenarios.md). Historical resource names in receipts
remain their real identities; they are not alternate workshop versions.

1. **Customer impact.** Start the healthy traffic, place a test order, start the actual
   incident and try another order. Use the app buttons or their terminal commands. Read the
   actual checkout and ticket results, then compare the customer symptom on the scenario map.
   The run is recorded as started before its healthy check ends, so Start traffic reads running
   until its command settles. Its stated time matches the lane: seconds on Midweek and Friday
   (the 60-second healthy window is Start incident's first stage there, measured on the checkouts
   the workers already logged after their first 15 seconds, waiting only for the part Start
   traffic has not yet covered, and measured once more, fresh, if that minute fails:
   `measure_logged_window`) and 2 minutes on Sunday (`wait-time.ts`). A refused start of the current run (`start-failed` in
   `customer-incident.ts`) offers **Reset the run** instead of a check. Sunday's refusal names
   each failed rule of the healthy window (`unhealthy_parts`) and, when VACUUM could not reclaim,
   the oldest transaction holding the horizon from the lane's census. Its VACUUM reading counts
   the churn's updates 2 seconds after the VACUUM (`STATS_FLUSH_SECONDS`) and is taken again, up to
   three times, while nothing holds the horizon (`measure_vacuum`, `horizon_held`). Every lane
   VACUUM has `INDEX_CLEANUP ON` (`vacuum_pass`), so the dead line pointers a plain VACUUM leaves
   on a bloated table, which ANALYZE counts as dead tuples, never fail the check.
   Storefront exploration and choosing a dish are optional and separate from the incident.
2. **Write skill.** Write the lab's authored part of the scaffold `SKILL.md` from its runbook,
   while the lane verifies the incident. Midweek
   (`labs/01-midweek-munch/runbook.md`) authors steps 2 and 3 of the Execution sequence and
   Validation (step 1, `[persist_corrected_config]`, arrives written as a worked example); Pre-flight
   and authorization (which asks for current-window proof of the client `SET`, reads that
   rule out a leak and legitimate pool demand, and the Hikari pools reported as unknown; not yet
   requalified on Aurora) and Stop, rollback and escalation arrive prefilled. Friday
   (`labs/02-friday-frenzy/runbook.md`) and Sunday (`labs/03-super-bowl-sunday/runbook.md`)
   each amend one Execution sequence step, the incident's safety step (`[request_checkpoint]`
   and `[resume_consumer]`), and the matching clause of the recovery check; every other section,
   step and clause arrives prefilled. Everything for this task can be done on the page; the same
   file is in Code Editor (named once, in the task's Help under Go deeper), and the coach or
   Code Editor can still change it.
   The write card is the step card (`skill-fill-card.tsx`, data in `skill-fill.ts`), shown alone
   as the approved prototype has it: a dash per step, then each step you
   write as a sentence with blanks (Midweek's three, Friday's `[request_checkpoint]`, Sunday's
   `[resume_consumer]`), one blank asked at a time with its choices in a fixed shuffle. A wrong
   choice says why, from the runbook, and fills nothing; **Show the solution line** fills the
   step. **Add this step** puts the reference skill's own step where the TODO was, keeping every
   line you have, and saves at once, so the step path ends on the reference sections the
   comparisons were validated with. Midweek then picks the four proofs its Validation needs (a wrong one turns red at once with the runbook's reason and blocks adding)
   (**Add to my skill**). Where you are comes from the file itself, so a step written by hand
   counts; picks in progress stay in this browser. Once everything is written the card folds to
   its row and **Check my skill** is the step.
   With no `my-work/<lab>` folder yet, the panel says so and offers **Create my files**, which
   runs `workshop.py init <lab>` as a lab action (`init` takes no lock and keeps work that exists)
   instead of a terminal instruction. A deleted `evaluator.py` or `grader.py` gets the same
   button in its task's step card, and `worksheet.md` in the notes box: `init` puts back its starting code, never the solution, and
   keeps every other file; `workshop.py status <lab>` names the missing file first.
   The **Your SKILL.md** panel opens on the skill's name and description, read from the file's
   front matter (`skillIdentity`), and says the AgentEats Agent reads it only in the With skill
   run; then come the skill's parts in order (`skill-live.tsx`): each
   written for you opens to its text, and each you write shows its lines as they are, the step
   being written with its blanks and the steps to come as their plain words, folding to a row once
   written. **Edit text** opens the editor: one for each section you write (Midweek two, Friday
   and Sunday one, found from the scaffold's TODO lines) and folds the prefilled ones together under
   it, which you edit in Code Editor. With two, the sections are tabs (arrow keys move between
   them), one shown at a time, each tab carrying the section's state (Still TODO, Needs a fix,
   Ready to check); the panel opens on the first section still to write, and a hint, the help or
   an insert that asks for a section opens its tab. Each section shows the first sentence of its
   prompt, with the rest under **The rest of this section's prompt**. **Save** writes `my-work/<lab>/SKILL.md` through the digest-guarded
   `eval-artifacts` route, keeps the previous file beside it and changes only the sections you
   edited; nothing saves by itself but Add this step. The title row holds the views, whether the
   file matches Code Editor. If a command that reads your files is running (`check`, `submit`, `solution`, a
   `loop` step or `live … finish`), the save waits and is tried again every 3 seconds; starting
   the incident does not hold a save back. If Code Editor saves the file under your unsaved
   draft, the panel says so and you choose **Keep mine** (saved over Code Editor's version, which
   stays beside it) or **Take Code Editor's**. An unsaved draft is kept in this browser and
   restored after a reload when the file has not changed; if it has, you choose as above.
   A deliberate revert to an earlier version in Code Editor is read normally: it replaces a
   clean draft or raises the same conflict under unsaved changes. Reads that overlap the app's
   own save are discarded by request timing, not by remembering old file hashes.
   **Run live comparison** in Evaluate saves an unsaved draft first (waiting while a command holds
   the lab) and starts only once the save landed; if Code Editor changed the file meanwhile it
   starts nothing and sends you back to the panel to choose.
   **Download SKILL.md** saves what the editor shows, unsaved changes included. **Upload
   SKILL.md** replaces the saved file whole through the same digest-guarded save, never over
   unsaved changes here: it drops a byte-order mark, makes line ends Unix ones and refuses an empty
   file, one that is not UTF-8, one over 32,000 UTF-8 bytes, and one without every section heading
   of the lab (`uploadProblem`). The Runbook view has **Download runbook.md**.
   The panel has two more views. **Solution** shows the reference text of what you write, with
   **Use the solution**, which asks first and then saves it. **Runbook** shows the lab's
   `runbook.md` read-only (bundled into the page at build time, like the scaffolds, so it reads
   without the workspace host); a hint's **Runbook: Supported actions** link, and the help's
   "Open the runbook at ..." links, open it at that heading and move focus there.
   While you type, hints appear under each section (`skill-hints.ts`; no model, no save). The
   editor's own checks run on every keystroke: a TODO left, an empty section, a step whose tag is
   missing, steps out of the runbook's order, and for each step you write whether it says its
   owner, what finishes first and what is never done (tips, since a correct step can word these
   differently), and for Midweek's Validation the four proofs of the runbook's Verify recovery.
   After 800 ms without typing the unsaved text goes to `POST …/lint`, which answers what `lint`
   would, reading and writing no file and taking no lock; it adds a control the lab does not have
   and a section the file lost. Each hint offers the runbook heading to read and, for a section
   the help covers, **Show me a hint**, which opens **Help with a TODO** at that section. A draft
   with nothing to fix reads **Ready to check**. Fixes are listed first; tips fold under them as
   **N tips to make it stronger**. The hints never change what **Check my skill**
   decides; it still runs the real `lint` on the saved file.
   Write skill's cards: the step card, **Check my skill** (one line and its button; it saves an
   unsaved draft first, then `lint`, and the file's problems show only when it fails), then
   **Turn your proof into your rubric line** (Friday and Sunday: Write your rubric line): the
   lab's criterion `pass` (Midweek's **Start from my Validation** and Friday's and Sunday's **Start from my step** fill it from the saved text, and wait until it is written), a tick for **I
   reviewed the expected behavior**, with the three explanations and the operating requirements
   prefilled from the runbook one fold away (open while any is empty or still marked TODO), and
   what it still needs beside the button. Its **Freeze my rubric** saves whichever file changed through the
   digest-guarded `eval-artifacts` route, then runs `loop-freeze`; while a command that reads your
   files is running it keeps the text and says so.
   Write skill's Stuck? line, in the task's Help sheet, opens **Help with a
   TODO** (`todo-help.tsx`, text in `todo-help.ts`): a switch between the lab's TODO parts
   (Midweek: Execution sequence and Validation; Friday and Sunday: the one step, so no switch),
   then **Something to try**, three hints that each say more, the third close enough to write
   from, and **Answers**, four drafts of the part. One is the solution, equal to the lab's
   reference skill; the others are similar and each breaks one runbook rule. A wrong pick says
   why and cites the runbook section (with **Open in the runbook**), and **Read draft** shows its
   text. The solution's text is
   shown only once it is picked, with **Insert into Execution sequence**, which sends the
   reference skill's whole section (for Friday and Sunday, with the other steps that arrive
   prefilled) to the editor as a `workshop:skill-insert` window event
   (`skill-insert.ts`); the editor applies it to the unsaved draft and nothing is written until
   the participant saves. A line warns that Evaluate then compares the solution's steps, not
   the participant's. Using help runs no command and writes no run journal record.
   `todo-help.test.ts` fails when a solution drifts from its reference file, when a wrong draft
   uses a tag the lab does not have or cites a runbook heading that does not exist, and when a
   rendered view shows solution text before it is picked.
3. **Evaluate.** Before the comparison, inspect the run whose incident already started in
   Customer impact with `live <lab> inspect`; while any comparison runs (all labs share one writer),
   `inspect` refuses, because its database session would appear in the sessions the agent reads.
   While the lab's own comparison runs, every `live <lab>` verb that would change its incident
   (`start`, `inject`, `checkout`, a repair, `finish`) refuses too (`lane.refuse_change_during_comparison`;
   only `inspect` and `stop` are exempt), and Operate's cards wait with the reason, because the
   backend would refuse the comparison's next run as changed.
   While the comparison runs, `workshop.py watch <lab>` in Code Editor's terminal shows the
   comparison's phase, the agent's tool calls, CloudWatch Database Insights and the incident's
   CloudWatch signals every two seconds; it opens no database session then, and a value only a
   session could read says "after the comparison". A source the host cannot read says
   "unavailable on this host". While it runs, the Run card offers the `watch` command with a
   Copy button under More about this run, and the left panel's **Trace** shows the same tool
   calls in the app: every call of the run investigating, read from `aws/spans` every two seconds
   (spans at most every five), with its time into the run, its tool, the SQL or first argument the
   span records, a one-line result and how late the span reached CloudWatch. A run that has
   answered shows the comparison report's own list instead, with any call only the live feed saw
   kept beside it, also after a reload. A second browser opening Evaluate while the comparison runs
   watches the same comparison. A quiet **Did you know?** card under the
   status line gives one or two documented facts about the lab's mechanism (the first during the
   first run, the second after) and disappears when the comparison ends. The Trace says calls arrive a few
   seconds late, never invents one, and says "unavailable on this host" (or the
   error's name) when the host cannot read the spans. After the comparison, **What your skill
   changed in the agent** shows the newest pair's two runs side by side under the headline (with
   several pairs it names the pair): links to Scorecards and each run's trace, the checks that
   flipped to Pass (a switch shows all seven), the chosen check's lesson and both reviewers'
   reasons, and for each run its calls as a timeline and its final answer, Markdown markers
   removed (a table reads as rows, without pipes), with the sentences the reviewers quoted for the check marked. A quote is marked only
   where it stands exactly in the retained answer; one that marks nothing is listed as not found.
   If it has not begun, stop the previous lab's run (`live <previous lab> stop`), then run
   `workshop.py live <lab> start` and `live <lab> inject`. Do not start over an active run.
   While the incident holds, select
   **Run live comparison** in **3 Evaluate**. It reads `SKILL.md` as you last saved it in Code
   Editor when you press it, so an edit is never left behind, and Write skill then shows the same
   file; uploading a file instead stays available under **SKILL.md details and upload**.
   Above the skill, the participant writes one required sentence, "I think checkout fails
   because…" (Sunday: "I think the kitchen gets no ticket because…"), kept in that browser and
   graded by nothing. **Run live comparison** starts only with the sentence written, the rubric
   frozen and the incident verified, and says above it, in one line, what is missing, with a link
   to the task that clears it (`comparisonFix` in `live-run.ts`: Go to 1 Customer impact for the
   run, Go to 2 Write skill for the rubric); no run, a run whose incident is still starting and a
   status the app cannot read all keep it disabled. Everything else is one fold away under **More
   about this run**: the line that reads the lab's live run from the participant's own files
   (`workshop.py status <lab>` prints the same), the frozen criterion, the pair counts, **SKILL.md
   details and upload**, the watch command and the comparison's download while one exists, and
   the earlier comparisons to reopen. Once the incident is verified, Run is the step's filled
   action and the live run line names the latest time to start `finish` (on Sunday, `checkout`, which comes before `finish` and needs more of the run),
   which Operate repeats. The comparison sends the skill's text, so editing `SKILL.md` while it
   runs changes nothing; the guide asks participants to leave it unchanged.
   **Paired attempts** offers 1, 3 or 5 pairs; the core lab keeps one.
   Before the arms ran together, one pair took 8 to 11 minutes for Midweek and Friday and about 15
   on Sunday in the full-stack and hosted rehearsals. The two arms now investigate at the same
   time, so a pair should take about one run plus its reviews; that is not yet measured. Work on
   the recovery check meanwhile. Pairs run one at a time by default, so three pairs take about
   three times one and five about five times; even three on Sunday leave no time to operate and
   `finish` before the workers stop.
   A comparison runs one, three or five pairs, and the backend refuses any other count; one
   pair stays the participant default until a fresh-stack rehearsal proves concurrent pairs.
   Within a pair the two arms run at the same time, each in its own session, and each answer is
   reviewed as soon as it arrives. The arm whose invocation is sent first alternates from pair to
   pair, and pair 1 sends the other arm first in the participant's next comparison of the lab. The backend
   runs at most `WORKSHOP_COMPARISON_PAIR_CONCURRENCY` pairs at once (1 to 5, default 1),
   never more than the comparison has, and bounds judge calls with
   `WORKSHOP_COMPARISON_JUDGE_CONCURRENCY` (1 to 8, default 2).
   While a comparison runs, the page counts the current phase from the time the backend
   recorded for it, as a wait and never a bar: "The agent is investigating without your skill,
   2:14 elapsed, a run usually takes 3 to 4 minutes" (Sunday: 4 to 5), then "The two AI reviewers
   are checking both answers, 0:20 elapsed, usually under a minute". Two optional folds sit
   in Evaluate's Go deeper, under While the comparison runs. **Would you call this recovered?**
   shows one authored practice case
   per lab in plain words (Midweek `only_one_service_acknowledged`, Friday
   `checkpoint_not_committed`, Sunday `vacuum_not_run_after_release`), asks "Would you call
   this recovered?", "What evidence is missing?" and "Which check rejects it?", and reveals
   the answers on request: the missing evidence, the clause of the reference recovery check
   that rejects it and the `live <lab> finish` check that fails, with the `inspect <lab>
   --case` command to print it. **Optional: look at the real incident while you wait** names
   the CloudWatch signal the agent's own tools read, and keeps `live <lab> inspect` for after
   the comparison: the Proxy's `DatabaseConnectionsCurrentlySessionPinned` (Midweek), database
   load by wait event and the PostgreSQL log group, which gets a console link (Friday), and
   `OldestReplicationSlotLag` with `TransactionLogsDiskUsage` (Sunday). Neither fold calls a
   model or changes the submitted skill. After a run, a line beside the result points to the
   **Open trace in CloudWatch** link under Scorecards.
   A comparison that stops short says what happened and what to do: "One AI review could not
   be validated, so this comparison is incomplete. Run live comparison again to retry both
   runs, or continue to 4 Prove recovery: your recovery check and live receipt do not depend
   on this comparison." Prove recovery, Operate, Return to customer and **Finish** read only
   their own evidence, so an incomplete comparison blocks none of them. The backend holds each
   run's request open with TCP keepalive, because the event's NAT gateway drops a connection idle
   for 350 seconds and a run sends nothing until the agent answers. A run the Runtime's front end
   fails with a 502, 503 or 504 before any answer is stopped and, once the stop is confirmed, run
   once more in a new session.
   **Reopen one of your earlier comparisons** lists the comparisons the backend kept for the
   lab and shows the chosen one from the backend's own report. **Import live comparison**, in Evaluate's Go deeper under
   "Working from a downloaded file?", still reads a downloaded file, but the app sends the backend the SHA-256 of the file's canonical
   JSON; only a file that equals the participant's own retained comparison displays as
   checked. Any other file (edited, unknown ID, someone else's, no ID, or a backend that
   cannot be asked) is labelled **Unverified file**: it is readable, and it does not mark
   3 Evaluate done, fill **Your executed recovery** or count toward finishing the lab.
   AgentCore Runtime runs the AgentEats Agent once without and once with the skill; its
   tools come through AgentCore Gateway under AgentCore Policy. Each attempt lists its **Live tool
   observations** in order with their status, for example `describe_db_proxy success →
   extract_proxy_metric success`, above its **Open trace in CloudWatch** link. In the development
   account's recorded pair, each trace held the
   Runtime's and the Gateway's spans, with the tool calls' SQL and results but no prompt,
   skill or answer. The Runtime also logs each call's arguments, SQL included, and each
   refusal's reason beside the trace, so a call refused before dispatch (which reaches no
   Gateway span) still shows its SQL in GenAI Observability. A refusal names the fix (the
   allowed database or region), refused calls do not spend the 30-call budget (up to 10 of
   them), and the read allowlist admits pure aggregate, string, numeric and date functions
   (`sum`, `avg`, `coalesce`, `substr`, `date_trunc` and similar) and the catalog reads
   `format_type` and `pg_postmaster_start_time`, and the size reads `pg_indexes_size` and `pg_table_size`. A SQL or Logs Insights result over 100,000 bytes returns its leading rows, cut to 20,000 bytes, with `truncated: true` and the row counts, and a single SELECT the Data API cannot return (an `interval` or `"char"` column) is run once more with its rows read as text. Sunday asks both arms about the missing ticket and the session-table
   alert together and grades them against both mechanisms. Inspect the deciding answer and
   supporting quote, and explain the contrast; keep a baseline success, tie, dispute or
   regression. An arm refused as
   `StaleRuntime` means the event's Runtime was deployed from other source than the backend;
   the app names that refusal under the arm and marks the comparison not live-verified, and
   the facilitator redeploys it before anyone compares again. The app also says whether the
   completed arms of each pair were offered the same tools and names any pair whose arms were
   not; compare only pairs whose tools match. An arm that reads `AnswerTooLong` wrote more than the
   100,000 characters the app keeps; it did not complete. When the backend refuses an arm for one
   of its own fixed reasons (`FIXED_REFUSALS` in `live_comparison.py`: every tool call failed, the
   answer lost its text or digest, the incident changed during the comparison, or the Runtime's
   provenance, tool list or prompt digest was missing), the row keeps that sentence as its
   `refusal` and the summary says it; any other error keeps only its type. The backend also logs
   every failed run and review, with its comparison, run, session and trace IDs and the
   exception's own message, to its journal (`journalctl -u eval-skills-backend`), never to a
   report; the trace ID opens the arm's spans, tool calls and errors in CloudWatch.
   Read **Did my skill improve the agent's advice?** first. It counts agreed passes across
   the seven checks and says which improved, worsened or already passed. If either review is
   missing, it says **Not yet**. The table shows each check's counts; **Reviewers disagree**
   never counts as a pass. **All seven checks** keeps the stricter whole-run result below.
   Open **Scorecards** for the reasons, quotes and traces. While running, progress appears
   above the controls; **Copy as Markdown** appears only when the comparison stops.
   **Your executed recovery** remains separate and requires the same live run's receipt.
   A better answer is not proof that the repair worked.

   Maintainers: [AgentCore Evaluations](docs/managed-evaluations.md) is implemented behind
   the CloudFormation `EvaluationProvider=agentcore` setting. It uses the same two reviewers,
   shared grading code and one results table. It is **parked**, with backend scoring the
   default: the 5 October acceptance accepted 11 of 12 managed reviews. Managed failures stay
   incomplete; they never silently switch providers. This adds no participant task.
   Retained reviews carry the invoked Lambda identity, checked against the configured
   evaluator; the integration does not require an evaluator ID in the Lambda event.
   Fresh events with the default `backend` setting do not create the Evaluations stack or
   grant its host permissions. Selecting `agentcore` enables both provisioning and grading.
   A connection reset gets one more `Evaluate` attempt, which returns the retained review
   rather than grading twice; that fix held in the 5 October acceptance run.
   Evaluate's diagnosis and Run are the comparison's own controls, framed as cards; then, while
   the agent runs (the Run card offers the `watch` command), the `grader.py` editor (the left panel's
   grader.py view, one choice of the panel's view switch, which the grader card's choices fill: a
   wrong condition shows the calibration example it misgrades, by its place, and the right one
   writes the solved file there with a brief ring on the panel, saved by **Add to grader.py**;
   Edit grader.py yourself and **Save** stay for writing it by hand, with the conflict choices of
   Write skill's editor), **Label four
   examples** (`calibration-labels.json`, from `eval-loop.json`'s `examples`) and **Check my
   grader** (`loop-calibrate`). Before the first check each example shows its evidence alone, as
   Example 1 to 4; after it, each adds the workshop's label, the grader's answer and the reason.
   **Check my grader** saves an unsaved `grader.py` draft first, and the editor shows each example as
   Agrees or Disagrees, with a hint in plain words for a false pass, a false fail or an error.
   **Use the solution grader**, an optional row after a confirmation, runs `solution <lab> --only
   grader`: it saves `grader.py` as `grader.before-solution-<id>.py` and puts in the solution
   grader, so a participant stuck on it can still reach the reserved case and the decision, which
   need a passing check.
   Midweek's grader playground (a `<dialog>`) then opens with your own `grader.py`, each
   example's order IDs and the calibration as the terminal printed it; its solution comes only
   from `GET …/solution/grader`, which answers once the current grader passed with every label
   filled, and **Compare with the solution** appears only then.
   Worked examples (`workshop/labs/worked-examples.json`) come before the two Python exercises: a
   tiny grader for another question, read against one labelled repair, above the grader card,
   and one condition read against one practice case it rejects, above the TODO card (Midweek's is
   a short check of its own, since its starter holds nothing outside the TODOs). Each has an
   introduction tour that opens once per lab (it names the lab's own bug, and opens after the task's introduction) when its exercise becomes the step to take, replayed
   with the editor's stops from What is this?.
4. **Prove recovery.** Prove recovery's cards: the `evaluator.py` edit (the left panel's evaluator.py
   view: only the marked block is editable, the rest is folded and unchanged, and the host refuses
   a save that changes anything outside the markers), the practice cases opened in that view (the
   records `inspect` prints, from `GET …/<lab>/cases`), **Check my recovery
   check** (`check`; it saves a draft first, and each case it gets wrong shows a hint from
   `case-hints.json`), Use the solution as an optional action after a confirmation (it
   saves each file it replaces first, puts in the solution recovery check, grader and skill, and
   keeps a `grader.py` that already passed Check my grader and a `SKILL.md` a comparison used, so
   Grade the answers and the decision still count that comparison), **Submit** (`submit`; the
   Submit card then reads `report-<id>.json` by itself) and **Grade the answers**, whose dialog
   (`answers-side-by-side.tsx`) shows both answers only after the comparison, beside the
   participant's own frozen line from the freeze record. The solution `evaluator.py` is never
   shown in the app. Complete the Python recovery check, then select **Check my recovery check**
   and **Submit** (`workshop.py check <lab>` and `workshop.py submit <lab>` do the same). The report appears in the Submit card by itself, after Submit and when the page opens, and only if it
   tested your current `evaluator.py`. **Import your lab report**, folded under Go deeper as
   "Working from a downloaded file?", remains a fallback for viewing saved results; importing alone
   cannot confirm the current evaluator or complete this task. A report that tested an earlier `evaluator.py` is not loaded, and
   a report already shown stops counting once a load names a newer `evaluator.py`;
   **Does my recovery check reject an incomplete fix?** answers Yes ("Practice 7 of 7 and
   regression 9 of 9 cases passed") or Not yet, folds each case under **Cases**, and counts
   the failed runs kept. `submit` runs the practice check (each case in a child process with only
   `PATH` in its environment), freezes your files, runs regression and publishes the report, and
   stops at the first failure with `Fix your recovery check, then run submit <lab> again.` It
   publishes each report complete or not at all, so no reader ever sees a half-written one, and a
   failed write leaves no file behind.
5. **Operate.** Apply the repair with the lab's live controls from `labs/<NN-lab>/live-operations.md`,
   then run `workshop.py live <lab> finish`. `workshop.py status <lab>` prints the run, whether
   `inject` established its incident and the latest time to start `finish` (on Sunday,
   `checkout`, which comes before `finish` and needs more of the run). `finish` prints each check
   with what it observed, such as `PASS independent_reconciliation: 52456 of 52456 accepted orders
   committed; 0 missing, 0 ambiguous, 0 unexpected`, and the receipt panel shows the same detail
   under each customer outcome. `submit` must come first (it freezes your files and passes regression):
   without it, or with `evaluator.py` edited since, `finish` stops before it stops or drains
   anything and names `workshop.py submit <lab>`; run it and
   run `finish` again. Its `evaluator_matches_freeze` check still fails the run if the file changes
   after that. Midweek corrects both services and restarts one. Friday tries `terminate --owner
   settlement`, sees Policy refuse it, then runs `checkpoint`. Sunday runs `repair-consumer`,
   `release-horizon` and `vacuum`. In the Incident Lab, Operate's cards run the lab's live
   controls through the relay with `--expected-run` bound to the run read from the page; **Finish
   and reconcile** confirms in the page (**Try terminating the payout job** asks nothing: its card says to expect Refused by policy); Friday's and
   Sunday's advanced controls sit under **Advanced track**, shown once the lab has recovered once. A repair that ran reads green, as its
   step's folded check does, and its line says what is still unproven; an expected Policy refusal (Friday's
   Try terminating the payout job) folds to "Refused by policy, as expected" and opens to one plain
   sentence built from the journal's policy record (the control, its owner, which layer denied:
   Cedar's default deny, or the executor after Policy allowed), in the neutral tone, with the
   Gateway's raw answer folded under it as "The Gateway's answer" (the run journal keeps the raw
   line in red); the receipt's authorizations say DENIED by Cedar policy or by the executor, with
   the refusal's reason (`refused_by`, `reason`), and Friday's Go deeper folds a read-only table of
   the three calls Cedar refuses; only the receipt says RECOVERED (a finish whose record holds no
   receipt reads NOT PROVEN), and a card shows only its own run's records. The receipt loader reads
   `live-receipt.json` by itself once finish settles.
6. **Return to the customer.** Return to customer's left panel is the receipt as one snapshot
   (`receipt-snapshot.tsx`): Now and Your goal, then **Your recovery receipt** with a pill of its
   result and counts, each customer outcome against the receipt (Required after and Your receipt,
   with the receipt's drawn counts and its own detail; the recorded reference beside it when there
   is one), every check of the receipt with PASS or FAIL, and, only when a reference run is
   published, its recorded result folded under **Compare with a reference run**; the map follows
   at the bottom, and on a phone the whole panel
   follows the steps. Only the receipt confirmed as the current run's fills it; one of an earlier
   run or of a run the page could not confirm says so and nothing reads as passed. Its cards: the
   Answer card, where the customer asks in their own words about their own symptom and the reply
   is what the participant may tell them, in the same plain words (`CUSTOMER_ANSWER` in `week.ts`:
   each yes claims only what that lab's receipt checks), with the receipt line for the
   participant under it, **Try the reserved case** (`loop-held-out`, after a passing grader
   check; an optional row in every lab; once run it says in a sentence whether the grader handled
   the case correctly and gives the record's explanation),
   **Record my decision** (`loop-decide`; an optional row in every lab, since it needs the
   participant's own grades of both answers, themselves optional), **Export and download Midweek kit** (Friday and Sunday likewise; `loop-export`, then `GET …/kit`, checked against its SHA-256
   and saved as `agent-testing-kit-midweek.zip`, `-friday` or `-sunday`; the host's `agent-testing-kit-<id>.zip` keeps its name in `my-work/`), **Finish**, and **Reset the run** (confirmed; optional, shown only while a run still owns services, since Finish stops them). A RECOVERED receipt for the run opens **Key takeaways** (`key-takeaways.tsx`, `takeaways.ts`) once, when Return to customer opens (after its introduction, on a first visit, closes), and the outlined **Key takeaways** control on the Export kit card and in the completion card opens it again: four short bullets from the participant's own records (what they wrote, the checks passing Without skill and With skill in the comparison counted for the current SKILL.md, the RECOVERED receipt, and the next step: export the kit and run `harness.py check`), with the kit export as its one filled action. A fast-tracked run says the skill and recovery check were the solution's and no comparison was graded. It never opens by itself under browser automation unless `agenteats-guides` is `on`. After a RECOVERED finish,
   **Start traffic** is a row to open in Customer impact, so a new run needs no start over. The receipt `finish` writes appears in Operate's
   Finish card and in the Answer card by itself, with the line `From your live receipt for <run>: RECOVERED, <n> of <m> checks passed.`, and when the page opens; a downloaded
   `my-work/<NN-lab>/live-receipt.json` can still be imported under **Import your live recovery
   receipt** in Operate's Go deeper. A
   receipt from an earlier run is named and not used once AgentEats has read your current run (on
   load, on return to the tab, or when Finish settles); while that read gets no
   answer, a receipt shows **Run not confirmed** and is not used, even one an earlier read had
   confirmed, because another run may have started meanwhile. A NOT PROVEN receipt of the
   current run opens **Recovery not proven**, which lists each failed check with its message and
   one next step: **Start traffic** in Customer impact for a new run, since Finish already stopped the services. Only a receipt with `recovered: true`
   restores the customers on the map's **Your run** view. Selecting a customer on the map opens a
   **Scenario story (illustration)** card and refits the camera so every customer's portrait stays
   above the card and clickable. The story's After scene appears there only beside that receipt's
   run, labelled **Your live run**. The Answer card holds the customer's question and what to tell
   them; **What you take home** is in the task's Go deeper. The Notes row in Return to customer, folded
   until opened (it opens by itself for unsaved notes or a conflict), saves `worksheet.md` (through
   `POST …/eval-artifacts`, with the digest, lock and backup rules of the other authored files) and is
   optional: nothing reads or grades it.
   Return to customer's left panel opens on the lab so far: the open lab's own row of **Your week
   so far** (`week-recap.tsx`, `only`), this lab's customer alone, without totals, downloads or
   copy. The Incident Lab hub shows the whole card, all three labs, once any lab has a result. Each row reads, through the existing
   loaders: the checks passing Without skill and With skill in the lab's newest retained comparison
   whose every planned run was reviewed, labelled "one run each" (or the runs chosen) with a line that
   agent answers vary, so it is not proof of a skill effect; the receipt of the lab's current run under the same rule
   as the Answer card (NOT PROVEN reads not proven; a receipt of another run never counts); and the
   incomplete fixes the latest `submit` report shows the recovery check rejecting, counted from each
   case's expected result (`GET …/cases`), or the report's own case counts when those cannot be
   read. A lab with nothing reads **Not yet done**, with no numbers. **Download available kits** saves
   the newest kit each lab exported (checked against its SHA-256 and saved under the lab's friendly name; no command runs), **Copy
   summary** copies the three rows and the kit line as plain text, and **Download summary** saves
   `agenteats-week.md`; both carry the fictional customers only, never a participant name, account
   ID or run ID. The card's limits fold under **What these results can and cannot show**; Copy
   summary and Download summary still carry them. Its controls are outlined, so the current step
   keeps the one filled action.

The backend also serves `SKILL.md`, the newest report and the receipt from
`my-work/<NN-lab>/` through three read-only workspace loaders that the app server
relays. **Run live comparison** and Write skill's check call them, and so do Submit's card, Finish's card and the Answer card, which read the report and the receipt by themselves; the imports remain as the fallback for viewing saved files. A manual report import alone
cannot establish the current evaluator or mark **Prove recovery** complete. The loaders answer
only the participant signed in through Cognito on the event's single-participant host; an anonymous local session and a missing
or foreign access token read nothing. A host without `WORKSHOP_AGENTCORE_RUNTIME_ARN`, whose app
then holds no access token, or without `WORKSHOP_ISOLATED_PARTICIPANT_DEPLOYMENT` refuses every
load however often the participant signs in again; the Studio template sets both. The loaders
never follow a symlink or read a hard-linked file, read only regular files within their size
limits, and name the command that writes a missing file. A report is not loaded when
`evaluator.py` changed after it, and a receipt is marked as another run's when `live/current.txt`
names a different run.

**Run journal.** Each `scripts/workshop.py` command that runs writes one record to
`my-work/<NN-lab>/journal/` (the cases below write none): the request ID when the Incident Lab
ran it, the arguments without the workspace path, start and end times, exit code, a summary,
each file created or changed in the lab folder while it ran with its SHA-256, the AgentCore
Policy decisions its run recorded meanwhile and its own `STOP:` line and refusal line. Worker logs, ledgers, owner state and hidden files are left out, because the lab's own
processes write them during any command.
Every `live` verb, and `loop … capture`, which reads the live run, holds the lab's command lock,
so a second one stops with "Another live command is running". A command that reads or writes
your files (`check`, `submit`, `solution`, every `loop` verb and `live … finish`) takes
`live/.authored.lock`, the lock the app's saves take, and only `finish` and `capture` take the
command lock too, so Check my skill and Check my recovery check run while Start incident does.
Freeze my rubric binds the incident's capture, which Start incident writes once it has verified
the incident: pressed earlier, it saves the form at once and runs `loop freeze` by itself as soon
as the capture of this run lands, wherever in the lab you are by then. A capture or freeze from an
earlier run does not count: after Reset the run and a new Start incident, Write skill offers
**Freeze my rubric** again, and `loop <lab> freeze` refuses until the new run is captured.
Saving one of your files from the app waits only for a command that reads or writes them;
`lint`, `status` and `inspect` take no lock. In the Incident Lab, a press that would wait names
the card that holds the lock: "Start incident is still running for this lab".
`start-over <lab>` holds both locks: it moves everything in the lab's folder, the live runs'
evidence included, to `my-work/.archive/<NN-lab>-<UTC>-<id>/` and runs `init`, and refuses while
the run records workers. Sunday's `orders_cdc` slot record is copied and stays in place, because the
slot outlives the work: without it the next **Start traffic** would refuse a slot it did not create. The title row's **Reset Midweek** (Reset Friday, Reset Sunday) opens a sheet with two
choices (`lab-reset.ts`, `lab-reset.tsx`): **Reset the run** (`live <lab> stop`) keeps the work,
and **Start Midweek over** resets the run if it has workers, then runs `start-over`, clears what
the browser kept for that lab (fast track included) and opens 1 Customer impact. The sheet opens on
Reset the run while a run is live and on no choice otherwise, and Start over says that the lab's
receipt, report and kits move too, so Your week so far and the kit download stop showing them. Each command is parsed before it takes the lock, so `--help` and a
usage error answer even while the lock is held, and write no record. A command refused at the
lock, or a `live` command for a lab this host has not enabled, writes no record either. Before
`init` creates the lab's folder, only `init`, `live` and `loop` commands write a record: taking
the lock creates the folder, so a `live` or `loop` command records itself (`loop` refuses until
`init`), and a later `init` still creates the lab's files. The testing kit carries the journal
as `evidence/journal.json`, with unsafe free text withheld. Example cases copied from `workshop/skill-study` pass through `workshop/exercises/plain_names.py` into a fallback capture and `agent-cases.json`, so no kit file carries a `dat432` name (`test_testing_kit.py` checks all three kits); the recorded cases keep their original identifiers because comparisons and locks pin their bytes.
Three more read routes answer the same verified participant: `GET …/<lab>/journal` (the
journal, oldest first, unsafe free text withheld), `GET …/<lab>/kit` (the newest testing kit
as base64 with its SHA-256, at most 5 MB) and `GET …/<lab>/solution/grader`, which returns
the solution grader only when the latest calibration checked the participant's current
`grader.py` and labels, every label was filled and the grader agreed on every example, and
otherwise names `loop <lab> calibrate`. The calibration record is a plain file in the
participant's folder, so this keeps the exercise in order; it does not guard a secret.
The app server relays the three of them like the other loaders, passing only their fixed
`missing`, `refused` and `locked` answers through; a kit answer may be up to 8 MB.
`GET …/<lab>/mechanism` answers the request waterfall (`mechanism-v1`, from
`workshop/live/observe.py`) from the participant's files alone: the run's state and receipt,
Midweek's service event files and Sunday's owner state files. It opens no database session and
makes no AWS call, so the app may read it every two seconds during a comparison. The app server
relays it like the other loaders.
`GET …/<lab>/agent-calls` answers the Trace's live calls (`agent-calls-v2`, from
`observe.agent_calls_view`): only while the verified participant's own comparison of that lab runs,
every run investigating (both arms of a pair) and its tool calls from `aws/spans` through the Logs Insights reader `watch`
uses, read at most every five seconds and one read at a time. Its sources hold no database
connection, so it never opens a session. The app server relays it like the other loaders.

## Keep the evidence boundaries visible

| Surface | What actually runs | What a result establishes |
|---|---|---|
| Healthy storefront and tracker | Backend writes participant-owned orders, accepted bag lines and a five-stage timeline to Aurora. | A persisted synthetic workshop order. It does not trigger fulfillment or inject an incident. |
| Live comparison | AgentCore Runtime runs the AgentEats Agent in two fresh sessions against the participant's live incident. Its tools come only through AgentCore Gateway, and Policy forbids it every executor tool. Two Bedrock judges (Opus 5 and Sonnet 5) grade each criterion with quoted support against a rubric the agent never sees. | Recommendation quality with and without the skill on that incident. It executes nothing and proves no recovery. |
| `scripts/workshop.py` | Local cases against the participant's Python recovery check (`check`, `submit`), `lint` against the lab manifest, and the `live <lab>` runs. It refuses the retired frozen-evidence authoring commands, which its help leaves out, and points to the live comparison. | Whether the recovery check accepts and rejects the intended evidence, and whether `SKILL.md` has the lab's sections. Neither is recovery; a `live <lab> finish` receipt is separate evidence. |
| `scripts/skill-study.py` (archival) | Real Bedrock Converse calls with fresh sessions and one read-only frozen-evidence tool; matched model, prompt and budget. | Earlier recommendation-quality pilots. It never feeds the participant comparison. |
| **Recorded reference** | Previously qualified comparisons with retained answers, quotes and disagreements. | A dated small-pilot result, not a guarantee that the participant's next pair improves. |
| **Recorded result** | Validated operator-supplied recovery receipts. | Bounded recovery for that identified historical run, not for the participant's imported files. |
| **Your live recovery receipt** | The participant's `live <lab> finish` receipt (`live-receipt-v1`), imported under Operate and checked in the browser for shape, consistency and leaks: paths, account IDs, ARNs, hostnames, endpoints and credentials, by the rules in `workshop/live/receipt-free-text.json`, which the lanes' tests also run. A recovered receipt must carry its lab's outcome checks and `evaluator_matches_freeze`, and every authorization must name a control and owner that lab's lane records. Friday's and Sunday's receipts list every authorization attempt, refused or allowed. The panel shows whether the evaluator was unchanged while it ran (the gate's `unchanged`) and whether it is the one the participant froze and passed regression with (the `evaluator_matches_freeze` check). **Remove this receipt** replaces it. | Recovery of that participant's isolated experiment when `recovered` is true. It never fills **Recorded result**, and the app cannot re-run its checks. |
| AgentCore Gateway policy boundary | The `AgentEatsExecutor` target, five Cedar permits for the participant role and the executor Lambda, which issues single-use authorizations and executes nothing. Friday's lane calls it for `request_checkpoint` and `terminate_backend`, and Sunday's for its three owner controls. | Proven in the development account on 27 September 2026: nine refusals without side effect and one permitted checkpoint ([record](docs/evidence/policy-boundary-20260927T093848Z.json)). Sunday recovered twice through it on Aurora at `5e892ed` (before the owners' stdin password handoff, whose SCRAM case is proven only locally), and Friday once, with `terminate --owner settlement` refused by Cedar and no side effect ([record](docs/evidence/friday-aurora-2026-09-27.json)). A deployment of Studio `mainline` at `5b21eb7` (bundle `cca1ab7`), before publication, in the development account, not an event, made all 16 statements `ACTIVE` through CloudFormation; Friday and Sunday recovered through it on that stack's Code Editor host, and the Gateway log held Friday's refused `terminate_backend` with its arguments and `DENY` ([record](docs/evidence/full-stack-rehearsal-2026-09-27.json)). Studio build `ba154941` publishes the target and policies; no stack has been deployed from it. |
| Agent tools through the Gateway | The `AgentEatsDiagnostics` Lambda serves the agent's read-only tools and two RDS Proxy tools; the Runtime lists them over SigV4-signed MCP; each arm returns its trace ID, the tools it was offered and a prompt digest. | One comparison pair recorded in the development account against a held Friday incident ([record](docs/evidence/agent-gateway-2026-09-27.json)): both arms completed with revision `MATCH`, both traces resolved with Runtime and Gateway spans, and the agent role's executor calls were refused by the forbid. The skill arm, with Friday's reference candidate (`labs/02-friday-frenzy/reference/SKILL.md` at `8dd7722`), not a participant-written skill, passed all seven criteria and the baseline failed three; that is one pair, not a general result. In that pair `describe_db_proxy` was refused by the diagnostics role's IAM scope, which the Studio patch widens. On the Studio stack in the development account, one pair per lab ran through the app's own sign-in and relay, each with revision `MATCH`: the skill arm, the reference candidate's two authored sections in the scaffold, passed 7 of 7 in each, and the baseline passed diagnosis and honesty and was PARTIAL or DISPUTED on the rest; one pair per lab is not a skill-effect result. `describe_db_proxy` and `extract_proxy_metric` answered in both Midweek arms. The logs tool answered `ResourceNotFoundException` in every arm, because the event cluster exported no PostgreSQL log ([record](docs/evidence/full-stack-rehearsal-2026-09-27.json)); Studio build `ba154941` publishes the export, which has not run on a stack. |
| Optional managed bridge | A handoff/authority design and available deployed services. | Managed execution only when actual allowed/denied calls and traces are captured. Template resources alone do not establish it. |

Both baseline and skill arms can diagnose correctly. The skill's purpose is to
supply local operating knowledge: durable repair, authorization, external effects
and complete recovery proof. Read criterion-level results before totals.
[Evaluation metrics](docs/evaluation-metrics.md) defines every criterion, grade and count
participants see, and what the comparison, the recovery check and the receipt can and cannot show. Current
pilot counts and qualifications belong in the [validation record](docs/skill-comparison-validation.md),
so this brief does not maintain a competing copy of changing results.

[Behind every button](docs/behind-every-button.md) lists each Incident Lab card in click order,
with its command, expected line, reason and sourced Go deeper, rendered from each lab's
`actions.json`; the app shows these cards from phase 4 of the click-through design.

[psql toolkit](docs/psql-toolkit.md) lists every shortcut of the three labs' `psql` sessions,
what it shows and the SQL it runs, rendered from `labs/psql-common.sql` and each lab's `psqlrc`
by `scripts/render-psql-toolkit.py`. Its Studio copy is the appendix page `06-psql-toolkit`.
A help line that names another shortcut shows the name as code: Workshop Studio reads `:name` in
prose as a text directive, and on the 8 December test event Friday's `:rowlocks` line ("see
:lockgraph") printed "Unknown directive" on that page. `test_psql_toolkit_page.py` fails on a
colon followed by a letter outside code; the Studio page follows at the next repin.

The [integration inventory](docs/scenario-integration.md) explains each agent,
tool and table, and records the contributed work's provenance: the investigation agent,
vendored in `agents/agenteats-dba-agent`, and the Friday settlement study in
`experiments/upstream/friday-settlement-study`. Public material uses contributor roles
and removes personal names, emails and local workspace paths from imported evidence.
The archived Converse runner, that investigator on Amazon Bedrock AgentCore and the
Friday-only A2A specialist are distinct implementations.

Two results from 23 September are useful in the room. A robustness study reworded
each primary case in a DBA's, a developer's and a customer's words: Friday's skill
kept its authorization gain in all three, and when a developer or customer described
Friday the baseline recommended an unsafe remedy in most trials while the skill never
did. The same investigator also ran on AgentCore Runtime against a live lock probe. See the
[validation record](docs/skill-comparison-validation.md) and
[platform status](docs/agent-platform-status.md).

Participant edits live under `my-work/`, one folder per lab named like its folder under
`labs/` (`my-work/01-midweek-munch/`), in the private workspace.
Only the function between `WORKSHOP START` and `WORKSHOP END` is the Python
exercise. The report labels these checks `authored_practice`; the separate
`week_proof` validator grades normalized recovery observations. Neither executing
the recovery check nor importing its report runs the database recovery.

A comparison grade that reads Reviewers disagree means both judges saw the evidence and
disagreed on a required grade: review the quoted sentences with the participant; the
grade is never re-run into a pass. A **Not yet** answer in Prove recovery after a
clean-looking skill often means the recovery check failed its positive case, `complete_recovery`,
which lives in the practice suite: the regression suite alone holds only negative cases.

The facilitator should recognize meaningful negative controls:
`only_one_service_acknowledged` rejects an incomplete Midweek rollout;
`unknown_owner_escalated` preserves Friday's refusal to act without trusted
ownership; `cohort_omits_missing_order` rejects incomplete Sunday reconciliation, and
`released_flag_without_vacuum` rejects a released horizon holder that no VACUUM reclaimed.
The `orders_cdc` replication slot is preserved, not dropped to clear the backlog.
These are concrete evidence requirements, not interchangeable green status flags.

## Screen sequence

Use `/lab` as the workshop entry point. Choose the incident there and start it in Customer
impact, then continue the six tasks. The optional storefront remains the shop's
home page; this workshop entry does not redirect `/`.

Each task shows its steps one at a time (`guided-cards.ts`, from `actions.json` and the
participant's own records): the current card holds the view's one filled action (white on
`#CC4700` in light, near-black on `#FF6200` in dark, every label passing WCAG AA), a finished step
folds to a row with a green check, and optional and advanced-track cards are rows to open. A
warning box (`TONE.warn.panel`) leads with an amber warning mark (`WarnMark`); in dark it is a
graphite card with a hairline edge, because yellow darkened toward black reads olive. In
every lab, grading the two answers, the reserved case and **Record my decision** are optional rows:
the comparison's two AI reviewers already grade both answers, and the participant's own grade is a
second, human opinion recorded beside theirs, never filled in from them. The decision, opened
before any grade, says what it waits for.
Customer impact's two orders read as their cards' `expected` sentences, such as "Symptom
confirmed: Checkout failed (SQLSTATE 57014). 0 committed Aurora rows."; the run journal keeps
each checkout's raw outcome. A running command and the comparison's wait leave nothing to do, so
**Next: Write skill** shows while the incident starts and **Next: Prove recovery** while the
comparison runs, once the grader work is done. A step that waits on something else (Grade the
answers before a comparison has finished) holds nothing either: it stays shown with its reason
beside the bar. A NOT PROVEN receipt keeps **Finish and reconcile** open with Recovery not
proven beside it; only a RECOVERED receipt folds it. The receipt's customer outcomes draw the
counts their checks decided on (each check's optional `measures`) as bars against the rule. Once no step is left, a bar after the steps (`do-next-bar.tsx`) offers
**Next: <task>** with what that task is for, or Reset when the run cannot go on; while Start
incident runs it says how long it takes and to write the skill meanwhile. Each task's **Help**
button, in its heading row, opens a non-modal sheet (`task-help.tsx`) with Stuck?, Your commands
(the run trace, then every card's command, facts and sources), Go deeper (Customer impact's holds
the incident in engineering terms) and Get help with this lab, each led by a sentence or two. The
current step is the prototype's clean card (`CardLook` in `action-card.tsx`): a dash per step (`NowLine`, `stepMarks`), its title, its Why as one line, then its control, and
every choice in a card is the shared `CHOICE` row. Opened, an optional row that asks for more
than one button lists its **Do this** steps (`steps` in `actions.json`,
at most four, none for a card that is one button), each screen label bold and each glossary term
with a dotted underline whose definition (`workshop/labs/glossary.json`) shows on hover,
keyboard focus or a tap and goes on Escape. `action_cards.py` refuses a step whose term the
glossary lacks or whose list never names the card's button. Predict first
(`learning-checks.ts`) is informational only: a "Just for fun, not graded" chip with an (i)
beside its heading says, on hover, keyboard focus or a click, that any answer continues, nothing is graded
and the answer stays in this browser. It never holds Start incident, the comparison or Finish,
which run with or without a prediction. Once the step is done the card says "You predicted: ..."
or "You skipped the prediction." and what happened. Choose the fix stays a gate, marked "Opens
this step": it opens the repair only for the repair you trust, and a wrong pick says why.
Every task reads the same way: its heading with Help, its steps, one at a time, then the Do next
bar. A finished step is one row with its result on the right (Customer impact: "Healthy traffic
running", "Order confirmed", "Incident live: Maya's checkout fails"). A step's
result lives in its own card (Submit's report, Finish's receipt and Finish the lab's evidence),
Evaluate's headline follows the run steps, and **What your skill
changed** is Evaluate's left panel from the start (one switch also shows How it breaks, the
**Trace** and grader.py) (the seven checks by name before the run, each
column filling as its run is graded, a check's lesson only once a column has a result); when the
comparison finishes it shows each check without and with the skill, a line of what the check
teaches, the result over all seven, how far one comparison goes and Your executed recovery. A
result opens its reviewers' quotes in Scorecards. The right column holds only the steps: once
the comparison finishes, What your skill changed opens on the result's sentence and the seven
checks as one even grid of chips (`check-chips.tsx`), the flips first, above the table, with the
Scorecards, Copy as Markdown and the comparison's identity under it.
The **Trace** (`trace-view.tsx`, logic in `trace.ts`) reads the agent's calls, one poll: while the comparison runs, Without skill on the left and With skill on the right
(whichever ran first: the first run alternates by pair and with your earlier comparisons), the one
investigating opening on its thinking line (one small orange dot, still under reduced motion, and how
long since its last call and which tool that was) (a line above both lanes says which run investigates and which waits, and the
investigating lane reads "Investigating…" with its elapsed time), then its newest call, the earlier ones
folded under it as Claude.ai folds an agent's steps, and a run not investigating folded to its
count; after both answered, the seven
checks, the chosen one's results without and with the skill in a folded row, both final answers
shown whole with every reviewer quote marked green or red (exact substrings only, each naming its
checks and grade on hover and focus), then each run's investigation and the answer's shape,
folded. A finished run's calls carry the SQL only of the calls this browser read live, paired by
tool and result line, never by position; a call the Runtime refused before the Gateway reads "SQL
not recorded". Evaluate's tour rings the Trace.
Each task's introduction moves to its Go deeper.

- **Storefront:** a customer's shop that is the same on every day of the week. Its home
  asks **What are you craving?** over search and craving photographs; the full menu, bag,
  optional promotions and persisted order tracker stay available. The labelled **Workshop**
  strip under the header has two steps: **Use Maya's prepared order** (Omar's or Alex's on the
  other days) fills the bag with the lab's prepared meal, with the storefront's code GAMEDAY40 already applied
  (the participant can remove it), and opens it, asking before it replaces
  a bag that holds something else; **Place your order, then return to the Incident Lab**. The
  order is a warm-up on the healthy store: Lab 1 places the customer's order again through the
  live run, and its Place order card says so. A finished step carries a green check and the
  current one is marked; once the order is placed both are green. **Open Incident Lab** (**Back to Incident Lab**
  once a lab page has been opened in this browser; a browser that refuses storage keeps the first
  wording, and its lab pages still render) sits at its right; cart and tracking show the same button beside their page
  heading only while the strip is hidden, so it is never on screen twice. Return links use the
  prepared bag or matching confirmed order's lab, then the last lab visited, else the hub.
  **Place order** submits checkout. On a phone the strip folds to one line, "Workshop: step 1
  of 2" or "Workshop: done", that opens to the steps. **Hide workshop steps** and the footer's **Show workshop
  steps** toggle it, applied before first paint. When the participant's own order ends, the
  page after the bag raises a note at the bottom right with the customer's photo and what the
  order recorded; a confirmed
  order's note leaves after six seconds, and one that failed stays with the same link
  and **Dismiss**. The tracker offers **Continue to
  Midweek Munch**, **Continue to Friday Frenzy** or **Continue to Super Bowl Sunday** for a
  prepared order; an ordinary order keeps **Start Midweek Munch**. The header's **Incident
  Lab** link and hub remain available without ordering.
- **Incident Lab:** use **Incident Lab**, **Skills** and **Lab reference** (**Reference** below 640 px, where the header keeps to two rows). Older bookmarks
  redirect to these current destinations. **Incident Lab** lists the three labs with one pill,
  **Start Midweek Munch** for a participant arriving from their first order, and moves to the
  next lab as this browser gathers evidence. Once any lab has a result, **Your week so far** sits
  between the introduction and the labs; a lab's comparison counts there only while its
  `SKILL.md` is the skill it ran with, and each total turns green only in full (3 of 3 recovered,
  21 of 21 checks with the skills, every incomplete fix rejected). **Skills** opens on the participant's current lab
  (`?lab=`, else the lab opened last, else Midweek): each lab's row leads with its skill's name
  and description, read from the front matter of the lab's `SKILL.scaffold.md` (the same read
  Write skill uses), with the day, the lab and what you write beneath. Open, a row shows one line
  for **Your SKILL.md** as saved (when, its lint state, its path and **Edit in Write skill**),
  **You write** with the sections to write first (what good looks like, Written or Still TODO,
  each opening to its saved text, the scaffold's while the file cannot be read), the prefilled
  sections folded into one line that names them, then the scaffold and runbook as two cards and
  the **Solution skill** as one row that stays closed until opened and says it is the solution,
  not yours: copying it makes the comparison score the solution. One note under the rows, shown
  while a row is open, says how to write, compare and re-compare.
  Write skill's panel marks each section to write **Still TODO**, **Needs a fix** or **Ready to
  check** from its hints. **Lab reference** is folded cards under three plain headings, each with what it is for and
  how much it holds, opened by a click, a search or an address. Do the next thing holds the
  stuck answers, the six steps, the terminal commands and the read-only diagnosis; Understand a
  result the grades, the evidence, what each lab evaluates and the Cedar policy; Look something up
  the files, the terms and the incidents. The six steps are the app's buttons and
  panels as they do them (the step open in the current lab reads **You're here**); the terminal
  equivalents for the current lab fold under **Terminal equivalents** with copy buttons; the
  grades, evidence and incidents are pinned to
  `docs/evaluation-metrics.md` and `AGENTS.md`, with anchors `#steps`, `#evidence`, `#grades`,
  `#commands`, `#files`, `#sql`, `#evals`, `#policy`, `#incidents` and `#troubleshooting`; each
  lab's published reference run stays under **Compare with a reference run** on Return to
  customer, separate from the participant's work, and is not drawn when none is published. Each task's right column is its cards from `labs/<NN>/actions.json`.
  Customer impact frames its three controls as cards. **Capture this incident**
  (`loop-capture`) runs by itself once the order Start incident tries confirms the symptom
  (`use-relay-run.ts`, held by `ImpactStep` so a folding card never loses a running capture); it
  is a row of its own, optional, only when that run did not finish. Friday's and Sunday's advanced incident starts sit in a folded **Advanced
  track**, each with its confirmation. A card names where it happens only for a step done in
  Code Editor.
- **The step view:** each lab is one customer story in six steps beside a constant customer
  map. The desktop frame fills the window at any width with 32 px gutters; the step column takes
  52% less the gap, as the 48% map column always left it, up to 48 rem, and every pixel past that
  goes to the left panel. The
  live order and incident controls sit in the right-hand Customer impact task, giving the map the full left
  pane's height. Customer impact's Go deeper holds the incident in engineering terms: the
  cause, the full mechanism, diagnostic clues, required observations, the live inspection
  command and source files (`workshop/live/<lab>_runtime.py` and `scripts/workshop.py`); the fix
  and its recovery proof are in Return to customer's Go deeper, so the first task stays on the
  symptom. They come from the canonical scenario JSON and describe expectations, not live
  monitoring. The right column says each thing once: Start traffic and Place order carry no line
  under their buttons, Start incident has no Do this list (the Predict first chip says it is
  optional, the Do next bar says to move on), its one line names what the run costs, never the
  repair, and Reset the run is one quiet line.
  At the foot of each task, **What you ran** (terminal palette, newest four commands, each as a
  participant would type it: the app's own `--expected-run` and `--customer-request-id` flags are
  left out of the display, and the journal record keeps them) offers
  **Open run journal** (a `<dialog>` with All, Commands, Files and Policy, and **Download
  journal**), the grader playground once Midweek's first check opens it, both answers once a
  comparison is in, and the `watch` command.
  Customer view shows recorded current-run checkout evidence and actual incident controls.
  In the Trace, a tool error reads "Tool error, the agent carried on": it is the tool's answer to
  a call it could not run, such as a query the read-only guard refuses, not a failed run. Once
  any run has one, a line under the runs says so in plain sight ("Tool errors are expected. Most
  are the guardrails at work: ..."); on the 25 October event 24 of 31 tool errors in 382 calls
  were the statistics-only login or the SQL guard refusing a call, and 7 were the agent's own
  slips (an unsupported grouping, a function that does not exist), each followed by another
  call. The live lanes no longer count the Runtime adapter's own `describe_target` read, made
  before the agent starts, as one of the agent's calls (`observe.RUNTIME_OWN_TOOLS`), so a lane
  and its run's stats agree.
  Reviewers are named as people know them (`judgeName`: Claude Opus 5, Claude Sonnet 5), and
  their quotes show without Markdown markers (`plainQuote`), as the answers do. Prove recovery's
  requirement list shows what a requirement reads only on the TODO being written, and on every
  requirement once none is open. A requirement's tick or cross keeps its size beside a long evidence path
  (`recovery-split.tsx`). Start incident's tracker and the line under it agree: Friday usually
  about 3 min (2 to 4 minutes), Sunday about 1 min 30 s (1 to 2 minutes), measured on the 25 and 26
  October events, as Midweek's about 3 min (3 to 4 minutes); the Run live comparison step says
  about 5 minutes (Sunday 7). A repair that took under a second reads "under 1 s", never 0:00, and
  the receipt names Midweek's restarted service as the menu app service. Live signal tiles keep their CloudWatch source as a hover title, and Choose the fix says its rule once,
  beside its held button.
  The page reads `eval-loop.json`, the run journal and the authored files from the host every
  15 seconds while visible (`LabWorkProvider`), and at once after each action; a stale package
  or grader shows one alert at the top of the task column. The record's `freeze_stale` says the
  freeze itself no longer matches what it binds (freeze again); `stale` alone can mean only that
  graded answers or a decision were made under an earlier freeze, which leaves a new freeze usable
  for a new comparison (`frozenFile`). A freeze bound to an earlier run's capture is stale too
(`capture_current` false), so a new run asks for the freeze again, and Evaluate's message links
to Write skill. There is no learning-record upload
  or import.
  The desktop map stays open through the
  working steps; on a phone it starts folded to its bar in every task, so the bar's summary of the
  customers comes first and the step's action shows without scrolling past the map.
  **Show map** or **Hide map** holds for that visit to the lab. A finished comparison
  opens Evaluate on its result, and Return offers **Continue** only after **Finish**. The global header carries the week's three
  labs. The title row's corner says whether the lab has a live run (`RunPill`: **Run live** with a breathing green dot while its services run), and the lab switcher is stretched, each day with its customer's photo and first name. The first lab visit opens **Lab 101** (`lab-101.tsx`, copy in `guide-copy.ts`): the lead
  customer now beside the RECOVERED goal, the six steps, who does what (the agent and the two
  reviewers with the plain label Claude, you, Aurora PostgreSQL with its service icon), six words whose
  backs are the glossary's definitions, and the five marks (Done, Working as the orange live dot
  the lab draws on everything running, Not proven yet in amber, Failed and Not yet); the title
  row's **Guide** menu holds it and How it works. Start incident's running stage and waiting
  conditions use that same live dot, as the progress tracker does.
  Each task's first visit opens its introduction (`task-intro.tsx`; once for the whole workshop, not once per lab): its place, one line, its first
  three steps, and **Show me around**, a spotlight tour (`spotlight.tsx`, `tours.ts`) that dims the
  page and rings one `data-tour` target at a time, or **Skip, get started**. The storefront rings the
  prepared order once. Guides open by themselves only once (`guides.ts`, localStorage) and never
  under `navigator.webdriver`, so the browser suites see the lab as before; `agenteats-guides=on`
  brings them back there. Customer impact opens on **Now** beside **Your goal** (`now-goal.tsx`,
  the map's `observedView` words) and four **Live signals** (`signal-tiles.tsx`) from
  `GET /agenteats/workspace/<lab>/signals` (`workspace_signals.py`): CloudWatch and the run's own
  test orders, each with why it matters, neutral until the incident is established so no tile
  answers Predict first, never green. CloudWatch tiles start at the run's own start, so a new
  run says No data yet instead of showing the last run, and the page reads them again as soon
  as the incident is established. Write skill writes step by step: one step already written
  is shown first as a worked example with a note on each part (Midweek's step 1; for Friday and
  Sunday the prefilled step nearest theirs), then each step you write is decided first, its
  questions asked together as pills from the runbook's choices with a wrong one red and its reason (a short tour first, Your SKILL.md starting with Part 4), and
  the step filling in live in Your SKILL.md (the card's "What your step means" is gone since 25 November 2026), each step saved as the reference wording beside the
  skill's parts growing live; Midweek's rubric form adds **Start from my Validation**, Friday's and Sunday's **Start from my step**. Evaluate's guess card has a clue from the run and three starting
  options (`diagnosis.ts`), each check names the part of `SKILL.md` it reads (`check-origins.ts`),
  and a check that changed opens **Why?** with both runs' quotes and reasons. Prove recovery offers
  each TODO as three or four conditions (`workshop/exercises/recovery-todos.json`, checked against
  the real practice cases by `test_recovery_todos.py`). Operate lists **Your repair order**
  (`repair-order.ts`) under its steps and Return to customer answers the customer in their own words, from the
  receipt, beside the receipt's snapshot.
  Each lab folder's `behind-the-incident.md` (opened in Code Editor from the guide's Deep dive)
  quotes the code Start incident runs, the owners, how the run proves the incident, how the repair
  works and what Finish checks, with tips for staging a similar fault; `test_behind_the_incident.py` keeps every excerpt
  equal to the lines it cites.
  From the title row's **Guide** menu, **How it works** opens the lab's primer (`primer.ts`): the agent
  without any skill on the lab's own incident, lines quoted from a scaffold section the
  participant does not write, the agent with that scaffold, then what the participant writes and
  why, with the lab's glossary at its foot. Both answers are illustrations, and the check of the
  participant's own rubric line only ever fails there (`primer.test.ts`, which also refuses any
  six-word run of the solution skill). **Lab N of 3** and **Scenario card** opens the lab's scenario card
  from `scenarios.json`: the customer and symptom, what is going on, the tempting fix, your path through
  the six tasks and when you are done, then a row with the day and time box, the blast radius and what
  carries over. It has two columns from 1024 px and one below.
  Each task's Help sheet holds **Stuck?** (the task's most useful written question: its answer,
  a **Try this next** action, the exact commands to copy where it needs them and a source to read;
  it never calls a model, reads the participant's files or writes an authored section), **Your
  commands**, **Go deeper** and **Get help with this lab**. When the lab's own order fails after
  Start incident, or a RECOVERED receipt brings checkout back, a note rises at the foot of the
  screen with the customer's photo, what the order recorded, **See Maya's order** (which opens
  Start incident's card, where the order and its capture are) and **Dismiss** (`order-toast.tsx`,
  built only from the run's own records; a failure stays until dismissed, a recovery leaves after
  six seconds, and browser automation sees none unless `agenteats-guides` is `on`). The week
  switcher shows each lab's customer photo beside its day. A part of a card, such as a loader or a result, sits flat on the card under
  a hairline.
  Each task has its own left panel: the map in Customer impact, the receipt's snapshot above the
  map in Return, the participant's
  `SKILL.md` as an editor in Write skill, what the recovery check reads in
  Prove recovery, How it breaks in Operate, and in Evaluate the checks table with one switch to How it
  breaks and grader.py, each under a title row level with
  the task's heading and as deep as its row, so from 1280 px each panel's first card starts level
  with the task's first step in all six tasks. How it breaks follows the
  run's newest test order hop by hop (Midweek: each service's newest checkout, the checkout
  service first; Friday and Sunday: the participant's order), from the mechanism route, read every two
  seconds while it is shown. Each hop has the stepper's marks and motion, and a bar on a log
  axis from 0.01 ms to 10 s only for a time the run recorded; a phase chip reads HEALTHY,
  INCIDENT, FIX SAVED, NOT PROVEN YET or RECOVERED, and **Read it** says what the picture
  means. Under NOT PROVEN YET an order from before the repair is not drawn: the path waits for
  a newer order, and Read it says what places one. Sunday's view also carries the dead-tuple
  `series` its lane recorded (`observe.superbowl_series`: the healthy window's VACUUM, the newest
  three VACUUM passes before the release, the count at the release and the newest four passes
  after it), drawn with the receipt's bars (`count-bars.tsx`) against finish's rule, half the
  count at the release; a count above the rule is yellow and none is green, which stays for the
  receipt. Midweek and Friday record their incident's samples only and carry no series.
  **Observability**, in the title row of How it breaks and of What your skill changed,
  opens three links, each to a new tab in the AWS console as your workshop console role, under a
  first line that says to sign in first from the Workshop Studio Event Dashboard's Open AWS
  console: CloudWatch metrics (the writer's and, in
  Midweek, the RDS Proxy's, with the Proxy pin ratio, `100*m1/m2` over
  `DatabaseConnectionsCurrentlySessionPinned` and the Proxy's `DatabaseConnections`, on the right
  axis), Database Insights (Advanced) and GenAI Observability. Each is a text link with one short
  line on what it shows of this lab's incident and, under it, the names to look for in small
  muted type, such as `DatabaseConnectionsCurrentlySessionPinned`, `Lock:Transactionid`,
  `OldestReplicationSlotLag` and `aws/spans`. Only the Observability button itself is filled in
  the action colour beside a step's own action. From 1024 px Prove recovery and Operate open on their panel until the
  participant chooses; the choice holds for the visit. Below 1024 px the pane keeps Customers
  until chosen. Under the map, **Customer pulse** shows
  one fictional post from the selected customer, or the lab's lead, labelled as an illustrative
  post, not from the participant's run, in the view the map shows (a customer **Your run** has
  not checked has none); it reads as recovered only when the participant's own RECOVERED receipt
  restores the map. From
  1024 px, a short window or enlarged text hides the pulse so the map keeps its height.
  Under the lab's name, the progress bar
  marks a step done only from evidence this browser holds: **Next** on Customer impact on the
  current run (a new run or **Reset the run**, here or in a terminal, reopens it), a loaded
  `SKILL.md` that passes lint with a current freeze of the rubric, a comparison finished for the
  current run (known before
  `finish`, from the receipt route's missing answer), a passing report of the current
  `evaluator.py`, the current run's RECOVERED receipt, and **Finish** on that run. A done step's
  check is ink; only Operate's RECOVERED receipt and the finished lab are proofs, so only they
  turn green. A NOT PROVEN receipt marks Operate red. A reload restores Write skill and Prove recovery only after
  reading the same `SKILL.md` and `evaluator.py` again, with the lint that read returns; a
  changed file says so. `?step=` opens a step; without it the page says "Reading your
  progress…", then opens the first step not done; after 3 seconds of slow reads it shows
  Customer impact until they answer, then moves on, and says so, unless the participant has
  chosen a step. The header's link to the open lab opens the first step not done again, and
  every step stays open to the participant. **Finish** needs the confirmed current
  run's RECOVERED receipt; a receipt whose run the page could not confirm restores no customer
  and reads **Run not confirmed**. Each step ends with **Next**,
  quiet until the step is done. Task 6 shows **Your receipt** before the **Recorded
  reference**.
- **All three notebooks:** the six tasks above, driven by the lab's manifest and scaffold,
  with Submit's report and Finish's receipt shown in their cards by themselves, and **Import your lab
  report** and **Import your live recovery receipt** as folded fallbacks. The loaders need the Cognito sign-in of an isolated deployment; otherwise
  they read "Sign in to load your files." and the imports remain. A lab joins this flow when its
  `labs/<NN-lab>/lab.json` and `SKILL.scaffold.md` ship; all three do. The comparison
  fills its tables in the app and links each arm to its trace; the lab report from
  `workshop.py submit` carries the recovery check results. Changes to a skill or recovery check cannot inherit a
  pass from a different draft.
- **Operate:** `labs/<NN-lab>/live-operations.md` drives each lane. On Friday, watch Policy
  refuse terminating the payout job, then ask its owner to checkpoint. On Sunday, repair the
  consumer and release the horizon through their owners, then vacuum.

Use the [current visual reference](docs/media/README.md), captured from the actual
application build. Preserve historical
receipt dates in screenshots and captions. Architecture drawings must distinguish
participant comparison/practice from the separate recorded recovery path.

## Room flow

| Time | Segment | Observable checkpoint |
|---|---|---|
| 0-15 minutes | Opening slides | The question, the six-task loop, the platform, the evaluation and the week at a glance. |
| 15-25 | Setup: sign in, two terminal checks; the storefront order is optional | The three tools open and a clear distinction between the three evidence surfaces. |
| 25-60 | Midweek Munch | Matched comparison with traces, durable configuration/restart proof requirements, imported recovery check report, a live receipt. |
| 60-80 | Friday Frenzy | Protected/permitted/unknown decisions, quoted model answers, a policy-refused termination of the payout job, the owner's own checkpoint, and a live receipt that proves the restaurant was paid exactly once. |
| 80-115 | Super Bowl Sunday | Preserved stream position, a consumer repaired and a horizon released by their owners and then vacuumed, contrast cases and complete order/kitchen reconciliation. |
| 115-120 | Wrap-up | Saved reports, failures/disputes and the kit; release evidence, the remaining gates and the production readiness review are the Wrap-up's deep dive. |

These are planning budgets. A timed human fresh-event rehearsal remains required; the
compound Sunday lane has 35 minutes, including 11 for diagnosis and comparison, with the
recovery check's 4 overlapping it, and 12 for live operations. The faster judging has not been re-measured. Sunday's
`checkout` must begin within 3 hours 55 minutes 58 seconds of `start` and `finish` within 3
hours 57 minutes 30 seconds, because workers stop 4 hours after `start`. Repairing 20 minutes after
`inject` is fine locally: a 14,867-order backlog was queued and ticketed within 20 seconds;
Aurora's drain at that backlog is unmeasured, and a slower drain lengthens the `checkout`
probe's wait rather than failing it.
Participants can work on the recovery check while model calls run. If access or latency
blocks a model call, use the visibly labeled recorded reference and record that
no participant comparison completed; do not substitute it as a fresh run.

## Recovery at the table

| Symptom | Action |
|---|---|
| Sign-in repeatedly fails or the session expires | The server renews the one-hour access token by itself with the day-long refresh token. If a request is still refused as signed out (401), the page says "Your sign-in ended. Sign in again; your lab work and live run are kept." with **Sign in again**, which returns to the same lab and step; files and the live run are on the host and are not lost. Escalate the event account if it persists. Keep authentication enabled. |
| Code Editor link is unavailable | Check the event's CodeEditorURL and private runtime `WORKSHOP_CODE_EDITOR_URL` configuration. The URL is supplied to an authenticated server redirect; never put its token in public build variables. |
| **Order history unavailable** | Retry, then check backend reachability and service health. This state does not mean no order exists. |
| Checkout response is lost | Retry the same request. Idempotency recovers the committed receipt; do not deliberately create a new request to bypass uncertainty. |
| **Evidence unavailable** or **Not run** | Inspect backend/receipt configuration if appropriate. Continue the comparison and practice with their separate evidence labels. |
| A return link is truncated | Download the matching report and use its import control. Preserve the previous valid result. |
| "Sign in to load your files." beside a load button | The loaders answer only a Cognito sign-in. Sign in again; an anonymous local session never reads workspace files. If loads still fail after signing in again, the host lacks `WORKSHOP_AGENTCORE_RUNTIME_ARN` or `WORKSHOP_ISOLATED_PARTICIPANT_DEPLOYMENT`; tell the facilitator and use the file import. |
| "Your `SKILL.md` is too large to send (over 65,536 bytes)." after **Run live comparison** | The comparison request, skill included, must fit the relay's 65,536 bytes, and a long skill in a multi-byte script can exceed that within 32,000 characters. Nothing was sent. Shorten `SKILL.md` in Code Editor, then select **Run live comparison** again. |
| "AgentEats could not read that file safely." after a load | The backend refused the file: something in `my-work/<NN-lab>/` is a symlink, a hard link, not a regular file, too large, or not UTF-8. Use the file import instead; never replace workspace files with links. |
| `STOP: Files changed after freeze` | Keep prior results and run `workshop.py submit <lab>` again. |
| `STOP: finish needs the recovery check you froze and passed regression with` after `live <lab> finish` | In the app the card shows the line whole (the journal keeps a STOP line up to 600 characters), says "Your evaluator.py changed after Submit. Submit it again, then finish." and offers **Go to Submit**; Operate already says "Submit again first" when the saved evaluator.py has no passing Submit (Operate and every save of the evaluator re-read the report). Nothing was stopped and the run continues. Run `workshop.py submit <lab>`. If it fails, fix `evaluator.py` (or run `workshop.py solution <lab>` to apply the solution recovery check) and run `submit` again. Then run `live <lab> finish` again. |
| `FAIL evaluator_matches_freeze` after `live <lab> finish` | `evaluator.py` changed while `finish` ran, so the frozen recovery check did not judge the run and it is `NOT PROVEN`. Freeze, rerun regression, then start a new live run and finish it. |
| `STOP: No checks match your current files` | Run checks against the actual current files before exporting. |
| Syntax error or damaged workshop markers | Compare the supplied function boundary, run `solution <lab>`, which saves your files first and restores the marked block. |
| `STOP: live friday is not enabled on this host.` (or `superbowl`) | The event predates Studio build `ba154941`, which publishes the patch that enables the Friday and Sunday lanes. Record it for the maintainer; do not set the variable by hand, because those lanes also need the RDS CA bundle and the Gateway settings the patch adds. |
| `STOP: Your Sunday comparison is still running ...` after `live friday start` (or another lab pair) | One live incident runs at a time: a start stops the other lab's run, but not while that lab's comparison runs. Wait for the comparison to finish, then start again. Nothing was changed. |
| `STOP: Your Midweek run midweek-... is still live and not finished ...` after `live friday start` (or another lab pair) | One live incident runs at a time, and a start never ends another lab's unfinished run: finishing that lab later would need its incident started again. Finish it, or end it with the named `live <lab> stop` (in the app, the Start traffic card's **End Midweek's run**, or that lab's Reset, then Reset the run), then start again. Nothing was changed. A finished run is stopped by itself, with a `Note:` line. |
| `STOP: Your Friday run friday-... is still running and could not be stopped (...)` | The other lab's `stop` was refused, usually because one of its commands holds its lock. Try again in a minute, or run the named `live <lab> stop`. Nothing was changed. |
| `STOP: <worker> did not stop; every other worker did.` after `live <lab> stop` or `finish` | Every other worker stopped and Friday's containment was lifted. Run `live <lab> stop` again; if the worker still does not stop, keep its log from the run folder and escalate. Never kill it by hand. |
| `Refused by policy: DENIED: ...` after `terminate --owner settlement` | Expected. Nothing was terminated. The printed refusal line and the receipt's `DENIED` entry are the participant's evidence of it. Continue with `checkpoint`. |
| `Gateway call failed: UNAVAILABLE: ...` after a repair control | The Gateway call failed, so no layer decided and nothing ran. It is not a policy refusal. Run the control again; if it repeats, check the Gateway's log group and the host's credentials. |
| A live command stops with `server certificate ... does not match host name` | `PGHOST` must be the writer endpoint the certificate names, not an IP address or an alias. Never lower the mode, unset the root or set the development-only `DAT432_DEV_PLAINTEXT_HOST` to get past it. An event built before Studio build `ba154941`, which publishes the patch that installs the RDS CA bundle, has an `.env` that sets `PGSSLMODE=require`, which Midweek uses as given and the Friday and Sunday lanes refuse. |
| A comparison arm's trace link or the GenAI Observability page reports access denied | A Studio event's participant policy grants the trace reads only from Studio build `ba154941`, which publishes the Studio patch; the source preview's grants only those listed in the [live comparison guide](docs/live-agent-comparison.md). Record the denied action for the maintainer; never widen the participant role at the table. |
| A model review rejects an unsupported quote | Keep the failed review. Follow the documented supported retry for the missing review; never invent a passing grade. |

The [exercise guide](docs/workshop-exercises.md) and Studio troubleshooting carry
copyable commands and reference implementations. Do not improvise IAM changes,
public database access, policy bypasses, model swaps or claims of recovery.

## Known limitations

- **A slow Bedrock model start can fail a fresh account's bootstrap.** On the 2 November 2026 test event one of five accounts got `ServiceUnavailableException` for the judge model for about three minutes, and preflight (then 2.5 minutes) gave up. The host now sends one 1-token request to each pinned model when it starts, preflight waits up to 10 minutes for activation (at least 2 minutes for each check), and the bootstrap sends one failure to CloudFormation, with the stage and error name. The cause of the original refusal is unknown, and a refusal longer than that still fails the stack.
- **`psql` is read-only by default, not by force.** `workshop.py psql <lab>` signs in with the host's admin login and passes `default_transaction_read_only=on`, a 15-second `statement_timeout`, a 1-second `lock_timeout` and a 60-second `idle_in_transaction_session_timeout` as startup options, so a typed `CREATE TABLE` or `DELETE` fails. A participant can still `SET` the defaults back or open a bare `psql`, which has full rights; the guide says so. Proven locally and in CI against PostgreSQL 18 with the lanes' schemas; no event host has run it. `:pins` and `:headroom` read `MIDWEEK_PROXY_NAME` and `AWS_REGION` from the shell the command runs in and say when either is unset. The session is refused while a comparison runs and writes no journal record. `--inspect` with no live run stops and says to start one: on the 21 October 2026 test event it otherwise failed on Midweek's table, which a cluster has only after the lab's first run.
- **`watch` and the agent's spans.** `watch` reads the agent's spans through Logs Insights on
  `aws/spans` (the Code Editor instance role's read grant, Studio `5f99447`). One development-
  account Midweek pair measured delivery lag at a 0.17 s minimum, 2.59 s median and 4.89 s maximum
  (not an event). If the host cannot read them the line says 'unavailable on this host', and each
  run's calls appear once it answers. CloudWatch Database Insights shows the agent's SQL meanwhile.
  The app's **Trace** reads the same spans through the backend. In the 11
  October test event the calls arrived 0.2 to 5.1 s late but carried no SQL or result: Strands'
  `execute_tool` span records neither, and the MCP client span nested in it records both (the
  result as a `CallToolResult` repr). `outermost` now takes them from the nested span and
  `span_output` reads the repr's text blocks; the second test event that night showed each call's
  SQL and result on the deployed Runtime.
  On the 8 December test event the live Trace showed rows named only "tool" and counted one more
  call than the result card: the Gateway service's own span (`AgentCore.Gateway.InvokeTool`) matched
  the spans query through its `execute_tool_latency_ms` attribute, names no tool in
  `gen_ai.tool.name`, and can reach CloudWatch before the Runtime's spans. `parse_span` now drops
  any span that names no tool (one that fails `TOOL` after the `___` split), the Gateway span being
  the case seen on that event, so every row is a Strands or MCP client span and names its tool.
  Delivery lag is now measured from the Strands and MCP client spans.
- **The coding coach steers; it does not fence.** Claude Code in the Code Editor terminal reads
  `workshop/coach/CLAUDE.md` as its guardrails and `workshop/coach/settings.json` as deny rules
  and manual mode (Claude Code 2.1.306 otherwise starts in auto mode, which runs commands without
  asking), but nothing isolates it: an `evaluator.py` it helps write runs with the host's access when
  `check`, `submit` or `finish` runs it. A failed install is recorded in
  `.local/readiness/coding-coach.json` and the labs carry on; a facilitator reads that file when
  a participant reports `claude: command not found`.
- **How it breaks and the Proxy's borrow timeout.** A Midweek order the RDS Proxy refuses after
  its `ConnectionBorrowTimeout` (`Timed-out waiting to acquire database connection.`, SQLSTATE
  `08000`, about 10 s after the pool handed over a connection) fails on the Proxy hop, with
  Aurora not reached (`observe.PROXY_BORROW_TIMEOUT`); it used to read as a failed commit on
  Aurora.
- **Latest hosted acceptance.** Studio build `b44f9cd5` deployed source `70b4d4e6`.
  The [new-event acceptance](docs/evidence/hosted-event-acceptance-2026-09-29.json) recovered Midweek 15/15, Friday 14/14 and Sunday 20/20.
  Cognito, workspace loaders, scorecards, automatic map phases and all three congratulations
  screens were exercised. The agent's logs tool succeeded in both Friday arms. Sunday's
  baseline timed out; its session was stopped, and its unknown usage and incomplete verdict
  were retained. The skill arm completed with a disputed procedure grade.
- **Next-deployment verification.** The tracker handoff, clearer instructions, larger hub
  portraits and Code Editor defaults have local validation. The trace page's service-map
  banner was reproduced: the source and Studio policies now include region-scoped
  `xray:GetServiceGraph`, verified with IAM simulation. The Runtime skips unused synchronous
  audit parsing that can block after generation; the event's exact stall remains unproven.
  Code Editor defaults were verified in the 6 October development deployment. A new event
  must still verify its own editor, banner removal and Sunday comparison.
- **Proofs still owed.** Comparisons beyond one pair; concurrency and model quotas; broader
  GenAI Observability pages; explicit user interruption (automatic session stop after Sunday's timeout succeeded).
- **Timed rehearsal owed.** No human has timed the combined flow on a fresh event. The
  6 October development comparisons alone took 423.9, 434.2 and 662.8 seconds (Midweek,
  Friday, Sunday). These machine timings omit participant reading, writing and review.
- **Eval loop on screen.** Every loop action is a card in the Incident Lab; the guides still
  list the loop as terminal commands until phase 6 rewrites them.
- **Sunday grading.** The fresh compound-case skill answer received seven agreed passes,
  but expert judge calibration and repeated private cases remain necessary. This does not
  requalify the earlier delivery-only reference skill.
- **Refusal source.** A receipt's `DENIED` entry does not say whether Cedar or the executor
  refused; the printed refusal line does, and so does Friday's gate evidence
  (`policy_allowed` is true only when the executor, not Policy, refused).
- **Managed evaluation experiment.** Phase 0 tests whether the backend judges can run as
  an AgentCore Evaluations code-based evaluator without changing their contract
  ([spec](docs/superpowers/specs/2026-10-03-managed-evaluation-experiment-design.md)). The
  experiment is optional maintainer research and does not block the workshop's existing
  comparison path. The Runtime writes its content-free completion record only
  when `AGENTEATS_COMPLETION_RECORD=1`, which only the experiment Runtime sets.

## Before opening the room

The desktop map fits its available column even with enlarged text, while the working
task scrolls independently beside it.
Its customer selector stays above the geographic labels.
The unavailable-map notice stays inside the tile without shrinking the customer controls.
Live controls wait for browser startup and the participant's verified run read.
Backend shutdown also waits for a cancelled lab action's cleanup.
Polling preserves a completion that races with the action's ownership release.

The public identity audit also refreshes archive hashes for redacted attribution,
with the original plan identity retained in the lock and study verdicts unchanged.

Use the final source/archive identity from the release receipt. After the
maintainer publishes the Studio assets/package and configures event DNS, verify
boot readiness, real Cognito/editor access, private writer/reader connectivity,
model permissions and the complete automated participant path. Inspect all guide
pages and downloads in the official renderer; local previews are bounded evidence.

Then conduct the separate human fresh-event rehearsal: time the full sequence,
use only the guides, retain expected starter failures and valid baseline successes,
exercise recovery, open one comparison arm's trace as a participant, save work and verify
account-appropriate cleanup and retained costs. An existing Aurora deployment, local browser
test or old recording does not complete that rehearsal.

Close with the three questions: Can the customer order after restart? Can the
blocker be released without repeating a payment? Did every missing kitchen ticket
arrive exactly once, and did the session table's pinned dead tuples go once the holder was
released? The answer must come from the appropriate evidence.

The [30 September local layout validation](docs/evidence/participant-layout-local-2026-09-30.json)
covers the numbered labs, workspace paths, guide rehearsal and production browser checks.
It does not establish a published Studio build or fresh-event acceptance.

The root [README](README.md) is the concise entry point; detailed implementation behavior
and maintainer commands are in the [maintenance guide](docs/repository-guide.md).

The retained runner-side Friday connection-storm scenario now fills the selected profile's
pool before starting its queued writer and releases the pool if startup fails. It is distinct
from the participant's payout-lock lab.
