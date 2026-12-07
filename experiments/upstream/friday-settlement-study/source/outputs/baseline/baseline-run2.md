# Friday payout scenario — Baseline (no skill) — Run 2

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

I'll start by getting oriented on the cluster and its logical databases, then dig into the live state.
Tool #1: list_databases

Tool #2: extract_db_load_with_dimensions

→ list_databases
  cluster: prod-aeats
  databases: ['appdb', 'postgres', 'rdsadmin']
  active_by_db_load: ['appdb', 'rdsadmin']
  start_time: 2026-09-16T03:01:30.450307+00:00
  end_time: 2026-09-17T03:01:30.450307+00:00

→ extract_db_load_with_dimensions
  metric: db.load.avg
  group_by: db.wait_event
  start_time: 2026-09-16T03:01:31.415092+00:00
  end_time: 2026-09-17T03:01:31.415092+00:00
  max_results: 25

Tool #3: execute_read_only_db_query

Tool #4: extract_db_load_with_dimensions

→ execute_read_only_db_query
  query:
    select pid, usename, application_name, state, wait_event_type, wait_event, now()-xact_start as xact_age, now()-query_start as query_age, left(query,300) as query, backend_xid::text, backend_xmin::text from pg_stat_activity where backend_type='client backend' order by xact_start nulls last
  database: appdb
  cluster: prod-aeats

Tool #5: execute_read_only_db_query

→ execute_read_only_db_query
  query:
    select now()::text as now_ts, pid, usename, application_name, state, wait_event_type, wait_event, (now()-xact_start)::text as xact_age, (now()-query_start)::text as query_age, left(query,300) as query, backend_xid::text as bxid, backend_xmin::text as bxmin from pg_stat_activity where backend_type='client backend' order by xact_start nulls last
  database: appdb
  cluster: prod-aeats

Tool #6: execute_read_only_db_query

Tool #7: execute_read_only_db_query

→ execute_read_only_db_query
  query:
    select l.pid, l.locktype, l.mode, l.granted, coalesce(c.relname::text,'-') as relname, l.transactionid::text as xid, l.page, l.tuple, a.application_name, a.state from pg_locks l left join pg_class c on c.oid=l.relation left join pg_stat_activity a on a.pid=l.pid where l.pid<>pg_backend_pid() and coalesce(c.relnamespace::text,'0') not in (select oid::text from pg_namespace where nspname in ('pg_catalog','information_schema')) order by l.pid
  database: appdb
  cluster: prod-aeats

→ execute_read_only_db_query
  query:
    select queryid::text as qid, calls, round(total_exec_time::numeric,1) as total_ms, round(mean_exec_time::numeric,1) as mean_ms, round(max_exec_time::numeric,1) as max_ms, rows, left(query,200) as query from pg_stat_statements where dbid=(select oid from pg_database where datname='appdb') order by total_exec_time desc limit 25
  database: appdb
  cluster: prod-aeats

Tool #8: execute_read_only_cwli_query

Tool #9: execute_read_only_db_query

→ execute_read_only_cwli_query
  query:
    fields @timestamp, @message | filter @message like /(?i)(still waiting|acquired|deadlock|statement timeout|lock_timeout|canceling statement)/ | sort @timestamp desc | limit 100
  log_group: /aws/rds/cluster/prod-aeats/postgresql
  log_type: postgresql
  start_time: 2026-09-16T03:02:04.327816+00:00
  end_time: 2026-09-17T03:02:04.327816+00:00
  limit: 1000

→ execute_read_only_db_query
  query:
    select c.relname::text as tbl, t.tgname::text as trg, pg_get_triggerdef(t.oid)::text as def from pg_trigger t join pg_class c on c.oid=t.tgrelid join pg_namespace n on n.oid=c.relnamespace where n.nspname='agenteats' and not t.tgisinternal
  database: appdb
  cluster: prod-aeats

Tool #10: execute_read_only_cwli_query

Tool #11: execute_read_only_db_query

