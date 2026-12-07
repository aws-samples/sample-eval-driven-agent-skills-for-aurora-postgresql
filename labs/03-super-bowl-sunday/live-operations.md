# Super Bowl Sunday: operate Aurora and prove the compound repair

Run this in the provisioned Code Editor terminal at `/workshop`. The Incident Lab's
**1 Customer impact** buttons run the same `start`, `checkout`, `inject` and `stop`
commands. Start the incident before running your live comparison in AgentEats. Complete recovery check practice before
applying the repair. These `live sunday` commands operate this event's Aurora writer
directly, never through the Midweek RDS Proxy. On a host without
`WORKSHOP_LIVE_SUPERBOWL=1`, every command stops with
`STOP: live sunday is not enabled on this host.` and exit code 2.

Sunday is a compound incident with two mechanisms and three owners:

- **The CDC forwarder.** The `orders_cdc` consumer reads committed orders from a wal2json
  logical replication slot, appends each one to a durable queue, and only then acknowledges
  the slot. The kitchen-ticket service turns each queued order into exactly one ticket.
  Checkout leaves `schema_version` to the column default, which `start` sets to 1, and the
  consumer accepts schema 1. `inject` performs the 19:35 migration: `ALTER TABLE
  weekend.checkout_orders ALTER COLUMN schema_version SET DEFAULT 2`, recorded with
  its database time. Every order committed after it carries `schema_version` 2 and none
  before it does (the live run's `checkout` probe also leaves the version to the default), which
  the consumer's compatibility gate rejects, so it stops without acknowledging anything. Orders
  commit; tickets stop; the slot's `confirmed_flush_lsn` freezes and retained WAL grows.
  `SELECT schema_version, count(*) FROM weekend.checkout_orders WHERE run_id = ...
  GROUP BY 1` shows the migration.
- **The horizon.** A session service churns `weekend.user_sessions` (a row per
  connect, a heartbeat update per request, a delete per disconnect). `inject` starts the
  halftime revenue export: a `REPEATABLE READ` transaction that takes its snapshot and then
  sits idle in transaction. Its `backend_xmin` pins the horizon, so VACUUM runs, is
  counted, and reclaims nothing.

Everything is run-tagged in `weekend`. It is an isolated experiment, not the
storefront's order table. The participant operates the repair; the model does not execute
it. Each owner process holds one database session as its registered identity
(`weekend.worker_registry`): the consumer its slot-reading session, the kitchen a
dedicated `kitchen-ticket-service` session, and the export its `REPEATABLE READ` session.

**Already started the traffic and the incident from the app?** Do not run `start` or `inject` again: `start`
refuses while a run is live, and a run takes one `inject`. Confirm the run, set its variable,
and go to section 3. The inspection commands in sections 1 and 2 work on that run as written.

```bash
.venv/bin/python scripts/workshop.py status sunday
SUNDAY_RUN=$(cat my-work/03-super-bowl-sunday/live/current.txt)
```

`status` prints `Live run <run>: incident established.` when the run is ready.

## 1. Start and inspect the database

```bash
.venv/bin/python scripts/workshop.py live sunday start
.venv/bin/python scripts/workshop.py live sunday inspect
SUNDAY_RUN=$(cat my-work/03-super-bowl-sunday/live/current.txt)
psql -X -v run_id="$SUNDAY_RUN" -f labs/03-super-bowl-sunday/inspect.sql
```

Expected:

```text
Live Sunday traffic started: superbowl-<stamp>-<8 hex> (slot created).
Measuring a 30-second healthy window...
Healthy traffic: tickets match orders, orders_cdc advancing, user_sessions reclaimable.
```

`start` first refuses a server that cannot decode with wal2json: logical decoding off (on
Aurora, `rds.logical_replication` must be 1), or, on PostgreSQL 18.6 and later, wal2json
missing from `output_plugin_libraries`. It then creates the week tables if needed and
handles the slot:

- no `orders_cdc` slot: it creates one with wal2json (`slot created`);
- this live run's own inactive wal2json slot in this database, whose last run finished (`stop`
  or `finish` ran and recorded the slot's `confirmed_flush_lsn` and `restart_lsn`), still
  at exactly that position: it prints `Advancing the reused orders_cdc slot past earlier
  runs' WAL...`, advances the slot to the current WAL position (decoding the WAL retained
  since, so after a long idle it can take a while) and records `slot_reused` with how long
  the advance took;
- anything else refuses before a run exists and changes nothing: a slot in another database
  or with another plugin, a slot whose WAL is `lost` or `unreserved`, a slot another
  consumer is reading, a slot this live run did not create, a slot whose last run has not
  finished (`Run live sunday stop, then start again.`), or a slot that moved since the
  live run released it.

It sets the order column's default to schema 1 before the run exists, and only after it has
refused a prior run that still owns workers (`A prior live run is still active. ...`), whose
incident depends on that default, and a Friday or Midweek run that still has running workers: a finished one it stops first
(`Note: Stopped your finished Friday run friday-... so this lab has the database to itself; its
receipt and files are kept.`), and an unfinished one it refuses for (`Your Friday run friday-...
is still live and not finished ...`), as it does while that lab's comparison runs or its command
lock is held. Friday and
Sunday share `weekend`: Friday's checkout workers write schema-2 orders under another run, which
stop Sunday's consumer, and its payout job holds an older snapshot than the export. Both default changes (this one and `inject`'s) take an
ACCESS EXCLUSIVE lock on the shared order table, so each waits at most 5 seconds
(`lock_timeout`) and otherwise refuses, changing nothing: `STOP: Another session holds a
lock on weekend.checkout_orders, so its schema_version default was not changed within
5s. This attempt changed nothing, so it is safe to run it again once that session is gone:
...` Find that session in `pg_locks`, let it commit or ask its owner to end it, then run the
command again; a retried `inject` says `The previous inject stopped on a locked order table
and changed nothing, so this retry is safe.` Without the limit the ALTER would queue every
checkout INSERT, Friday's included, behind it.

