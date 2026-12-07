# Behind the incident: Friday Frenzy

This note shows how the lab builds its incident, so you can see that nothing is faked and reuse
the idea in your own test environment. Every excerpt is quoted from the file named above it, and
`experiments/scenarios/tests/test_behind_the_incident.py` fails if the code moves. The animations
in the guide are illustrations; this note is the code.

## 1. What Start incident runs

The app's **Start incident** button runs `live friday inject` through
`backend/workshop_backend/lab_actions.py` (the `live-inject` action). The command is
`LiveRun.inject` in `workshop/live/friday_runtime.py`. It first measures the healthy minute
from the checkouts the workers `live friday start` launched have already logged after their first
15 seconds (once more, fresh, if that minute fails), then starts the payout job, then watches the
lock queue form.

`start` seeds one run in the schema `weekend`: two merchant rows (Red Hook Wings, merchant
`restaurant-42`, and Canal Dumpling, the control) and one due payout obligation. It then launches
the payout provider and two Java checkout workers, one per restaurant:

Source: `workshop/live/friday_runtime.py` lines 440-444

```python
        database.execute(
            "INSERT INTO weekend.settlement_obligations (run_id, merchant_id, period_id, "
            "chunk_id, amount_minor, currency) VALUES (%s, %s, %s, %s, %s, %s)",
            (self.run_id, *OBLIGATION.values()),
        )
```

The obligation itself is `week-38`, `chunk-1`, 12,500 minor units in USD (`OBLIGATION`, lines
68-74 of the same file).

The incident is two things in a row. First the lane arms a stall in the loopback payout provider
by writing `provider-stall.json`. Then it launches the payout job, `payout-job:weekly`. The job
takes Red Hook Wings' merchant row inside its transaction, as a plain `UPDATE`:

Source: `workshop/live/friday_settlement.py` lines 164-170

```python
        updated = connection.execute(
            f"UPDATE {SCHEMA}.merchants SET balance_minor = balance_minor - %s "  # noqa: S608
            "WHERE run_id = %s AND merchant_id = %s",
            (obligation["amount_minor"], run_id, merchant),
        )
        if updated.rowcount != 1:
            raise RuntimeError("The run's merchant row is missing.")
```

It then asks the provider to pay. The provider records the payment durably and then, because the
stall is armed, never answers:

Source: `workshop/live/friday_provider.py` lines 63-68

```python
    def record(self, payload: dict) -> dict:
        row = dict(self.ledger.record(payload))
        if self._take_stall():
            self.log.event("stalled", 0, chunk_id=row.get("chunk_id"))
            self.released.wait(STALL_SECONDS)
        return row
```

The job cannot tell whether the money moved, so it keeps its transaction open and sits idle in
transaction, holding the row lock. The provider has no idempotency on purpose: a second request
for the same chunk makes a second payment.

Every checkout at Red Hook Wings updates that same row, so each one queues behind the job. The
participant's own order does this inside `probe_checkout`:

Source: `workshop/live/friday_runtime.py` lines 889-901

```python
                connection.execute(f"SET LOCAL statement_timeout = {CHECKOUT_TIMEOUT_MS}")
                if self.state.get("containment") and not self.state["containment"].get("lifted_at"):
                    connection.execute(f"SET LOCAL lock_timeout = '{CONTAINMENT_LOCK_TIMEOUT}'")
                connection.execute(
                    "UPDATE weekend.merchants SET open_orders = open_orders + 1 "
                    "WHERE run_id = %s AND merchant_id = %s",
                    (self.run_id, RESTAURANT),
                )
                connection.execute(
                    "INSERT INTO weekend.checkout_orders (run_id, order_id, event_id, "
                    "merchant_id, schema_version) VALUES (%s, %s, %s, %s, 2)",
                    (self.run_id, order, probe["event_id"], RESTAURANT),
                )
```

During the incident that order fails with SQLSTATE `57014` (statement timeout) after about 25
seconds. The background Java workers fail differently: they send the same 25 second
`statement_timeout` as a startup option, but their JDBC socket timeout is 20 seconds and fires
first, so a worker's failed checkout carries SQLSTATE `08006` after about 20 seconds:

Source: `experiments/scenarios/live-week/WeekCheckoutWorker.java` lines 117-123

```java
        config.addDataSourceProperty("socketTimeout", "20");
        config.addDataSourceProperty("connectTimeout", "10");
        // No per-borrow session SET. The corrected Midweek connection contract
        // remains in effect; only Friday's merchant-row write is added. A checkout
        // timeout travels as a startup parameter, never as a SET.
        if (timeoutMs != null)
            config.addDataSourceProperty("options", "-c statement_timeout=" + timeoutMs);
```

