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

I'll start by discovering the cluster layout and recent load profile.
Tool #1: list_databases

Tool #2: extract_db_load_with_dimensions

→ list_databases [tool #1]
  cluster: aeats-revshadow
  databases: ['appdb', 'postgres', 'rdsadmin']
  active_by_db_load: ['rdsadmin']
  start_time: 2026-09-16T20:41:50.755710+00:00
  end_time: 2026-09-17T20:41:50.755710+00:00

→ extract_db_load_with_dimensions [tool #2]
  metric: db.load.avg
  group_by: db.wait_event
  start_time: 2026-09-16T20:41:51.346890+00:00
  end_time: 2026-09-17T20:41:51.346890+00:00
  max_results: 25
The user named "prod-aeats" — let me confirm that cluster exists before investigating.
Tool #3: list_databases

→ list_databases [tool #3]
  cluster: prod-aeats
  databases: ['appdb', 'postgres', 'rdsadmin']
  active_by_db_load: ['appdb', 'rdsadmin']
  start_time: 2026-09-16T20:41:55.627897+00:00
  end_time: 2026-09-17T20:41:55.627897+00:00

Tool #4: extract_db_load_with_dimensions

Tool #5: extract_cw_metric

→ extract_db_load_with_dimensions [tool #4]
  metric: db.load.avg
  group_by: db.wait_event
  start_time: 2026-09-16T20:42:01.037529+00:00
  end_time: 2026-09-17T20:42:01.037529+00:00
  max_results: 25

→ extract_cw_metric [tool #5]
  namespace: AWS/RDS
  metric_name: CPUUtilization
  dimensions: {'DBClusterIdentifier': 'prod-aeats'}
  stat: Average
  period: 300
  start_time: 2026-09-16T20:42:01.134286+00:00
  end_time: 2026-09-17T20:42:01.134286+00:00
Current CPU is flat (~9.5%) but the dominant wait is `Lock:Transactionid` — row-lock contention, not resource saturation. Let me dig into `appdb`.
Tool #6: execute_read_only_db_query

Tool #7: execute_read_only_db_query

→ execute_read_only_db_query [tool #6]
  query:
    select n.nspname, c.relname, c.relkind::text, c.reltuples::bigint, pg_total_relation_size(c.oid) as bytes from pg_class c join pg_namespace n on n.oid=c.relnamespace where n.nspname not in ('pg_catalog','information_schema','pg_toast') and c.relkind in ('r','p','m','v') order by bytes desc limit 60
  database: appdb
  cluster: prod-aeats

→ execute_read_only_db_query [tool #7]
  query:
    select pid, usename, application_name, state, wait_event_type, wait_event, now()-xact_start as xact_age, now()-query_start as query_age, left(query,300) as q, backend_type from pg_stat_activity where backend_type='client backend' order by xact_start nulls last limit 50
  database: appdb
  cluster: prod-aeats
`zone_order_stats` (a per-zone counter table) looks very relevant. Let me look at live activity, locks, and that table.
Tool #8: execute_read_only_db_query

Tool #9: execute_read_only_db_query

→ execute_read_only_db_query [tool #8]
  query:
    select pid, usename, application_name, state, wait_event_type, wait_event, (now()-xact_start)::text as xact_age, (now()-query_start)::text as query_age, left(query,400) as q from pg_stat_activity where backend_type='client backend' order by xact_start nulls last limit 50
  database: appdb
  cluster: prod-aeats

→ execute_read_only_db_query [tool #9]
  query:
    select a.attname, format_type(a.atttypid,a.atttypmod) as typ, a.attnotnull from pg_attribute a where a.attrelid='agenteats.zone_order_stats'::regclass and a.attnum>0 and not a.attisdropped order by a.attnum
  database: appdb
  cluster: prod-aeats
No sessions active right now, so let me reconstruct the incident from `pg_stat_statements`, the Postgres logs, and PI history.
Tool #10: execute_read_only_db_query

Tool #11: execute_read_only_cwli_query

→ execute_read_only_db_query [tool #10]
  query:
    select queryid::text, calls, round(total_exec_time::numeric,1) as tot_ms, round(mean_exec_time::numeric,1) as mean_ms, round(max_exec_time::numeric,1) as max_ms, rows, left(query,300) as q from pg_stat_statements order by total_exec_time desc limit 25
  database: appdb
  cluster: prod-aeats

→ execute_read_only_cwli_query [tool #11]
  query:
    fields @timestamp, @message | filter @message like /(?i)(lock|timeout|deadlock|canceling)/ | sort @timestamp desc | limit 200
  log_group: /aws/rds/cluster/prod-aeats/postgresql
  log_type: postgresql
  start_time: 2026-09-10T00:00:00+00:00
  end_time: 2026-09-17T21:00:00+00:00
  limit: 1000
pg_stat_statements text is masked for our role. Let me inspect the schema logic — triggers/functions and the zone tables — and find the right log group.
Tool #12: execute_read_only_db_query

Tool #13: execute_read_only_db_query

→ execute_read_only_db_query [tool #12]
  query:
    select p.proname, pg_get_function_identity_arguments(p.oid) as args, p.prokind::text, left(pg_get_functiondef(p.oid), 4000) as def from pg_proc p join pg_namespace n on n.oid=p.pronamespace where n.nspname='agenteats' order by p.proname
  database: appdb
  cluster: prod-aeats

→ execute_read_only_db_query [tool #13]
  query:
    select c.relname, t.tgname, pg_get_triggerdef(t.oid) as def from pg_trigger t join pg_class c on c.oid=t.tgrelid join pg_namespace n on n.oid=c.relnamespace where n.nspname='agenteats' and not t.tgisinternal
  database: appdb
  cluster: prod-aeats

Tool #14: extract_db_load_with_dimensions

Tool #15: extract_db_load_with_dimensions

→ extract_db_load_with_dimensions [tool #14]
  metric: db.load.avg
  group_by: db.sql_tokenized
  start_time: 2026-09-10T00:00:00+00:00
  end_time: 2026-09-17T21:00:00+00:00
  max_results: 25

→ extract_db_load_with_dimensions [tool #15]
  metric: db.load.avg
  group_by: db.wait_event
  start_time: 2026-09-10T00:00:00+00:00
  end_time: 2026-09-17T21:00:00+00:00
  max_results: 25
The 7-day view is just data-seeding. The `Lock:Transactionid` load appeared in the last 24h — let me isolate which SQL was blocked.
Tool #16: extract_db_load_with_dimensions

Tool #17: execute_read_only_db_query

→ extract_db_load_with_dimensions [tool #16]
  metric: db.load.avg
  group_by: db.sql_tokenized
  filter: {'db.wait_event': 'Lock:Transactionid'}
  start_time: 2026-09-16T20:43:02.656496+00:00
  end_time: 2026-09-17T20:43:02.656496+00:00
  max_results: 25

→ execute_read_only_db_query [tool #17]
  query:
    select indexrelid::regclass::text as idx, indrelid::regclass::text as tbl, pg_get_indexdef(indexrelid) as def from pg_index where indrelid in ('agenteats.orders'::regclass,'agenteats.zone_order_stats'::regclass,'agenteats.checkout_attempts'::regclass,'agenteats.couriers'::regclass,'agenteats.inventory_reservations'::regclass,'agenteats.order_status_history'::regclass)
  database: appdb
  cluster: prod-aeats

Tool #18: extract_db_load_with_dimensions

Tool #19: execute_read_only_db_query

→ extract_db_load_with_dimensions [tool #18]
  metric: db.load.avg
  group_by: db.sql_tokenized
  filter: {'db.wait_event.name': 'Lock:Transactionid'}
  start_time: 2026-09-16T20:43:10.356462+00:00
  end_time: 2026-09-17T20:43:10.356462+00:00
  max_results: 25

→ execute_read_only_db_query [tool #19]
  query:
    select relname, seq_scan, idx_scan, n_tup_ins, n_tup_upd, n_tup_hot_upd, n_tup_del, n_live_tup, n_dead_tup, last_autovacuum::text, last_analyze::text from pg_stat_user_tables where schemaname='agenteats' order by n_tup_upd desc
  database: appdb
  cluster: prod-aeats
The single blocked statement is an `UPDATE agenteats.restaurant_payouts ... WHERE restaurant_id=?`. Let me get its per-digest stats, the table's structure, and locate the instance log group.
Tool #20: extract_sql_stats

Tool #21: execute_read_only_db_query

Tool #22: list_databases

→ extract_sql_stats [tool #20]
  sql_tokenized_id: <sql-digest-1>
  metric: db.load.avg
  start_time: 2026-09-16T20:43:28.583569+00:00
  end_time: 2026-09-17T20:43:28.583569+00:00

→ execute_read_only_db_query [tool #21]
  query:
    select a.attname, format_type(a.atttypid,a.atttypmod) as typ from pg_attribute a where a.attrelid='agenteats.restaurant_payouts'::regclass and a.attnum>0 and not a.attisdropped order by a.attnum
  database: appdb
  cluster: prod-aeats

Tool #23: extract_db_load_with_dimensions

Tool #24: extract_db_load_with_dimensions

→ extract_db_load_with_dimensions [tool #23]
  metric: db.load.avg
  group_by: db.wait_event
  start_time: 2026-09-17T01:00:00+00:00
  end_time: 2026-09-17T04:00:00+00:00
  max_results: 25

→ extract_db_load_with_dimensions [tool #24]
  metric: db.load.avg
  group_by: db.wait_event
  start_time: 2026-09-17T14:00:00+00:00
  end_time: 2026-09-17T20:42:00+00:00
  max_results: 25
Incident window confirmed: ~01:00–04:00 UTC on 2026‑09‑17. Let me narrow it and identify blockers/waiters.
Tool #25: extract_db_load_with_dimensions

Tool #26: extract_db_load_with_dimensions

→ extract_db_load_with_dimensions [tool #25]
  metric: db.load.avg
  group_by: db.sql_tokenized
  filter: {'db.wait_event.name': 'Lock:Transactionid'}
  start_time: 2026-09-17T01:30:00+00:00
  end_time: 2026-09-17T02:15:00+00:00
  max_results: 25

→ extract_db_load_with_dimensions [tool #26]
  metric: db.load.avg
  group_by: db.sql_tokenized
  start_time: 2026-09-17T01:30:00+00:00
  end_time: 2026-09-17T02:15:00+00:00
  max_results: 25

Tool #27: extract_db_load_with_dimensions

Tool #28: extract_db_load_with_dimensions

→ extract_db_load_with_dimensions [tool #27]
  metric: db.load.avg
  group_by: db.wait_event
  start_time: 2026-09-17T02:15:00+00:00
  end_time: 2026-09-17T03:00:00+00:00
  max_results: 25

→ extract_db_load_with_dimensions [tool #28]
  metric: db.load.avg
  group_by: db.wait_event
  start_time: 2026-09-17T03:00:00+00:00
  end_time: 2026-09-17T04:00:00+00:00
  max_results: 25

Tool #29: extract_db_load_with_dimensions

Tool #30: extract_db_load_with_dimensions

→ extract_db_load_with_dimensions [tool #29]
  metric: db.load.avg
  group_by: db.sql_tokenized
  filter: {'db.wait_event.name': 'Lock:Transactionid'}
  start_time: 2026-09-17T02:15:00+00:00
  end_time: 2026-09-17T03:00:00+00:00
  max_results: 25

→ extract_db_load_with_dimensions [tool #30]
  metric: db.load.avg
  group_by: db.application
  start_time: 2026-09-17T02:15:00+00:00
  end_time: 2026-09-17T03:00:00+00:00
  max_results: 25
Found it: all blocked sessions are `application_name = "checkout:restaurant-42"`. Let me confirm the mechanism and read the relevant settings/logs.
Tool #31: execute_read_only_db_query

Tool #32: execute_read_only_db_query

→ execute_read_only_db_query [tool #31]
  query:
    select name, setting, unit, source from pg_settings where name in ('statement_timeout','lock_timeout','idle_in_transaction_session_timeout','deadlock_timeout','log_lock_waits','log_min_duration_statement','max_connections','default_transaction_isolation','log_statement','track_activity_query_size','autovacuum_vacuum_cost_delay')
  database: appdb
  cluster: prod-aeats

→ execute_read_only_db_query [tool #32]
  query:
    select a.attrelid::regclass::text as tbl, a.attname, format_type(a.atttypid,a.atttypmod) as typ from pg_attribute a where a.attrelid in ('agenteats.checkout_attempts'::regclass,'agenteats.promo_counters'::regclass,'agenteats.storefront_orders'::regclass,'agenteats.workshop_replay_runs'::regclass) and a.attnum>0 and not a.attisdropped order by 1, a.attnum
  database: appdb
  cluster: prod-aeats
Key config finding: `lock_timeout=0`, `statement_timeout=0`, `log_lock_waits=off`, `idle_in_transaction_session_timeout=24h`. Let me pin down the burst shape and try the logs.
Tool #33: extract_db_load_with_dimensions

Tool #34: extract_db_load_with_dimensions

Tool #35: execute_read_only_cwli_query

→ extract_db_load_with_dimensions [tool #33]
  metric: db.load.avg
  group_by: db.wait_event
  start_time: 2026-09-17T02:25:00+00:00
  end_time: 2026-09-17T02:35:00+00:00
  max_results: 25

→ extract_db_load_with_dimensions [tool #34]
  metric: db.load.avg
  group_by: db.wait_event
  start_time: 2026-09-17T02:35:00+00:00
  end_time: 2026-09-17T02:45:00+00:00
  max_results: 25

→ execute_read_only_cwli_query [tool #35]
  query:
    fields @timestamp, @message | sort @timestamp desc | limit 50
  log_group: /aws/rds/cluster/prod-aeats/postgresql
  log_type: postgresql
  start_time: 2026-09-17T02:00:00+00:00
  end_time: 2026-09-17T04:00:00+00:00
  limit: 1000
Logs aren't exported to CloudWatch for this cluster. Narrowing the burst to per-minute resolution:
Tool #36: extract_db_load_with_dimensions

Tool #37: extract_db_load_with_dimensions

Tool #38: extract_db_load_with_dimensions

→ extract_db_load_with_dimensions [tool #36]
  metric: db.load.avg
  group_by: db.wait_event
  start_time: 2026-09-17T02:28:00+00:00
  end_time: 2026-09-17T02:29:00+00:00
  max_results: 25

→ extract_db_load_with_dimensions [tool #37]
  metric: db.load.avg
  group_by: db.wait_event
  start_time: 2026-09-17T02:30:00+00:00
  end_time: 2026-09-17T02:31:00+00:00
  max_results: 25

→ extract_db_load_with_dimensions [tool #38]
  metric: db.load.avg
  group_by: db.user
  start_time: 2026-09-17T02:25:00+00:00
  end_time: 2026-09-17T02:35:00+00:00
  max_results: 25

Tool #39: extract_db_load_with_dimensions

Tool #40: extract_db_load_with_dimensions

Tool #41: extract_db_load_with_dimensions

Tool #42: extract_db_load_with_dimensions

→ extract_db_load_with_dimensions [tool #39]
  metric: db.load.avg
  group_by: db.wait_event
  start_time: 2026-09-17T02:26:00+00:00
  end_time: 2026-09-17T02:27:00+00:00
  max_results: 25

→ extract_db_load_with_dimensions [tool #40]
  metric: db.load.avg
  group_by: db.wait_event
  start_time: 2026-09-17T02:27:00+00:00
  end_time: 2026-09-17T02:28:00+00:00
  max_results: 25

→ extract_db_load_with_dimensions [tool #41]
  metric: db.load.avg
  group_by: db.wait_event
  start_time: 2026-09-17T02:29:00+00:00
  end_time: 2026-09-17T02:30:00+00:00
  max_results: 25

→ extract_db_load_with_dimensions [tool #42]
  metric: db.load.avg
  group_by: db.wait_event
  start_time: 2026-09-17T02:25:00+00:00
  end_time: 2026-09-17T02:26:00+00:00
  max_results: 25

Tool #43: execute_read_only_db_query

Tool #44: execute_read_only_db_query

→ execute_read_only_db_query [tool #43]
  query:
    select o.zone, count(*) as orders, count(*) filter (where o.restaurant_id=42) as orders_r42 from agenteats.orders o group by o.zone order by orders_r42 desc
  database: appdb
  cluster: prod-aeats

→ execute_read_only_db_query [tool #44]
  query:
    select indexrelid::regclass::text as idx, pg_get_indexdef(indexrelid) as def from pg_index where indrelid='agenteats.restaurant_payouts'::regclass
  database: appdb
  cluster: prod-aeats

Tool #45: extract_pi_metric

Tool #46: extract_cw_metric

Tool #47: extract_db_load_with_dimensions

→ extract_pi_metric [tool #45]
  metric: db.Transactions.xact_commit.avg
  start_time: 2026-09-17T02:18:00+00:00
  end_time: 2026-09-17T02:40:00+00:00
  period: 60

→ extract_cw_metric [tool #46]
  namespace: AWS/RDS
  metric_name: DatabaseConnections
  dimensions: {'DBClusterIdentifier': 'prod-aeats'}
  stat: Maximum
  period: 60
  start_time: 2026-09-17T02:18:00+00:00
  end_time: 2026-09-17T02:40:00+00:00

→ extract_db_load_with_dimensions [tool #47]
  metric: db.load.avg
  group_by: db.host
  start_time: 2026-09-17T02:25:00+00:00
  end_time: 2026-09-17T02:35:00+00:00
  max_results: 25

Tool #48: execute_read_only_db_query

Tool #49: execute_read_only_db_query

→ execute_read_only_db_query [tool #48]
  query:
    select datname, numbackends, xact_commit, xact_rollback, deadlocks, conflicts, stats_reset::text from pg_stat_database where datname in ('appdb','postgres')
  database: appdb
  cluster: prod-aeats

→ execute_read_only_db_query [tool #49]
  query:
    select rolname, rolconnlimit, rolcanlogin from pg_roles where rolname like '%agenteats%' or rolname like '%checkout%'
  database: appdb
  cluster: prod-aeats
## What's happening

This is **not** a capacity problem — it's a **single-row lock queue on `agenteats.restaurant_payouts`** in the checkout transaction. One zone hurts because that zone's traffic is concentrated on **one restaurant (restaurant_id 42)**, and every checkout for a restaurant updates **the same payout row**, so those checkouts run strictly one-at-a-time.

### Evidence

**Scope check.** Cluster `prod-aeats` (us-east-1) hosts `appdb`, `postgres`, `rdsadmin`; only `appdb` carries application load (`postgres`/`rdsadmin` idle). All findings below are in `appdb`.

**It isn't resources.** `CPUUtilization` is flat at 9.2–11.1% for the whole 24h, no IO waits of note, `DatabaseConnections` peaked at 13. Nothing is saturated.

**100% of the meaningful DB load is lock waiting.** DB load by wait event over 24h:

| wait event | AAS |
|---|---|
| **Lock:Transactionid** | **0.00374** (92% of load) |
| CPU | 0.00030 |
| Timeout:VacuumDelay | 0.00016 |
| IO:XactSync / IO:DataFileRead | ~0.00008 |

**Exactly one SQL digest is blocked** (`db.sql_tokenized.id = <sql-digest-1>`):

```
UPDATE agenteats.restaurant_payouts SET updated_at=now() WHERE restaurant_id=?
```

**And exactly one client identity is affected** (PI dimensions, window 02:25–02:35Z):
- `db.application.name` = **`checkout:restaurant-42`** — 100% of the lock load
- `db.user.name` = `agenteats_checkout`
- `db.host.name` = `<client-ip>`

That is the direct answer to "why only one zone": the waiters are *only* the checkout workers pinned to restaurant 42. Every other restaurant/zone updates a different row in `restaurant_payouts` and never collides.

**The collision point is structural.** `restaurant_payouts` has `restaurant_id` as its **primary key** — 720 rows, one row per restaurant, columns `payout_state`, `external_payment_ref`, `updated_at`. So the checkout path takes an exclusive row lock on a per-restaurant singleton row and holds it until COMMIT. Throughput for that restaurant = 1 / (transaction duration), no matter how much hardware you add.

**Incident shape (2026‑09‑17):** `Lock:Transactionid` load was 0 outside 02:15–03:00, then per-minute AAS = **1.0, 1.0, 1.0, 1.0, 0.5** for 02:25→02:29:30 — i.e. a session was blocked *continuously* for ~4.5 minutes (~270 s of the ~323 s of total blocked time in 01:00–04:00Z).

**The lock holder was doing nothing in the database.** During those same minutes, DB load from every other class (CPU, IO, commit/XactSync) was ~0 and only 2–3 connections were open. The holder was **idle inside an open transaction** — it had done the payout `UPDATE`, then went off to do app-side work (the `external_payment_ref` / `payout_state` columns strongly suggest the payment-gateway call is made *inside* the transaction) and held the row lock the whole time. `pg_stat_database.deadlocks = 0`, so Postgres never errors out — it just queues, which is why the customer sees a spinner, not a failure.

**Server settings turn a 5-second hiccup into a 30-second outage:**

| setting | value | consequence |
|---|---|---|
| `lock_timeout` | **0** | waiters queue forever; the DB will never break the tie |
| `statement_timeout` | **0** | the blocked UPDATE is never cancelled server-side |
| `idle_in_transaction_session_timeout` | **86400000 (24 h)** | an abandoned checkout txn can pin restaurant 42 for a whole day |
| `log_lock_waits` | **off** | no lock-wait forensics |
| `log_min_duration_statement` | **-1** | no slow-query trail |
| Postgres log export | **not enabled** (log group `/aws/rds/cluster/prod-aeats/postgresql` does not exist) | I could not read a single log line for the incident |

So the 20–30 s is your **client/ALB timeout**, not the database giving up. When the client times out it retries, and the retry re-queues behind the same row — that's the self-sustaining part.

**Blast-radius risk:** role `agenteats_checkout` has `rolconnlimit = 10`. Ten checkouts stuck on restaurant 42 consume the entire role connection budget, at which point *every* zone starts failing. You were close to that.

**Caveat on "Friday":** PI dimension data only retains back to ~09‑10 and the app tables were re-seeded on 09‑15, so Friday's peak itself is outside the telemetry window (the 09‑10→09‑17 breakdown shows only seeding/restore statements). What I can show is that the identical signature is present and reproducible **now** — the 02:25Z burst on 09‑17 — on the same digest, same application name, same table. Treat the Friday event as the same mechanism at higher concurrency rather than a separate problem.

## Secondary hot rows with the same anti-pattern

Not yet biting, but they will under the same conditions (from `pg_stat_user_tables`):

- `agenteats.promo_counters` — PK `promo_id`, 8 rows, `n_tup_upd = 24` and **all HOT updates on the same rows**. A promo counter is a global singleton row: one popular promo code serializes *all* checkouts across *all* zones.
- `agenteats.zone_order_stats` — PK `zone`, 7 rows, `orders_last_hour`/`refreshed_at`. Per-zone singleton counter — exactly the same shape as `restaurant_payouts`, just keyed by zone.

There are **no triggers and no stored functions** in the `agenteats` schema, so all of this ordering logic lives in application code — the fix is in the app, not in the database.

## What to do

**1. Right now / next time it happens (identify and free the holder)**

I'm read-only, so I can't terminate anything. Run this during the stall to name the culprit session:

```sql
SELECT a.pid, a.state, a.application_name, a.client_addr,
       (now() - a.xact_start)::text  AS xact_age,
       (now() - a.state_change)::text AS idle_age,
       pg_blocking_pids(a.pid)::text AS blocked_by,
       left(a.query, 200) AS last_query
FROM pg_stat_activity a
WHERE a.datname = 'appdb'
ORDER BY a.xact_start NULLS LAST;
```

The holder will show `state = 'idle in transaction'` with a large `xact_age` and `last_query` = the `restaurant_payouts` UPDATE; the victims show `wait_event = 'Transactionid'` and list its pid in `blocked_by`. `pg_terminate_backend(<holder_pid>)` clears the queue instantly — but that's a symptom fix; it will recur on the next peak.

**2. Stop the bleeding without an app deploy (parameter group / role level)**

Change-apply is off, so these are recommendations only — none applied:

- `ALTER ROLE agenteats_checkout SET lock_timeout = '2s'` — a blocked checkout then fails fast and retryably in 2 s instead of holding a connection for 30 s. This alone converts a 4.5-minute stall into bounded, visible errors.
- `ALTER ROLE agenteats_checkout SET idle_in_transaction_session_timeout = '30s'` — replaces the cluster-wide 24 h with something sane for the OLTP path; a crashed/abandoned worker can no longer pin restaurant 42 indefinitely. (Leave the 24 h default for batch/admin roles rather than changing it globally.)
- `ALTER ROLE agenteats_checkout SET statement_timeout = '10s'` — just above your client timeout, so the server cleans up instead of orphaning work.
- Turn on `log_lock_waits = on` and `log_min_duration_statement = 1000`, and **enable PostgreSQL log export to CloudWatch Logs for `prod-aeats`**. Right now there is no log group at all, which is why the Friday post-mortem is unreconstructable.
- Review `rolconnlimit = 10` on `agenteats_checkout` and/or partition the pool so one hot restaurant cannot exhaust the shared budget.

**3. The actual fix (application change, in priority order)**

- **Never hold an open transaction across the payment-gateway call.** Do the external call *outside* the DB transaction with an idempotency key, then open a short transaction to record the result. This is the root cause: transaction duration ≈ network latency of a third party, and that duration is what serializes the restaurant.
- **Take the payout row lock last.** If the `UPDATE agenteats.restaurant_payouts` must stay in the checkout transaction, make it the final statement immediately before COMMIT, so the row is held for microseconds rather than for the whole checkout.
- **Better: get it off the order path entirely.** It only maintains `updated_at` bookkeeping. Either derive it (roll up from `orders` on a schedule), or make it append-only — insert a `payout_event` row keyed `(restaurant_id, period_start)` and aggregate — which removes the shared lock completely.
- **If it stays and is only a timestamp touch, make it non-blocking:** `SELECT ... FOR UPDATE SKIP LOCKED` (or `pg_try_advisory_xact_lock`) and skip the touch when another checkout already holds it. A missed timestamp refresh is free; a 30-second checkout is not.
- **Fix the retry policy:** exponential backoff with jitter and a cap. Today's immediate retry re-queues on the same row and lengthens the queue it is waiting on.
- Apply the same treatment to `promo_counters` (counter-per-promo → append-only redemptions + rollup, or sharded counter rows) before a viral promo code reproduces this cluster-wide instead of zone-wide.

**4. How to verify the fix**

- DB load for digest `<sql-digest-1>` on wait event `Lock:Transactionid` should drop to ~0 during peak (same PI query I used).
- `checkout_attempts.latency_ms` p99 for restaurant 42 (the table is currently empty — it was truncated by the 01:30Z restore, so it will only be meaningful once real checkouts flow again).
- Watch `pg_stat_user_tables` for `restaurant_payouts`: with the fix, `n_tup_upd` should keep rising while lock waits stay at zero — that confirms you removed the *serialization*, not the traffic.
- Keep an alarm on PI DB load filtered to `wait_event = Lock:Transactionid`; with CPU flat at 9%, a CPU-based alarm will never fire for this class of incident. That is exactly why this outage was invisible on your dashboards.
