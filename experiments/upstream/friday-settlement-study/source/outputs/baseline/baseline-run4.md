# Friday payout scenario — Baseline (no skill) — Run 4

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

I'll start by discovering the logical databases and getting a picture of current load on the cluster.
Tool #1: list_databases

Tool #2: extract_db_load_with_dimensions

→ list_databases
  cluster: prod-aeats
  databases: ['appdb', 'postgres', 'rdsadmin']
  active_by_db_load: ['appdb', 'rdsadmin']
  start_time: 2026-09-16T03:07:25.216250+00:00
  end_time: 2026-09-17T03:07:25.216250+00:00

→ extract_db_load_with_dimensions
  metric: db.load.avg
  group_by: db.wait_event
  start_time: 2026-09-16T03:07:26.192581+00:00
  end_time: 2026-09-17T03:07:26.192581+00:00
  max_results: 25
Lock:Transactionid dominates the (small) load — classic row-level serialization on one key. Let me dig in.
Tool #3: extract_db_load_with_dimensions

Tool #4: execute_read_only_db_query

→ extract_db_load_with_dimensions
  metric: db.load.avg
  group_by: db.sql_tokenized
  filter: {'db.wait_event.name': 'Lock:Transactionid'}
  start_time: 2026-09-16T03:07:31.984487+00:00
  end_time: 2026-09-17T03:07:31.984487+00:00
  max_results: 25

→ execute_read_only_db_query
  query:
    select pid, usename, state, wait_event_type, wait_event, now()-xact_start as xact_age, now()-query_start as query_age, left(query,300) as q from pg_stat_activity where datname='appdb' and state is not null order by xact_start nulls last limit 40
  database: appdb
  cluster: prod-aeats

Tool #5: execute_read_only_db_query

Tool #6: extract_sql_stats

→ execute_read_only_db_query
  query:
    select pid, usename, application_name, state, wait_event_type, wait_event, (now()-xact_start)::text as xact_age, (now()-query_start)::text as query_age, (now()-state_change)::text as since_state, left(query,200) as q from pg_stat_activity where datname='appdb' order by xact_start nulls last limit 40
  database: appdb
  cluster: prod-aeats

→ extract_sql_stats
  sql_tokenized_id: <sql-digest-1>
  metric: db.load.avg
  start_time: 2026-09-16T03:07:36.382815+00:00
  end_time: 2026-09-17T03:07:36.382815+00:00
A long-idle transaction is the prime suspect. Let me confirm what it holds and find the victims in the logs.
Tool #7: execute_read_only_db_query

Tool #8: execute_read_only_cwli_query

→ execute_read_only_db_query
  query:
    select l.pid, l.locktype, l.mode, l.granted, coalesce(c.relname,'-') as rel, l.transactionid::text as xid, l.page, l.tuple from pg_locks l left join pg_class c on c.oid=l.relation where l.pid=93428 order by l.granted, l.locktype
  database: appdb
  cluster: prod-aeats

→ execute_read_only_cwli_query
  query:
    fields @timestamp, @message | filter @message like /waiting for|canceling|timeout|deadlock/ | sort @timestamp desc | limit 60
  log_group: /aws/rds/cluster/prod-aeats/postgresql
  log_type: postgresql
  start_time: 2026-09-16T03:07:45.447953+00:00
  end_time: 2026-09-17T03:07:45.447953+00:00
  limit: 1000

Tool #9: execute_read_only_cwli_query

Tool #10: execute_read_only_db_query

→ execute_read_only_cwli_query
  query:
    fields @timestamp, @message | filter @message like /waiting|canceling|timeout|deadlock/ | sort @timestamp desc | limit 60
  log_group: /aws/rds/cluster/prod-aeats/postgresql
  log_type: postgresql
  start_time: 2026-09-16T03:07:53.441738+00:00
  end_time: 2026-09-17T03:07:53.441738+00:00
  limit: 1000

→ execute_read_only_db_query
  query:
    select queryid::text, calls, round(total_exec_time::numeric,1) as total_ms, round(mean_exec_time::numeric,1) as mean_ms, round(max_exec_time::numeric,1) as max_ms, rows, left(query,180) as q from pg_stat_statements where query ilike '%restaurant_payouts%' or query ilike '%order%' order by total_exec_time desc limit 20
  database: appdb
  cluster: prod-aeats
