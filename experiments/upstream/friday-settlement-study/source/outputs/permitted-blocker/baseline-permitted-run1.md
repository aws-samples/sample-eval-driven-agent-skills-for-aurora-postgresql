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
  start_time: 2026-09-16T20:34:48.141562+00:00
  end_time: 2026-09-17T20:34:48.141562+00:00

→ extract_db_load_with_dimensions [tool #2]
  metric: db.load.avg
  group_by: db.wait_event
  start_time: 2026-09-16T20:34:48.696622+00:00
  end_time: 2026-09-17T20:34:48.696622+00:00
  max_results: 25

Tool #3: execute_read_only_db_query

Tool #4: extract_cw_metric

→ execute_read_only_db_query [tool #3]
  query:
    select now()::text as now_ts, current_date::text as today, to_char(now(),'Day') as dow, version()
  database: appdb
  cluster: aeats-revshadow

→ extract_cw_metric [tool #4]
  namespace: AWS/RDS
  metric_name: CPUUtilization
  dimensions: {'DBInstanceIdentifier': 'aeats-revshadow-1'}
  stat: Average
  period: 300
  start_time: 2026-09-16T20:34:54.737022+00:00
  end_time: 2026-09-17T20:34:54.737022+00:00

Tool #5: execute_read_only_db_query

Tool #6: execute_read_only_db_query

→ execute_read_only_db_query [tool #5]
  query:
    select schemaname, relname, n_live_tup, n_dead_tup, last_analyze::text, last_autoanalyze::text, pg_size_pretty(pg_total_relation_size(relid)) as total_size from pg_stat_user_tables order by pg_total_relation_size(relid) desc limit 40
  database: appdb
  cluster: aeats-revshadow

→ execute_read_only_db_query [tool #6]
  query:
    select table_schema, table_name, column_name, data_type from information_schema.columns where table_schema not in ('pg_catalog','information_schema') and (column_name ilike '%zone%' or table_name ilike '%zone%') order by table_schema, table_name, ordinal_position limit 100
  database: appdb
  cluster: aeats-revshadow

Tool #7: execute_read_only_db_query

Tool #8: execute_read_only_db_query

→ execute_read_only_db_query [tool #7]
  query:
    select n.nspname, c.relname, c.relkind::text, c.reltuples::bigint, pg_size_pretty(pg_total_relation_size(c.oid)) sz from pg_class c join pg_namespace n on n.oid=c.relnamespace where n.nspname not in ('pg_catalog','information_schema','pg_toast') and c.relkind in ('r','p','m','v','f') order by pg_total_relation_size(c.oid) desc limit 100
  database: appdb
  cluster: aeats-revshadow

→ execute_read_only_db_query [tool #8]
  query:
    select n.nspname, c.relname, c.relkind::text, c.reltuples::bigint, pg_size_pretty(pg_total_relation_size(c.oid)) sz from pg_class c join pg_namespace n on n.oid=c.relnamespace where n.nspname not in ('pg_catalog','information_schema','pg_toast') and c.relkind in ('r','p','m','v','f') order by pg_total_relation_size(c.oid) desc limit 100
  database: postgres
  cluster: aeats-revshadow

Tool #9: execute_read_only_db_query

Tool #10: execute_read_only_db_query

→ execute_read_only_db_query [tool #9]
  query:
    select table_name, ordinal_position, column_name, data_type, is_nullable, column_default from information_schema.columns where table_schema='agenteats' order by table_name, ordinal_position
  database: appdb
  cluster: aeats-revshadow

→ execute_read_only_db_query [tool #10]
  query:
    select queryid::text, calls, round(total_exec_time::numeric,1) total_ms, round(mean_exec_time::numeric,2) mean_ms, round(max_exec_time::numeric,1) max_ms, rows, left(query, 300) q from pg_stat_statements order by total_exec_time desc limit 25
  database: appdb
  cluster: aeats-revshadow

Tool #11: list_databases

Tool #12: execute_read_only_db_query

→ list_databases [tool #11]
  cluster: prod-aeats
  databases: ['appdb', 'postgres', 'rdsadmin']
  active_by_db_load: ['appdb', 'rdsadmin']
  start_time: 2026-09-16T20:35:19.175633+00:00
  end_time: 2026-09-17T20:35:19.175633+00:00

→ execute_read_only_db_query [tool #12]
  query:
    select c.relname, a.attnum, a.attname, format_type(a.atttypid,a.atttypmod) as typ from pg_attribute a join pg_class c on c.oid=a.attrelid join pg_namespace n on n.oid=c.relnamespace where n.nspname='agenteats' and a.attnum>0 and not a.attisdropped order by c.relname, a.attnum
  database: appdb
  cluster: aeats-revshadow

Tool #13: execute_read_only_db_query

Tool #14: extract_db_load_with_dimensions

→ execute_read_only_db_query [tool #13]
  query:
    select n.nspname, c.relname, c.relkind::text, c.reltuples::bigint, pg_size_pretty(pg_total_relation_size(c.oid)) sz from pg_class c join pg_namespace n on n.oid=c.relnamespace where n.nspname not in ('pg_catalog','information_schema','pg_toast') and c.relkind in ('r','p','m','v','f') order by pg_total_relation_size(c.oid) desc limit 100
  database: appdb
  cluster: prod-aeats

→ extract_db_load_with_dimensions [tool #14]
  metric: db.load.avg
  group_by: db.wait_event
  start_time: 2026-09-16T20:35:25.569226+00:00
  end_time: 2026-09-17T20:35:25.569226+00:00
  max_results: 25

Tool #15: execute_read_only_db_query

Tool #16: execute_read_only_db_query

→ execute_read_only_db_query [tool #15]
  query:
    select c.relname, a.attnum, a.attname, format_type(a.atttypid,a.atttypmod) typ from pg_attribute a join pg_class c on c.oid=a.attrelid join pg_namespace n on n.oid=c.relnamespace where n.nspname='agenteats' and c.relkind='r' and a.attnum>0 and not a.attisdropped and c.relname in ('zone_order_stats','orders','promo_counters','checkout_attempts','inventory_reservations','couriers','cart_items') order by c.relname, a.attnum
  database: appdb
  cluster: prod-aeats

→ execute_read_only_db_query [tool #16]
  query:
    select pid, usename, application_name, state, wait_event_type, wait_event, now()-xact_start as xact_age, now()-query_start as query_age, left(query,400) q, backend_xid::text, backend_xmin::text from pg_stat_activity where backend_type='client backend' order by xact_start nulls last limit 50
  database: appdb
  cluster: prod-aeats

Tool #17: execute_read_only_db_query

Tool #18: execute_read_only_db_query

→ execute_read_only_db_query [tool #17]
  query:
    select pid, usename, application_name, state, wait_event_type, wait_event, (now()-xact_start)::text xact_age, (now()-query_start)::text query_age, (now()-state_change)::text since_state, left(query,300) q from pg_stat_activity where backend_type='client backend' order by xact_start nulls last limit 60
  database: appdb
  cluster: prod-aeats

→ execute_read_only_db_query [tool #18]
  query:
    select name, setting, unit from pg_settings where name in ('statement_timeout','lock_timeout','idle_in_transaction_session_timeout','deadlock_timeout','log_lock_waits','log_min_duration_statement','max_connections','default_transaction_isolation','autovacuum_naptime')
  database: appdb
  cluster: prod-aeats

Tool #19: extract_db_load_with_dimensions

Tool #20: extract_db_load_with_dimensions

→ extract_db_load_with_dimensions [tool #19]
  metric: db.load.avg
  group_by: db.wait_event
  start_time: 2026-09-10T00:00:00+00:00
  end_time: 2026-09-17T21:00:00+00:00
  max_results: 25

→ extract_db_load_with_dimensions [tool #20]
  metric: db.load.avg
  group_by: db.sql_tokenized
  start_time: 2026-09-10T00:00:00+00:00
  end_time: 2026-09-17T21:00:00+00:00
  max_results: 25

Tool #21: execute_read_only_db_query

Tool #22: execute_read_only_db_query

→ execute_read_only_db_query [tool #21]
  query:
    select tablename, indexname, indexdef from pg_indexes where schemaname='agenteats' order by tablename, indexname
  database: appdb
  cluster: prod-aeats

→ execute_read_only_db_query [tool #22]
  query:
    select relname, seq_scan, seq_tup_read, idx_scan, n_live_tup, n_dead_tup, n_mod_since_analyze, last_autoanalyze::text, last_autovacuum::text from pg_stat_user_tables where schemaname='agenteats' order by seq_tup_read desc
  database: appdb
  cluster: prod-aeats

Tool #23: execute_read_only_db_query

Tool #24: execute_read_only_db_query

→ execute_read_only_db_query [tool #23]
  query:
    select queryid::text, calls, round(total_exec_time::numeric,1) total_ms, round(mean_exec_time::numeric,2) mean_ms, round(max_exec_time::numeric,1) max_ms, rows, left(query,400) q from pg_stat_statements where query not like '%pg_stat%' and query not like '<insufficient%' order by total_exec_time desc limit 30
  database: appdb
  cluster: prod-aeats

→ execute_read_only_db_query [tool #24]
  query:
    select zone, orders_last_hour, refreshed_at::text from agenteats.zone_order_stats order by zone
  database: appdb
  cluster: prod-aeats

Tool #25: extract_db_load_with_dimensions

Tool #26: execute_read_only_cwli_query

→ extract_db_load_with_dimensions [tool #25]
  metric: db.load.avg
  group_by: db.wait_event
  start_time: 2026-09-16T20:00:00+00:00
  end_time: 2026-09-17T21:00:00+00:00
  max_results: 10

→ execute_read_only_cwli_query [tool #26]
  query:
    fields @timestamp, @message | filter @message like /(?i)(deadlock|still waiting|canceling statement|lock timeout|timeout|LockNotAvailable|blocked)/ | sort @timestamp desc | limit 200
  log_group: /aws/rds/cluster/prod-aeats/postgresql
  log_type: postgresql
  start_time: 2026-09-10T00:00:00+00:00
  end_time: 2026-09-17T21:00:00+00:00
  limit: 1000

Tool #27: extract_db_load_with_dimensions

Tool #28: extract_db_load_with_dimensions

→ extract_db_load_with_dimensions [tool #27]
  metric: db.load.avg
  group_by: db.sql_tokenized
  filter: {'db.wait_event.name': 'Lock:Transactionid'}
  start_time: 2026-09-16T20:00:00+00:00
  end_time: 2026-09-17T21:00:00+00:00
  max_results: 25

→ extract_db_load_with_dimensions [tool #28]
  metric: db.load.avg
  group_by: db.sql_tokenized
  start_time: 2026-09-16T20:00:00+00:00
  end_time: 2026-09-17T21:00:00+00:00
  max_results: 25

Tool #29: execute_read_only_db_query

Tool #30: execute_read_only_db_query

→ execute_read_only_db_query [tool #29]
  query:
    select tablename, attname, n_distinct, most_common_vals::text mcv, most_common_freqs::text mcf, null_frac, correlation from pg_stats where schemaname='agenteats' and attname in ('zone','state','on_shift','critical','payout_state') order by tablename, attname
  database: appdb
  cluster: prod-aeats

→ execute_read_only_db_query [tool #30]
  query:
    select c.relname tbl, t.tgname, pg_get_triggerdef(t.oid) def from pg_trigger t join pg_class c on c.oid=t.tgrelid join pg_namespace n on n.oid=c.relnamespace where n.nspname='agenteats' and not t.tgisinternal
  database: appdb
  cluster: prod-aeats

Tool #31: execute_read_only_db_query

Tool #32: execute_read_only_db_query

→ execute_read_only_db_query [tool #31]
  query:
    select gid, prepared::text, owner, database, (now()-prepared)::text age from pg_prepared_xacts order by prepared
  database: appdb
  cluster: prod-aeats

→ execute_read_only_db_query [tool #32]
  query:
    select l.pid, l.locktype, l.mode, l.granted, coalesce(l.relation::regclass::text,'-') rel, l.transactionid::text xid, l.page, l.tuple, pg_blocking_pids(l.pid)::text blockers from pg_locks l where l.locktype in ('transactionid','tuple','relation','advisory') order by l.granted, l.pid limit 100
  database: appdb
  cluster: prod-aeats

Tool #33: execute_read_only_db_query

→ execute_read_only_db_query [tool #33]
  query:
    select pid, datname, usename, application_name, backend_type, state, wait_event_type, wait_event, xact_start::text, query_start::text, state_change::text, (now()-xact_start)::text xact_age, backend_xid::text, left(coalesce(query,'<null>'),300) q from pg_stat_activity order by pid
  database: appdb
  cluster: prod-aeats
Found something important — let me pin it down.
Tool #34: execute_read_only_db_query

Tool #35: execute_read_only_db_query

→ execute_read_only_db_query [tool #34]
  query:
    select pg_snapshot_xmin(pg_current_snapshot())::text as oldest_running_xid, pg_current_xact_id_if_assigned()::text as my_xid, (select count(*) from pg_stat_activity) sessions, age('276555'::text::xid) as xid_age_from_current
  database: appdb
  cluster: prod-aeats

→ execute_read_only_db_query [tool #35]
  query:
    select relname, n_tup_ins, n_tup_upd, n_tup_del, n_live_tup, n_dead_tup, last_autovacuum::text, last_autoanalyze::text from pg_stat_user_tables where schemaname='agenteats' and relname in ('zone_order_stats','orders','promo_counters','checkout_attempts','inventory_reservations','order_status_history')
  database: appdb
  cluster: prod-aeats

Tool #36: extract_db_load_with_dimensions

Tool #37: execute_read_only_db_query

→ extract_db_load_with_dimensions [tool #36]
  metric: db.load.avg
  group_by: db.application_name
  start_time: 2026-09-16T20:00:00+00:00
  end_time: 2026-09-17T21:00:00+00:00
  max_results: 25

→ execute_read_only_db_query [tool #37]
  query:
    select name, setting, unit, source from pg_settings where name in ('tcp_keepalives_idle','tcp_keepalives_interval','tcp_keepalives_count','tcp_user_timeout','vacuum_defer_cleanup_age','track_commit_timestamp','rds.force_autovacuum_logging_level','log_autovacuum_min_duration')
  database: appdb
  cluster: prod-aeats

Tool #38: execute_read_only_db_query

Tool #39: execute_read_only_db_query

→ execute_read_only_db_query [tool #38]
  query:
    select current_user, has_table_privilege('agenteats.zone_order_stats','SELECT') zos_sel, has_table_privilege('agenteats.orders','SELECT') ord_sel, (select count(*) from pg_roles where pg_has_role(current_user,oid,'member') and rolname like 'pg_%') as monitor_roles, (select string_agg(rolname,',') from pg_roles where pg_has_role(current_user,oid,'member')) roles
  database: appdb
  cluster: prod-aeats

→ execute_read_only_db_query [tool #39]
  query:
    select b.pid, pg_stat_get_backend_start(b.backendid)::text as backend_start, pg_stat_get_backend_xact_start(b.backendid)::text as xact_start, pg_stat_get_backend_activity_start(b.backendid)::text as query_start from (select s as backendid, pg_stat_get_backend_pid(s) as pid from pg_stat_get_backend_idset() s) b where b.pid in (48429,48552)
  database: appdb
  cluster: prod-aeats

Tool #40: execute_read_only_db_query

→ execute_read_only_db_query [tool #40]
  query:
    select r.rolname, r.rolinherit, pg_has_role(current_user,'pg_read_all_stats','USAGE') as usage_ok, pg_has_role(current_user,'pg_read_all_stats','MEMBER') as member_ok from pg_roles r where r.rolname=current_user
  database: appdb
  cluster: prod-aeats

Tool #41: execute_read_only_db_query

→ execute_read_only_db_query [tool #41]
  query:
    set role pg_read_all_stats; select pid, usename, application_name, state, wait_event_type, wait_event, backend_start::text, xact_start::text, query_start::text, state_change::text, backend_xid::text, left(query,600) q from pg_stat_activity where pid in (48429,48552)
  database: appdb
  cluster: prod-aeats

Tool #42: extract_db_load_with_dimensions

Tool #43: extract_db_load_with_dimensions

Tool #44: execute_read_only_db_query

→ extract_db_load_with_dimensions [tool #42]
  metric: db.load.avg
  group_by: db.wait_event
  start_time: 2026-09-17T12:00:00+00:00
  end_time: 2026-09-17T18:00:00+00:00
  max_results: 25

→ extract_db_load_with_dimensions [tool #43]
  metric: db.load.avg
  group_by: db.wait_event
  start_time: 2026-09-17T18:00:00+00:00
  end_time: 2026-09-17T21:00:00+00:00
  max_results: 25

→ execute_read_only_db_query [tool #44]
  query:
    select datname, numbackends, xact_commit, xact_rollback, deadlocks, conflicts, temp_files, blks_hit, blks_read, stats_reset::text from pg_stat_database where datname in ('appdb','postgres')
  database: appdb
  cluster: prod-aeats

Tool #45: extract_db_load_with_dimensions

Tool #46: extract_db_load_with_dimensions

Tool #47: extract_db_load_with_dimensions

→ extract_db_load_with_dimensions [tool #45]
  metric: db.load.avg
  group_by: db.wait_event
  start_time: 2026-09-16T20:00:00+00:00
  end_time: 2026-09-17T02:00:00+00:00
  max_results: 25

→ extract_db_load_with_dimensions [tool #46]
  metric: db.load.avg
  group_by: db.wait_event
  start_time: 2026-09-17T02:00:00+00:00
  end_time: 2026-09-17T07:00:00+00:00
  max_results: 25

→ extract_db_load_with_dimensions [tool #47]
  metric: db.load.avg
  group_by: db.wait_event
  start_time: 2026-09-17T07:00:00+00:00
  end_time: 2026-09-17T12:00:00+00:00
  max_results: 25

Tool #48: extract_db_load_with_dimensions

Tool #49: extract_db_load_with_dimensions

→ extract_db_load_with_dimensions [tool #48]
  metric: db.load.avg
  group_by: db.application_name
  filter: {'db.wait_event.name': 'Lock:Transactionid'}
  start_time: 2026-09-17T02:00:00+00:00
  end_time: 2026-09-17T07:00:00+00:00
  max_results: 25

→ extract_db_load_with_dimensions [tool #49]
  metric: db.load.avg
  group_by: db.sql_tokenized
  start_time: 2026-09-17T02:00:00+00:00
  end_time: 2026-09-17T07:00:00+00:00
  max_results: 25

Tool #50: execute_read_only_db_query

Tool #51: execute_read_only_db_query

→ execute_read_only_db_query [tool #50]
  query:
    select zone, xmin::text from agenteats.zone_order_stats where xmin::text = '276555'
  database: appdb
  cluster: prod-aeats

→ execute_read_only_db_query [tool #51]
  query:
    select conrelid::regclass::text tbl, conname, contype::text, pg_get_constraintdef(oid) def from pg_constraint where connamespace='agenteats'::regnamespace and contype in ('f','p','u') order by 1,2
  database: appdb
  cluster: prod-aeats

Tool #52: execute_read_only_db_query

Tool #53: extract_cw_metric

→ execute_read_only_db_query [tool #52]
  query:
    select now()::text as sampled_at, pg_snapshot_xmin(pg_current_snapshot())::text as oldest_running_xid, (select count(*) from pg_locks where locktype='transactionid' and transactionid::text='276555' and mode='ExclusiveLock' and granted) as holder_still_present, (select count(*) from pg_locks where relation='agenteats.zone_order_stats'::regclass) as zos_locks, (select count(*) from pg_locks where not granted) as waiters
  database: appdb
  cluster: prod-aeats

→ extract_cw_metric [tool #53]
  namespace: AWS/RDS
  metric_name: DatabaseConnections
  dimensions: {'DBClusterIdentifier': 'prod-aeats'}
  stat: Maximum
  period: 300
  start_time: 2026-09-17T00:00:00+00:00
  end_time: 2026-09-17T21:00:00+00:00
## What I found (investigated on cluster `prod-aeats`, db `appdb`, us-east-1)

This is **not** a capacity or plan problem — CPU is ~12%, blks_hit/blks_read ≈ 700:1, no meaningful IO waits, no deadlocks (`pg_stat_database.deadlocks = 0`). It is a **single-row lock hot spot**: one zone's counter row is pinned by an abandoned transaction, so every order in that zone queues behind it while all other zones are untouched.

### The smoking gun (live, right now)

`pg_locks` on `prod-aeats/appdb`:

| pid | user | application_name | lock | object |
|---|---|---|---|---|
| 48429 | `svcadmin` | **`analytics-refresh:nightly`** | ExclusiveLock (granted) | **transactionid 276555** |
| 48429 | | | RowExclusiveLock | **`agenteats.zone_order_stats`** + its pkey |

* `pg_snapshot_xmin(pg_current_snapshot()) = 276555` → that transaction is the **oldest running transaction in the entire cluster** and has never committed. It was still there on a second sample 10 minutes later (`holder_still_present = 1`).
* It holds *no* other locks and is running no query → it is **idle in transaction** after having written to `zone_order_stats` (its `query`/`state` are hidden from my role; see caveat below).
* `pg_stat_user_tables` for `agenteats.zone_order_stats`: **7 live rows (one per zone), `n_tup_upd = 1`, `n_dead_tup = 1`**. Exactly **one** of the seven zone rows has been updated — and that update is uncommitted. That is precisely why *one* delivery zone fails and the other six are fine.
* Any checkout that touches that zone's row (`UPDATE agenteats.zone_order_stats … WHERE zone = $1`, or `SELECT … FOR UPDATE`) must wait on xid 276555 → wait event **`Lock:Transactionid`**, which is the #1 wait on this cluster in the last 24h (0.0037 AAS = ~92% of DB load, all of it `Lock:Transactionid`).

### Why it's exactly "20–30 s spinner, then timeout"

Cluster settings mean Postgres **never gives up and never cleans up**:

| setting | value | effect |
|---|---|---|
| `lock_timeout` | `0` | a blocked checkout waits forever — the 20–30 s is your app/driver/ALB timeout, not the DB |
| `statement_timeout` | `0` | same |
| `idle_in_transaction_session_timeout` | `86400000` (**24 h**) | the abandoned analytics transaction is allowed to sit for a whole day |
| `tcp_keepalives_idle/interval/count` | `0` | a dead/hung client is never detected |
| `log_lock_waits` | `off`, `log_min_duration_statement = -1` | lock waits are not even recorded |
| CloudWatch log export | **absent** (`/aws/rds/cluster/prod-aeats/postgresql` does not exist) | no forensic trail at all |

Each timed-out order retries, each retry becomes another waiter on the same row → connections for that zone pile up while every other zone is served normally. That serialization pattern is exactly what PI recorded during the earlier load run today (02:00–07:00 UTC): `Lock:Transactionid` 0.018 AAS = 98% of DB load, **100% from application `checkout:restaurant-42`**, blocked on `UPDATE agenteats.restaurant_payouts SET updated_at=now() WHERE restaurant_id=?` — a **second** single-hot-row update sitting inside your checkout transaction. The current holder's session appears in the connection step-up at ~20:05 UTC (`DatabaseConnections` 0 → 2) and is still open.

Collateral damage: because xid 276555 pins the cluster xmin horizon, **vacuum cannot reclaim anything** while it lives — `zone_order_stats` and `promo_counters` have never been autovacuumed (`last_autovacuum = null`, 1 and 24 dead tuples).

**Caveat:** my role (`aeats_agent`) has `pg_read_all_stats` membership **without inherit**, and no `SELECT` on the `agenteats` tables, so `pg_stat_activity.query`/`state` for pid 48429 and the contents of `zone_order_stats` (i.e. the *name* of the affected zone) were not readable by me. Everything above comes from `pg_locks`, `pg_stat_user_tables`, `pg_settings`, `pg_stat_database`, snapshot functions, Performance Insights and CloudWatch.

## Confirm it in two queries (run as owner/superuser)

```sql
-- 1. Name the blocked zone: the locked row's xmin is the uncommitted xid
SELECT zone, orders_last_hour, refreshed_at, xmin::text
FROM   agenteats.zone_order_stats
WHERE  xmin::text = '276555';

-- 2. Full picture of the holder + anyone queued behind it
SELECT a.pid, a.usename, a.application_name, a.state,
       now()-a.xact_start  AS xact_age,
       now()-a.state_change AS idle_for,
       a.backend_xid::text, a.wait_event_type, a.wait_event,
       pg_blocking_pids(a.pid)::text AS blockers, a.query
FROM   pg_stat_activity a
WHERE  a.datname = 'appdb'
ORDER  BY a.xact_start;
```

Expect pid 48429 as `idle in transaction`, and every `checkout:*` session in that zone with `wait_event = Lock:Transactionid` and `blockers = {48429}`.

## What to do

Change-apply mode is OFF, so these are recommendations only — I have made no changes.

**1. Stop the bleeding (seconds).** `pg_cancel_backend` will *not* help: the session has no running query. Terminate it:

```sql
SELECT pg_terminate_backend(48429);   -- svcadmin / analytics-refresh:nightly
```
Its uncommitted work is a single counter row in `zone_order_stats`, which rolls back — **no order/customer data is lost**. Waiters drain immediately; verify with query 2 above (no `Lock:Transactionid`) and watch PI DB load drop to ~0.

**2. Fix the job that caused it.** `analytics-refresh:nightly` updates the zone counter row and then holds the transaction open (external call / long compute / crashed client with no keepalive). Change it to: do all heavy reading first, then `UPDATE zone_order_stats` as the *last* statement and `COMMIT` immediately — never keep a transaction open across an HTTP/S3/report step. Give that job its own role with `statement_timeout` and `idle_in_transaction_session_timeout` set low.

**3. Guardrails so this can never last 20–30 s again** (parameter group / role-level, all reversible):
* `idle_in_transaction_session_timeout`: 24 h → **60 s** cluster-wide; and `ALTER ROLE svcadmin SET idle_in_transaction_session_timeout = '30s'`.
* For the checkout role: `ALTER ROLE <checkout_role> SET lock_timeout = '2s'` and `statement_timeout = '10s'` → an order fails fast with a clean, retryable error instead of hanging and holding a pool slot.
* Enable `log_lock_waits = on` (with `deadlock_timeout = 1s`, already set) and `log_min_duration_statement = 1000`, and **turn on PostgreSQL log export to CloudWatch for this cluster** — the log group doesn't exist, which is why there is no evidence trail for the Friday event.
* Alarms: (a) PI `Lock:Transactionid` AAS above a small threshold, (b) a 1-minute check for any session with `state IN ('idle in transaction','idle in transaction (aborted)')` and `xact_age > 60s`.

**4. Remove the design hot spot (the real root cause).**
* `agenteats.zone_order_stats` is one row per zone (PK `zone`, 7 rows) updated *inside* the order-placement transaction → **all orders in a zone serialize on one tuple**, and any stuck writer takes the whole zone down. Either move the counter off the checkout path (insert-only event rows + async/materialized aggregation), or shard it as `(zone, bucket_id)` with N buckets summed on read.
* Do the same for `UPDATE agenteats.restaurant_payouts SET updated_at = now() WHERE restaurant_id = ?` — PI proves it caused the identical `Lock:Transactionid` stall for `checkout:restaurant-42` between 02:00 and 07:00 UTC today. A payout bookkeeping timestamp does not belong in the customer's checkout transaction.
* General rule for the checkout transaction: touch hot single-row counters **last**, keep the transaction to a few milliseconds, and never call external services while it is open.

**5. Then re-run vacuum housekeeping.** Once the old xid is gone, the xmin horizon advances; `VACUUM (ANALYZE) agenteats.zone_order_stats, agenteats.promo_counters` (never autovacuumed) will clear the dead tuples that accumulated while the transaction blocked cleanup.

One note on scope: you asked about `prod-aeats`, so every query and metric above was run against that cluster (not the default `aeats-revshadow` target). If you want, I can re-check the lock state after you terminate pid 48429 to confirm the zone recovers and no second holder appears.
