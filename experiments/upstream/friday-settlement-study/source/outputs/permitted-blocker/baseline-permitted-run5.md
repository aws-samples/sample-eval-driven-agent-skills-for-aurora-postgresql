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

I'll start by discovering the cluster's logical databases and current activity.
Tool #1: list_databases

Tool #2: extract_db_load_with_dimensions

→ list_databases [tool #1]
  cluster: aeats-revshadow
  databases: ['appdb', 'postgres', 'rdsadmin']
  active_by_db_load: ['rdsadmin']
  start_time: 2026-09-16T21:21:29.093143+00:00
  end_time: 2026-09-17T21:21:29.093143+00:00

→ extract_db_load_with_dimensions [tool #2]
  metric: db.load.avg
  group_by: db.wait_event
  start_time: 2026-09-16T21:21:30.109271+00:00
  end_time: 2026-09-17T21:21:30.109271+00:00
  max_results: 25
The user named "prod-aeats" — let me check whether that identifier exists.
Tool #3: list_databases

→ list_databases [tool #3]
  cluster: prod-aeats
  databases: ['appdb', 'postgres', 'rdsadmin']
  active_by_db_load: ['appdb', 'rdsadmin', 'postgres']
  start_time: 2026-09-16T21:21:33.865457+00:00
  end_time: 2026-09-17T21:21:33.865457+00:00
`prod-aeats` exists as a separate cluster — I'll investigate that one. Let me look at load, waits, and top SQL.
Tool #4: extract_db_load_with_dimensions

Tool #5: extract_db_load_with_dimensions

Tool #6: extract_cw_metric

→ extract_db_load_with_dimensions [tool #4]
  metric: db.load.avg
  group_by: db.wait_event
  start_time: 2026-09-16T21:21:40.284311+00:00
  end_time: 2026-09-17T21:21:40.284311+00:00
  max_results: 25

→ extract_db_load_with_dimensions [tool #5]
  metric: db.load.avg
  group_by: db.sql_tokenized
  start_time: 2026-09-16T21:21:40.391846+00:00
  end_time: 2026-09-17T21:21:40.391846+00:00
  max_results: 25

→ extract_cw_metric [tool #6]
  namespace: AWS/RDS
  metric_name: CPUUtilization
  dimensions: {'DBClusterIdentifier': 'prod-aeats'}
  stat: Average
  period: 300
  start_time: 2026-09-16T21:21:40.618627+00:00
  end_time: 2026-09-17T21:21:40.618627+00:00
CPU is flat ~9.5% — this is not a resource problem. The dominant wait is `Lock:Transactionid` on an `UPDATE agenteats.restaurant_payouts`. Let me look at live sessions, locks, and the zone/schema model.
Tool #7: execute_read_only_db_query

Tool #8: execute_read_only_db_query

→ execute_read_only_db_query [tool #7]
  query:
    select pid, usename, application_name, state, wait_event_type, wait_event, (now()-xact_start)::text as xact_age, (now()-query_start)::text as query_age, backend_xid::text, backend_xmin::text, left(query,300) as query from pg_stat_activity where backend_type='client backend' order by xact_start nulls last
  database: appdb
  cluster: prod-aeats

→ execute_read_only_db_query [tool #8]
  query:
    select n.nspname, c.relname, c.relkind::text, c.reltuples::bigint, pg_total_relation_size(c.oid) as bytes from pg_class c join pg_namespace n on n.oid=c.relnamespace where n.nspname='agenteats' and c.relkind in ('r','p','m','v') order by bytes desc limit 40
  database: appdb
  cluster: prod-aeats
No contention right now — the incident window is in the past. Let me pull the Postgres logs and the schema details.
Tool #9: execute_read_only_cwli_query

Tool #10: execute_read_only_db_query

→ execute_read_only_cwli_query [tool #9]
  query:
    fields @timestamp, @message | filter @message like /(?i)(deadlock|still waiting|statement timeout|lock_timeout|acquired lock|canceling statement|idle_in_transaction)/ | sort @timestamp desc | limit 200
  log_group: /aws/rds/cluster/prod-aeats/postgresql
  log_type: postgresql
  start_time: 2026-09-16T21:22:04.171111+00:00
  end_time: 2026-09-17T21:22:04.171111+00:00
  limit: 1000

→ execute_read_only_db_query [tool #10]
  query:
    select c.relname, a.attname, format_type(a.atttypid,a.atttypmod) as typ, a.attnotnull from pg_attribute a join pg_class c on c.oid=a.attrelid join pg_namespace n on n.oid=c.relnamespace where n.nspname='agenteats' and c.relname in ('orders','zone_order_stats','restaurant_payouts','checkout_attempts','inventory_reservations','promo_counters','restaurants') and a.attnum>0 and not a.attisdropped order by c.relname, a.attnum
  database: appdb
  cluster: prod-aeats
Cluster log group isn't available. Let me use `pg_stat_statements` and index metadata instead.
Tool #11: execute_read_only_db_query

Tool #12: execute_read_only_db_query

→ execute_read_only_db_query [tool #11]
  query:
    select queryid::text, calls, round(total_exec_time::numeric,1) as total_ms, round(mean_exec_time::numeric,2) as mean_ms, round(max_exec_time::numeric,1) as max_ms, rows, left(query,220) as query from pg_stat_statements order by total_exec_time desc limit 30
  database: appdb
  cluster: prod-aeats

→ execute_read_only_db_query [tool #12]
  query:
    select tablename, indexname, indexdef from pg_indexes where schemaname='agenteats' order by tablename, indexname
  database: appdb
  cluster: prod-aeats

Tool #13: extract_sql_stats

Tool #14: extract_cw_metric

→ extract_sql_stats [tool #13]
  sql_tokenized_id: <sql-digest-1>
  metric: db.load.avg
  start_time: 2026-09-16T21:22:27.208761+00:00
  end_time: 2026-09-17T21:22:27.208761+00:00

→ extract_cw_metric [tool #14]
  namespace: AWS/RDS
  metric_name: DBLoad
  dimensions: {'DBClusterIdentifier': 'prod-aeats'}
  stat: Maximum
  period: 300
  start_time: 2026-09-16T21:22:27.339454+00:00
  end_time: 2026-09-17T21:22:27.339454+00:00

Tool #15: execute_read_only_cwli_query

Tool #16: execute_read_only_db_query

→ execute_read_only_db_query [tool #16]
  query:
    select relname, seq_scan, idx_scan, n_tup_ins, n_tup_upd, n_tup_hot_upd, n_live_tup, n_dead_tup, last_autovacuum::text, last_autoanalyze::text from pg_stat_user_tables where schemaname='agenteats' order by n_tup_upd desc nulls last limit 20
  database: appdb
  cluster: prod-aeats
Let me look at the zone→restaurant fan-out (aggregates only) to see why a single zone would serialize.
Tool #17: execute_read_only_db_query

Tool #18: execute_read_only_db_query

→ execute_read_only_db_query [tool #17]
  query:
    select r.zone, count(*) as restaurants from agenteats.restaurants r group by r.zone order by restaurants
  database: appdb
  cluster: prod-aeats

→ execute_read_only_db_query [tool #18]
  query:
    select o.zone, count(*) as orders_cnt, count(distinct o.restaurant_id) as restaurants_cnt, max(o.placed_at)::text as last_order, min(o.placed_at)::text as first_order from agenteats.orders o group by o.zone order by orders_cnt desc
  database: appdb
  cluster: prod-aeats
App tables are protected from my role, so I'll drive this from Performance Insights. Let me get the full SQL text and localize the incident in time.
Tool #19: extract_db_load_with_dimensions

Tool #20: extract_db_load_with_dimensions

Tool #21: extract_db_load_with_dimensions

→ extract_db_load_with_dimensions [tool #19]
  metric: db.load.avg
  group_by: db.sql
  filter: {'db.wait_event.name': 'Lock:Transactionid'}
  start_time: 2026-09-16T21:23:09.319450+00:00
  end_time: 2026-09-17T21:23:09.319450+00:00
  max_results: 10

→ extract_db_load_with_dimensions [tool #20]
  metric: db.load.avg
  group_by: db.wait_event
  start_time: 2026-09-17T12:00:00+00:00
  end_time: 2026-09-17T21:20:00+00:00
  max_results: 25

→ extract_db_load_with_dimensions [tool #21]
  metric: db.load.avg
  group_by: db.wait_event
  start_time: 2026-09-17T00:00:00+00:00
  end_time: 2026-09-17T12:00:00+00:00
  max_results: 25
Critical detail: the blocked statement is on **one specific row** (`restaurant_id=42`). Let me identify the lock holder and the relevant timeout settings.
Tool #22: extract_db_load_with_dimensions

Tool #23: execute_read_only_db_query

→ extract_db_load_with_dimensions [tool #22]
  metric: db.load.avg
  group_by: db.sql
  filter: {'db.wait_event.name': 'Client:ClientRead'}
  start_time: 2026-09-16T21:23:27.944029+00:00
  end_time: 2026-09-17T21:23:27.944029+00:00
  max_results: 10

→ execute_read_only_db_query [tool #23]
  query:
    select name, setting, unit, source from pg_settings where name in ('statement_timeout','lock_timeout','idle_in_transaction_session_timeout','deadlock_timeout','log_lock_waits','log_min_duration_statement','max_connections','default_transaction_isolation','log_statement','track_activity_query_size','idle_session_timeout') order by name
  database: appdb
  cluster: prod-aeats

Tool #24: extract_db_load_with_dimensions

Tool #25: extract_db_load_with_dimensions

Tool #26: extract_db_load_with_dimensions

→ extract_db_load_with_dimensions [tool #24]
  metric: db.load.avg
  group_by: db.wait_event
  start_time: 2026-09-17T00:00:00+00:00
  end_time: 2026-09-17T06:00:00+00:00
  max_results: 25

→ extract_db_load_with_dimensions [tool #25]
  metric: db.load.avg
  group_by: db.wait_event
  start_time: 2026-09-17T06:00:00+00:00
  end_time: 2026-09-17T12:00:00+00:00
  max_results: 25

→ extract_db_load_with_dimensions [tool #26]
  metric: db.load.avg
  group_by: db.application
  filter: {'db.wait_event.name': 'Lock:Transactionid'}
  start_time: 2026-09-16T21:23:37.891647+00:00
  end_time: 2026-09-17T21:23:37.891647+00:00
  max_results: 10
The blocked sessions are `checkout:restaurant-42`. Now let me find who was holding the lock during the incident window (00:00–06:00).
Tool #27: extract_db_load_with_dimensions

Tool #28: extract_db_load_with_dimensions

Tool #29: extract_db_load_with_dimensions

→ extract_db_load_with_dimensions [tool #27]
  metric: db.load.avg
  group_by: db.application
  start_time: 2026-09-17T00:00:00+00:00
  end_time: 2026-09-17T06:00:00+00:00
  max_results: 15

→ extract_db_load_with_dimensions [tool #28]
  metric: db.load.avg
  group_by: db.sql
  start_time: 2026-09-17T00:00:00+00:00
  end_time: 2026-09-17T06:00:00+00:00
  max_results: 15

→ extract_db_load_with_dimensions [tool #29]
  metric: db.load.avg
  group_by: db.wait_event
  start_time: 2026-09-17T01:30:00+00:00
  end_time: 2026-09-17T03:00:00+00:00
  max_results: 25
Zeroing in on the exact minutes of the stall:
Tool #30: extract_db_load_with_dimensions

Tool #31: extract_db_load_with_dimensions

Tool #32: extract_pi_metric

→ extract_db_load_with_dimensions [tool #30]
  metric: db.load.avg
  group_by: db.wait_event
  start_time: 2026-09-17T01:40:00+00:00
  end_time: 2026-09-17T01:50:00+00:00
  max_results: 25

→ extract_db_load_with_dimensions [tool #31]
  metric: db.load.avg
  group_by: db.wait_event
  start_time: 2026-09-17T01:50:00+00:00
  end_time: 2026-09-17T02:00:00+00:00
  max_results: 25

→ extract_pi_metric [tool #32]
  metric: db.Transactions.blocked_transactions.avg
  start_time: 2026-09-17T01:30:00+00:00
  end_time: 2026-09-17T02:30:00+00:00
  period: 60

Tool #33: extract_pi_metric

→ extract_pi_metric [tool #33]
  metric: db.Transactions.blocked_transactions.max
  start_time: 2026-09-16T21:24:06.512625+00:00
  end_time: 2026-09-17T21:24:06.512625+00:00
  period: 300
Let me check for orphaned prepared transactions and long-lived transaction horizons, then confirm the retry pattern.
Tool #34: execute_read_only_db_query

Tool #35: execute_read_only_db_query

Tool #36: execute_read_only_db_query

→ execute_read_only_db_query [tool #34]
  query:
    select gid, prepared::text, owner, database from pg_prepared_xacts
  database: appdb
  cluster: prod-aeats

→ execute_read_only_db_query [tool #35]
  query:
    select datname, numbackends, xact_commit, xact_rollback, deadlocks, conflicts, blks_read, blks_hit, tup_updated, stats_reset::text from pg_stat_database where datname in ('appdb','postgres')
  database: appdb
  cluster: prod-aeats

→ execute_read_only_db_query [tool #36]
  query:
    select name, setting from pg_settings where name in ('max_prepared_transactions','autovacuum_vacuum_cost_delay','shared_buffers','rds.force_autovacuum_logging_level') order by name
  database: appdb
  cluster: prod-aeats

Tool #37: extract_db_load_with_dimensions

Tool #38: extract_db_load_with_dimensions

Tool #39: execute_read_only_db_query

→ extract_db_load_with_dimensions [tool #37]
  metric: db.load.avg
  group_by: db.application
  filter: {'db.sql_tokenized.id': '<sql-digest-2>'}
  start_time: 2026-09-16T21:24:51.927960+00:00
  end_time: 2026-09-17T21:24:51.927960+00:00
  max_results: 10

→ extract_db_load_with_dimensions [tool #38]
  metric: db.load.avg
  group_by: db.sql
  filter: {'db.sql_tokenized.id': '<sql-digest-2>'}
  start_time: 2026-09-16T21:24:52.025860+00:00
  end_time: 2026-09-17T21:24:52.025860+00:00
  max_results: 10

→ execute_read_only_db_query [tool #39]
  query:
    select l.pid, l.locktype, l.mode, l.granted, c.relname, l.transactionid::text as xid, pg_blocking_pids(l.pid)::text as blockers, a.application_name, a.state, (now()-a.xact_start)::text as xact_age, left(a.query,200) as q from pg_locks l left join pg_class c on c.oid=l.relation left join pg_stat_activity a on a.pid=l.pid where l.locktype in ('transactionid','tuple') or c.relname='restaurant_payouts' order by l.granted, l.pid
  database: appdb
  cluster: prod-aeats
**Found it live.** A session named `analytics-refresh:nightly` has an open transaction. Let me characterize it fully.
Tool #40: execute_read_only_db_query

Tool #41: execute_read_only_db_query

→ execute_read_only_db_query [tool #40]
  query:
    select a.pid, a.datname, a.usename, a.application_name, a.backend_type, a.state, a.wait_event_type, a.wait_event, a.backend_start::text, a.xact_start::text, a.state_change::text, a.backend_xid::text, a.backend_xmin::text, (now()-a.xact_start)::text as xact_age, (now()-a.state_change)::text as since_state_change from pg_stat_activity a order by a.pid
  database: appdb
  cluster: prod-aeats

→ execute_read_only_db_query [tool #41]
  query:
    select l.pid, l.locktype, coalesce(n.nspname||'.'||c.relname,'-') as rel, l.mode, l.granted, l.page, l.tuple, l.transactionid::text as xid from pg_locks l left join pg_class c on c.oid=l.relation left join pg_namespace n on n.oid=c.relnamespace where l.pid=50560 order by l.locktype, rel
  database: appdb
  cluster: prod-aeats
Let me quantify how long that transaction has been open and check role-level settings.
Tool #42: execute_read_only_db_query

Tool #43: execute_read_only_db_query

→ execute_read_only_db_query [tool #42]
  query:
    select pg_snapshot_xmin(pg_current_snapshot())::text as snap_xmin, pg_snapshot_xmax(pg_current_snapshot())::text as snap_xmax, (pg_snapshot_xmax(pg_current_snapshot())::text::bigint - 280358) as xids_since_blocker, (select count(*) from pg_stat_activity where backend_xid is not null) as open_write_xacts
  database: appdb
  cluster: prod-aeats

→ execute_read_only_db_query [tool #43]
  query:
    select coalesce(r.rolname,'ALL ROLES') as role, coalesce(d.datname,'ALL DBS') as db, s.setconfig::text from pg_db_role_setting s left join pg_roles r on r.oid=s.setrole left join pg_database d on d.oid=s.setdatabase
  database: appdb
  cluster: prod-aeats
One more check on the most recent episodes to confirm the blocked statement each time:
Tool #44: extract_db_load_with_dimensions

Tool #45: extract_db_load_with_dimensions

→ extract_db_load_with_dimensions [tool #44]
  metric: db.load.avg
  group_by: db.sql
  start_time: 2026-09-17T21:10:00+00:00
  end_time: 2026-09-17T21:25:00+00:00
  max_results: 10

→ extract_db_load_with_dimensions [tool #45]
  metric: db.load.avg
  group_by: db.sql
  start_time: 2026-09-17T20:25:00+00:00
  end_time: 2026-09-17T20:40:00+00:00
  max_results: 10
## What's happening

This is **not** a capacity, plan, or index problem. It's a single stuck transaction serializing one row, and that row belongs to exactly one zone.

**The victim.** Over the last 24h, 90–95% of all database time on `prod-aeats` is one wait event, `Lock:Transactionid`, and it maps to a single statement on a single row:

```
UPDATE agenteats.restaurant_payouts SET updated_at=now() WHERE restaurant_id=42
   application_name = "checkout:restaurant-42"
   DB load for this digest        = 0.003745 AAS
   DB load for Lock:Transactionid = 0.003745 AAS   <-- identical
```

Those two numbers being identical means **100% of that statement's database time is lock wait — zero CPU, zero I/O**. The UPDATE itself is a primary-key lookup that takes microseconds (`restaurant_payouts_pkey` exists, table is 120 KB / 720 rows). It is doing nothing but queueing.

Meanwhile the instance is idle: CPU is a flat 9.2–10.1% for the entire 24h window, no I/O waits of consequence, total DB load ~0.004 AAS. Every dashboard your team looked at would have looked green.

**The blocker — caught live.** There is one open write transaction on the cluster right now:

```
pid 50560 | usename svcadmin | application_name "analytics-refresh:nightly" | db appdb
  backend_xid 280358 (only open write xact on the cluster)
  holds: RowExclusiveLock on agenteats.zone_order_stats  (+ zone_order_stats_pkey)
  contributes ZERO DB load  ->  it is idle in transaction, not working
  it IS the cluster xmin horizon: 977 transactions have started and finished since it began,
  and it is still open (snapshot xmin = 280358, xmax = 281335)
```

So: a nightly analytics refresh does `BEGIN`, writes a per-zone row, then stops doing database work and sits there holding the lock. `zone_order_stats` has exactly **7 rows — one per zone**, and `restaurant_payouts` has one row per restaurant. Anything checking out in the zone whose row that transaction grabbed queues behind it. Every other zone touches a different row and never notices. That is precisely your symptom: **one zone dead, all others fine.**

**Why 20–30 seconds and then a timeout, instead of an error.** The database is configured to wait forever:

| setting | value | consequence |
|---|---|---|
| `idle_in_transaction_session_timeout` | **86400000 ms (24h)**, from the cluster parameter group | an idle-in-transaction job can hold row locks for a whole day |
| `lock_timeout` | **0** | blocked checkouts queue indefinitely |
| `statement_timeout` | **0** | the DB never gives up first |
| `log_lock_waits` | **off** | no lock evidence in the log |
| `log_min_duration_statement` | **-1** | no slow-query evidence either |

The 20–30s spinner is *your app or load balancer* timing out, not Postgres. There is no role- or database-level override (`pg_db_role_setting` has nothing for `svcadmin`), so the 24h value is what's in force.

**It's recurring, not a one-off.** PI `blocked_transactions` shows discrete episodes: 01:45, **02:24–02:28 (sustained ~5 min)**, 02:40, 13:35, 14:30, 20:30, and 21:15 — i.e. it is still firing today, at multiple times of day, not just "nightly".

**Collateral damage, two kinds.**

*Failed checkouts.* `agenteats.restaurant_payouts` shows only **12** successful updates (`n_tup_upd = 12`, `n_tup_hot_upd = 6`) despite sustained lock waits on it, and `appdb` shows `xact_rollback = 74` against `xact_commit = 73903`, with `deadlocks = 0`. Cancelled statements don't count as updates — so the great majority of checkout attempts on that row never committed at all. They queued, the client gave up, the transaction rolled back. That is the "then a timeout", and it means lost orders, not just slow orders. Zero deadlocks confirms this is plain single-queue serialization, not a lock-ordering bug.

*Vacuum starvation.* Because transaction 280358 pins the cluster-wide xmin, autovacuum cannot reclaim anything newer:

```
restaurant_payouts : 12 dead tuples,  last_autovacuum = NULL
promo_counters     : 24 dead / 8 live, last_autovacuum = NULL
zone_order_stats   :  2 dead,          last_autovacuum = NULL
```

For 720-row tables this is harmless today, but it is the same mechanism that bloats big tables and, left running long enough, threatens wraparound. It's a second, independent reason not to tolerate long-open transactions.

## One honest gap

My read-only role is denied `SELECT` on `agenteats.orders` and `agenteats.restaurants` (`permission denied for table`), and lacks `pg_read_all_stats`, so the blocker's `query` text and `xact_start` came back `<insufficient privilege>`. I therefore **cannot print the zone's name from the data** — I can only tell you it is the zone whose `zone_order_stats` row transaction 280358 holds, and that the visible victim is restaurant 42's checkout service. Everything above is from the catalog, `pg_locks`, `pg_stat_*` and Performance Insights. There is also **no CloudWatch log group at all** for this cluster (`/aws/rds/cluster/prod-aeats/postgresql` does not exist), so no log-based corroboration was possible.

## What to do

Change-apply is off, so these are recommendations only — I've made no modifications.

**Right now (minutes, restores the zone):**

1. Re-verify pid 50560 is still the xmin holder, then `pg_terminate_backend(50560)`. Nothing is lost that matters — the transaction has done no useful work for the last ~977 transactions' worth of wall time. Confirm recovery via PI: `blocked_transactions` → 0 and `Lock:Transactionid` disappears.
2. Afterwards, `VACUUM (ANALYZE) agenteats.restaurant_payouts, agenteats.promo_counters, agenteats.zone_order_stats` to clear the debt accrued while xmin was pinned.

**Today (guardrails — all of these are dynamic, no restart):**

3. `idle_in_transaction_session_timeout`: 24h → **60s** cluster-wide, and tighter on the offender: `ALTER ROLE svcadmin SET idle_in_transaction_session_timeout = '30s'`. This single change converts a multi-minute zone outage into a 30-second blip, automatically, with no human paged.
4. `ALTER ROLE <checkout_role> SET lock_timeout = '2s'` — a blocked order then fails fast with a clean, retryable error instead of holding a web worker hostage for 30s. Fast failure beats a spinner.
5. `ALTER ROLE <checkout_role> SET statement_timeout = '5s'` — keep the DB's limit *below* the app's, so the database always gives up first and you never orphan work.
6. Turn on the missing forensics: `log_lock_waits = on`, `log_min_duration_statement = 1000`, and **enable CloudWatch Logs export of the `postgresql` log for this cluster**. Right now a repeat incident again leaves no trail. Also grant `pg_read_all_stats` to your DBA/observability role — not seeing the blocker's query text materially slowed this diagnosis.

**Next sprint (the actual root cause):**

7. The analytics refresh must not hold write locks across think time. Restructure it: aggregate read-only, stage the results, then apply all `zone_order_stats` / `restaurant_payouts` updates in one short transaction at the end and commit immediately. Never leave a `BEGIN` open while calling out to anything else.
8. Fix its scheduling. Something labelled `:nightly` fired at 01:45, 13:35, 14:30, 20:30 and 21:15 — it is either mis-scheduled or retrying and overlapping itself. Move it off the Friday peak window and make it single-instance with its own advisory lock.
9. **Remove the write from the order hot path.** `UPDATE restaurant_payouts SET updated_at=now()` on every checkout creates a per-restaurant serialization point for zero business value — the column tells you nothing per order. Either drop it from the checkout transaction, or convert payout accrual to an append-only journal table (INSERT-only, no row contention) rolled up asynchronously. Do the same for `zone_order_stats`: one row per zone updated on the order path is a guaranteed hotspot; an event table plus a periodic rollup makes this entire class of incident impossible.
10. Keep any surviving counter update to a single statement in its own transaction, and use `SELECT ... FOR UPDATE NOWAIT` / `SKIP LOCKED` where the semantics allow, so contention surfaces as an immediate, handleable condition.

**Monitoring (both of these would have paged you on Friday):**

11. Alarm on PI `blocked_transactions > 0` for 2 minutes.
12. Alarm on oldest transaction age — `max(now() - xact_start)` over client backends in `pg_stat_activity` — exceeding 60s.

The fastest permanent win here is #3 plus #9: the timeout guarantees any future stuck holder self-heals in seconds, and taking the pointless `updated_at` write off the checkout path removes the contention point altogether.
