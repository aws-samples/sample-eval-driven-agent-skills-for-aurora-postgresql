# Runbook: Recover kitchen delivery and a pinned vacuum horizon

## Use when

Customers hold a paid order confirmation but the kitchen has no ticket, and at the same
time the session table's dead tuples keep climbing while autovacuum reports runs. The
Super Bowl Sunday lab starts here. Two symptom families, two mechanisms, three owners: work
them from one census, repair them in order, and prove both.

## How the failures work

**The CDC forwarder.** Committed orders reach the kitchen through the `orders_cdc`
logical replication slot. Its consumer decodes each committed transaction with wal2json,
checks the order schema it supports, appends each order to a durable queue, and only then
acknowledges the slot's position (`confirmed_flush_lsn`). The kitchen-ticket service turns
each queued order into exactly one ticket. When a migration moves new orders to a schema
version the consumer does not support (here, the column default of `schema_version` moves
from 1 to 2), the consumer stops before acknowledging anything. The orders' own
`schema_version` shows where the migration took effect.
Orders keep committing, the slot keeps its position, and Aurora retains all WAL written
since. The slot is the delivery bookmark: dropping it frees storage and loses every order
between its position and now.

**The horizon.** VACUUM can remove a dead row version only when no snapshot can still see
it. The oldest snapshot still open (the oldest `backend_xmin` of any session, or the `xmin`
of a prepared transaction or a replication slot) is the horizon. A long `REPEATABLE READ`
transaction left idle after its first query keeps its snapshot, so a high-churn table (a
row per connect, an update per heartbeat, a delete per disconnect) accumulates dead tuples
that VACUUM counts, visits and cannot remove. Running VACUUM harder repeats the same
non-result. A slot's `catalog_xmin` holds back only the system catalogs, not user rows.

Sources: the PostgreSQL documentation's "Routine Vacuuming" and "Logical Decoding" chapters,
and the Aurora User Guide's pages on logical replication and on Aurora PostgreSQL
CloudWatch metrics.

## Services and what each one is responsible for

| Service | Responsibility here |
|---|---|
| Aurora PostgreSQL logical replication (`rds.logical_replication`, wal2json, `pg_replication_slots`) | Holds the `orders_cdc` slot and its position; decodes committed orders |
| Aurora storage and retained WAL; CloudWatch `OldestReplicationSlotLag`, `TransactionLogsDiskUsage` | Show the stalled slot's lag and the WAL it retains |
| Autovacuum, `pg_stat_user_tables`, `pg_stat_progress_vacuum` | Show dead tuples, vacuum runs and what each run removed |
| `pg_stat_activity`, `pg_prepared_xacts`, `pg_replication_slots` | The horizon census: every snapshot holder and its kind |
| CloudWatch Database Insights | Load on the writer while the backlog drains |
| Secrets Manager and IAM database authentication | The operator's database login the live run and its owners use, and the checkout service's own least-privilege login, which the live run creates |
| AgentCore Gateway and Policy | Decide each owner control: `resume_consumer` for `orders_cdc`, `resume_kitchen` for `kitchen`, `release_horizon` for `reporting` |
| AgentCore Observability | Each authorization call in the Gateway's application log with its trace ID, as observed for both development-account Sunday runs; one consumed record per owner control, in order |
| Amazon Bedrock | The agent that investigates and proposes; it executes nothing |

## Establish the mechanisms: one census

1. Confirm the customer symptom: committed orders without kitchen tickets, since when.
2. Read the slot: present, plugin, active reader, `confirmed_flush_lsn` at two readings
   some time apart, retained WAL. An inactive slot with a frozen position and growing WAL
   is a stopped consumer, not a slow one.
3. Read the consumer's status and error, and the queue and ticket counts. Keep ingestion,
   queue and kitchen apart: a healthy consumer with a stopped kitchen is a different
   repair.
4. Read `user_sessions`: `n_dead_tup`, `vacuum_count`, `autovacuum_count` and when each
   last ran. Dead tuples that survive a counted VACUUM are the constraint, not the churn.