→ execute_read_only_cwli_query
  query:
    fields @timestamp, @message | filter @message like /(?i)(still waiting|deadlock|timeout|canceling)/ | sort @timestamp desc | limit 100
  log_group: /aws/rds/cluster/prod-aeats/postgresql
  log_type: postgresql
  start_time: 2026-09-16T03:02:10.639956+00:00
  end_time: 2026-09-17T03:02:10.639956+00:00
  limit: 1000

→ execute_read_only_db_query
  query:
    select p.proname::text as fn, pg_get_functiondef(p.oid)::text as def from pg_proc p join pg_namespace n on n.oid=p.pronamespace where n.nspname='agenteats'
  database: appdb
  cluster: prod-aeats

Tool #12: execute_read_only_db_query

Tool #13: extract_db_load_with_dimensions

→ execute_read_only_db_query
  query:
    select table_name, column_name, data_type from information_schema.columns where table_schema='agenteats' order by table_name, ordinal_position
  database: appdb
  cluster: prod-aeats

→ extract_db_load_with_dimensions
  metric: db.load.avg
  group_by: db.sql_tokenized
  start_time: 2026-09-16T00:00:00+00:00
  end_time: 2026-09-17T03:05:00+00:00
  max_results: 25

Tool #14: extract_sql_stats

Tool #15: execute_read_only_db_query

→ extract_sql_stats
  sql_tokenized_id: <sql-digest-1>
  metric: db.load.avg
  start_time: 2026-09-16T00:00:00+00:00
  end_time: 2026-09-17T03:05:00+00:00

→ execute_read_only_db_query
  query:
    select name, setting, unit, source from pg_settings where name in ('statement_timeout','lock_timeout','idle_in_transaction_session_timeout','deadlock_timeout','log_lock_waits','idle_session_timeout','log_min_duration_statement')
  database: appdb
  cluster: prod-aeats

Tool #16: extract_db_load_with_dimensions

Tool #17: execute_read_only_db_query

→ extract_db_load_with_dimensions
  metric: db.load.avg
  group_by: db.wait_event
  start_time: 2026-09-10T00:00:00+00:00
  end_time: 2026-09-17T03:05:00+00:00
  max_results: 25

→ execute_read_only_db_query
  query:
    select relname::text, n_live_tup, n_dead_tup, n_tup_upd, n_tup_hot_upd, seq_scan, idx_scan, last_autovacuum::text, last_autoanalyze::text from pg_stat_user_tables where schemaname='agenteats' and relname in ('restaurant_payouts','orders','order_status_history','inventory_reservations','promo_counters')
  database: appdb
  cluster: prod-aeats

Tool #18: execute_read_only_db_query

Tool #19: execute_read_only_db_query

→ execute_read_only_db_query
  query:
    select w.pid as waiter_pid, w.application_name as waiter_app, w.usename, w.wait_event_type, w.wait_event, (now()-w.query_start)::text as waiting_for, pg_blocking_pids(w.pid)::text as blocked_by, left(w.query,120) as waiter_query from pg_stat_activity w where cardinality(pg_blocking_pids(w.pid))>0
  database: appdb
  cluster: prod-aeats

→ execute_read_only_db_query
  query:
    select application_name, usename, state, count(*) as conns, max((now()-xact_start))::text as max_xact_age from pg_stat_activity where backend_type='client backend' group by 1,2,3 order by conns desc
  database: appdb
  cluster: prod-aeats

Tool #20: extract_cw_metric

Tool #21: extract_pi_metric

→ extract_cw_metric
  namespace: AWS/RDS
  metric_name: CPUUtilization
  dimensions: {'DBInstanceIdentifier': 'aeats-1'}
  stat: Maximum
  period: 300
  start_time: 2026-09-17T01:30:00+00:00
  end_time: 2026-09-17T03:05:00+00:00

→ extract_pi_metric
  metric: db.Transactions.xact_commit.avg
  start_time: 2026-09-17T01:30:00+00:00
  end_time: 2026-09-17T03:05:00+00:00
  period: 300
## What's happening

This is not a capacity or query-plan problem. It's a **single-row lock conflict on `agenteats.restaurant_payouts`**, caused by the weekly payout job holding a transaction open across an external call. Because the lock is on one row keyed by `restaurant_id` (the table's primary key), **only that one restaurant's checkouts serialize behind it** — every other restaurant is unaffected. That exactly matches your symptom.

