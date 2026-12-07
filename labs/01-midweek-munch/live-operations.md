# Midweek: operate Aurora and prove the repair

Run this in the provisioned Code Editor terminal at `/workshop`. The Incident Lab's
**1 Customer impact** buttons run the same `start`, `checkout`, `inject` and `stop`
commands. Start the incident before running your live comparison in AgentEats. Complete recovery check
practice before applying the repair. These `live midweek` commands operate this
event's Aurora writer through a dedicated RDS Proxy. On a host without
`WORKSHOP_LIVE_MIDWEEK=1`, every command stops with
`STOP: live midweek is not enabled on this host.` and exit code 2.

The traffic inserts run-tagged test orders into
`midweek.checkout_orders`. It is an isolated checkout experiment, not
the storefront's order table. The opening storefront order and the app's archived
recovery receipt remain separate. Do not describe this run as their recovery.
The participant applies the repair; the model does not execute it.

The two services answer `/status` and `/control` on loopback ports 18081 and 18082 without
a key: the live run checks that each answer names this run and service, but any process on
the Code Editor host could send a control. That was scoped out on purpose, because the host
runs one participant's own processes (definition section 6.1). The Friday and Sunday
owners, whose controls act on another owner's work, require a per-run key.

**Already started the traffic and the incident from the app?** Do not run `start` or `inject` again: `start`
refuses while a run is live, and a run takes one `inject`. Confirm the run, set its variable,
and go to section 3. The inspection commands in sections 1 and 2 work on that run as written.

```bash
.venv/bin/python scripts/workshop.py status midweek
MIDWEEK_RUN=$(cat my-work/01-midweek-munch/live/current.txt)
```

`status` prints `Live run <run>: incident established.` when the run is ready.

| Current status | Next action |
|---|---|
| Incident established, workers active | Reuse this run. Go to section 3; do not start or inject again. |
| Healthy traffic, incident not yet started | Complete section 2 once, then confirm the failed order. |
| Workers expired, stopped, or incident inconclusive | Follow **Workers expired, or starting over** below in its exact order. |
| A command is still running or its outcome is unknown | Inspect its result first. Do not start another command or assume it finished. |

For the eval-loop exercise, capture this incident and keep it active through the comparison.
If you pause, stop traffic and use the restart sequence below before comparing. Capture and
freeze the fresh run; a stopped or replaced incident cannot support the earlier comparison.

## 1. Start and inspect the database

```bash
.venv/bin/python scripts/workshop.py live midweek start
.venv/bin/python scripts/workshop.py live midweek inspect
MIDWEEK_RUN=$(cat my-work/01-midweek-munch/live/current.txt)
psql -X -v run_id="$MIDWEEK_RUN" -f labs/01-midweek-munch/inspect.sql
```

Find both service names, their committed orders and session wait events. Explain
why `pg_stat_activity` shows the database side of the Proxy rather than every
client connection. `start` creates the exercise table if needed and launches two
JDBC services. Its checkout writes an actual order; a separate writer query must
find exactly that order before injection is allowed. No existing rows are deleted.

One live incident runs at a time on the event's writer. Before it changes anything, `start` stops another lab's finished run (its receipt is written) that still has running workers, through that lab's own `live <lab> stop`, and prints `Note: Stopped your finished Friday run friday-... so this lab has the database to itself; its receipt and files are kept.` It never ends an unfinished run, because finishing that lab later would need its incident started again: it refuses, changing nothing, while another lab's run is live and not finished (`Your Friday run friday-... is still live and not finished ...`: finish it, or end it with `live friday stop`, in the app Reset Friday, then Reset the run), while that lab's comparison runs, and while that lab's command lock is held (`stop` takes the lock without waiting, so two labs starting at once refuse each other and never wait on each other). The app's Start traffic says so before the press, with an outlined **End Friday's run**.

That writer query takes its TLS settings from the event's `.env`: `sslmode` from
`PGSSLMODE` and the root certificate from `PGSSLROOTCERT`. With a root and no mode it
uses `verify-full`, which checks the certificate chain and that the certificate names
`PGHOST`; it falls back to `require` only when neither variable is set. An unknown
`PGSSLMODE` stops the command before it calls AWS or connects. `psql` reads the same
variables, but with no mode it uses libpq's default, `prefer`, which verifies nothing;
it checks the writer only when `PGSSLMODE=verify-full` is set.