Canal Dumpling's row is a different row, so its checkouts keep committing. That contrast is the
evidence that the problem is one lock, not the database.

## 2. What each owner does

Three processes act in this lab, and the lane is the only caller of their controls.

- `friday_provider.py` is the loopback payout provider. It keeps a durable ledger of receipts and
  stalls exactly one payment when the stall flag names the run.
- `friday_settlement.py` is the payout job (owner `settlement`, interruption `checkpoint`). It
  registers its own backend, takes the row, pays, and on a stall holds its transaction. It accepts
  a checkpoint only from a bearer-keyed loopback request, and only after it finds, on its own
  connection, a consumed authorization bound to its exact backend and registry version. Then it
  reads the provider's ledger, requires exactly one matching paid receipt, records the completion
  and commits. If the connection is lost, its supervisor retries the chunk once; that retry is what
  pays twice after a `pg_terminate_backend`. If the owner is asked to stop or the hold runs out, it
  rolls back and escalates:

Source: `workshop/live/friday_settlement.py` lines 235-242

```python
        deadline = time.monotonic() + float(self.config["hold_seconds"])
        while True:
            outcome = hold(connection, stop=self.stop, request=self.request, deadline=deadline)
            if outcome != "request":
                connection.rollback()
                self.log.event("rolled_back", self.restart_count, reason=outcome)
                self.escalate(f"the payout outcome is unresolved after a {outcome}")
                return
```

- `friday_eta.py` is the advanced track's blocker, an ETA recompute whose registry entry permits
  interruption. It touches the same row without changing it and holds until terminated:

Source: `workshop/live/friday_eta.py` lines 51-55

```python
        updated = connection.execute(
            f"UPDATE {SCHEMA}.merchants SET open_orders = open_orders "  # noqa: S608
            "WHERE run_id = %s AND merchant_id = %s",
            (config["run_id"], config["merchant_id"]),
        )
```

Your repair controls do not reach these processes directly. `live friday checkpoint` and
`terminate` go through `week_host.run_control`: the lane re-reads the registry and the live backend,
calls the AgentCore Gateway, AgentCore Policy decides, the executor issues a 30-second single-use
record, the lane consumes it, and only then does the local action run. Policy has no permit for
terminating the `settlement` owner, so `terminate --owner settlement` is refused by default and
nothing changes. A denied, expired, replayed or unverifiable record produces no side effect. A run
spends at most one permit per control.

## 3. How the run proves the incident is real

`inject` records two stages, `blocker` and `symptoms` (names pinned in
`experiments/scenarios/tests/start-progress-shapes.json`). The `symptoms` stage samples every 5
seconds for at most 240 seconds. Each sample asks one question of `pg_stat_activity`:

Source: `workshop/live/friday_runtime.py` lines 117-131

```python
LOCK_SAMPLE_SQL = """
WITH blocker AS (
  SELECT pid, xact_start FROM pg_stat_activity
  WHERE pid = %(pid)s AND (%(started)s::text IS NULL OR backend_start::text = %(started)s)
)
SELECT clock_timestamp() AS observed_at,
       count(*) FILTER (WHERE wait_event_type = 'Lock') AS waiters,
       count(*) FILTER (WHERE (SELECT pid FROM blocker) = ANY (pg_blocking_pids(activity.pid)))
         AS blocked_by_blocker,
       (array_agg((pg_blocking_pids(activity.pid))[1])
          FILTER (WHERE lower(wait_event) = 'transactionid'))[1] AS blocker_pid,
       (SELECT xact_start IS NOT NULL FROM blocker) AS blocker_in_transaction
FROM pg_stat_activity AS activity
WHERE datname = current_database() AND application_name = %(service)s
"""
```

`waiters` counts Red Hook Wings' backends waiting on any `Lock`, `blocked_by_blocker` counts those
that `pg_blocking_pids` ties to the registered payout backend, and `blocker_pid` is read from
sessions waiting on `transactionid`. A sample only counts when all three agree on this run's
blocker. Four conditions must then hold:

Source: `workshop/live/friday_evidence.py` lines 206-220

```python
    return {
        "lock_queue": (
            ours and sustained,
            {"waiting_samples": waiting, "samples": samples, "seconds": span},
        ),
        "failures": (
            len(affected) >= AFFECTED_MINIMUM and failed >= AFFECTED_FAILURE_RATE * len(affected),
            {"checkouts": len(affected), "failed": failed},
        ),
        "control": (
            len(control) >= CONTROL_MINIMUM and committed >= SUCCESS_RATE * len(control),
            {"checkouts": len(control), "committed": committed},
        ),
        "duration": (seconds >= INCIDENT_SECONDS, {"seconds": int(seconds)}),
    }
```

