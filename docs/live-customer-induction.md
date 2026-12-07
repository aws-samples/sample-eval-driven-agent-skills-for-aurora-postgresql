# Live customer induction

Customer impact begins the real lab live run. Its four buttons run, in order:

```text
.venv/bin/python scripts/workshop.py live <lab> start
.venv/bin/python scripts/workshop.py live <lab> checkout
.venv/bin/python scripts/workshop.py live <lab> inject
.venv/bin/python scripts/workshop.py live <lab> checkout
```

A fifth control, **Reset the run**, runs `live <lab> stop` on a started, incident-running or expired
run so a new run can start. Start incident and Reset each ask for a confirmation that states what they
do to the run.

`<lab>` is `midweek`, `friday` or `sunday`. The buttons run these commands on the event's
Code Editor host through the lab action relay, with the backend's own environment and the
request ID. The manual terminal route remains available, including `inspect` and `stop`. Only
the terminal offers advanced incident variants and the repair controls; `stop` is also
**Reset the run**. Earlier live runs must be stopped as the lab guide requires; Friday and
Sunday share the same schema.

The main customer order is a test request through the live run's actual
database path. No catalog price or payment is claimed. The optional storefront
bag remains a separate commerce order and cannot reproduce these incidents.

| Lab | What inject actually changes | Customer attempt |
|---|---|---|
| Midweek | Enables the redundant session SET in service A; pinned connections exhaust the shared Proxy budget. | Service B's fresh probe fails; independently query for its committed Aurora row. |
| Friday | Starts the weekly payout owner that holds Red Hook Wings' row while its provider stalls. | A fresh checkout waits on the transaction lock and errors; verify that no row committed. |
| Sunday | Switches order schema to version 2, breaking the consumer compatibility gate; starts the writer's horizon-holding export. | A fresh order commits, but its bounded kitchen acknowledgement wait observes no ticket. |

Read the mechanism, diagnostics and full recovery requirements in
[scenarios.md](scenarios.md). A single attempt establishes neither provider
reconciliation, slot preservation, vacuum cleanup nor full customer recovery.
Evaluate must use the same active run. The 4-hour lifetime begins at
start; the new sequence needs a timed human rehearsal.

## Endpoint and evidence contract

The frontend relays GET `/agenteats/workspace/<lab>/customer`, POST
`/agenteats/workspace/<lab>/actions` and GET `/agenteats/workspace/<lab>/actions/<request>`
to `backend/workshop_backend/lab_actions.py`. All require the configured API key, an isolated
single-participant deployment and a Cognito access token verified for the relay's subject.
Anonymous preview identities cannot operate or read customer evidence. `live` actions also
require Linux and `WORKSHOP_LIVE_<LAB>=1`; the CLI retains its complete preflight checks. The
relay sanitizes every error answer except the action routes' own fixed 403, 409 and 422 refusals
(`ACTION_REFUSALS` in `relay-contract.ts`, pinned both ways to the backend by
`relay.test.ts`), so "Inspect the current run before this action" or "Live controls require
the provisioned Code Editor host" reaches the participant instead of a generic line. The
relay no longer forwards the retired evidence-replay routes (`agenteats/workshop/*`); their
backend routes remain for maintainers behind the API key.

POST accepts only `{request_id, action, expected_run_id, params}`. `action` is a registered
action ID; the Customer impact buttons send `live-start`, `live-inject`, `live-checkout` and
`live-stop`. Start needs a run with no recorded workers (`none`, `stopped`, `finished`); an
expired run must be reset first, because the CLI refuses to start over workers it still
records. Stop needs a `started`, `incident` or `expired` run. The server stores each UUID in
`my-work/.lab-actions/` before launching a fixed subprocess argument vector with no shell. The
CLI checks `--expected-run` under its normal exclusive command lock and writes one run journal
record naming the request (`WORKSHOP_REQUEST_ID`); the answer is built from that record. A
second app process cannot launch a lock-taking command for the lab while the store's lease is
held. Arbitrary arguments, environments and scripts are never accepted. For checkout, the app
also supplies `--customer-request-id`; the resulting probe records that UUID so a subsequent
terminal checkout cannot substitute for the button's order.

Commands run asynchronously within their registered limit (ten minutes for `live` verbs). A
Sunday checkout the app starts waits at most 480 seconds for its kitchen ticket
(`APP_TICKET_WAIT_SECONDS`), so a draining backlog ends as a recorded result inside that limit;
a terminal checkout keeps the full wait. The browser polls GET and
does not retry POST automatically. A repeated UUID returns its prior result;
changed bindings are refused. A running record after backend restart is unknown,
and is never re-executed. An operator must inspect such a run in Code Editor.
On shutdown or timeout, the CLI parent is terminated and the outcome stays unknown;
owned workload workers retain their existing lifetime and terminal stop path.

GET projects at most twelve probes from the current run's state. It checks run and
order identity, integer row/ticket counts, outcome, timestamp and SQLSTATE. It
never returns raw subprocess output, database errors, connection properties or
credentials. The one exception is a refused command's last `STOP:` line, returned as the
job's `reason` only when it is at most 300 characters and no class of
`workshop/live/receipt-free-text.json` matches it; a path, host, endpoint, identifier or
credential withholds the whole line. Each job also returns its `started_at` and the run it
was bound to, so a refused inject is never attributed to a newer run. New probes record before/after the incident; older probes with no phase
remain unclassified. Results are recorded observations, not a fresh health probe.
Missing, malformed or unsafe files establish nothing. UI labels distinguish
checkout ERROR from COMMITTED with no kitchen ticket. The independent recovery
receipt and gate remain required in subsequent steps.

Local tests use temporary participant files and controlled subprocess results.
They validate authorization, command binding, ambiguity, retry and evidence
projection without AWS. Running all four app actions against event Aurora remains
a deployment acceptance check; local screenshots do not prove it.