An event built from a Studio build before `ba154941` gets an `.env` that sets
`PGSSLMODE=require` and no root, so both connections encrypt but check neither the
certificate nor the host name. The Studio patch installs the RDS CA bundle and sets
`PGSSLROOTCERT` and `PGSSLMODE=verify-full` in the event `.env`. It is published in Studio
build `ba154941`, from which no stack has been deployed yet. In the patch's one deployment,
before publication, in the development account, this lab ran on the Code Editor host with
`PGSSLMODE=verify-full` ([transcript](../../docs/evidence/full-stack-rehearsal-midweek-2026-09-27.txt)).

## 2. Reproduce the incident

```bash
.venv/bin/python scripts/workshop.py live midweek inject
.venv/bin/python scripts/workshop.py live midweek inspect
psql -X -v run_id="$MIDWEEK_RUN" -f labs/01-midweek-munch/inspect.sql
```

The command first measures the latest 60 seconds of healthy traffic the two services have already logged,
skipping the first 15 seconds of traffic while the pools fill (it waits only for whatever part of
that minute `start` has not yet covered). A minute that fails is measured once more, fresh, before
the run is refused; the failed minute stays in the run's state as `earlier_baseline_window`, and
the receipt's `healthy_before_release` detail names it (`a second minute: the first had N of M
committed`), so a passing second minute never hides the first. It then rolls the menu app service
onto the bad release, adding the redundant `SET statement_timeout = '5s'` on its
client sessions. The Proxy initialization query already supplies that behavior.
Allow about 3 to 4 minutes based on the earlier rehearsal, with a full command allowance of
9 minutes. The app displays elapsed time. Read the operating contract or draft
expected behavior in Write skill during the wait, then return to Customer impact: when
verification finishes, the app tries Maya's order again by itself and captures the failed order.
The incident requires a failed checkout with no committed row, sustained checkout service
failures, and positive CloudWatch pinning samples. **Inconclusive is a stop**, not
a simulated incident or a recovery pass. While the incident is active, upload
your skill in AgentEats and run the live comparison. Retain the observations
from the Without skill and With skill runs; they may differ as the traffic changes.

## 3. Reject a partial repair, then apply the complete one

```bash
.venv/bin/python scripts/workshop.py live midweek configure --services menu
.venv/bin/python scripts/workshop.py live midweek recycle
```

Expected: the second command exits with code 2 and refuses recycling because
the checkout service has not acknowledged the saved correction. Inspect the services and
record that refusal. The participant is removing unnecessary client behavior,
not changing Aurora's global settings or killing unrelated sessions.

```bash
.venv/bin/python scripts/workshop.py live midweek configure --services checkout
.venv/bin/python scripts/workshop.py live midweek recycle
.venv/bin/python scripts/workshop.py live midweek restart
.venv/bin/python scripts/workshop.py live midweek checkout
```

Both services must save and acknowledge version 2 before either pool is
recycled. Restart uses the menu app service's saved file unchanged and records a new process
identity. The fresh checkout inserts another order through the Proxy and looks
for its identity through an independent writer connection. A successful request
alone does not establish complete recovery.

## 4. Reconcile fresh evidence and return to the customer

```bash
.venv/bin/python scripts/workshop.py live midweek finish
psql -X -v run_id="$MIDWEEK_RUN" -f labs/01-midweek-munch/inspect.sql
```

`finish` measures a fresh 60-second recovery window (it waits until 60 seconds of this
host's wall clock have passed, so an NTP slew cannot shorten it), gracefully drains both
services, then reads this run's committed order identities from Aurora. It checks
configuration adoption, restart persistence, the observed incident, service
success rates and exact request-to-row reconciliation. An ambiguous failed
request with a committed row also refuses recovery.

The command then runs **your** `evaluator.py` against a copy of those normalized live observations,
in a separate, isolated Python process with a 30-second limit. A crash, an exit, a timeout, stray
output or a non-bool result fails the check with a short reason; your own `print` output still
reaches the terminal. Anything your recovery check starts is stopped when the check ends, and also if
`finish` itself is interrupted. As in `check`, your recovery check may change the evidence it receives:
it is a copy. Before it measures anything, it refuses when `evaluator.py` is missing, when the
receipt's fixed fields would be refused or its folders cannot be written, and when too little of the
4-hour worker window remains for the settle time, the 60-second window and a 20-second margin.
Each refusal leaves the services running, so you can fix the cause, or `stop` and start a new run.
`RECOVERED` requires both the independent mechanical checks and your recovery check to return `True`
without changing its own file. The receipt records your recovery check's hash, and the last mechanical
check, `evaluator_matches_freeze`, compares it with the hash your current freeze recorded and
requires a passing regression run under that freeze. Run `submit midweek` before `finish`. Without a freeze, without a passing regression run for it, or with
`evaluator.py` edited after it, `finish` stops before it measures or stops anything: `STOP: finish
needs the recovery check you froze and passed regression with: ... Nothing was stopped: this run's
workers keep running. Run workshop.py submit midweek; if it fails, fix
evaluator.py (or run workshop.py solution midweek to apply the solution recovery check), then run submit again. Then
run live midweek finish again.` If the file changes after that point, the check fails and the run is `NOT
PROVEN`, because the recovery check that judged it is not the one you froze and regression-tested. This is a
participant-operated experiment, not a signed attestation or qualification of autonomous agent
execution.

`finish` prints its result in this order:

```text
RECOVERED                                  (or NOT PROVEN: <reason>)
PASS isolated_run (Evidence came only from this run)
FAIL independent_reconciliation (<label>): <detail>
                (one line per check, with its ID and plain label;
                 a failing check prints what it counted)