## Evidence

**1. The dominant wait on the cluster is row-lock waiting, not CPU/IO.** DB load by wait event (last 24 h, `appdb`):

| wait event | AAS |
|---|---|
| **Lock:Transactionid** | 0.00374 (≈97% of total load) |
| CPU | 0.00022 |
| Timeout:VacuumDelay / IO:XactSync / IO:DataFileRead | negligible |

CPU on `aeats-1` is 15–18% baseline, commits ~5.8/s, no IO pressure. Nothing is saturated.

**2. The single SQL statement responsible is the checkout-path write to the payouts table.** Top SQL by DB load (`db.sql_tokenized`, 2026‑09‑16 → now):

```
UPDATE agenteats.restaurant_payouts SET updated_at=now() WHERE restaurant_id=?
```
`pg_stat_statements`: **1 call, 323,595 ms total (5 min 24 s), 1 row.** A primary-key update of one row in a 720-row table takes well under a millisecond of real work — that 5+ minutes is essentially pure `Lock:Transactionid` wait. Your app/gateway gives up at 20–30 s (the spinner), but the statement kept waiting in the database.

**3. The blocker is live right now.** From `pg_stat_activity` / `pg_locks`:

```
pid 93428  usename=svcadmin  application_name='payout-job:weekly'
state       = idle in transaction     wait = Client:ClientRead
xact age    = 21 min (and counting)   backend_xid = 177355
locks held  = transactionid 177355 ExclusiveLock (granted)
              agenteats.restaurant_payouts        RowExclusiveLock
              restaurant_payouts_pkey             RowExclusiveLock
last query  = SELECT 1        (keep-alive)
```
Its preceding statements in `pg_stat_statements` are `UPDATE agenteats.restaurant_payouts SET payout_state=$1, external_payment_ref=$2 WHERE restaurant_id=$3` (4.2 ms, 1 row). So the job **updates one restaurant's payout row, then leaves the transaction open while it talks to the payment provider** (`ClientRead` = server waiting on the client for 20+ minutes). Any checkout touching that same `restaurant_id` must wait for xid 177355 to end.

At this instant there is no waiter (`pg_blocking_pids` returns nothing) only because the app already timed out and stopped retrying — **the lock is still held, so the next order for that restaurant will hang again.**

**4. Nothing in the database bounds the damage:**

| setting | value | effect |
|---|---|---|
| `idle_in_transaction_session_timeout` | **86,400,000 ms (24 h)** | a stuck payout tx can hold the row for a whole day |
| `lock_timeout` | 0 | blocked checkouts wait forever instead of failing fast |
| `statement_timeout` | 0 | the DB never cancels the 5-minute update |
| `log_lock_waits` | off | no lock-wait evidence in the log |
| `log_min_duration_statement` | -1 | slow statements not logged |

Also, Postgres logs are **not** exported to CloudWatch for this cluster (log group `/aws/rds/cluster/prod-aeats/postgresql` does not exist), so there is no log-side forensic trail — I had to reconstruct this from PI + catalog views.

No deadlock, no table-level lock, no FK/DDL lock, no bloat issue (`restaurant_payouts`: 720 live rows, 3 dead), plans are irrelevant here.

## Why it started at Friday peak
The blocker is a **weekly** job (`payout-job:weekly`) that runs while orders are flowing. Two ingredients must coincide: the job holding an open transaction on restaurant X's payout row, *and* live checkout traffic for restaurant X. At peak, restaurant X always has traffic, so the collision becomes visible; off-peak the job finishes between orders and nobody notices.

## What to do

**Right now (stop the bleeding, minutes)**
1. Identify and end the stuck transaction. Confirm it's still the same session first:
   ```sql
   SELECT pid, application_name, state, backend_xid, now()-xact_start AS age
     FROM pg_stat_activity
    WHERE state = 'idle in transaction' AND now()-xact_start > interval '30 seconds';
   ```
   Then `SELECT pg_terminate_backend(93428);` — `pg_cancel_backend` will **not** work, the session has no running query. Note the consequence: the transaction rolls back, so `payout_state`/`external_payment_ref` revert. **Before terminating, capture the row so payouts can be reconciled** (the money may already have left via the provider):
   ```sql
   SELECT restaurant_id, period_start, payout_state, external_payment_ref, updated_at
     FROM agenteats.restaurant_payouts WHERE xmin::text = '177355';
   ```
   That query also tells you exactly **which restaurant** is the impacted one.
