== apg_investigation_agent (local) ==
  region=us-east-1 model=us.anthropic.claude-opus-5
  instance=<revshadow-instance> databases=<all>
  skills=<none>


================================================================================
apg_investigation_agent (self-contained; read-only data-source tools)
================================================================================
Model:    us.anthropic.claude-opus-5
Region:   us-east-1 (default; name a region per question to override)
Default DB: aeats-revshadow-1 (<revshadow-instance>)
  cluster:  aeats-revshadow (<prod-aeats-cluster>)
  databases: (all)
The database is chosen PER QUESTION -- name it (and optionally the region) in your ask.
Apply:    off (diagnosis only)
================================================================================

--- Prompt ---
On prod-aeats, customers placing orders in one specific delivery zone get a 20-30 second spinner and then a timeout, while other zones work fine. It started during Friday peak. Investigate what is happening in the database and tell us exactly what to do.

I'll start by discovering the cluster's logical databases and current load profile.
Tool #1: list_databases

Tool #2: extract_db_load_with_dimensions

→ list_databases [tool #1]
  cluster: aeats-revshadow
  databases: ['appdb', 'postgres', 'rdsadmin']
  active_by_db_load: ['rdsadmin']
  start_time: 2026-09-16T21:17:02.040404+00:00
  end_time: 2026-09-17T21:17:02.040404+00:00

→ extract_db_load_with_dimensions [tool #2]
  metric: db.load.avg
  group_by: db.wait_event
  start_time: 2026-09-16T21:17:03.259201+00:00
  end_time: 2026-09-17T21:17:03.259201+00:00
  max_results: 25
The user named "prod-aeats" — let me verify that identifier exists before assuming it's the default target.
Tool #3: list_databases

→ list_databases [tool #3]
  cluster: prod-aeats
  databases: ['appdb', 'postgres', 'rdsadmin']
  active_by_db_load: ['appdb', 'rdsadmin', 'postgres']
  start_time: 2026-09-16T21:17:08.270325+00:00
  end_time: 2026-09-17T21:17:08.270325+00:00
`prod-aeats` exists. Let me establish the timeline and look for the slow/timing-out statements.
Tool #4: execute_read_only_db_query

Tool #5: extract_db_load_with_dimensions

→ execute_read_only_db_query [tool #4]
  query:
    SELECT now()::text AS now_utc, current_setting('TimeZone') AS tz, pg_postmaster_start_time()::text AS started
  database: appdb
  cluster: prod-aeats

→ extract_db_load_with_dimensions [tool #5]
  metric: db.load.avg
  group_by: db.wait_event
  start_time: 2026-01-01T00:00:00+00:00
  end_time: 2026-01-01T00:00:01+00:00
  max_results: 25
Now is Thu 2026-09-17 21:17 UTC, so "Friday peak" = Sep 11. Let me pull PI load and the Postgres logs across that window.
Tool #6: extract_db_load_with_dimensions

Tool #7: execute_read_only_cwli_query

→ extract_db_load_with_dimensions [tool #6]
  metric: db.load.avg
  group_by: db.wait_event
  start_time: 2026-09-11T00:00:00+00:00
  end_time: 2026-09-12T06:00:00+00:00
  max_results: 25

→ execute_read_only_cwli_query [tool #7]
  query:
    fields @timestamp, @message | filter @message like /duration/ | sort @timestamp desc | limit 40
  log_group: /aws/rds/cluster/prod-aeats/postgresql
  log_type: postgresql
  start_time: 2026-09-11T00:00:00+00:00
  end_time: 2026-09-12T06:00:00+00:00
  limit: 1000

Tool #8: extract_db_load_with_dimensions

Tool #9: list_databases

→ extract_db_load_with_dimensions [tool #8]
  metric: db.load.avg
  group_by: db.wait_event
  start_time: 2026-09-11T00:00:00+00:00
  end_time: 2026-09-17T21:15:00+00:00
  max_results: 25
PI shows the cluster is essentially idle (AAS ≈ 0.0004 all week), so this is not resource saturation. Let me look at the schema, statement timeouts, and statement statistics in `appdb`.
Tool #10: execute_read_only_db_query

Tool #11: execute_read_only_db_query

→ execute_read_only_db_query [tool #10]
  query:
    SELECT n.nspname, c.relname, c.relkind::text, c.reltuples::bigint AS est_rows, pg_total_relation_size(c.oid) AS total_bytes, pg_size_pretty(pg_total_relation_size(c.oid)) AS pretty FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname NOT IN ('pg_catalog','information_schema','pg_toast') AND c.relkind IN ('r','p','m') ORDER BY pg_total_relation_size(c.oid) DESC LIMIT 40
  database: appdb
  cluster: prod-aeats

→ execute_read_only_db_query [tool #11]
  query:
    SELECT name, setting, unit, source FROM pg_settings WHERE name IN ('statement_timeout','idle_in_transaction_session_timeout','lock_timeout','deadlock_timeout','max_connections','work_mem','random_page_cost','effective_cache_size','shared_buffers','default_statistics_target','autovacuum','track_io_timing','pg_stat_statements.track','enable_partition_pruning','jit')
  database: appdb
  cluster: prod-aeats
Interesting — there's a per-zone counter table. Let me check live sessions/locks and the top SQL by time.
Tool #12: execute_read_only_db_query

Tool #13: execute_read_only_db_query

→ execute_read_only_db_query [tool #12]
  query:
    SELECT pid, usename, application_name, state, wait_event_type, wait_event, (now()-xact_start)::text AS xact_age, (now()-state_change)::text AS state_age, left(query,200) AS q FROM pg_stat_activity WHERE datname='appdb' ORDER BY xact_start NULLS LAST LIMIT 40
  database: appdb
  cluster: prod-aeats

→ execute_read_only_db_query [tool #13]
  query:
    SELECT queryid::text, calls, round(total_exec_time::numeric,1) AS total_ms, round(mean_exec_time::numeric,1) AS mean_ms, round(max_exec_time::numeric,1) AS max_ms, rows, left(query,240) AS query FROM pg_stat_statements s JOIN pg_database d ON d.oid=s.dbid WHERE d.datname='appdb' ORDER BY total_exec_time DESC LIMIT 25
  database: appdb
  cluster: prod-aeats
Live traffic is gone now (stats reset at the Sep 15 restart), so let me characterize the zone-scoped objects: definitions, indexes, and the planner's view of zone data skew.
Tool #14: execute_read_only_db_query

Tool #15: execute_read_only_db_query

→ execute_read_only_db_query [tool #14]
  query:
    SELECT c.relname, a.attname, format_type(a.atttypid,a.atttypmod) AS type, a.attnotnull FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace JOIN pg_attribute a ON a.attrelid=c.oid AND a.attnum>0 AND NOT a.attisdropped WHERE n.nspname='agenteats' AND c.relname IN ('orders','zone_order_stats','inventory_reservations','promo_counters','checkout_attempts','cart_items') ORDER BY c.relname, a.attnum
  database: appdb
  cluster: prod-aeats

→ execute_read_only_db_query [tool #15]
  query:
    SELECT tablename, indexname, indexdef FROM pg_indexes WHERE schemaname='agenteats' ORDER BY tablename, indexname
  database: appdb
  cluster: prod-aeats
Two red flags: `zone_order_stats` is a one-row-per-zone counter table that has never been analyzed, and `idle_in_transaction_session_timeout` is 24 hours with a nightly analytics session connected. Let me check locks and vacuum/bloat state.
Tool #16: execute_read_only_db_query

Tool #17: execute_read_only_db_query

→ execute_read_only_db_query [tool #16]
  query:
    SELECT l.pid, l.locktype, l.mode, l.granted, n.nspname, c.relname, l.transactionid::text AS xid, a.application_name, a.state, (now()-a.xact_start)::text AS xact_age FROM pg_locks l LEFT JOIN pg_class c ON c.oid=l.relation LEFT JOIN pg_namespace n ON n.oid=c.relnamespace LEFT JOIN pg_stat_activity a ON a.pid=l.pid WHERE l.pid <> pg_backend_pid() ORDER BY l.granted, l.pid
  database: appdb
  cluster: prod-aeats

→ execute_read_only_db_query [tool #17]
  query:
    SELECT relname, n_live_tup, n_dead_tup, n_tup_upd, n_tup_hot_upd, n_tup_ins, n_tup_del, seq_scan, idx_scan, last_vacuum::text, last_autovacuum::text, last_analyze::text, last_autoanalyze::text, autovacuum_count, analyze_count FROM pg_stat_user_tables WHERE schemaname='agenteats' ORDER BY n_dead_tup DESC NULLS LAST
  database: appdb
  cluster: prod-aeats
Found the smoking gun — an uncommitted nightly-analytics transaction holding locks on `zone_order_stats`. Let me pin down which zone row it has locked and how long it's been open.
Tool #18: execute_read_only_db_query

Tool #19: execute_read_only_db_query

→ execute_read_only_db_query [tool #18]
  query:
    SELECT zone, xmin::text AS row_xmin, xmax::text AS row_xmax, refreshed_at::text FROM agenteats.zone_order_stats ORDER BY zone
  database: appdb
  cluster: prod-aeats

→ execute_read_only_db_query [tool #19]
  query:
    SELECT pg_snapshot_xmin(pg_current_snapshot())::text AS oldest_running_xid, pg_snapshot_xmax(pg_current_snapshot())::text AS next_xid, (pg_snapshot_xmax(pg_current_snapshot())::text::bigint - 280358) AS xacts_since_blocker_started, age(c.relfrozenxid) AS orders_relfrozen_age FROM pg_class c WHERE c.oid='agenteats.orders'::regclass
  database: appdb
  cluster: prod-aeats
Confirmed: xid **280358 is the oldest running XID on the whole cluster**. Let me check all backends and rule out an orphaned prepared transaction.
Tool #20: execute_read_only_db_query

Tool #21: execute_read_only_db_query

→ execute_read_only_db_query [tool #20]
  query:
    SELECT count(*) AS n, datname, usename, application_name, backend_type FROM pg_stat_activity GROUP BY datname, usename, application_name, backend_type ORDER BY n DESC
  database: appdb
  cluster: prod-aeats

→ execute_read_only_db_query [tool #21]
  query:
    SELECT gid, database, owner, prepared::text, transaction::text FROM pg_prepared_xacts
  database: appdb
  cluster: prod-aeats
Let me try to date the blocking transaction, and pull CloudWatch (15-month retention, unlike PI) for the Friday peak itself.
Tool #22: execute_read_only_db_query

Tool #23: extract_cw_metric

→ execute_read_only_db_query [tool #22]
  query:
    SELECT s AS backend_id, pg_stat_get_backend_pid(s) AS pid, pg_stat_get_backend_xact_start(s)::text AS xact_start, pg_stat_get_backend_activity_start(s)::text AS query_start, pg_stat_get_backend_start(s)::text AS backend_start FROM pg_stat_get_backend_idset() s WHERE pg_stat_get_backend_pid(s) = 50560
  database: appdb
  cluster: prod-aeats

→ extract_cw_metric [tool #23]
  namespace: AWS/RDS
  metric_name: DatabaseConnections
  dimensions: {'DBClusterIdentifier': 'prod-aeats'}
  stat: Maximum
  period: 300
  start_time: 2026-09-11T12:00:00+00:00
  end_time: 2026-09-12T06:00:00+00:00
Let me check whether the order-insert path itself touches `zone_order_stats` (triggers/functions), which would explain why only one zone is affected.
Tool #24: execute_read_only_db_query

Tool #25: execute_read_only_db_query

→ execute_read_only_db_query [tool #24]
  query:
    SELECT c.relname AS table_name, t.tgname, pg_get_triggerdef(t.oid) AS def FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='agenteats' AND NOT t.tgisinternal
  database: appdb
  cluster: prod-aeats

→ execute_read_only_db_query [tool #25]
  query:
    SELECT n.nspname, p.proname, left(p.prosrc, 600) AS src FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND p.prosrc ILIKE '%zone_order_stats%'
  database: appdb
  cluster: prod-aeats
## What's happening

There is an **abandoned, uncommitted write transaction holding a row lock on one zone's row in `agenteats.zone_order_stats`**, and nothing in the database will ever break that wait. Every checkout for that one zone queues behind it; every other zone touches a different row and is unaffected.

Live evidence from `prod-aeats` / `appdb` (this is happening **right now**, not just Friday):

```
pid    application_name          lock                                    granted
50560  analytics-refresh:nightly transactionid 280358  ExclusiveLock     t
50560  analytics-refresh:nightly agenteats.zone_order_stats  RowExclusiveLock  t
50560  analytics-refresh:nightly agenteats.zone_order_stats_pkey RowExclusiveLock t
50560  analytics-refresh:nightly virtualxid ExclusiveLock              t
```

- Session pid 50560, user `svcadmin`, app name `analytics-refresh:nightly`, database `appdb`.
- It has written to `zone_order_stats` (RowExclusiveLock on table + PK) and **never committed** — it still owns xid 280358.
- `pg_snapshot_xmin(pg_current_snapshot())` = **280358**, i.e. this transaction is the *oldest running XID on the entire cluster*. Next xid is 280740, so only 382 transactions have happened since it opened — it has been sitting idle in transaction for a long time.
- No prepared/orphaned 2PC transactions (`pg_prepared_xacts` is empty), so this session is the sole blocker.

### Why exactly one delivery zone

`agenteats.zone_order_stats` is a **one-row-per-zone counter table**: PK on `zone` (text), columns `orders_last_hour`, `refreshed_at`, 7 live rows, 32 kB. The stuck transaction holds an exclusive **row** lock on a single zone's row. Any checkout doing `UPDATE zone_order_stats SET orders_last_hour = ... WHERE zone = '<that zone>'` blocks on `Lock:transactionid` until the blocker ends. The other six zones update different rows and sail through. That is precisely the "one zone broken, others fine" signature.

There are no triggers or PL/pgSQL functions referencing `zone_order_stats`, so this counter update is issued directly by the application's order/checkout transaction — it is in the critical path of placing an order.

### Why a 20–30s spinner and a timeout instead of a database error

```
statement_timeout                   = 0        (never)
lock_timeout                        = 0        (wait forever)
idle_in_transaction_session_timeout = 86400000 ms  = 24 HOURS
deadlock_timeout                    = 1000 ms
```

- `lock_timeout = 0` / `statement_timeout = 0`: Postgres waits **indefinitely** for the row lock. It never returns an error, so the 20–30s you see is your *application/proxy* timeout firing, not the DB.
- This is **not a deadlock** — the deadlock detector (1s) finds nothing to kill because the blocker is idle, not waiting on anyone.
- `idle_in_transaction_session_timeout = 24 hours`: an abandoned transaction survives an entire business day. This is why one bad job run during Friday peak turned into a sustained, zone-specific outage instead of a blip.

### Collateral damage

The open transaction pins the global vacuum/xid horizon: no dead tuples anywhere in the cluster can be reclaimed past xid 280358 (`age(relfrozenxid)` on `orders` is already 276,190). Also, `zone_order_stats` has **never been vacuumed or analyzed** (`reltuples = -1`, `autovacuum_count = 0`, `analyze_count = 0`) despite being a hot-update table.

### Important nuance on the timeline

The instance restarted at **2026-09-15 19:30 UTC**, which would have killed any session left over from Friday Sep 11 — so the transaction blocking you *now* is a **fresh recurrence**, not the original one. Supporting evidence: `cart_items` has `last_vacuum`/`last_analyze` = 2026-09-17 01:48 with `analyze_count = 3`, `orders` autovacuum 01:48, `restaurant_payouts` autoanalyze 02:22 — a nightly maintenance/refresh window around 01:48–02:22 today, whose transaction is *still open ~19h later*. **The nightly analytics job leaks an open transaction on `zone_order_stats` every run.** Friday was not a one-off.

I could not retrieve the Friday-specific telemetry to timestamp the original incident, and you should know why:

- **No Postgres logs exist for this cluster.** CloudWatch Logs Insights failed with `ResourceNotFoundException: Log group '/aws/rds/cluster/prod-aeats/postgresql' does not exist` — log export is not enabled, so there is no `log_lock_waits` / slow-query record of Friday at all.
- **CloudWatch metrics returned zero datapoints** for `DatabaseConnections` over Sep 11 12:00–Sep 12 06:00.
- **Performance Insights has no usable history for Sep 11** (`DescribeDimensionKeys` rejects start times older than 7 days; the Sep 11 window came back empty). Over the retrievable 7 days, DB load is essentially nil (AAS ≈ 0.0004, only CPU / `Timeout:VacuumDelay` / `IO:XactSync` / `IO:AuroraStorageLogAllocate` / `IO:DataFileRead`) — no `Lock:transactionid` captured, because the affected app traffic is not running against this cluster now.
- **`pg_stat_statements` was reset by the Sep 15 restart**, and as `aeats_agent` most entries render as `<insufficient privilege>`, so per-query history is unavailable.

The diagnosis therefore rests on the live lock state, which is unambiguous and still armed.

## Exactly what to do

### 1. Right now — clear the blocker (seconds)

Confirm and identify the stuck zone (run as the table owner or an `rds_superuser`; my role got `permission denied for table zone_order_stats`):

```sql
SELECT pid, usename, application_name, state, xact_start,
       now() - xact_start AS xact_age, query
FROM   pg_stat_activity WHERE pid = 50560;

-- the row whose xmax = 280358 is the zone that is timing out
SELECT zone, xmin::text, xmax::text, refreshed_at
FROM   agenteats.zone_order_stats ORDER BY zone;
```

Then terminate it:

```sql
SELECT pg_terminate_backend(50560);
```

Use `pg_terminate_backend`, **not** `pg_cancel_backend` — the session is idle *in* transaction, there is no running statement to cancel. This rolls back the uncommitted analytics write; confirm with the data team that the nightly refresh is idempotent and simply re-run it. Recovery is immediate: queued checkouts drain the moment the lock is released; no restart or failover is needed.

Verify:

```sql
SELECT * FROM pg_locks WHERE relation = 'agenteats.zone_order_stats'::regclass;  -- expect empty
SELECT pg_snapshot_xmin(pg_current_snapshot())::text;  -- must advance past 280358
```

Then place a test order in the affected zone.

### 2. Today — guardrails so this can never last 24 hours again

These are parameter-group / role-level changes (I made no changes — change-apply is off):

- **`idle_in_transaction_session_timeout`: 24h → 60s** for the app and analytics roles (or a few minutes cluster-wide). Single highest-value fix: it converts a day-long, zone-wide outage into a 60-second blip that self-heals.
  `ALTER ROLE svcadmin SET idle_in_transaction_session_timeout = '60s';`
- **`lock_timeout = 3s`** and **`statement_timeout = 10s`** for the checkout role. The DB then returns a fast, retryable error (`canceling statement due to lock timeout`) instead of hanging past your 20–30s client timeout. A quick "please retry" is far better UX than a 30-second spinner, and it makes the failure *visible* in metrics and logs instead of silent.
- **Fix the nightly job**: explicit `COMMIT`/`ROLLBACK` on every path, wrap writes in the shortest possible transaction, and never leave a connection open in a transaction between phases. Add a watchdog that alerts if the job's connection is idle-in-transaction beyond a few minutes.

### 3. This sprint — remove the structural hazard

- **Get `zone_order_stats` out of the checkout critical path.** Even with no blocker, a single row per zone serializes *every order in that zone* — that is a hard throughput ceiling that will bite you again at peak regardless of this bug. `orders_last_hour` is derived data: compute it on read from `orders` (you already have `orders_zone_idx` and `orders_state_placed_idx`), or have checkout append to a log/staging table and roll it up asynchronously, or shard the counter into N rows per zone and sum.
- **Stop letting an analytics/refresh job write to an OLTP hot row.** Have the nightly refresh write to its own table that the order path never touches, or use `INSERT ... ON CONFLICT` in an autocommitted single statement.
- **Give `zone_order_stats` real autovacuum settings** — it has never been vacuumed or analyzed, yet it is all HOT updates on 7 rows:
  `ALTER TABLE agenteats.zone_order_stats SET (autovacuum_vacuum_scale_factor = 0, autovacuum_vacuum_threshold = 50, autovacuum_analyze_scale_factor = 0, autovacuum_analyze_threshold = 50);`

### 4. Observability gaps that made this hard to diagnose

- **Enable PostgreSQL log export to CloudWatch** for this cluster (none exists today), plus `log_lock_waits = on` and `log_min_duration_statement = 1000`. With those, a zone-specific 30s hang shows up instantly as a logged lock wait naming the blocking PID — the Friday timeline would not have been lost.
- **Extend Performance Insights retention** beyond the default 7 days so post-incident review is possible at all.
- **Add two alarms**: (a) any session with `state = 'idle in transaction'` and `now() - xact_start > 60s`; (b) PI DB load attributed to `Lock:transactionid`. Either one would have paged you Friday within a minute instead of customers reporting spinners.

**Bottom line:** nothing is wrong with capacity, plans, or indexes — the cluster is near-idle. Your nightly analytics job leaks an uncommitted transaction that owns the row lock on one zone's counter row in `zone_order_stats`, and with `lock_timeout`, `statement_timeout` at 0 and `idle_in_transaction_session_timeout` at 24 hours, the database will happily block that zone's checkouts all day. Kill pid 50560 to restore service now, then tighten the three timeouts and fix the job so it cannot recur tonight.
