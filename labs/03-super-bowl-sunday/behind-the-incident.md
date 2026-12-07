# Behind the incident: Super Bowl Sunday

This note shows how the lab builds its incident, so you can see that nothing is faked and reuse
the idea in your own test environment. Every excerpt is quoted from the file named above it, and
`experiments/scenarios/tests/test_behind_the_incident.py` fails if the code moves. The animations
in the guide are illustrations; this note is the code.

Sunday is two faults at once, and they are independent. A schema change stops the consumer that
feeds the kitchen. A transaction left open pins VACUUM. Repairing one does not repair the other.

## 1. What Start incident runs

The app's **Start incident** button runs `live superbowl inject` through
`backend/workshop_backend/lab_actions.py` (the `live-inject` action; the stopped-kitchen variant
adds `--stop-kitchen`). The command is `LiveRun.inject` in `workshop/live/superbowl_runtime.py`.
Its start record has four stages: `delivering`, `migration`, `export` and `symptoms`.

`live superbowl start` has already created the logical replication slot `orders_cdc` with the
`wal2json` plugin, launched the consumer, the kitchen and a session service, and started a
checkout worker that leaves `schema_version` to the column default:

Source: `workshop/live/superbowl_runtime.py` lines 591-591

```python
            sql = "SELECT lsn::text AS lsn FROM pg_create_logical_replication_slot(%s, 'wal2json')"
```

**The migration.** The first fault is one statement. New orders get `schema_version` 2 because the
column default changes from 1 to 2:

Source: `workshop/live/superbowl_runtime.py` lines 143-146

```python
#: The order schema before and after the 19:35 migration. Sunday's checkout leaves
#: ``schema_version`` to the column default, so the migration is a change of default.
PRE_MIGRATION_SCHEMA, MIGRATED_SCHEMA = 1, 2
SCHEMA_DEFAULT_SQL = f"ALTER TABLE {ORDERS} ALTER COLUMN schema_version SET DEFAULT {{}}"
```

The lane runs it under a short lock timeout, because `SET DEFAULT` takes an `ACCESS EXCLUSIVE` lock
on the shared order table and an unbounded wait would queue every checkout behind it:

Source: `workshop/live/superbowl_runtime.py` lines 368-372

```python
    try:
        with connection.transaction():
            requested = observe.database_now(connection)
            connection.execute(f"SET LOCAL lock_timeout = '{LOCK_TIMEOUT}'")
            connection.execute(SCHEMA_DEFAULT_SQL.format(version))
```

**The consumer stops.** The `orders_cdc` consumer peeks decoded changes from the slot without
consuming them, validates each order's schema version, queues it for the kitchen, and only then
advances the slot. It reads the slot like this:

Source: `workshop/live/superbowl_consumer.py` lines 45-48

```python
PEEK_SQL = (
    "SELECT lsn::text AS lsn, xid::text AS xid, data FROM pg_logical_slot_peek_changes("
    "%s, NULL, %s, 'format-version', '1', 'add-tables', 'weekend.checkout_orders')"
)
```

It starts out supporting schema 1 only. The first order that carries version 2 makes it pause
without acknowledging anything:

Source: `workshop/live/superbowl_consumer.py` lines 158-161

```python
            prefix, version = deliverable(records, self.supported)
            if records and not prefix:
                self.rejected = rejected_orders(records[0])
                raise SchemaMismatch(f"the consumer does not support order schema {version}")
```

