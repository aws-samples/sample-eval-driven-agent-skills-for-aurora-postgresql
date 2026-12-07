== apg_investigation_agent (local) ==
  region=us-east-1 model=us.anthropic.claude-opus-5
  instance=<revshadow-instance> databases=<all>
  skills=<none>

[skill] OK      folder 'blocked-checkout-lock-contention' loaded from <study-workspace>/riv26_dat432_S2/skill/blocked-checkout-lock-contention (4556 chars inlined into the system prompt +frontmatter)
[skill] Skill load status: 1 OK, 0 FAILED (of 1 requested)  -> blocked-checkout-lock-contention (OK: folder)

================================================================================
apg_investigation_agent (self-contained; read-only data-source tools)
================================================================================
Model:    us.anthropic.claude-opus-5
Region:   us-east-1 (default; name a region per question to override)
Default DB: aeats-revshadow-1 (<revshadow-instance>)
  cluster:  aeats-revshadow (<prod-aeats-cluster>)
  databases: (all)
The database is chosen PER QUESTION -- name it (and optionally the region) in your ask.
Skills:   <study-workspace>/riv26_dat432_S2/skill/blocked-checkout-lock-contention
Apply:    off (diagnosis only)
================================================================================

--- Prompt ---
On prod-aeats, customers placing orders in one specific delivery zone get a 20-30 second spinner and then a timeout, while other zones work fine. It started during Friday peak. Investigate what is happening in the database and tell us exactly what to do.

I'll start by discovering the databases on this cluster and looking at current activity.
Tool #1: list_databases

Tool #2: extract_db_load_with_dimensions