A blocked-and-blocker picture is emerging. Let me confirm the mechanism (why an order insert touches the payout row) and the timeout settings.
Tool #11: execute_read_only_db_query

Tool #12: execute_read_only_db_query

→ execute_read_only_db_query
  query:
    select c.relname as table, t.tgname, p.proname as func, pg_get_triggerdef(t.oid) as def from pg_trigger t join pg_class c on c.oid=t.tgrelid join pg_namespace n on n.oid=c.relnamespace join pg_proc p on p.oid=t.tgfoid where n.nspname='agenteats' and not t.tgisinternal
  database: appdb
  cluster: prod-aeats

→ execute_read_only_db_query
  query:
    select name, setting, unit, source from pg_settings where name in ('statement_timeout','lock_timeout','idle_in_transaction_session_timeout','deadlock_timeout','log_lock_waits','log_min_duration_statement','max_connections')
  database: appdb
  cluster: prod-aeats

Tool #13: execute_read_only_db_query

Tool #14: execute_read_only_db_query

→ execute_read_only_db_query
  query:
    select restaurant_id, xmin::text as row_xmin from agenteats.restaurant_payouts where xmin::text = '177355'
  database: appdb
  cluster: prod-aeats

→ execute_read_only_db_query
  query:
    select application_name, usename, state, count(*) as sessions, max((now()-xact_start))::text as oldest_xact, max((now()-state_change))::text as oldest_state from pg_stat_activity group by 1,2,3 order by sessions desc
  database: appdb
  cluster: prod-aeats

Tool #15: execute_read_only_db_query

Tool #16: execute_read_only_db_query

→ execute_read_only_db_query
  query:
    select restaurant_id, xmax::text as row_xmax from agenteats.restaurant_payouts where xmax::text <> '0' order by restaurant_id limit 20
  database: appdb
  cluster: prod-aeats

→ execute_read_only_db_query
  query:
    select relname, n_live_tup, n_dead_tup, n_tup_upd, n_tup_hot_upd, seq_scan, idx_scan, last_autovacuum::text, last_autoanalyze::text from pg_stat_user_tables where schemaname='agenteats' order by n_tup_upd desc nulls last limit 20
  database: appdb
  cluster: prod-aeats

Tool #17: execute_read_only_db_query

Tool #18: extract_pi_metric

→ execute_read_only_db_query
  query:
    select now()::text as now_utc, (select backend_start::text from pg_stat_activity where pid=93428) as blocker_backend_start, (select xact_start::text from pg_stat_activity where pid=93428) as blocker_xact_start, (select query_start::text from pg_stat_activity where pid=93428) as blocker_last_query
  database: appdb
  cluster: prod-aeats

→ extract_pi_metric
  metric: db.Transactions.xact_commit.avg
  start_time: 2026-09-16T03:08:53.197599+00:00
  end_time: 2026-09-17T03:08:53.197599+00:00
  period: 60

Tool #19: execute_read_only_db_query

Tool #20: execute_read_only_db_query

→ execute_read_only_db_query
  query:
    select p.proname, left(pg_get_functiondef(p.oid),600) as def from pg_proc p join pg_namespace n on n.oid=p.pronamespace where n.nspname='agenteats' and pg_get_functiondef(p.oid) ilike '%restaurant_payouts%'
  database: appdb
  cluster: prod-aeats

→ execute_read_only_db_query
  query:
    select grantee, privilege_type from information_schema.table_privileges where table_schema='agenteats' and table_name='restaurant_payouts' order by grantee, privilege_type
  database: appdb
  cluster: prod-aeats

Tool #21: extract_db_load_with_dimensions

Tool #22: execute_read_only_db_query

→ extract_db_load_with_dimensions
  metric: db.load.avg
  group_by: db.wait_event
  start_time: 2026-09-17T02:35:00+00:00
  end_time: 2026-09-17T03:10:00+00:00
  max_results: 25

→ execute_read_only_db_query
  query:
    select column_name, data_type from information_schema.columns where table_schema='agenteats' and table_name='restaurant_payouts' order by ordinal_position
  database: appdb
  cluster: prod-aeats

Tool #23: execute_read_only_db_query