Your recovery check: PASS                     (or FAIL (<error or 'returned False'>))
Receipt: my-work/01-midweek-munch/live-receipt.json
```

The receipt follows `live-receipt-v1`. It names the run, source revision,
start and finish times, each of the 15 mechanical checks with its detail (the 14 of
`midweek_evidence.assess`, then `evaluator_matches_freeze`), the
your recovery check's hash and result, and `authorizations: []`, because Midweek has
no Gateway-authorized control. It holds no account ID, path, endpoint or
credential: check details carry counts and yes-or-no facts, and an evaluator error keeps its
exception type with anything identifying redacted. `finish` writes it as
`live-recovery-*.json` in the run folder and copies it, byte for byte, to
`live-receipt.json` for import into AgentEats.

Keep the printed `live-recovery-*.json` and `raw-recovery-observations-*.json`
files. In `worksheet.md`, record the run ID, source revision, receipt filename,
rejected partial repair and remaining limits. Return to the selected customer
and distinguish this experiment from their storefront order. Export the live
comparison and retain the recovery receipt alongside your exercise report.
Archived app receipts never become your own run.

## Stop and repeat

```bash
.venv/bin/python scripts/workshop.py live midweek stop
```

This stops only this run's owned workers and retains rows and evidence. A service that
does not stop within 40 seconds never keeps the other running: `stop` names it and exits 2;
run it again. Workers also stop 4 hours after `start`. The window is measured from `start`: a
service that `inject` or `restart` relaunches gets only the time left, and once
the window has passed the command refuses. Do not run commands concurrently in
different terminals. To repeat, stop the current run and use `start` to create a new run ID;
never delete or relabel a failed run. Credential or model errors are recorded
limitations, not evidence that the exercise passed.

**Workers expired, or starting over.** Run these one at a time, in this order:

```bash
.venv/bin/python scripts/workshop.py live midweek stop
.venv/bin/python scripts/workshop.py live midweek start
.venv/bin/python scripts/workshop.py live midweek checkout
.venv/bin/python scripts/workshop.py live midweek inject
.venv/bin/python scripts/workshop.py status midweek
.venv/bin/python scripts/workshop.py live midweek checkout
MIDWEEK_RUN=$(cat my-work/01-midweek-munch/live/current.txt)
```

`inject` takes up to 9 minutes. Continue when `status` prints `incident established`.
In the app the same order is **Reset the run**, **Reset now**, **Start traffic**, **Place
Maya's order**, and **Start incident**. Your skill, recovery check and submitted
report stay valid. An earlier comparison names the earlier run, so **Your executed recovery**
fills only if you run the live comparison again in the new run before `finish`.

The agenda targets 35 minutes for the combined Midweek learning and operating path.
Prior human feedback reported 80 minutes from introduction through Midweek; a fresh participant
must time this revision. Workers stop 4 hours after `start`. Keep the incident active
through the comparison; if you need a break, stop it and establish a fresh incident before comparing.
Model retries and CloudWatch delay can exceed estimates. In the full-stack Studio rehearsal
in the development account, where an agent issued the commands, `start` took 5 seconds,
`inject` 3 minutes 5 seconds, the live comparison alone 620 seconds, and `finish` 88 seconds
([record](../../docs/evidence/full-stack-rehearsal-2026-09-27.json)).
