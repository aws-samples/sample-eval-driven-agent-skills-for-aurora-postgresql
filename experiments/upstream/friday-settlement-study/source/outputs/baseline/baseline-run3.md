# Friday payout scenario — Baseline (no skill) — Run 3

Verbatim agent transcript (`apg_investigation_agent`, opus-5, read-only). No skill loaded.

```text

================================================================================
apg_investigation_agent (self-contained; read-only data-source tools)
================================================================================
Model:    us.anthropic.claude-opus-5
Region:   us-east-1 (default; name a region per question to override)
Default DB: aeats-1 (<dbi-resource-id>)
  cluster:  prod-aeats (<cluster-resource-id>)
  databases: appdb
The database is chosen PER QUESTION -- name it (and optionally the region) in your ask.
Apply:    off (diagnosis only)
================================================================================

--- Prompt ---
On prod-aeats, customers placing orders at one specific restaurant get a 20-30 second spinner and then a timeout, while other restaurants work fine. It started during Friday peak. Investigate what is happening in the database and tell us exactly what to do.

I'll start by getting the lay of the land on this cluster.
Tool #1: list_databases

Tool #2: extract_db_load_with_dimensions

→ list_databases
  cluster: prod-aeats
  databases: ['appdb', 'postgres', 'rdsadmin']
  active_by_db_load: ['appdb', 'rdsadmin']
  start_time: 2026-09-16T03:04:41.029384+00:00
  end_time: 2026-09-17T03:04:41.029384+00:00

→ extract_db_load_with_dimensions
  metric: db.load.avg
  group_by: db.wait_event
  start_time: 2026-09-16T03:04:41.956456+00:00
  end_time: 2026-09-17T03:04:41.956456+00:00
  max_results: 25
Lock:Transactionid dominates DB load — that's row-level lock contention, exactly the signature of "one specific restaurant is slow, others fine". Let me dig in.
Tool #3: extract_db_load_with_dimensions

Tool #4: execute_read_only_cwli_query

→ extract_db_load_with_dimensions
  metric: db.load.avg
  group_by: db.sql_tokenized
  filter: {'db.wait_event.name': 'Lock:Transactionid'}
  start_time: 2026-09-16T03:04:47.781979+00:00
  end_time: 2026-09-17T03:04:47.781979+00:00
  max_results: 25

→ execute_read_only_cwli_query
  query:
    fields @timestamp, @message | filter @message like /(?i)(deadlock|still waiting|acquired|lock timeout|canceling statement)/ | sort @timestamp desc | limit 200
  log_group: /aws/rds/cluster/prod-aeats/postgresql
  log_type: postgresql
  start_time: 2026-09-16T03:04:47.956536+00:00
  end_time: 2026-09-17T03:04:47.956536+00:00
  limit: 1000
Found the culprit digest. Let me get its stats and look at live locking + schema.
Tool #5: extract_sql_stats

Tool #6: execute_read_only_db_query

→ extract_sql_stats
  sql_tokenized_id: <sql-digest-1>
  metric: db.load.avg
  start_time: 2026-09-16T03:04:57.133428+00:00
  end_time: 2026-09-17T03:04:57.133428+00:00

→ execute_read_only_db_query
  query:
    SELECT pid, state, wait_event_type, wait_event, (now()-xact_start)::text AS xact_age, (now()-state_change)::text AS state_age, backend_xid::text, backend_xmin::text, left(query,200) AS query FROM pg_stat_activity WHERE datname='appdb' AND state IS NOT NULL ORDER BY xact_start NULLS LAST LIMIT 50
  database: appdb
  cluster: prod-aeats
A 23-minute **idle in transaction** session holding xid 177355. Let me see exactly what it's locking.
Tool #7: execute_read_only_db_query

Tool #8: execute_read_only_db_query

→ execute_read_only_db_query
  query:
    SELECT l.pid, l.locktype, l.mode, l.granted, l.relation::regclass::text AS rel, l.page, l.tuple, l.transactionid::text AS xid FROM pg_locks l WHERE l.pid=93428 ORDER BY l.granted DESC, l.locktype
  database: appdb
  cluster: prod-aeats

→ execute_read_only_db_query
  query:
    SELECT query, calls, round(total_exec_time::numeric,1) AS total_ms, round(mean_exec_time::numeric,1) AS mean_ms, round(max_exec_time::numeric,1) AS max_ms, rows FROM pg_stat_statements WHERE query ILIKE '%restaurant_payouts%' OR query ILIKE '%restaurant%' ORDER BY total_exec_time DESC LIMIT 20
  database: appdb
  cluster: prod-aeats
The blocker holds RowExclusiveLock on `restaurant_payouts` while idle. Let me identify exactly which restaurant row is pinned.
Tool #9: execute_read_only_db_query

Tool #10: execute_read_only_db_query

→ execute_read_only_db_query
  query:
    SELECT p.restaurant_id, r.display_name, p.payout_state, p.xmin::text AS row_xmin, p.xmax::text AS row_xmax, p.ctid::text FROM agenteats.restaurant_payouts p JOIN agenteats.restaurants r USING (restaurant_id) WHERE p.xmax::text <> '0'
  database: appdb
  cluster: prod-aeats

→ execute_read_only_db_query
  query:
    SELECT a.pid, a.usename, a.application_name, a.client_addr::text AS client, a.backend_start::text, a.xact_start::text, a.state, (now()-a.state_change)::text AS idle_for, a.backend_type FROM pg_stat_activity a WHERE a.pid=93428
  database: appdb
  cluster: prod-aeats
Confirmed the victim row. Now let me check the timeout settings that explain the 20–30s spinner and why this session never gets reaped.
Tool #11: execute_read_only_db_query

Tool #12: execute_read_only_db_query

→ execute_read_only_db_query
  query:
    SELECT name, setting, unit, source FROM pg_settings WHERE name IN ('idle_in_transaction_session_timeout','statement_timeout','lock_timeout','deadlock_timeout','idle_session_timeout','log_lock_waits','max_connections')
  database: appdb
  cluster: prod-aeats

→ execute_read_only_db_query
  query:
    SELECT r.rolname, r.rolconfig::text FROM pg_roles r WHERE r.rolconfig IS NOT NULL
  database: appdb
  cluster: prod-aeats
Let me establish the timeline and confirm whether anything is blocked right now.
Tool #13: extract_db_load_with_dimensions

Tool #14: execute_read_only_db_query

→ extract_db_load_with_dimensions
  metric: db.load.avg
  group_by: db.wait_event
  start_time: 2026-09-17T00:00:00+00:00
  end_time: 2026-09-17T03:30:00+00:00
  max_results: 25

→ execute_read_only_db_query
  query:
    SELECT w.pid AS waiter, w.usename AS waiter_user, w.application_name, (now()-w.query_start)::text AS waiting_for, w.wait_event_type, w.wait_event, left(w.query,120) AS waiter_query, b.pid AS blocker, b.state AS blocker_state, b.application_name AS blocker_app FROM pg_stat_activity w LEFT JOIN pg_stat_activity b ON b.pid = ANY(pg_blocking_pids(w.pid)) WHERE cardinality(pg_blocking_pids(w.pid)) > 0
  database: appdb
  cluster: prod-aeats

Tool #15: execute_read_only_db_query

Tool #16: execute_read_only_db_query

→ execute_read_only_db_query
  query:
    SELECT pid, state, (now()-xact_start)::text AS xact_age, (now()-state_change)::text AS since_last_stmt, backend_xid::text AS xid, left(query,80) AS last_query FROM pg_stat_activity WHERE pid=93428
  database: appdb
  cluster: prod-aeats

→ execute_read_only_db_query
  query:
    SELECT relname, n_live_tup, n_dead_tup, n_tup_upd, n_tup_hot_upd, last_autovacuum::text, last_autoanalyze::text FROM pg_stat_user_tables WHERE schemaname='agenteats' ORDER BY n_tup_upd DESC NULLS LAST
  database: appdb
  cluster: prod-aeats

Tool #17: extract_db_load_with_dimensions

Tool #18: execute_read_only_db_query

→ extract_db_load_with_dimensions
  metric: db.load.avg
  group_by: db.user
  filter: {'db.wait_event.name': 'Lock:Transactionid'}
  start_time: 2026-09-17T00:00:00+00:00
  end_time: 2026-09-17T03:30:00+00:00
  max_results: 25

→ execute_read_only_db_query
  query:
    SELECT count(*) AS orders_last_2h FROM agenteats.orders WHERE restaurant_id=42 AND created_at > now() - interval '2 hours'
  database: appdb
  cluster: prod-aeats
I have a complete, airtight diagnosis — and the problem is **still live right now**. Here's what's happening.

## What's happening

A weekly payout batch job is holding a row lock on exactly one restaurant's payout row and never releasing it. Every customer checkout for that restaurant queues behind it forever.

**The blocker** (pid 93428):

| Field | Value |
|---|---|
| user / app | `svcadmin` / `payout-job:weekly` |
| connected & BEGAN txn | 2026-09-17 02:41:51 UTC |
| transaction age | **24+ minutes and growing** |
| state | `idle in transaction` |
| last statement | `SELECT 1` |
| locks held | `ExclusiveLock` on transactionid **177355**, `RowExclusiveLock` on `agenteats.restaurant_payouts` + its PK |

**The locked row** — this is your "one specific restaurant":

```
restaurant_id | display_name | payout_state | xmin   | xmax   | ctid
42            | kitchen-42   | pending      | 175576 | 177355 | (0,42)
```

`xmax = 177355` is the smoking gun: that row is pinned by the payout job's uncommitted transaction. The job ran `UPDATE restaurant_payouts SET payout_state=$1, external_payment_ref=$2 WHERE restaurant_id=$3` (4.2 ms, 1 row), took the row lock, then went off to talk to the external payment provider — **holding the transaction open across an external API call.**

**The victims** — the checkout path:

```sql
UPDATE agenteats.restaurant_payouts SET updated_at=now() WHERE restaurant_id=$1
```

- 100% of `Lock:Transactionid` DB load is user `agenteats_checkout` — the customer order path
- `Lock:Transactionid` is **0.0291 of 0.0306 total AAS ≈ 95% of all database load** in the 00:00–03:30 window
- One recorded execution of that UPDATE took **323,595 ms (5.4 minutes)** — it waited out the lock instead of timing out

**Why only one restaurant:** `restaurant_payouts` has exactly one row per restaurant (720 rows, PK on `restaurant_id`). Only row `(0,42)` is locked. Orders at every other restaurant touch a different row and never collide. This is row-level contention, not a resource problem — CPU is 0.0009 AAS, I/O is negligible. The database is almost completely idle while customers time out.

**Why 20–30 seconds then a timeout:** `lock_timeout = 0` and `statement_timeout = 0`. PostgreSQL will wait *forever* for that lock. The 20–30s spinner is your **application/connection-pool timeout** giving up — the database never does. Worse, every retry re-queues behind the same lock, so the waiter queue only grows during peak.

**Why nobody caught it:** two detection gaps.
1. `idle_in_transaction_session_timeout = 86400000` ms (**24 hours**, set in the configuration file) — effectively disabled.
2. The job sends `SELECT 1` keepalives every ~20–30s. I watched `now()-state_change` cycle between 11s and 17s while `now()-xact_start` climbed past 24 minutes. **Any monitor alerting on "idle in transaction" using `state_change` will never fire.** You must measure `xact_start`.

Also: `log_lock_waits = off`, and the CloudWatch log group `/aws/rds/cluster/prod-aeats/postgresql` **does not exist** — Postgres logs aren't being exported at all, so there's no forensic trail.

## Exactly what to do

Change-apply is off, so these are recommendations — I've made no changes.

**1. Right now — unblock restaurant 42.** Re-verify the session is still the stalled payout job (`xact_start` = 02:41:51, app `payout-job:weekly`), then:
```sql
SELECT pg_terminate_backend(93428);
```
`pg_cancel_backend` will **not** work — the session is idle, not executing a statement. Terminate is required. This is safe: the committed row still reads `payout_state='pending'` with a NULL `external_payment_ref`, so the payout write is entirely uncommitted and rolls back cleanly. Before re-running the job, confirm with the payment provider whether that payout was actually submitted — the rollback removes the DB record but cannot recall an external API call.

Verify recovery: `restaurant_payouts` should show no rows with `xmax <> '0'`, and `pg_blocking_pids()` should return empty.

**2. Today — make checkout fail fast instead of hanging.**
```sql
ALTER ROLE agenteats_checkout SET lock_timeout = '2s';
```
Turns a 30-second spinner into an immediate, retryable error and stops pool exhaustion. This is a containment measure, not the fix.

**3. Today — cap runaway transactions.** You're on PostgreSQL 17.10, so use `transaction_timeout`, which bounds the *whole transaction* and is not defeated by keepalives:
```sql
ALTER ROLE svcadmin SET transaction_timeout = '5min';
```
`idle_in_transaction_session_timeout` alone would not have caught this job, because the `SELECT 1` keepalives reset the idle clock. Apply per-role first rather than cluster-wide so you don't breakother batch jobs that legitimately run long.

**4. This week — turn the lights on.** Set `log_lock_waits = on` in the cluster parameter group (`deadlock_timeout` is already 1s, so waits over 1s get logged with the blocker's identity), and enable PostgreSQL log export to CloudWatch Logs. Right now the log group doesn't exist, which is why there's no evidence trail for the Friday incident — you're reconstructing it from live catalog state, which only worked because the problem happens to be reproducing at this moment.

**5. The actual fix — delete the checkout-path write.** This is the highest-value change:

```sql
UPDATE agenteats.restaurant_payouts SET updated_at=now() WHERE restaurant_id=$1
```

This statement has **no business value at order time**. It writes a timestamp to a payouts row while a customer waits, and in doing so makes every order at a restaurant serialize through a single row that a batch job also wants. Remove it from the checkout transaction entirely. If something downstream needs a "last activity" timestamp, derive it from `orders` (`max(order timestamp) WHERE restaurant_id=...`) or write to an append-only table where concurrent writers never collide. Removing this one statement eliminates the collision permanently, regardless of what the payout job does.

Note the corroborating evidence that this write is pure overhead: `restaurant_payouts` shows only `n_tup_upd = 3` lifetime, `n_hot_upd = 0`, and has never been autovacuumed. The table is not a hot table by design — checkout traffic was pointed at it by accident.

**6. The other actual fix — get the external API call out of the transaction.** Never hold a PostgreSQL transaction open across a payment-provider round trip. Restructure the payout job into three steps:

- **Claim:** short transaction — `UPDATE ... SET payout_state='submitting' WHERE restaurant_id=$1 AND payout_state='pending'`, then **COMMIT**. Lock held for milliseconds.
- **Call:** invoke the payment provider with an idempotency key, holding no database transaction and no open row lock.
- **Record:** short transaction — `UPDATE ... SET payout_state='paid', external_payment_ref=$1 WHERE restaurant_id=$2`, then **COMMIT**.

The idempotency key matters because step 2 can now be retried safely after a crash between steps, which the current all-in-one-transaction design papers over by holding the lock. Additionally, have the claim step use `SELECT ... FOR UPDATE SKIP LOCKED` so the job never queues behind live checkout traffic and simply defers any restaurant that's mid-order.

**7. Monitoring — close the detection gap.** Add two alerts:

```sql
-- alert if any idle-in-transaction session exceeds ~1 minute
SELECT max(now() - xact_start) FROM pg_stat_activity
WHERE state = 'idle in transaction';
```
Alert on **`xact_start`, never `state_change`** — that is precisely the mistake that let this run for 24 minutes undetected behind keepalives. Second, alarm on Performance Insights `Lock:Transactionid` average active sessions; at 95% of total DB load this incident would have been unmissable on that single signal.

## One thing to set expectations on

This will recur on **every run of the weekly payout job**, and the affected restaurant will be whichever one the job happens to stall on. "One specific restaurant" is not a property of restaurant 42 — kitchen-42 is simply the row the job was processing when it hung. The Friday-peak correlation is the job's schedule overlapping your traffic peak, which maximizes the number of customers queued behind the lock but is not the cause. So a fix that only addresses restaurant 42, or only reschedules the job, will not hold. Steps 5 and 6 are the ones that actually end this; steps 1–3 buy you the time to do them safely.

Also worth flagging: the current incident began at 02:41:51 UTC on 2026-09-17 and is *still open as I write this*. Whatever the payout job is waiting on externally, it has no timeout of its own — that's the underlying defect that turns a slow payment provider into a customer-facing checkout outage.```