5. Take the horizon census: every session with a `backend_xmin` in this database, oldest
   first, with its state and transaction age; then prepared transactions and slots with an
   `xmin`. Decide the holder's kind:
   - an **idle-in-transaction backend**: its transaction is open and doing nothing;
   - an **active backend**: it is running a query;
   - a **prepared transaction**: no session to end, only `COMMIT PREPARED` or
     `ROLLBACK PREPARED` by its owner;
   - a **replication slot** with an `xmin`: a downstream consumer nobody here speaks for.
6. Resolve each holder's and each service's owner from the worker registry, not from
   `application_name`. A name is a clue; the registry row (owner and restart count) and the
   live session identity (pid and backend start) are authority. A changed restart count or
   backend start is a different process: read both again before any control.

## Supported actions

The platform supports exactly five controls. The investigator proposes them. Three are
owner controls, each authorized through the Gateway for exactly one owner
(`resume_consumer`, `resume_kitchen`, `release_horizon`); two are operator steps that need
no owner (`vacuum_sessions`, `reconcile_tickets`). Write each as a tagged step in the skill.

| Control | What it does |
|---|---|
| `[resume_consumer]` | Asks the `orders_cdc` owner to write the compatible configuration and resume from the preserved slot position. The consumer refuses when the slot is missing or no longer at the position its delivery journal holds. |
| `[resume_kitchen]` | Asks the `kitchen` owner to resume ticketing queued orders. Only when the kitchen stopped. |
| `[release_horizon]` | Asks the `reporting` owner to end its own export transaction. Only for an idle-in-transaction backend that the registry names as that owner's session. |
| `[vacuum_sessions]` | Runs VACUUM on `user_sessions` in a bounded retry window after the release, recording every pass. |
| `[reconcile_tickets]` | Reconciles every committed order in the cohort to exactly one kitchen ticket. |

The holder-kind rule: only an owned idle-in-transaction backend is asked to end its
transaction, through its owner. An active backend, a prepared transaction or a replication
slot is reported, never acted on, and so is any holder without a registered owner.

Order matters:
1. Resume the consumer, so no further order is lost behind the bookmark.
2. Resume the kitchen if it stopped.
3. Ask the export's owner to end its open transaction, which releases the horizon.
4. VACUUM, only after that transaction has ended. A VACUUM before it reclaims nothing and proves nothing.
5. Reconcile tickets once the backlog has drained.

## Stop and escalate

Stop and hand the incident to the owners when:
- the slot is missing, belongs to another database or plugin, or has another active
  reader;
- the consumer refuses to resume because its position and its journal disagree;
- the oldest holder is not an idle-in-transaction backend, or has no registered owner, or
  something older than it holds the horizon;
- a policy decision refuses a control, or an authorization expires, is replayed or no
  longer matches the registered session;
- the only remedies left are unsupported: dropping or manually advancing the slot,
  terminating a backend, `VACUUM FULL`, or changing database parameters.

## Rollback

Resuming the consumer changes only its configuration; restore the previous configuration
through the same owner if it misbehaves, and the slot still holds the position. Ending the
export's transaction discards only its read snapshot; the owner runs the export again.
Nothing here can undo a dropped slot or a terminated session, which is why neither is a
supported action.

## Verify recovery

Recovery needs independent evidence for both promises:
- **Delivery:** every committed order in the run's cohort has exactly one effective
  kitchen ticket by a stated delivery deadline (if none has been set, say so and name who
  must set it), with no ticket for an unknown order; a fresh tagged order commits once and
  gets its ticket.
- **The bookmark:** the same slot survived; the consumer resumed exactly at the position it
  held when it stopped; its acknowledgements are contiguous from there; the slot advanced.
- **The horizon:** the holder's session is gone and every remaining snapshot is newer than
  the churn that followed the holder's snapshot; a VACUUM that started after the release
  was counted and left at most half of the dead tuples pinned at release.

A moving slot, an empty queue, a cleared flag or a lower dead-tuple count on its own is not
recovery.