From then on orders keep committing, no kitchen ticket is made, the slot's `confirmed_flush_lsn`
stops moving, and Aurora has to keep every WAL record after it. Dropping the slot would free that
space and lose every order after the bookmark, which is why the lab calls it the tempting wrong
answer. (PostgreSQL manual, "Logical Decoding Concepts" and the `pg_replication_slots` view,
https://www.postgresql.org/docs/current/logicaldecoding-explanation.html.)

**The horizon holder.** The second fault is the halftime revenue export. It opens a
`REPEATABLE READ` transaction, takes its snapshot by reading the run's orders, and then stays idle
in that transaction:

Source: `workshop/live/superbowl_export.py` lines 51-57

```python
        self.connection.autocommit = False
        self.connection.isolation_level = IsolationLevel.REPEATABLE_READ
        with self.connection.cursor() as cursor:
            cursor.execute(SNAPSHOT_SQL, (self.run_id,))
            orders = _value(cursor.fetchone(), "orders")
            cursor.execute(OWN_HORIZON_SQL)
            horizon = cursor.fetchone()
```

The snapshot sets the session's `backend_xmin`. VACUUM may remove a dead row version only if no
snapshot can still see it, so while the export's `backend_xmin` is old, VACUUM runs and reclaims
nothing from the rows that died after it (PostgreSQL manual, "Routine Vacuuming",
https://www.postgresql.org/docs/current/routine-vacuuming.html).

**The churn.** The session service gives VACUUM something to do. Every 250 ms it adds two
sessions, heartbeats the 40 least recently seen ones and deletes sessions beyond 200. Each
`UPDATE` and `DELETE` leaves a dead tuple in `user_sessions`:

Source: `workshop/live/superbowl_churn.py` lines 38-43

```python
HEARTBEAT_SQL = f"""
UPDATE {_TABLE} SET heartbeat = heartbeat + 1, last_seen_at = clock_timestamp()
 WHERE run_id = %(run)s AND session_id IN (
   SELECT session_id FROM {_TABLE} WHERE run_id = %(run)s
    ORDER BY last_seen_at LIMIT %(heartbeats)s)
"""  # noqa: S608 - fixed table name; values bound
```

## 2. What each owner does

Each owner holds one database session as its registered identity, accepts control only on loopback
with the run's bearer key, and acts only after it finds, on its own connection, a consumed
authorization record bound to that exact session.

- The consumer (owner `orders_cdc`, interruption `resume`) delivers and pauses as above. Its
  `resume` writes the compatible configuration, refuses a second resume (which would move its
  bookmark), and continues from the preserved slot position:

Source: `workshop/live/superbowl_consumer.py` lines 223-224

```python
            self.supported = REPAIRED
            self.paused = False
```

- The kitchen (owner `kitchen`) turns queued orders into exactly one ticket each; its ledger
  deduplicates by order and event. In the stopped-kitchen variant it also stops, and
  `resume_kitchen` restarts it.
- The export (owner `reporting`, interruption `release`) ends its own transaction on an authorized
  request, then closes. It is never terminated.
- The session service has no controls and holds no snapshot between ticks.

Your repair controls (`repair-consumer`, `resume-kitchen`, `release-horizon`) go through the
AgentCore Gateway: the lane calls the executor tool (`resume_consumer`, `resume_kitchen`,
`release_horizon`), AgentCore Policy checks that the owner matches, the executor issues a 30-second
single-use record, the lane consumes it, and the owner re-checks it. Only an owned,
idle-in-transaction holder is asked to end; an active backend, a prepared transaction or a
replication slot is reported and left alone. Nothing is ever dropped or terminated.

## 3. How the run proves the incident is real

`inject` waits for three conditions, polling every 5 seconds for at most 240 seconds. The floors
are constants in `workshop/live/superbowl_evidence.py`:

Source: `workshop/live/superbowl_evidence.py` lines 29-35

```python
SLOT_FROZEN_SECONDS = 60
#: Lane A's floors (``aurora_pg_scenarios.agenteats.events.superbowl``): fewer dead tuples
#: than this is not real churn; a VACUUM while held must leave at least this fraction; a
#: VACUUM after the release must reclaim at least this fraction.
MIN_DEAD_TUPLES = 1_000
CONSTRAINED_RETENTION = 0.5
MIN_RECLAIMED_FRACTION = 0.5
```

- `stalled`: the consumer stopped on orders the migration wrote, and zero kitchen tickets exist for
  post-migration orders while the slot stayed unchanged:

Source: `workshop/live/superbowl_evidence.py` lines 211-216

```python
    passed = (
        by_migration
        and incident["post_inject_orders"] >= 1
        and incident["post_inject_tickets"] == 0
        and incident["slot_frozen_seconds"] >= SLOT_FROZEN_SECONDS
    )
```

- `holder`: the export is the strictly oldest snapshot holder in the census and is idle in its
  transaction, and no prepared transaction or slot is as old.
- `constrained`: a VACUUM run while the export held its snapshot left at least half of at least
  1,000 dead tuples. The run does that VACUUM itself, so the claim "VACUUM cannot help" is measured,
  not assumed.

Until those hold, the start record shows how far each got (slot frozen seconds, dead tuples so
far). If 240 seconds pass first, the incident is "not established" and the run stops.

You can run the census yourself with `live superbowl inspect` or
`psql -X -v run_id="$SUPERBOWL_RUN" -f labs/03-super-bowl-sunday/inspect.sql`. The horizon query is:

Source: `labs/03-super-bowl-sunday/inspect.sql` lines 36-43

```sql
SELECT pid, application_name, state, backend_type, backend_xmin, backend_xid,
       greatest(age(backend_xid), age(backend_xmin)) AS xmin_age,
       clock_timestamp() - xact_start AS transaction_age
FROM pg_stat_activity
WHERE (backend_xmin IS NOT NULL OR backend_xid IS NOT NULL) AND pid <> pg_backend_pid()
  AND backend_type <> 'autovacuum worker'
  AND (datname = current_database() OR datname IS NULL)
ORDER BY greatest(age(backend_xid), age(backend_xmin)) DESC;
```

`backend_xmin` is the oldest transaction ID the session's snapshot needs, `backend_xid` is the ID of
a transaction that wrote, `xmin_age` is the larger of their ages (bigger means older and more
harmful), and `transaction_age` is how long the transaction has been open. The slot query above it
shows `confirmed_flush_lsn` (the bookmark), `restart_lsn` and `retained_wal`; watch
`confirmed_flush_lsn` and `retained_wal`, since this consumer peeks rather than streams and
`active` is not the signal. The `pg_stat_user_tables` query shows `n_dead_tup` against
`vacuum_count`.

## 4. How the repair works

Two mechanisms, two owners, and VACUUM last. Each owner control goes through the Gateway as
section 2 describes, and none repeats once it has acted.

**Repair the consumer** (`repair-consumer`) needs an established incident and a consumer that has
not resumed yet, then asks the Gateway for a `resume_consumer` record:

Source: `workshop/live/superbowl_runtime.py` lines 1076-1080

```python
    def repair_consumer(self) -> None:
        """``[resume_consumer]``: compatible configuration, resume from the preserved position."""
        self._require_incident("repair-consumer")
        self._require_not_resumed("consumer")
        result = self.authorized_control("resume_consumer", "consumer", "resume")
```

The consumer acts only after it finds that consumed record for its own session. Then it reads the
slot and checks that its `confirmed_flush_lsn` is the position its own delivery journal holds; a
slot that moved or is gone is refused, not resumed:

Source: `workshop/live/superbowl_consumer.py` lines 216-222

```python
            authorization = self.authorized()
            try:
                slot = self.reader.read()
                self.delivery.reconcile_position(slot["confirmed_flush_lsn"])
            except (RuntimeError, ValueError) as error:
                self.record(status="RECONCILIATION_REQUIRED", error=type(error).__name__)
                raise Refused(f"the preserved slot position cannot be resumed: {error}") from error
```

Only then does it accept schemas 1 and 2 (section 2's excerpt) and continue from that position. It
appends each order to the durable queue before it advances the slot, so the orders that committed
during the stall, Alex's among them, reach the kitchen from the preserved bookmark.

**Resume the kitchen** (`resume-kitchen`) belongs to the stopped-kitchen variant only: the lane
refuses when this run's kitchen was not stopped. The kitchen resumes from the queue after it finds
its own `resume_kitchen` record, and its ledger deduplicates by order and event, so redelivery
never makes a second ticket.

**Ask the export to end its transaction** (`release-horizon`) first classifies the oldest
transaction holding back VACUUM, and asks for an authorization only when that holder is an
idle-in-transaction backend registered to the export in this run, matched by pid and
`backend_start`:

Source: `workshop/live/superbowl_runtime.py` lines 330-341

```python
    kind = holder_kind(oldest)
    if kind != "idle_backend":
        return (
            f"The oldest transaction holding back VACUUM (the horizon holder) is "
            f"{KIND_LABELS.get(kind, kind)}. Report it to its owner; this live run asks only an "
            "idle-in-transaction backend to end its transaction, and only through its owner."
        )
    registered = (
        export is not None
        and oldest.get("pid") == export.get("pid")
        and oldest.get("backend_start") == export.get("backend_start")
    )
```

An active backend, a prepared transaction, a replication slot or an idle backend with no registered
owner is reported, and nothing is sent. The export then ends its own transaction. Its snapshot is
older than the authorization record, so it checks the record on a short second session, then
commits, re-registers as released and closes:

Source: `workshop/live/superbowl_export.py` lines 72-83

```python
        with self.lock:
            verification = self.verifier()
            try:
                authorization = self.authorized(verification)
            finally:
                verification.close()
            self.connection.commit()
            self.connection.autocommit = True
            self.reregister(lifecycle="released", restart_step=0)
            self.connection.close()
            self.record(status="RELEASED", released_at=now(), authorization_id=authorization)
            self.done.set()
```

The lane records the dead tuples at the release, waits for the export's session to leave, and stops
the export.

**Vacuum sessions** (`vacuum`) runs a plain `VACUUM` of `user_sessions`. Before a release it runs
one pass and stops; after one it repeats for up to 30 seconds until at most half the dead tuples
counted at the release remain:

Source: `workshop/live/superbowl_runtime.py` lines 1300-1303

```python
        release = self.state.get("release") or {}
        released = bool(release.get("released_at"))
        ceiling = (1 - MIN_RECLAIMED_FRACTION) * (release.get("dead_at_release") or 0)
        deadline = time.monotonic() + (RECLAIM_DEADLINE_SECONDS if released else 0)
```

That is why VACUUM comes last: while the export's snapshot pins the horizon, a pass cannot remove
the dead tuples that snapshot might still need, which section 3 measures. The lane does not make
the two repairs wait for each other; the consumer comes first because Alex's paid order is waiting
on it, and Finish and reconcile needs both.

## 5. How Finish and reconcile proves recovery

`live superbowl finish` drains, reads Aurora again, and passes the observations to `assess` in
`workshop/live/superbowl_evidence.py`. The receipt has 20 checks, the 19 of `assess` plus
`evaluator_matches_freeze`:

- `isolated_run`, `healthy_before_incident`: records belong to this run, and the baseline delivered
  at least 100 orders with a ticket each.
- `incident_observed`, `holder_present_before`, `cleanup_constrained`: sections 1 and 3 held.
- `consumer_resume_authorized`, `consumer_repaired`: one consumed permit for `resume_consumer`; the
  consumer now accepts schemas 1 and 2, has restarted at least once, acknowledged orders after it
  resumed and is still delivering at finish.
- `kitchen_delivering`: the kitchen never stopped, or it resumed through an authorized control and
  is still delivering at finish.
- `slot_survived`: the same `orders_cdc` slot (wal2json, this database, WAL not lost) resumed from
  the preserved position, with contiguous acknowledgements and a later bookmark than before.
- `release_authorized`, `holder_released`: one consumed permit for `release_horizon`; the export's
  session is gone and every remaining snapshot is newer than the churn.
- `vacuum_ran_after_release`, `dead_tuples_reclaimed`: a counted VACUUM ran after the release and
  left at most half the dead tuples that were pinned.
  When the export was never released, the check reports "Release did not occur" instead of a count.
- `fresh_checkout`, `all_processes_drained`, `fresh_database_read`, `complete_request_outcomes`,
  `independent_reconciliation`: a new order after both repairs committed once with one ticket, the
  checkout, consumer and kitchen all caught up and stopped, and Aurora was read afterwards.
- `kitchen_reconciled`: every committed order has exactly one effective kitchen ticket.
- `evaluator_matches_freeze`: your recovery check is the one `submit` froze.

Slot progress alone is not recovery: the order matters, and so does the ticket count.

## 6. Tips for staging a fault like this yourself

- Use a disposable cluster. A logical slot that nobody advances retains WAL until the volume fills.
  The lab reuses one slot name, `orders_cdc`, and advances it on `start`; plan the same cleanup.
- Make the consumer's failure stop and wait, never skip. The consumer pauses without
  acknowledging, which is what keeps the bookmark valid.
- Take a measured baseline before changing anything, as `delivering` does (30 healthy seconds with
  every order ticketed), and measure the held VACUUM yourself.
- Bound DDL with `lock_timeout`. `ALTER TABLE ... SET DEFAULT` takes an exclusive lock briefly but
  queues behind any long transaction, and then everything queues behind it.
- Repair the owner, not the symptom. The export ends its own transaction; the consumer resumes
  from its own bookmark.
- Watch these: CloudWatch `OldestReplicationSlotLag` and `TransactionLogsDiskUsage` on the writer
  (the lab's own list; whether they follow this logical slot is still unconfirmed on Aurora), and
  `db.load.avg` by `db.user.name` in Database Insights. In PostgreSQL watch
  `pg_replication_slots.confirmed_flush_lsn`, `pg_stat_activity.backend_xmin` and `xact_start`,
  `pg_stat_user_tables.n_dead_tup`, and `pg_stat_progress_vacuum`.
- Keep a reader-instance claim out of it: the lab makes no claim that a query on a reader holds
  the writer's horizon.