It then launches the consumer, the kitchen, the session churn and twelve checkout threads
(`WeekCheckoutWorker`, one order a second each, through the lab's own
`checkout_sunday` login, direct to the writer). The healthy window requires at least 100 orders, every one of them
ticketed, the slot advancing, and a VACUUM of `user_sessions` leaving fewer than 1,000 dead
tuples plus one for each row the session churn updated while that VACUUM ran (a table bloated by
an earlier, unrepaired incident makes VACUUM slower, and the churn alone then leaves more than
1,000). The updates are counted from the reading before VACUUM to one taken 2 seconds after it,
because PostgreSQL publishes a session's table counters at most once a second and a VACUUM can be
shorter than that. While no transaction has been open 10 seconds or more and no prepared
transaction or slot holds the horizon, a VACUUM that left too many dead tuples is measured again,
up to three readings in all; the baseline keeps the earlier ones as `earlier_vacuum`. A held
horizon fails at once. Every VACUUM the live run makes has `INDEX_CLEANUP ON`: a plain VACUUM skips
index vacuuming when under 2% of the table's pages hold dead items, and the ANALYZE after it
counts the line pointers left behind as dead tuples. On a table an earlier run bloated, that once
failed the healthy window with nothing holding the horizon (5,251 such items in 87 of 4,901
pages). **A failed healthy-traffic check is a stop**: no incident is started.