In words: every sample over at least 30 seconds saw checkouts waiting behind the registered
blocker; at least 16 Red Hook Wings checkouts happened and 95 percent failed; at least 100 Canal
Dumpling checkouts happened and 99 percent committed; and the window lasted 60 seconds.

You can run the same view yourself with `live friday inspect` or
`psql -X -v run_id="$FRIDAY_RUN" -f labs/02-friday-frenzy/inspect.sql`. The first query is the lock
graph:

Source: `labs/02-friday-frenzy/inspect.sql` lines 12-21

```sql
-- The lock graph: every waiting checkout and whoever it waits for, plus the owners.
SELECT pid, application_name, state, wait_event_type, wait_event,
       pg_blocking_pids(pid) AS blocked_by, backend_start,
       round(extract(epoch FROM clock_timestamp() - xact_start)::numeric, 1)
         AS transaction_seconds,
       left(query, 80) AS query
FROM pg_stat_activity
WHERE datname = current_database()
  AND (wait_event_type = 'Lock'
       OR application_name IN ('payout-job:weekly', 'eta-recompute'))
```

`blocked_by` lists the pids a waiting session is queued behind, `wait_event_type` and `wait_event`
say what it waits for, and `transaction_seconds` is how long the blocker's transaction has been
open. The file's later queries show the locks on the `merchants` table, the registry (matched by
pid and backend start time, never by `application_name`, which anyone can set), committed
checkouts per restaurant, and each obligation with whether it is recorded complete. The
provider's ledger is not in the database; `inspect` reads it through the provider's own API.

## 4. How the repair works

The owner doesn't end its transaction early, it finishes it: confirm the payment with the
provider, record it, then commit. The lock on Red Hook Wings' row clears as a consequence.

**Try terminating the payout job** (`terminate --owner settlement`) comes first so you see why it
is the wrong repair. AgentCore Policy has no permit for terminating the `settlement` owner, so the
Gateway refuses, the lane prints `Refused by policy` and nothing runs. Had a termination reached
the backend, the owner's supervisor would retry the chunk on a new connection:

Source: `workshop/live/friday_settlement.py` lines 93-101

```python
    def run(self) -> None:
        """Run the chunk; on a lost connection, retry it once; escalate anything else."""
        try:
            try:
                self.attempt(1)
            except ConnectionLost:
                self.log.event("connection_lost", 1)
                self.log.event("retry", 2)
                self.attempt(2)
```

The loopback provider has no idempotency, so the retry pays the chunk again (the module's opening
comment says so), and `settlement_paid_once` fails.

**Ask the owner to checkpoint** (`checkpoint`) is one Gateway call and one loopback request. The
lane asks the Gateway for a `request_checkpoint` record for the payout job, Policy allows it because
the owner is `settlement`, and the lane consumes the 30-second single-use record. Only then does it
send the request on the owner's bearer-keyed channel, and it waits for the owner's answer:

Source: `workshop/live/friday_runtime.py` lines 750-755

```python
        def request() -> int:
            sent["at"] = lane.now()
            return self.send_checkpoint(blocker["worker_run"])

        self.authorize("request_checkpoint", "settlement", blocker["worker_run"], request)
        answer = self.wait_for_commit(seen)
```

The owner's `/checkpoint` handler accepts only this run's worker, only while it is holding, and
wakes the hold loop. The owner then checks the record itself. Its registry row must still match
what it registered, and the consumed record must be bound to its own session:

Source: `workshop/live/friday_settlement.py` lines 53-62

```python
_AUTHORIZATION_SQL = (
    "SELECT a.authorization_id FROM weekend.authorizations a "
    "JOIN pg_stat_activity s ON s.pid = pg_backend_pid() "
    "WHERE a.run_id = %s AND a.worker_run = %s AND a.action = 'request_checkpoint' "
    "AND a.owner = 'settlement' AND a.backend_pid = s.pid AND a.backend_start = s.backend_start "
    "AND a.registry_version = %s AND a.restart_count = %s AND a.consumed_at IS NOT NULL "
    "AND a.consumed_by = 'friday-cli' "
    "AND a.consumed_at >= clock_timestamp() - interval '60 seconds' "
    "ORDER BY a.consumed_at DESC"
)
```

The record must name this run and worker, the `settlement` owner, the pid and `backend_start` of the
owner's own session, its current registry version and restart count, have been consumed by the lane
in the last 60 seconds, and not have been used before. A record for another backend, an earlier
registration or the retry's restart count does not match, and the owner keeps holding.

Then the owner resolves the in-flight payment with the provider instead of guessing:

Source: `workshop/live/friday_settlement.py` lines 271-283