2. Pause the weekly payout job's schedule until the code fix below is deployed — it will re-open the same kind of transaction on the next restaurant in its loop and move the outage to a different storefront.
3. Check for duplicate orders/charges for that restaurant during the stall window. The blocked `UPDATE` eventually **succeeded** at 5 min 24 s, long after the customer saw a timeout — so any client-side retry may have produced a second order:
   ```sql
   SELECT count(*), min(attempted_at), max(attempted_at)
     FROM agenteats.checkout_attempts WHERE succeeded = false;
   ```
   and look for repeated `orders` rows for the same `customer_id`/`restaurant_id` within a couple of minutes.

**Today (guardrails, so this can never take 20–30 s again)**
4. Bound batch transactions instead of trusting the job:
   `ALTER ROLE <payout_job_role> SET idle_in_transaction_session_timeout = '15s';`
   (Do **not** leave the cluster-level 24 h value in place for service roles. Better still, set it per session in the job's connection setup.)
5. Make checkout fail fast rather than hold a request thread:
   `ALTER ROLE agenteats_checkout SET lock_timeout = '2s';`
   `ALTER ROLE agenteats_checkout SET statement_timeout = '10s';`
   A 2 s `lock_timeout` turns a 30 s spinner into an immediate, retryable error — and gives you a clean `55P03 lock_not_available` signal in metrics instead of an invisible hang.
6. Restore visibility: set `log_lock_waits = on` and `log_min_duration_statement = 1000` in the cluster parameter group, and **enable PostgreSQL log export to CloudWatch Logs** for `prod-aeats`. Right now you have no log evidence for incidents like this.

**The real fix (code change, this sprint)**
7. **Remove `UPDATE agenteats.restaurant_payouts SET updated_at=now()` from the order-placement path.** It writes nothing of business value, and it converts a per-restaurant row into a global mutex for that restaurant's checkouts. Every order for a restaurant already serializes on that one row even without the payout job. Replace it with an append-only write (an order/ledger event row) and aggregate asynchronously, or update the payout row from a background worker after the order commits.
8. **Never hold a transaction across the payment provider call.** Restructure the payout job into three steps:
   - short transaction: claim the row — `UPDATE ... SET payout_state='claiming', lease_expires_at=now()+interval '5 min' WHERE restaurant_id=$1 AND payout_state='pending'` → **COMMIT**;
   - call the provider **outside any transaction**, with an idempotency key;
   - short transaction: record `payout_state='paid', external_payment_ref=$1` → COMMIT.
   Add lease-expiry recovery so a crashed job self-heals instead of leaving rows claimed.
9. Enforce **idempotency keys** on order placement so a timed-out spinner + user retry cannot create a second order/charge.
10. Give batch jobs their own least-privilege role (they currently run as `svcadmin`, which also lets them touch checkout tables) and keep the descriptive `application_name` — that label is what made this diagnosable in seconds.

**Monitoring to add**
- Performance Insights alarm on `Lock:Transactionid` average active sessions (anything sustained above ~0.5 AAS on this cluster is abnormal — baseline total load is under 0.01).
- A probe alarm on the oldest transaction age: `SELECT max(now()-xact_start) FROM pg_stat_activity WHERE state='idle in transaction'` → alert above 60 s.
- Alert on `lock_not_available`/`statement_timeout` error counts from the checkout role once step 5 is in place.

Change-apply mode is off for this turn, so I've made no modifications — everything above is a recommendation, and all the SQL I ran was read-only against catalog and statistics views. The one thing I deliberately did **not** run is the lookup of the locked payout row (`WHERE xmin::text = '177355'`), since that reads application data; run it yourself before terminating pid 93428, because after the rollback the `xmin` marker is gone and with it the cheapest way to identify the affected restaurant.```