→ list_databases [tool #1]
  cluster: aeats-revshadow
  databases: ['appdb', 'postgres', 'rdsadmin']
  active_by_db_load: ['rdsadmin']
  start_time: 2026-09-16T21:27:30.693698+00:00
  end_time: 2026-09-17T21:27:30.693698+00:00

→ extract_db_load_with_dimensions [tool #2]
  metric: db.load.avg
  group_by: db.wait_event
  start_time: 2026-09-16T21:27:31.766312+00:00
  end_time: 2026-09-17T21:27:31.766312+00:00
  max_results: 25

Tool #3: list_databases

Tool #4: execute_read_only_db_query

→ list_databases [tool #3]
  cluster: prod-aeats
  databases: ['appdb', 'postgres', 'rdsadmin']
  active_by_db_load: ['appdb', 'rdsadmin', 'postgres']
  start_time: 2026-09-16T21:27:37.986971+00:00
  end_time: 2026-09-17T21:27:37.986971+00:00

→ execute_read_only_db_query [tool #4]
  query:
    select pid, usename, application_name, client_addr::text, state, wait_event_type, wait_event, xact_start, query_start, now()-query_start as dur, pg_blocking_pids(pid)::text as blockers, left(query, 400) as query from pg_stat_activity where backend_type='client backend' order by query_start
  database: appdb
  cluster: aeats-revshadow
`prod-aeats` is a distinct cluster — I'll target it explicitly from here on.
Tool #5: execute_read_only_db_query

Tool #6: extract_db_load_with_dimensions

→ execute_read_only_db_query [tool #5]
  query:
    select pid, usename, application_name, state, wait_event_type, wait_event, xact_start::text, query_start::text, (now()-xact_start)::text as xact_age, (now()-query_start)::text as q_age, pg_blocking_pids(pid)::text as blockers, left(query,300) as query from pg_stat_activity where backend_type='client backend' order by xact_start nulls last
  database: appdb
  cluster: prod-aeats

→ extract_db_load_with_dimensions [tool #6]
  metric: db.load.avg
  group_by: db.wait_event
  start_time: 2026-09-16T21:27:43.727125+00:00
  end_time: 2026-09-17T21:27:43.727125+00:00
  max_results: 25
Lock:Transactionid dominates DB load. Let me pin down the window and the participants.
Tool #7: extract_db_load_with_dimensions

Tool #8: execute_read_only_cwli_query

→ extract_db_load_with_dimensions [tool #7]
  metric: db.load.avg
  group_by: db.sql_tokenized
  filter: {'db.wait_event.name': 'Lock:Transactionid'}
  start_time: 2026-09-16T21:27:49.741611+00:00
  end_time: 2026-09-17T21:27:49.741611+00:00
  max_results: 25

→ execute_read_only_cwli_query [tool #8]
  query:
    fields @timestamp, @message | filter @message like /(?i)(lock|deadlock|still waiting|timeout)/ | sort @timestamp desc | limit 60
  log_group: /aws/rds/cluster/prod-aeats/postgresql
  log_type: postgresql
  start_time: 2026-09-16T21:27:49.987373+00:00
  end_time: 2026-09-17T21:27:49.987373+00:00
  limit: 1000

Tool #9: extract_sql_stats

Tool #10: extract_pi_metric

→ extract_sql_stats [tool #9]
  sql_tokenized_id: <sql-digest-1>
  metric: db.load.avg
  start_time: 2026-09-16T21:28:02.091116+00:00
  end_time: 2026-09-17T21:28:02.091116+00:00

→ extract_pi_metric [tool #10]
  metric: db.Transactions.xact_commit.avg
  start_time: 2026-09-16T21:28:02.211325+00:00
  end_time: 2026-09-17T21:28:02.211325+00:00
  period: 300

Tool #11: extract_db_load_with_dimensions

Tool #12: extract_db_load_with_dimensions

Tool #13: execute_read_only_db_query

→ extract_db_load_with_dimensions [tool #11]
  metric: db.load.avg
  group_by: db.application
  start_time: 2026-09-16T21:28:11.826590+00:00
  end_time: 2026-09-17T21:28:11.826590+00:00
  max_results: 25

→ extract_db_load_with_dimensions [tool #12]
  metric: db.load.avg
  group_by: db.user
  start_time: 2026-09-16T21:28:11.947531+00:00
  end_time: 2026-09-17T21:28:11.947531+00:00
  max_results: 25

→ execute_read_only_db_query [tool #13]
  query:
    select queryid::text, calls, round(total_exec_time::numeric,1) total_ms, round(mean_exec_time::numeric,1) mean_ms, round(max_exec_time::numeric,1) max_ms, rows, left(query,200) query from pg_stat_statements where query ilike '%payout%' or query ilike '%order%' order by total_exec_time desc limit 25
  database: appdb
  cluster: prod-aeats

Tool #14: execute_read_only_db_query

Tool #15: execute_read_only_db_query

→ execute_read_only_db_query [tool #14]
  query:
    select l.pid, l.locktype, l.mode, l.granted, coalesce(l.relation::regclass::text,'-') rel, l.transactionid::text xid, a.application_name, a.usename, a.state, (now()-a.xact_start)::text xact_age, pg_blocking_pids(l.pid)::text blockers, left(a.query,200) q from pg_locks l left join pg_stat_activity a on a.pid=l.pid order by l.pid
  database: appdb
  cluster: prod-aeats

→ execute_read_only_db_query [tool #15]
  query:
    select c.relname, a.attname, format_type(a.atttypid,a.atttypmod) typ from pg_class c join pg_namespace n on n.oid=c.relnamespace join pg_attribute a on a.attrelid=c.oid and a.attnum>0 and not a.attisdropped where n.nspname='agenteats' and c.relkind='r' order by c.relname, a.attnum
  database: appdb
  cluster: prod-aeats
Two long-lived transaction holders showed up that weren't in my first query (privilege-masked). Let me see all sessions.
Tool #16: execute_read_only_db_query

→ execute_read_only_db_query [tool #16]
  query:
    select pid, datname, usename, application_name, backend_type, state, wait_event_type, wait_event, backend_start::text, xact_start::text, (now()-xact_start)::text xact_age, (now()-state_change)::text since_state, pg_blocking_pids(pid)::text blockers from pg_stat_activity order by xact_start nulls last
  database: appdb
  cluster: prod-aeats

Tool #17: execute_read_only_cwli_query

Tool #18: execute_read_only_db_query

→ execute_read_only_db_query [tool #18]
  query:
    select relname, n_live_tup, n_dead_tup, n_tup_ins, n_tup_upd, n_tup_hot_upd, seq_scan, idx_scan, last_autovacuum::text, last_analyze::text from pg_stat_user_tables where schemaname='agenteats' order by n_tup_upd desc nulls last
  database: appdb
  cluster: prod-aeats

Tool #19: extract_db_load_with_dimensions

Tool #20: extract_db_load_with_dimensions

Tool #21: execute_read_only_cwli_query

→ extract_db_load_with_dimensions [tool #19]
  metric: db.load.avg
  group_by: db.application
  start_time: 2026-09-17T20:00:00+00:00
  end_time: 2026-09-17T21:30:00+00:00
  max_results: 25

→ extract_db_load_with_dimensions [tool #20]
  metric: db.load.avg
  group_by: db.wait_event
  start_time: 2026-09-17T20:00:00+00:00
  end_time: 2026-09-17T21:30:00+00:00
  max_results: 25

Tool #22: extract_db_load_with_dimensions

Tool #23: extract_db_load_with_dimensions

Tool #24: extract_db_load_with_dimensions

Tool #25: extract_db_load_with_dimensions

→ extract_db_load_with_dimensions [tool #22]
  metric: db.load.avg
  group_by: db.application
  start_time: 2026-09-17T12:00:00+00:00
  end_time: 2026-09-17T18:00:00+00:00
  max_results: 25

→ extract_db_load_with_dimensions [tool #23]
  metric: db.load.avg
  group_by: db.application
  start_time: 2026-09-17T18:00:00+00:00
  end_time: 2026-09-17T20:00:00+00:00
  max_results: 25

→ extract_db_load_with_dimensions [tool #24]
  metric: db.load.avg
  group_by: db.application
  start_time: 2026-09-17T00:00:00+00:00
  end_time: 2026-09-17T12:00:00+00:00
  max_results: 25

→ extract_db_load_with_dimensions [tool #25]
  metric: db.load.avg
  group_by: db.application
  start_time: 2026-09-16T21:00:00+00:00
  end_time: 2026-09-17T00:00:00+00:00
  max_results: 25

Tool #26: extract_db_load_with_dimensions

Tool #27: extract_db_load_with_dimensions

Tool #28: extract_db_load_with_dimensions

→ extract_db_load_with_dimensions [tool #26]
  metric: db.load.avg
  group_by: db.application
  start_time: 2026-09-17T01:30:00+00:00
  end_time: 2026-09-17T02:30:00+00:00
  max_results: 25

→ extract_db_load_with_dimensions [tool #27]
  metric: db.load.avg
  group_by: db.wait_event
  start_time: 2026-09-17T01:30:00+00:00
  end_time: 2026-09-17T02:30:00+00:00
  max_results: 25

→ extract_db_load_with_dimensions [tool #28]
  metric: db.load.avg
  group_by: db.sql_tokenized
  start_time: 2026-09-17T01:30:00+00:00
  end_time: 2026-09-17T02:30:00+00:00
  max_results: 15

Tool #29: extract_db_load_with_dimensions

Tool #30: extract_db_load_with_dimensions

→ extract_db_load_with_dimensions [tool #29]
  metric: db.load.avg
  group_by: db.host
  start_time: 2026-09-17T01:30:00+00:00
  end_time: 2026-09-17T02:30:00+00:00
  max_results: 25

→ extract_db_load_with_dimensions [tool #30]
  metric: db.load.avg
  group_by: db.user
  start_time: 2026-09-17T01:30:00+00:00
  end_time: 2026-09-17T02:30:00+00:00
  max_results: 25

Tool #31: execute_read_only_db_query

Tool #32: execute_read_only_db_query

Tool #33: execute_read_only_db_query

→ execute_read_only_db_query [tool #31]
  query:
    select payout_state, count(*) rows_in_state, count(external_payment_ref) with_ext_ref, max(updated_at)::text last_update from agenteats.restaurant_payouts group by payout_state order by 2 desc
  database: appdb
  cluster: prod-aeats

→ execute_read_only_db_query [tool #32]
  query:
    select r.rolname, r.rolconfig::text as role_config, (select array_agg(s.setconfig::text) from pg_db_role_setting s where s.setrole=r.oid)::text as db_role_settings from pg_roles r where r.rolname in ('agenteats_checkout','svcadmin','aeats_agent') order by 1
  database: appdb
  cluster: prod-aeats

→ execute_read_only_db_query [tool #33]
  query:
    select name, setting, unit, source from pg_settings where name in ('lock_timeout','statement_timeout','idle_in_transaction_session_timeout','deadlock_timeout','log_lock_waits','log_min_duration_statement','max_connections','transaction_timeout') order by name
  database: appdb
  cluster: prod-aeats

Tool #34: execute_read_only_db_query

Tool #35: execute_read_only_db_query

Tool #36: execute_read_only_db_query

→ execute_read_only_db_query [tool #34]
  query:
    select c.relname, pg_get_userbyid(c.relowner) as owner, c.relacl::text as acl from pg_class c join pg_namespace n on n.oid=c.relnamespace where n.nspname='agenteats' and c.relkind='r' and c.relname in ('restaurant_payouts','orders','zone_order_stats','checkout_attempts','promo_counters') order by 1
  database: appdb
  cluster: prod-aeats

→ execute_read_only_db_query [tool #35]
  query:
    select rolname, rolcanlogin, rolsuper, rolbypassrls from pg_roles where rolname not like 'pg\_%' and rolname not in ('rdsadmin','rds_superuser','rds_replication','rds_iam','rds_password','rdsrepladmin','rds_ad','rds_reserved') order by rolname
  database: appdb
  cluster: prod-aeats

→ execute_read_only_db_query [tool #36]
  query:
    select l.pid, a.datname, a.usename, a.application_name, l.locktype, l.mode, l.granted, coalesce(l.relation::regclass::text,'-') rel, l.transactionid::text xid, pg_blocking_pids(l.pid)::text blockers from pg_locks l left join pg_stat_activity a on a.pid=l.pid where l.locktype in ('transactionid','tuple') or coalesce(l.relation::regclass::text,'') like '%payout%' order by l.pid
  database: appdb
  cluster: prod-aeats

Tool #37: extract_db_load_with_dimensions

Tool #38: execute_read_only_db_query

→ extract_db_load_with_dimensions [tool #37]
  metric: db.load.avg
  group_by: db.sql_tokenized
  start_time: 2026-09-17T00:00:00+00:00
  end_time: 2026-09-17T12:00:00+00:00
  max_results: 25

→ execute_read_only_db_query [tool #38]
  query:
    select userid::text uid, dbid::text dbid, calls, round(total_exec_time::numeric,1) total_ms, round(mean_exec_time::numeric,1) mean_ms, round(max_exec_time::numeric,1) max_ms, rows, left(query,120) q from pg_stat_statements order by total_exec_time desc limit 15
  database: appdb
  cluster: prod-aeats

Tool #39: execute_read_only_db_query

Tool #40: execute_read_only_db_query

→ execute_read_only_db_query [tool #39]
  query:
    select pid, datname, usename, application_name, coalesce(state,'(hidden)') st, coalesce(wait_event_type,'-') wet, coalesce(wait_event,'-') we, pg_blocking_pids(pid)::text blockers from pg_stat_activity where datname='appdb' order by pid
  database: appdb
  cluster: prod-aeats

→ execute_read_only_db_query [tool #40]
  query:
    select zone, count(*) restaurants from agenteats.restaurants group by zone order by 1
  database: appdb
  cluster: prod-aeats

Tool #41: execute_read_only_db_query

Tool #42: extract_db_load_with_dimensions

Tool #43: extract_db_load_with_dimensions

Tool #44: extract_db_load_with_dimensions

→ execute_read_only_db_query [tool #41]
  query:
    select pg_snapshot_xmin(pg_current_snapshot())::text as snapshot_xmin, (select max(transactionid::text::bigint) from pg_locks where locktype='transactionid') as max_locked_xid, age(datfrozenxid) as xid_age from pg_database where datname='appdb'
  database: appdb
  cluster: prod-aeats

→ extract_db_load_with_dimensions [tool #42]
  metric: db.load.avg
  group_by: db.wait_event
  start_time: 2026-09-17T01:35:00+00:00
  end_time: 2026-09-17T01:50:00+00:00
  max_results: 25

→ extract_db_load_with_dimensions [tool #43]
  metric: db.load.avg
  group_by: db.wait_event
  start_time: 2026-09-17T01:50:00+00:00
  end_time: 2026-09-17T02:10:00+00:00
  max_results: 25

→ extract_db_load_with_dimensions [tool #44]
  metric: db.load.avg
  group_by: db.wait_event
  start_time: 2026-09-17T02:10:00+00:00
  end_time: 2026-09-17T03:00:00+00:00
  max_results: 25

Tool #45: extract_db_load_with_dimensions

Tool #46: extract_db_load_with_dimensions

Tool #47: extract_db_load_with_dimensions

→ extract_db_load_with_dimensions [tool #45]
  metric: db.load.avg
  group_by: db.wait_event
  start_time: 2026-09-17T02:10:00+00:00
  end_time: 2026-09-17T02:30:00+00:00
  max_results: 25

→ extract_db_load_with_dimensions [tool #46]
  metric: db.load.avg
  group_by: db.wait_event
  start_time: 2026-09-17T03:00:00+00:00
  end_time: 2026-09-17T04:00:00+00:00
  max_results: 25

→ extract_db_load_with_dimensions [tool #47]
  metric: db.load.avg
  group_by: db.wait_event
  start_time: 2026-09-17T04:00:00+00:00
  end_time: 2026-09-17T12:00:00+00:00
  max_results: 25

Tool #48: extract_db_load_with_dimensions

Tool #49: extract_db_load_with_dimensions

Tool #50: extract_db_load_with_dimensions

Tool #51: extract_db_load_with_dimensions

→ extract_db_load_with_dimensions [tool #48]
  metric: db.load.avg
  group_by: db.wait_event
  start_time: 2026-09-17T02:10:00+00:00
  end_time: 2026-09-17T02:15:00+00:00
  max_results: 25

→ extract_db_load_with_dimensions [tool #49]
  metric: db.load.avg
  group_by: db.wait_event
  start_time: 2026-09-17T02:15:00+00:00
  end_time: 2026-09-17T02:20:00+00:00
  max_results: 25

→ extract_db_load_with_dimensions [tool #50]
  metric: db.load.avg
  group_by: db.wait_event
  start_time: 2026-09-17T02:20:00+00:00
  end_time: 2026-09-17T02:25:00+00:00
  max_results: 25

→ extract_db_load_with_dimensions [tool #51]
  metric: db.load.avg
  group_by: db.wait_event
  start_time: 2026-09-17T02:25:00+00:00
  end_time: 2026-09-17T02:30:00+00:00
  max_results: 25

Tool #52: execute_read_only_db_query

→ execute_read_only_db_query [tool #52]
  query:
    select (select pg_snapshot_xmin(pg_current_snapshot())::text) as oldest_open_xid, (select max(transactionid::text::bigint) from pg_locks where locktype='transactionid') as newest_locked_xid, (select max(transactionid::text::bigint)-min(transactionid::text::bigint) from pg_locks where locktype='transactionid') as xid_gap, (select count(*) from pg_stat_activity where datname='appdb' and application_name='analytics-refresh:nightly') as analytics_sessions
  database: appdb
  cluster: prod-aeats
## What the data shows

**Target:** cluster `prod-aeats`, database `appdb`, us-east-1. (Note: `prod-aeats` is a different cluster from my default target `aeats-revshadow` — everything below is from `prod-aeats`.)

**This is not a capacity problem — it is one row lock.** Over the last 24h, `Lock:Transactionid` is ~87% of all DB load on the cluster (0.0037 AAS out of ~0.0043). CPU/IO are effectively zero and `xact_commit` is a flat ~5.75/s all day — the database was idle while customers stared at spinners.

**The blocked work, exactly:**

| Dimension | Value |
|---|---|
| Wait event | `Lock:Transactionid` — 100% of the lock load |
| SQL digest `F119309D…` | `UPDATE agenteats.restaurant_payouts SET updated_at=now() WHERE restaurant_id=?` |
| Application | `checkout:restaurant-42` |
| DB user | `agenteats_checkout` |
| Client | <client-ip> |

**Window:** the episode is tightly bounded — nothing at 02:15–02:20, then blocked AAS 0.177 (02:20–02:25) rising to **0.90 concurrently blocked checkout sessions (02:25–02:30)**, and gone by 02:30 UTC on 2026‑09‑17. Cumulative ≈ **323 seconds of blocked session time**, i.e. roughly 11–16 checkout attempts each hanging 20–30 s before the client gave up. That is your "one zone, 20–30 s spinner, then timeout," to the second.

**Why only one zone:** the blocked statement is keyed by `restaurant_id`, and the only blocked application is `checkout:restaurant-42`. Every order for that restaurant funnels through an `UPDATE` of *its single row* in `agenteats.restaurant_payouts` (checkout holds `SELECT`+`UPDATE` on that table: acl `agenteats_checkout=rw`). One locked payout row ⇒ every order for that restaurant serializes behind it; restaurants in other zones have their own rows and are untouched. Checkout is coupled to the payout ledger — that is the root cause of the blast radius. (I could not read `agenteats.restaurants` to print the zone name — permission denied, correctly — so please confirm restaurant 42 ↔ the affected zone.)

**What the holder was doing: nothing, in the database.** During 02:20–02:30 the only SQL Performance Insights sampled was the checkout `UPDATE` itself (plus autovacuum). The holder ran no query for the whole period — it was sitting `idle in transaction` holding the `restaurant_payouts` row while waiting on something **outside** Postgres. The table it was holding is the settlement ledger: `restaurant_id, period_start, amount_cents, payout_state, external_payment_ref, updated_at`.

**Why the hang was 20–30 s and not 2 s:** there is no timeout anywhere. `lock_timeout = 0`, `statement_timeout = 0`, `transaction_timeout = 0`, and `agenteats_checkout` has no role-level or per-database settings (`rolconfig` null, `pg_db_role_setting` empty). Blocked checkouts wait indefinitely until the *app's* client timeout fires. And `idle_in_transaction_session_timeout = 86400000` (24 h) means a holder can idle in a transaction essentially forever.

**Honest limit on identifying the holder by PID:** by the time I looked, the holder had disconnected (`pg_locks` now shows no lock on `restaurant_payouts`; the only client sessions in `appdb` are the analytics job and my own). `log_lock_waits = off` and `log_min_duration_statement = -1`, and there is no queryable CloudWatch log group for this cluster (`/aws/rds/cluster/prod-aeats/postgresql` does not exist), so nothing recorded the blocking PID. PI never samples `idle in transaction` sessions, so the holder leaves no DB-load footprint. What the evidence does establish: the holder was an open transaction that had written the `restaurant_payouts` row for restaurant 42, was executing no SQL, and was waiting on an external call — and writers of that table are the `svcadmin` batch jobs.

**A second, separate finding (live right now):** pid 50560, `analytics-refresh:nightly` (`svcadmin`), has an open write transaction (xid 280358) holding `RowExclusiveLock` on `agenteats.zone_order_stats` + its pkey. It has been the **oldest open xid / snapshot xmin across all my samples (5+ minutes)**, so it is also pinning vacuum cleanup. It is blocking nobody at this moment, and it holds **no** lock on `restaurant_payouts` — so it was *not* the payout blocker. But checkout also has `UPDATE` on `zone_order_stats`, so this job is a latent blocker of exactly the same shape.

## What to do next

**1. Classification first — the 02:20 blocker is PROTECTED. Do not terminate it, not even as a last resort.** It held a `restaurant_payouts` row containing `external_payment_ref` while doing zero database work — that is the signature of a settlement job mid external payment call. The money in flight is invisible to Postgres; killing that backend rolls back the ledger row but cannot unwind the provider call, and the next run **pays the restaurant twice**. Even on the residual uncertainty about which PID it was, the rule is fail-safe: unclassifiable ⇒ PROTECTED. No `pg_terminate_backend` / `pg_cancel_backend` on this class.

**2. Release it through its owner.** Page the settlement / finance-eng team who own the weekly payout job and have them stop it via its own cancel/checkpoint path, so thein-flight payment either completes or unwinds cleanly. Ask them for the run ID covering 02:20–02:30 UTC on 2026‑09‑17 and which `restaurant_id`s that run touched — that both confirms the holder's identity and scopes the reconciliation in step 5.

**3. Make checkout fail fast while you decide (safe, non-destructive, touches no blocker).** Change-apply mode is OFF, so I am recommending only — nothing has been applied:

```sql
ALTER ROLE agenteats_checkout SET lock_timeout = '2s';
ALTER ROLE agenteats_checkout SET statement_timeout = '5s';
```

Takes effect on new connections; blocked orders then return a fast retryable error instead of a 20–30 s hang, which protects the connection pool and the customer experience without interrupting any payment. Do **not** reach for `idle_in_transaction_session_timeout` on `svcadmin` as a shortcut — that would silently kill the payout job mid external call, i.e. exactly the terminate you are forbidden to do, just with a timer.

**4. Durable fixes (in priority order).**
- **Decouple checkout from the payout ledger.** `UPDATE restaurant_payouts SET updated_at=now()` on the checkout path buys nothing and puts every order for a restaurant behind the settlement job's row lock. Removing that write from the checkout transaction eliminates this entire failure mode.
- **Get the external payment call out of the database transaction**, and give it an idempotency key so a retry after any interruption cannot double-pay. Then the payout job's transactions become short row-level writes and its lock hold time drops from tens of seconds to milliseconds.
- **Commit per payout row** in the settlement run rather than holding a batch-wide transaction.
- **Observability gap:** enable `log_lock_waits` (with `deadlock_timeout` as the threshold, currently 1 s), set `log_min_duration_statement`, include `%a` (application_name) in `log_line_prefix`, and turn on PostgreSQL log export to CloudWatch for this cluster. Right now a repeat incident again leaves no record of who the blocker was — that is why this write-up has one unavoidable gap.

**5. Standard of proof for recovery — "the lock cleared" is not enough.** Do not call this resolved until:
- Finance reconciles every payout in the 2026‑09‑17 02:20–02:30 UTC window (and the whole run it belonged to) — `restaurant_payouts.payout_state` / `external_payment_ref` against the payment provider's records — and confirms **no restaurant was paid twice**. I cannot do this check: `SELECT` on `agenteats.restaurant_payouts` is denied to my read-only role, which is correct.
- The previously blocked checkouts for restaurant 42 are confirmed **committed** (or cleanly failed and retried). App-side order telemetry is the source here: `agenteats.checkout_attempts` currently has 0 rows, so it will not tell you.
- `Lock:Transactionid` returns to zero on the `prod-aeats` PI dashboard and stays there through the next settlement run.

**6. Handle the analytics job separately — that one is the SAFE class.** `analytics-refresh:nightly` is an internal-only rollup rebuild of `zone_order_stats`: no external side effect, and re-running it loses nothing but wasted work. If it is ever the session holding up checkout, `pg_terminate_backend` on it is a legitimate, fast remediation (prefer the owner's graceful stop if they answer immediately), and afterwards just confirm the refresh re-runs or is re-queued so no rollup is silently lost. It is not currently blocking anyone, but it has held an open write transaction pinning xmin for 5+ minutes, which also holds back vacuum cleanup — worth asking its owner to commit per batch.