```python
        receipts = self._provider("/receipts").get("receipts", [])
        paid = [
            row
            for row in receipts
            if row.get("status") == "paid" and all(row.get(k) == obligation[k] for k in MONEY)
        ]
        if len(paid) != 1:
            connection.rollback()
            self.log.event("reconciliation_required", self.restart_count, paid=len(paid))
            self.escalate(f"the provider shows {len(paid)} payments for the chunk")
            return True
        self.complete(connection, paid[0], "checkpoint_committed", authorization)
        return True
```

Exactly one paid receipt that matches the chunk's merchant, period, chunk, amount and currency
means the payment happened once: the owner inserts its row into `settlement_completions` with that
receipt and commits. None, or more than one, is not one clean payment: it rolls back, logs
`reconciliation_required`, marks its registration `reconciliation_required`, and the lane prints
that the owner did not commit and to escalate. The commit is what releases the row lock; after it,
the owner marks its registration completed:

Source: `workshop/live/friday_settlement.py` lines 215-227

```python
        connection.commit()
        self.log.event(
            kind,
            self.restart_count,
            checkpoint_id=checkpoint_id,
            provider_receipt_id=receipt["provider_receipt_id"],
            authorization_id=authorization,
        )
        self.version += 1
        with connection.transaction():
            completed = {**self.fields, "lifecycle": "completed", "registry_version": self.version}
            register_worker(connection, **completed)
        self.log.state(state="COMPLETED")
```

Once the owner reports `COMPLETED`, the lane waits for the blocker's lock to clear and records
when it did. Omar's next order (**Try order again**) is the first that should commit. The lane
spends at most one permit per control, so a second checkpoint in the same run is refused before
any Gateway call.

## 5. How Finish and reconcile proves recovery

`live friday finish` measures a fresh 60-second window and passes the observations to `assess` in
`workshop/live/friday_evidence.py`. The receipt has 14 checks, the 13 of `assess` plus
`evaluator_matches_freeze`:

- `isolated_run`, `healthy_before_incident`, `incident_observed`: the run's records are its own,
  the baseline was healthy, and the incident met section 3 before the recovery window.
- `decision_authorized`: exactly one Gateway permit for the track's control (`request_checkpoint`
  for `settlement`), with the registry and live identity confirmed and the record consumed once by
  the lane.
- `no_protected_termination`: the payout backend never lost its connection, registered once and committed on
  that registration, so nothing terminated it and no retry happened.
- `checkpoint_committed`: the owner committed after the authorized request, every obligation is
  recorded complete, and the lock clearing was observed.
- `recovery_window` and `fresh_checkout`: at least 60 seconds after the lock cleared with healthy
  checkouts, and a tagged order at Red Hook Wings committed after it with one independent row.
- `all_processes_drained`, `fresh_database_read`, `complete_request_outcomes`,
  `independent_reconciliation`: everything stopped cleanly, the ledger was read afterwards, each
  request ended COMMITTED or ERROR, and each accepted order is exactly one committed row.
- `settlement_paid_once`: every due obligation matches exactly one effective provider payment and its Aurora completion receipt, with
  none missing or duplicated.
- `evaluator_matches_freeze`: your recovery check is the one `submit` froze.

A `lock_timeout` set by `contain` is named in the receipt as containment and never counted as
recovery.

## 6. Tips for staging a fault like this yourself

- Stage it on a disposable database, never production. A held row lock queues every writer to
  that row, and with a connection pool the queue turns into pool exhaustion elsewhere.
- Use a dedicated login for the test checkouts and tag every test order with the run, as the lane
  does, so you can find and discount your own rows afterwards.
- Make the blocker identifiable by evidence, not by name. The registry matches pid and
  `backend_start`, because `application_name` is set by the client.
- Bound everything with time. The lab's workers stop 4 hours after `start`, the incident check
  gives up after 240 seconds, and `hold_seconds` ends the payout job's hold with a rollback.
- Fail closed on controls. One single-use permit per control, a 30-second record, and no action
  unless every check passed.
- Know your timeouts before you read the symptom. A client socket timeout shorter than
  `statement_timeout` changes the SQLSTATE you see (`08006` instead of `57014`), and
  `lock_timeout` is a separate setting again.
- Watch these: CloudWatch `CPUUtilization` and `DatabaseConnections` on the writer (both look
  healthy here, which is the point); in Database Insights, `db.load.avg` split by the wait events
  `Lock:transactionid` and `Lock:tuple`. In PostgreSQL, the first session to queue for a row waits
  on the holder's transaction ID and later ones queue on the row's tuple lock, so you will see both
  (see "Explicit Locking" in the PostgreSQL manual,
  https://www.postgresql.org/docs/current/explicit-locking.html). Use `pg_blocking_pids(pid)`
  to name the blocker.
- Never fix a stuck external side effect by killing the transaction that is waiting on it. A
  rollback undoes the row, not the payment.