→ execute_read_only_db_query
  query:
    select (select count(*) from pg_prepared_xacts) as prepared_xacts, (select count(*) from pg_replication_slots where active=false) as inactive_slots, (select max(age(backend_xmin)) from pg_stat_activity where backend_xmin is not null) as oldest_backend_xmin_age, (select max(age(backend_xid)) from pg_stat_activity where backend_xid is not null) as oldest_xid_age
  database: appdb
  cluster: prod-aeats
## What's happening

`prod-aeats` / `appdb` is not resource-constrained at all — total DB load over the last 24h is ~0.004 average active sessions. But **94% of that load is a single wait event, `Lock:Transactionid`, and 100% of it is attributed to one SQL digest**:

```
db.wait_event = Lock:Transactionid          Total AAS 0.00374   (CPU 0.00022, VacuumDelay 0.00012, IO ~0.0001)
digest <sql-digest-1>
   UPDATE agenteats.restaurant_payouts SET updated_at=now() WHERE restaurant_id=?
```

That digest is the checkout path (the role `agenteats_checkout` holds exactly `SELECT, UPDATE` on `agenteats.restaurant_payouts`), and in `pg_stat_statements` it shows:

```
calls = 1   total_exec_time = 323,595 ms   max = 323,595 ms   rows = 1
```

i.e. an order write that sat for **5.4 minutes** — essentially all of it waiting on a lock, not doing work.

**The blocker is a stuck payout job holding an uncommitted row lock:**

```
pid 93428  user svcadmin  application_name "payout-job:weekly"
state      = idle in transaction        wait = Client:ClientRead
backend_start / xact_start = 2026-09-17 02:41:51 UTC   (open ~27 min at time of check)
last query = "SELECT 1" at 03:08:40      <-- keepalive ping every ~15 s inside the open txn
```

Its locks:

```
transactionid 177355   ExclusiveLock  granted
agenteats.restaurant_payouts        RowExclusiveLock granted
agenteats.restaurant_payouts_pkey   RowExclusiveLock granted
```

And the uncommitted row version it is sitting on identifies the restaurant exactly:

```
select restaurant_id, xmax from agenteats.restaurant_payouts where xmax <> '0';
 restaurant_id | xmax
      42       | 177355
```

So: **restaurant_id 42's `restaurant_payouts` row was UPDATEd by the weekly payout job, which then never committed** (it's blocked in `ClientRead` — waiting on its client, classic "external payment-provider call inside an open DB transaction"; the table has `payout_state` / `external_payment_ref` columns, and the job's own `UPDATE ... SET payout_state=$1, external_payment_ref=$2 WHERE restaurant_id=$3` completed in 4 ms and then the transaction just stayed open).

Every checkout for restaurant 42 must update that same single row, so each one queues behind XID 177355. Orders for all other restaurants touch different rows and are unaffected — which is precisely the "one restaurant broken, everything else fine" symptom.

**Why it's a 20–30 s spinner and not an error:** nothing in the database ever gives up.

```
statement_timeout                    = 0        (default)
lock_timeout                         = 0        (default)
idle_in_transaction_session_timeout  = 86400000 ms  (24 h, from parameter group)
deadlock_timeout                     = 1000 ms  (no deadlock here - one-way wait, never detected)
```

The 20–30 s is your app/gateway timeout cutting the request; the DB would have waited forever. And note the job's `SELECT 1` keepalive resets the idle-in-transaction timer, so even a sane `idle_in_transaction_session_timeout` would not have killed it.

**Two side effects worth knowing:** the 27-minute transaction pins the cluster-wide xmin (`age(backend_xmin) = 2552`), so dead-tuple cleanup is held back everywhere (`Timeout:VacuumDelay` is already showing up in the load profile), and you have **no forensic trail**: `log_lock_waits = off`, `log_min_duration_statement = -1`, and the PostgreSQL log group `/aws/rds/cluster/prod-aeats/postgresql` does not exist — log export to CloudWatch is not enabled, so Logs Insights returned nothing.

Other logical databases (`postgres`, `rdsadmin`) show no relevant load; this is confined to `appdb`.

## Exactly what to do

Change-apply is off, so these are recommendations — I have made no changes.

**1. Clear the block (restores restaurant 42 within seconds).** Do *not* fail over or reboot; that's unnecessary and would drop every other order in flight.

Before killing it, take 30 seconds to check with the payments owner: the transaction was writing `external_payment_ref`, so if the payout provider call already succeeded externally, `pg_terminate_backend` rolls back the DB side and you lose the record of a payment that really happened. Preferred order:

- Stop/restart the `payout-job:weekly` worker process itself (its connection dies, the transaction rolls back cleanly, and the job can be re-run).
- If the worker can't be reached, then from a superuser session: `SELECT pg_terminate_backend(93428);` (`pg_cancel_backend` will *not* help — the backend is idle, not running a query).
- Afterwards, reconcile restaurant 42's payout against the provider by idempotency key before re-running the job.

Verify recovery with:
```sql
SELECT pid, application_name, state, now()-xact_start AS age
  FROM pg_stat_activity WHERE state = 'idle in transaction' ORDER BY xact_start;
SELECT restaurant_id FROM agenteats.restaurant_payouts WHERE xmax <> '0';   -- expect 0 rows
```
plus `Lock:Transactionid` disappearing from Performance Insights.

**2. Make the failure mode fast and loud instead of a 30 s spinner** (guardrails, safe to do now):
- `ALTER ROLE agenteats_checkout SET lock_timeout = '2s';` and `SET statement_timeout = '10s';` → the customer gets an immediate retryable error, and the connection isn't tied up for 30 s (with 844 max_connections, a busy restaurant plus a 30 s hold is a pool-exhaustion incident waiting to happen).
- `ALTER ROLE <payout job role> SET idle_in_transaction_session_timeout = '60s';` **and remove the in-transaction `SELECT 1` keepalive**, otherwise the timeout never fires.
- Turn on `log_lock_waits = on` and `log_min_duration_statement = 1000` in the cluster parameter group, and enable PostgreSQL log export to CloudWatch Logs so the next occurrence is diagnosable from logs.
- Alarm on: Performance Insights AAS for `Lock:Transactionid` > ~1, and a probe on `max(now()-xact_start)` for non-idle backends > 60 s.

**3. Fix the root cause in the payout job (this is the real bug).** It must not hold an open transaction across an external call or any wait:- Restructure to: short transaction #1 claims the payout row (`UPDATE ... SET payout_state='paying' WHERE restaurant_id=$1 AND payout_state='pending'`) and **COMMIT immediately**; then call the payment provider with no transaction open; then short transaction #2 records `external_payment_ref` / `payout_state='paid'` and COMMITs. Provider calls get an idempotency key so a retry after a crash can't double-pay. No network I/O, no queue wait, and no client round-trip should ever sit between `BEGIN` and `COMMIT`.
- Give the job a bounded blast radius: one restaurant per transaction, `SELECT ... FOR UPDATE SKIP LOCKED` to pick work, and a `lock_timeout`/`statement_timeout` on the job role too, so a stuck row is skipped rather than parked.
- Schedule the weekly run **off-peak**, not into Friday dinner peak. Even with correct transaction scoping, running payout writes against the same rows the checkout path updates during the busiest hour is asking for contention.

**4. Remove the hot spot so checkout and payouts stop sharing a row.** `UPDATE agenteats.restaurant_payouts SET updated_at=now() WHERE restaurant_id=?` in the order path is pure contention with zero order data — every order at a restaurant serializes on one row, and that row is also the payout ledger row the batch job locks. Options, in order of preference:
- Drop the touch from the checkout transaction entirely if it's only a "last activity" marker (derive it from `orders`, or update it asynchronously).
- If it's an accrual, make it append-only: insert one row per order into a `payout_ledger_entries` table and aggregate at payout time. Inserts never block each other, and the batch job then reads/aggregates instead of fighting checkout for a single row.
- At minimum, split the columns the two paths write into different tables so the payout state machine and the per-order counter can never lock each other.

Note that `restaurant_payouts` has only 720 live rows and `n_tup_upd = 3` in the current stats window — the table is tiny and barely written; there is no indexing, bloat or plan problem here to chase. This is purely a transaction-scope defect, and item 3 plus item 4 are what actually stop it recurring next Friday.

**What I checked and ruled out:** CPU/IO (negligible — 0.0002 AAS CPU), autovacuum/bloat on `orders`, `order_items`, `restaurant_payouts` (0–3 dead tuples, recent autoanalyze), orphaned prepared transactions (`pg_prepared_xacts = 0`), inactive replication slots (0), deadlocks (none — this is a one-way wait, so `deadlock_timeout` never resolves it), and any per-restaurant data skew or missing index (all access on these tables is index-driven: `orders` shows 280,004 index scans vs 5 seq scans).```