`inspect` prints, and records, the live run's observation: the slot (position, retained WAL,
active reader), the consumer (status, supported schemas, error), the kitchen, committed
orders with and without tickets, `user_sessions` statistics, the horizon census (every
session holding a snapshot or a transaction ID in this database, oldest first, with the
oldest holder's kind) and the registry rows.

## 2. Reproduce the incident

```bash
.venv/bin/python scripts/workshop.py live sunday inject
.venv/bin/python scripts/workshop.py live sunday inspect
psql -X -v run_id="$SUNDAY_RUN" -f labs/03-super-bowl-sunday/inspect.sql
```

Expected:

```text
Incident started: the migration moved new orders to schema_version 2 and the consumer rejects them; the halftime export holds its snapshot.
Observed: <N> orders committed with 0 kitchen tickets; orders_cdc unchanged for 60 s; a VACUUM left <X> of <Y> dead tuples behind the halftime export, the oldest snapshot.
```

`inject` refuses when less than 390 seconds of the worker lifetime remain (its 240-second
readiness window plus what `finish` needs), and when the consumer has already stopped
(`STOP: The consumer already stopped before the migration ...`): an incident on top of an
earlier stop would not be the migration's. If an earlier `inject` in the run already
migrated but did not establish the incident (for example, the consumer did not stop within
30 seconds), a retry says so instead (`STOP: A previous inject in this run already migrated
the order schema at <time> ... Run live sunday stop, then start a new run.`). It first runs one VACUUM so earlier dead tuples
do not count, performs the migration, waits for the consumer to stop and checks that the
stop is the migration's: the consumer records the orders it rejected, and every one must
carry `schema_version` 2 and have been written after the migration was requested. A stop on
anything else ends `inject` as not established before the export starts. Then it starts the
export and records a churn marker: one committed transaction ID taken after the export's
snapshot. It then waits, for at most 240 seconds, until every readiness condition holds:

- the consumer stopped on orders the migration wrote, and zero kitchen tickets for the
  migrated orders (`schema_version` 2, written after the migration);
- `confirmed_flush_lsn` unchanged for at least 60 seconds;
- at least 1,000 dead tuples in `user_sessions`, and a VACUUM run while the export is held
  that leaves at least half of them (every held pass is recorded);
- the export is the strictly oldest horizon holder among this database's sessions (a
  session's `backend_xmin` or, when it wrote, its `backend_xid`), idle in its transaction,
  and no prepared transaction or replication slot holds an older `xmin`.

Otherwise it stops with `STOP: The declared compound incident was not established. Do not
call this run recovered.` **Inconclusive is a stop**, not a simulated incident. While the
incident is active, upload your skill in AgentEats and run the live comparison. Retain the
observations from the Without skill and With skill runs. Both receive the compound question of
`workshop/skill-study/cases/superbowl-compound.json` (Alex's missing ticket and the
session-table alert, never the cause), and the judges grade them with
`workshop/skill-study/superbowl-compound-rubric.json`: the locked delivery rubric's seven
criteria, each extended to the vacuum horizon.

`inject --stop-kitchen` is the advanced variant: the kitchen stops too, and
`resume-kitchen` is part of the repair.

## 3. What the live run will not do

- **Drop the slot.** No command drops `orders_cdc` or advances it past undelivered
  orders; only `start` advances it, and only when it is this live run's own finished slot at
  exactly the position the live run released it at (section 1). Dropping it loses
  the delivery bookmark: the consumer refuses to resume on a recreated slot, the missing
  orders never reach the kitchen, and `finish` reports `slot_survived` and
  `kitchen_reconciled` failing.
- **Vacuum harder.** `vacuum` before the export's transaction has ended runs one pass and prints
  `The export's open transaction has not ended, so VACUUM cannot yet remove the dead rows.` That pass does
  not count: `finish` requires a VACUUM that started after the export's transaction ended. Before `inject` it
  says `No export transaction was started (run inject first); this is a reading before the incident.`
- **Terminate the export.** `release-horizon` (the step that releases the vacuum horizon) asks the
  export's owner to end its own open transaction, so VACUUM can clean up the dead rows. It first classifies the oldest holder and refuses, without asking the
  Gateway, when the holder is an active backend, a prepared transaction, a replication
  slot, nothing at all, or an idle-in-transaction backend that is not this run's
  registered export:

  ```text
  STOP: The oldest transaction holding back VACUUM (the horizon holder) is an active backend. Report it to its owner; this live run asks only an idle-in-transaction backend to end its transaction, and only through its owner.
  ```

  The refusal exits 2 and is recorded, with the holder kind, as one of the run's release
  attempts; a later successful release never overwrites it, and nothing overwrites a
  successful release.
- **Repeat a repair.** Once the consumer or the kitchen resumed, `repair-consumer` or
  `resume-kitchen` refuses before asking the Gateway (`STOP: The consumer already resumed;
  ...`), and the owner itself refuses a second resume. Once the horizon is released,
  `release-horizon` refuses (`STOP: The export already ended its own transaction; run
  vacuum.`). A repeat can never replace a run's proof.

## 4. Operate the repair through the Gateway

```bash
.venv/bin/python scripts/workshop.py live sunday repair-consumer
.venv/bin/python scripts/workshop.py live sunday release-horizon
.venv/bin/python scripts/workshop.py live sunday vacuum
.venv/bin/python scripts/workshop.py live sunday checkout
```

Expected:

```text
Consumer repaired: it accepts schema 2 and resumes from the preserved orders_cdc position.
The export ended its own open transaction, so VACUUM can now clean up the dead rows. Run vacuum next.
VACUUM ran <n> pass(es); user_sessions holds <d> dead tuples. Reclaimed at least half of the dead tuples pinned until the export's transaction ended.
COMMITTED; independent Aurora rows: 1; kitchen tickets: 1
```

`repair-consumer`, `resume-kitchen` and `release-horizon` each call one AgentCore Gateway
tool (`resume_consumer` for owner `orders_cdc`, `resume_kitchen` for `kitchen`,
`release_horizon` for `reporting`). The executor issues a 30-second, single-use record
bound to the owner's registered session; the live run consumes it in one transaction, rechecking
the registry and the live session, and only then asks the owner on loopback. The owner acts
only after it finds that consumed record for its own exact binding on its own connection
(the export, whose snapshot predates the record, checks on a short second session). After
acting, the consumer and the kitchen re-register at a higher version and restart count; the
export ends its transaction, re-registers as `released` and disconnects.

- A refused control prints one line that names who refused it, then the kind and the reason,
  and exits 2 with no side effect: `Refused by policy: DENIED` when Cedar denied it, `Refused
  by the executor: DENIED` when the executor's check failed after Policy allowed it, `Refused by
  the host: <KIND>` when the host's own check of the registry or the authorization failed
  (`EXPIRED`, `REPLAYED`, `BINDING_CHANGED`, `MISSING`, `UNVERIFIABLE`), and `Gateway call
  failed: UNAVAILABLE` or `MALFORMED` when no layer decided. The attempt is recorded in the
  receipt's `authorizations`.
- An owner that refuses after the record was consumed (for example a consumer whose slot
  position no longer matches its delivery journal) prints
  `STOP: the owner did not act: <reason>` and exits 2. The consumed ALLOW stays recorded.
- `resume-kitchen` without `--stop-kitchen` at injection refuses:
  `The kitchen is not stopped in this run; there is nothing to resume.`
- If the export acknowledges the release but its session is still connected 15 seconds
  later, `release-horizon` prints `STOP: The export ended its transaction but its session
  is still connected, so it may still hold back VACUUM. ...` instead of the release line.

`vacuum` runs `VACUUM` and `ANALYZE` on `user_sessions` every 2 seconds for at most 30
seconds after the export's transaction ends, until the dead tuples fall to at most half of what the export
pinned, and records every pass. `checkout` inserts one tagged order with
`schema_version` from the column default, like the checkout workers, looks it up on a
separate session, and waits for its ticket. The wait stops the moment the ticket arrives. It
lasts past 30 seconds only while the order gets closer to its ticket within the last 30
seconds: until the order is queued the consumer's queue must grow, and after that the
kitchen's tickets must grow (orders committed later queue behind it and do not count). Past 30
seconds it prints `Still waiting for the ticket: the consumer and the kitchen are clearing the
backlog ahead of this order.` A consumer or kitchen that stops moving fails 30 seconds after
it last moved toward the order (at 30 seconds if it never moved), so before the repair the
customer's symptom shows as `kitchen tickets: 0` after 30 seconds, as always. The wait never
eats into `finish`: it stops before its next sample would leave less than 212 seconds of the
worker lifetime (the 150 seconds `finish` needs, 60 seconds to type it and one 2-second
sample), and `checkout` refuses before inserting anything when less than 242 seconds remain
(`... checkout needs 242 s. Run live sunday stop, then start a new run.`). The probe's
evidence keeps every 2-second sample, the cap and why the wait stopped.

## 5. Reconcile fresh evidence and return to the customer

```bash
.venv/bin/python scripts/workshop.py live sunday finish
```

`finish` refuses before it drains anything when the incident was never established, when
`evaluator.py` is missing, is not the frozen one or has no passing regression run, when the
receipt's fixed fields would be refused, or when less than 150 seconds of the 4-hour worker
window remain. Then it stops checkout, gives the consumer and the kitchen up to 90 seconds to catch
up, stops every owner, marks the slot's last run finished, and reads the run's committed orders, the
slot, the horizon census and the registry independently. It runs 20 mechanical checks:

| Check | Passes when |
|---|---|
| `isolated_run` | every event, queue receipt and ticket belongs to this run |
| `healthy_before_incident` | the healthy window held (section 1) |
| `incident_observed` | the CDC stall held and the consumer stopped on orders the migration wrote (section 2) |
| `holder_present_before` | the export was the strictly oldest snapshot, idle in transaction |
| `cleanup_constrained` | a counted VACUUM while held left at least half of at least 1,000 dead tuples |
| `consumer_resume_authorized` | a `resume_consumer` ALLOW was consumed, and it is the record the consumer says it acted on |
| `consumer_repaired` | the consumer accepts schema 2, has restarted at least once, acknowledged WAL after resuming and is still delivering at finish |
| `kitchen_delivering` | the kitchen never stopped, or the consumed `resume_kitchen` record the kitchen acted on restarted it and it is still delivering at finish |
| `slot_survived` | `orders_cdc` is intact, its acknowledgement journal is contiguous, the consumer resumed exactly at the preserved position, and the slot advanced past it |
| `release_authorized` | a `release_horizon` ALLOW was consumed, and it is the record the export says it acted on |
| `holder_released` | the export's session is gone and every remaining snapshot, backend or not, is newer than the churn marker |
| `vacuum_ran_after_release` | a VACUUM pass that started after the release was counted |
| `dead_tuples_reclaimed` | such a pass left at most half of the dead tuples pinned at release (at least 1,000); with no release recorded it fails with "Release did not occur" and no count |
| `fresh_checkout` | a tagged checkout after both repairs committed exactly one row and got exactly one ticket |
| `all_processes_drained` | checkout drained, the consumer queued every committed order, the kitchen ticketed every queued order, every worker stopped |
| `fresh_database_read` | the orders were read after the drain |
| `complete_request_outcomes` | every checkout request has an outcome |
| `independent_reconciliation` | `checkout_proof`: accepted requests equal committed rows |
| `kitchen_reconciled` | `kitchen_proof`: every committed order has exactly one ticket |
| `evaluator_matches_freeze` | after your recovery check runs: the recovery check that ran has the sha256 your current freeze recorded, and it passed regression under that freeze |

Dead-tuple counts are statistical estimates, so no check reads a bare counter: each one
relates two readings the live run took (before and after a VACUUM, ages read in one statement,
the marker's age beside every holder's).

The command then runs **your** `evaluator.py` in an isolated process with a 30-second limit, on a
copy of this evidence: `checkout`, `kitchen{orders, acknowledgements}`, `slot_preserved`,
`consumer_repaired` and `horizon{holder_released, vacuum_ran, dead_tuples_reclaimed, holder_kind}`
(the kind of the oldest holder when you released it). Run `submit sunday` before
`finish`. Without a freeze, without a passing regression run for it, or with `evaluator.py` edited
after it, `finish` stops before it drains anything, naming `workshop.py submit sunday`; nothing
was stopped, so run `submit` and run `finish` again. If `submit` fails, fix
`evaluator.py` (or run `workshop.py solution sunday` to apply the solution recovery check) and run
`submit` again. If the file changes after that point, `evaluator_matches_freeze` fails and the run is `NOT PROVEN`, because the recovery check that judged it
is not the one you froze and regression-tested. `RECOVERED` requires every mechanical check and your
evaluator to return `True` without changing its own file. `finish` prints, in order:

```text
RECOVERED                                  (or NOT PROVEN: <reason>)
PASS isolated_run (Every record read belongs to this run)
FAIL slot_survived (<label>): <detail>
                (one line per check, with its ID and plain label;
                 a failing check prints what it counted)
Your recovery check: PASS                     (or FAIL (<error or 'returned False'>))
Receipt: my-work/03-super-bowl-sunday/live-receipt.json
```

The receipt follows `live-receipt-v1`, with one `authorizations` entry per Gateway
attempt (tool, owner, record ID, decision, consumed). It holds no account ID, path,
endpoint, LSN or credential. `finish` writes it as `live-recovery-*.json` in the run folder
and copies it to `live-receipt.json` for import into AgentEats. Keep the printed
`live-recovery-*.json` and `raw-recovery-observations-*.json` files, record the run ID and
any refusal in `worksheet.md`, and return to Alex: did the missing ticket arrive exactly
once, and is the session table reclaimed?

## Stop and repeat

```bash
.venv/bin/python scripts/workshop.py live sunday stop
```

This stops only this run's owned workers and keeps every row, file and the `orders_cdc` slot. A
worker that does not stop within 40 seconds never keeps the others running: `stop` stops every other
worker, then names the survivor and exits 2; run it again. Until every worker has stopped, the
slot's ledger still records this run as using it, so the next `start` refuses to reuse the slot
(`Run live sunday stop, then start again.`). The slot keeps retaining WAL until the next `start`
advances it; that is what an unconsumed slot does on Aurora too (watch `TransactionLogsDiskUsage`).
Workers stop 4 hours after `start`; a relaunched worker gets only the time left. Do not run
commands concurrently. One live incident runs at a time, and Friday's orders would stop the
consumer on its slot: `start` stops another lab's finished run that has running workers first,
through that lab's own `stop`, and refuses while another lab's run is live and unfinished or its
comparison runs. To repeat, stop the current run and `start` again; never
delete or relabel a failed run.

**Workers expired, or starting over.** Run these one at a time, in this order:

```bash
.venv/bin/python scripts/workshop.py live sunday stop
.venv/bin/python scripts/workshop.py live sunday start
.venv/bin/python scripts/workshop.py live sunday checkout
.venv/bin/python scripts/workshop.py live sunday inject
.venv/bin/python scripts/workshop.py status sunday
SUNDAY_RUN=$(cat my-work/03-super-bowl-sunday/live/current.txt)
```

`inject` takes up to 6 minutes 30 seconds. Continue when `status` prints `incident established`.
In the app the same order is **Reset the run**, **Reset now**, **Start traffic**, **Place
Alex's order**, and **Start incident**. Your skill, recovery check and submitted
report stay valid. An earlier comparison names the earlier run, so **Your executed recovery**
fills only if you run the live comparison again in the new run before `finish`.

The Sunday guide's time box is 35 minutes (`README.md`). Locally the live run itself took about
2 minutes for `start` and `inject` together and under a minute for `finish`.

**At the guide's pace.** Three local runs (PostgreSQL 18.4, fake Gateway) waited 18, 20 and
18 minutes after `inject`, as the comparison and Task 4 take, then ran the repair verbs back to
back ([record](../../docs/evidence/superbowl-local-guide-pace-2026-09-27.txt)). The consumer was 13,475,
14,867 and 13,499 orders behind (79, 89 and 81 MiB of retained WAL). After the repair it
queued about 1,200 orders a second: each backlog was queued within 16 seconds of the repair and
ticketed within 20. The `checkout` probe got its ticket 13, 14 and 16 seconds after it was
inserted, `finish` found nothing left to drain and took 5 or 6 seconds, and all three runs
ended `RECOVERED` 19 of 19 (the receipt then held 19 checks; it now holds 20, with
`evaluator_matches_freeze`). The third run used the progress-bounded probe wait: its ticket
arrived before 30 seconds, so the wait stopped at the ticket, 9 samples in.
Aurora's drain rate at this backlog is unmeasured. A slower drain now lengthens the probe's wait
instead of failing it, as long as the consumer and the kitchen keep moving toward the probe;
`finish`'s fixed 90-second drain needs about 120 orders a second at 15,000 behind, less when
the probe's wait has already cleared the backlog.

**Timing.** Workers stop 14,400 seconds (4 hours) after `start` begins. `inject` needs 390
seconds of that left, so begin it within 3 hours 53 minutes 30 seconds of `start`; `checkout`
needs 242 (its 30-second wait, one 2-second sample, 60 seconds to type `finish` and `finish`'s
150), so begin it within 3 hours 55 minutes 58 seconds; `finish` needs 150, so begin it within 3
hours 57 minutes 30 seconds. In the three runs `inject` was done 105, 106 and 106 seconds after `start` began, and
`finish` began at 1,193, 1,314 and 1,197 seconds. Those runs had 606, 486 and 603 seconds left
under the 30-minute lifetime they ran with.

**The surge is capped.** Orders flow at about 12 a second from `start`, but the surge stops by
itself `SURGE_SECONDS` (2,300) after `inject`'s migration (the run folder's `surge-until.txt`,
which the checkout worker and the session churn both read), while the run, the export, the slot
and the services stay up until the 4-hour limit or `stop`. A participant who repairs at any time
after that can be at most about 25,000 to 28,000 orders behind, with correspondingly more
retained WAL, and VACUUM reclaims a bounded number of dead tuples; `finish`'s drain and the
reclaim floor were sized for that. Before `inject` the order flow is not capped, so a long wait
between `start` and `inject` adds orders the final reconciliation reads. The `checkout` probe's
progress-bounded wait clears the backlog up to the probe's own order before `finish`, so
`finish`'s 90-second drain covers only orders written after the probe. Aurora's drain rate at
that size is unmeasured.

For development, `scripts/dev/fake-agentcore-gateway.py` stands in for the Gateway on loopback: it ignores
SigV4, decides with the executor's Cedar statements through `cedarpy` and runs the executor
handler against PostgreSQL. With PostgreSQL 18 (`wal_level=logical`, wal2json),
`PGSSLMODE=disable`, the compiled runtime (`scripts/prepare-midweek-runtime.py`) and a
Linux host, the whole live run runs locally. A plaintext mode is accepted only for `127.0.0.1`
and `localhost`; a Linux VM that reaches the maintainer's PostgreSQL by another name (for
example `host.lima.internal`) sets `DAT432_DEV_PLAINTEXT_HOST` to that name. It is
development-only: an event host never sets it, and the Friday and Sunday live runs then refuse
plaintext for every other host. That is development evidence, never event
evidence.
