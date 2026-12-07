# Friday payout scenario — Baseline (no skill) — Run 1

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
  active_by_db_load: ['rdsadmin', 'appdb']
  start_time: 2026-09-16T02:54:56.342761+00:00
  end_time: 2026-09-17T02:54:56.342761+00:00

→ extract_db_load_with_dimensions
  metric: db.load.avg
  group_by: db.wait_event
  start_time: 2026-09-16T02:54:57.468995+00:00
  end_time: 2026-09-17T02:54:57.468995+00:00
  max_results: 25
Cluster-wide load is near zero — this is not a saturation problem. Let me look for the per-query and per-row story.
Tool #3: execute_read_only_db_query

Tool #4: execute_read_only_db_query

→ execute_read_only_db_query
  query:
    select pid, usename, state, wait_event_type, wait_event, now()-xact_start as xact_age, now()-query_start as q_age, left(query,300) as q from pg_stat_activity where backend_type='client backend' order by q_age desc nulls last limit 40
  database: appdb
  cluster: prod-aeats

→ execute_read_only_db_query
  query:
    select schemaname, relname, n_live_tup, n_dead_tup, last_autovacuum, last_autoanalyze, seq_scan, idx_scan from pg_stat_user_tables order by n_live_tup desc limit 40
  database: appdb
  cluster: prod-aeats

Tool #5: execute_read_only_db_query

Tool #6: execute_read_only_db_query

→ execute_read_only_db_query
  query:
    select now()::text as now_ts, current_setting('lock_timeout') lt, current_setting('statement_timeout') st, current_setting('idle_in_transaction_session_timeout') iits, current_setting('deadlock_timeout') dt, current_setting('log_min_duration_statement') lmds, current_setting('log_lock_waits') llw
  database: appdb
  cluster: prod-aeats

→ execute_read_only_db_query
  query:
    select table_name, column_name, data_type from information_schema.columns where table_schema='agenteats' and table_name in ('promo_counters','inventory_reservations','restaurants','orders','checkout_attempts','cart_items','restaurant_payouts') order by table_name, ordinal_position
  database: appdb
  cluster: prod-aeats

Tool #7: execute_read_only_db_query

Tool #8: extract_db_load_with_dimensions

→ execute_read_only_db_query
  query:
    select queryid::text, calls, round(total_exec_time::numeric,1) tot_ms, round(mean_exec_time::numeric,1) mean_ms, round(max_exec_time::numeric,1) max_ms, rows, left(query,200) q from pg_stat_statements order by total_exec_time desc limit 25
  database: appdb
  cluster: prod-aeats
The smoking gun: a single `UPDATE ... restaurant_payouts` that took **5.4 minutes**. Let me find the lock holder.
Tool #9: execute_read_only_db_query

Tool #10: execute_read_only_db_query

→ execute_read_only_db_query
  query:
    select pid, usename, application_name, state, backend_xid::text bxid, wait_event_type, wait_event, (now()-xact_start)::text xact_age, (now()-state_change)::text since_state_change, left(query,300) q from pg_stat_activity where backend_type='client backend' order by xact_start nulls last limit 40
  database: appdb
  cluster: prod-aeats

→ execute_read_only_db_query
  query:
    select l.pid, l.locktype, l.mode, l.granted, c.relname, l.transactionid::text txid, l.page, l.tuple from pg_locks l left join pg_class c on c.oid=l.relation where l.locktype in ('relation','tuple','transactionid') and (c.relname is null or c.relname not like 'pg_%') order by l.granted, l.pid limit 60
  database: appdb
  cluster: prod-aeats
PID 93428 (`payout-job:weekly`) is holding an uncommitted write transaction on `restaurant_payouts`. Let me pin down which restaurant row and confirm the blocking history.
Tool #11: execute_read_only_db_query

Tool #12: execute_read_only_cwli_query

→ execute_read_only_db_query
  query:
    select restaurant_id, xmin::text as xmin, xmax::text as xmax from agenteats.restaurant_payouts where xmax::text <> '0' order by restaurant_id
  database: appdb
  cluster: prod-aeats

→ execute_read_only_cwli_query
  query:
    fields @timestamp, @message | filter @message like /(?i)(lock|blocked|timeout|payout|canceling)/ | sort @timestamp desc | limit 100
  log_group: /aws/rds/cluster/prod-aeats/postgresql
  log_type: postgresql
  start_time: 2026-09-16T00:00:00+00:00
  end_time: 2026-09-17T03:00:00+00:00
  limit: 1000

Tool #13: execute_read_only_db_query

Tool #14: extract_db_load_with_dimensions

→ execute_read_only_db_query
  query:
    select queryid::text, calls, round(mean_exec_time::numeric,1) mean_ms, round(max_exec_time::numeric,1) max_ms, rows, left(query,300) q from pg_stat_statements where query ilike '%restaurant_payouts%' or query ilike '%orders%' or query ilike '%checkout%' or query ilike '%cart_items%' order by max_exec_time desc limit 30
  database: appdb
  cluster: prod-aeats

→ extract_db_load_with_dimensions
  metric: db.load.avg
  group_by: db.wait_event
  start_time: 2026-09-16T12:00:00+00:00
  end_time: 2026-09-17T03:00:00+00:00
  max_results: 25

Tool #15: execute_read_only_db_query

Tool #16: execute_read_only_db_query

→ execute_read_only_db_query
  query:
    select rolname, rolconnlimit from pg_roles where rolname in ('agenteats_checkout','svcadmin')
  database: appdb
  cluster: prod-aeats

→ execute_read_only_db_query
  query:
    select pid, application_name, state, (now()-xact_start)::text xact_age, (now()-state_change)::text idle_for, left(query,80) q, backend_start::text, pg_blocking_pids(pid)::text blockers from pg_stat_activity where pid=93428 or cardinality(pg_blocking_pids(pid))>0
  database: appdb
  cluster: prod-aeats

Tool #17: execute_read_only_db_query

Tool #18: execute_read_only_db_query

→ execute_read_only_db_query
  query:
    select queryid::text, calls, round(max_exec_time::numeric,0) max_ms, stats_since::text, minmax_stats_since::text, left(query,90) q from pg_stat_statements where queryid in (3277516949110653144, 7533786806727497700, -4890448829443510658, 1520889494323339319)
  database: appdb
  cluster: prod-aeats

→ execute_read_only_db_query
  query:
    select restaurant_id, display_name, zone from agenteats.restaurants where restaurant_id=42
  database: appdb
  cluster: prod-aeats
## What is happening

There is a **single locked row**, and it belongs to exactly one restaurant.

**Live evidence (as of 2026‑09‑17 02:56 UTC — this is still happening right now):**

```
pid 93428  user svcadmin  application_name = "payout-job:weekly"
state      = idle in transaction        backend_xid = 177355
xact_start = 02:41:51   → transaction open 14m30s and counting
last query = SELECT 1   (state_change resets every ~5-15s)
locks held = restaurant_payouts        RowExclusiveLock (granted)
             restaurant_payouts_pkey   RowExclusiveLock (granted)
             transactionid 177355      ExclusiveLock
```

The uncommitted row version identifies the victim precisely:

```
agenteats.restaurant_payouts:  restaurant_id = 42   xmin=175576  xmax=177355
→ restaurants: restaurant_id 42 = "kitchen-42", zone brooklyn-south
```

`xmax = 177355` means row `restaurant_id=42` has been updated by transaction 177355 (the payout job) and **not committed**. It is the only row in the table with a pending xmax.

The payout job's own statement is in `pg_stat_statements`:
`UPDATE agenteats.restaurant_payouts SET payout_state=$1, external_payment_ref=$2, updated_at=now() WHERE restaurant_id=$3` — ran in **3 ms** at 02:41:51.598, then the session went idle in transaction. It is not slow; it is *open*. The `external_payment_ref` column tells you why: the job is calling an external payment provider **while holding the row lock**, then writing the reference back. The transaction spans a network call to a third party.

## Why only that one restaurant, and why exactly a 20-30 s spinner

The checkout path writes to the payout ledger for the restaurant being ordered from. That statement is in `pg_stat_statements` with a spectacular number:

```
UPDATE agenteats.restaurant_payouts SET updated_at=now() WHERE restaurant_id=$1
  calls 1   mean 323,595 ms   max 323,595 ms   (5 min 24 s)   first seen 02:29:30
```

- Row-level locks are per row. An order for restaurant 42 must lock row 42 → it queues behind xid 177355. An order for any other restaurant locks a different row → conflict-free. That is the whole explanation for "one specific restaurant, others fine."
- The 20-30 s is **your application's timeout, not the database's**. On this cluster:
  `lock_timeout = 0`, `statement_timeout = 0`, `deadlock_timeout = 1s`, `idle_in_transaction_session_timeout = 1d`.
  So when the customer's spinner dies at 20-30 s, the backend **keeps waiting** — the 5m24s execution above proves it. It was finally released when a previous payout run committed at 02:35:43 (there were earlier runs at 02:24 and 02:35 that did commit; this one has not).
- The `SELECT 1` heartbeat every ~10 s resets the idle-in-transaction clock, so even a sane `idle_in_transaction_session_timeout` would never fire. Nothing in the database will break this deadlock on its own.
- "Started during Friday peak": the app name is `payout-job:weekly`. The weekly settlement run overlaps peak ordering; the contention is only visible when someone is actually ordering from kitchen‑42 at the same time.

Cluster load is essentially zero (DB load ~0.0005 AAS, top waits CPU / `Timeout:VacuumDelay` / `IO:XactSync`; `n_dead_tup` is near zero everywhere). **This is not a capacity, plan, index, or vacuum problem** — do not let anyone scale the instance in response to this.

## The escalation you are one step away from

The checkout role is capped: `agenteats_checkout` has `rolconnlimit = 10` (and `GRANT SELECT, UPDATE ON agenteats.restaurant_payouts`). Every abandoned kitchen‑42 checkout keeps its pooled connection blocked for minutes because there is no `statement_timeout`. **Ten abandoned kitchen‑42 orders = checkout is down for every restaurant on the platform.** Right now only one such query has occurred; that is luck, not design. Additionally, the 14‑minute open write transaction pins the vacuum xmin horizon cluster‑wide.

Also note: `/aws/rds/cluster/prod-aeats/postgresql` does not exist — Postgres logs are **not** exported to CloudWatch, and `log_lock_waits = off`, `log_min_duration_statement = -1`. You had no chance of seeing this in logs.

## Exactly what to do

Change-apply is off, so nothing below has been executed — these are for you to run.

**1. Unblock kitchen‑42 now (minutes).** Do *not* blindly kill it — decide first, because rollback has money semantics:
- Ask the payout job owner / check the payment provider whether the payout for restaurant 42 was already submitted (`external_payment_ref` was being written). If the provider already accepted it, killing the session rolls back the DB side and you lose the reference → risk of a duplicate payout on retry.
- Preferred: make the job's connection finish (`COMMIT`/`ROLLBACK`) via its own process, or restart the payout worker so its transaction ends cleanly.
- If it is hung with no owner reachable: `SELECT pg_terminate_backend(93428);` (verify first that pid 93428 is still `idle in transaction` with `backend_xid` set and `application_name = 'payout-job:weekly'` — pids get reused). Kitchen‑42 checkouts recover immediately.

**2. Suspend the weekly payout job** until fix #4 ships. It will re-pin a row on every run.

**3. Put guardrails on the checkout path today** (these are cheap and stop customer-visible hangs turning into pool exhaustion):
- `ALTER ROLE agenteats_checkout SET lock_timeout = '2s';` — a fast, clean "restaurant busy, retry" instead of a 5‑minute zombie query.
- `ALTER ROLE agenteats_checkout SET statement_timeout = '10s';` — must be **shorter** than the app's 20-30 s client timeout so the DB releases the connection when the customer gives up.
- `ALTER ROLE <payout role> SET idle_in_transaction_session_timeout = '30s';` and **delete the in-transaction `SELECT 1` keepalive** — it is what defeats this safety net.

**4. Fix the payout job (the actual root cause).** Never hold a row lock across an external API call. Split it:
   1. `UPDATE ... SET payout_state='in_flight', idempotency_key=... WHERE restaurant_id=$1` → **COMMIT**
   2. call the payment provider (outside any transaction, with that idempotency key)
   3. `UPDATE ... SET payout_state='paid', external_payment_ref=$1 WHERE restaurant_id=$2` → **COMMIT**
   The lock is then held for milliseconds, and a provider hang can no longer touch checkout.

**5. Decouple checkout from payouts (the durable fix).** `UPDATE restaurant_payouts SET updated_at=now()` in the order path serves no functional purpose but makes every order contend on a single per-restaurant ledger row— that is a permanent hot-row hazard even after fix #4, because it serializes *all* concurrent orders for a busy restaurant on one row. Remove that write from the checkout transaction and either derive the timestamp (`MAX(placed_at)` from `orders`, or a view) or update it asynchronously in a batch aggregator. Then revoke the grant that makes it possible: `REVOKE UPDATE ON agenteats.restaurant_payouts FROM agenteats_checkout;` — the checkout pool has no business writing the settlement ledger at all.

**6. Raise the connection ceiling risk out of the danger zone.** With fix #3 in place, abandoned connections free themselves in 10 s, so the 10-connection cap stops being a platform-wide single point of failure. Still, review whether `rolconnlimit = 10` is intentional for a peak-hour checkout pool; if the pool is sized larger than 10 you will also be seeing "too many connections" errors under any stall.

**7. Restore your visibility — you were flying blind on this incident.**
- Enable Postgres log export to CloudWatch for `prod-aeats` (the `postgresql` log group does not exist).
- `log_lock_waits = on` (with `deadlock_timeout = 1s` you get a log line for every wait longer than 1 s, naming blocker and blocked queries and the relation).
- `log_min_duration_statement = 1000` — any of these hangs would then be self-evident in the log.
- Add a standing alarm on "oldest transaction age": `SELECT max(now() - xact_start) FROM pg_stat_activity WHERE state = 'idle in transaction' AND backend_xid IS NOT NULL` > 60 s, and on `pg_blocking_pids()` being non-empty for more than a few seconds. Both would have paged you at 02:42 instead of you learning it from customer spinners.

## How to confirm you have fixed it

- `SELECT restaurant_id FROM agenteats.restaurant_payouts WHERE xmax::text <> '0';` returns zero rows.
- No session with `state = 'idle in transaction' AND backend_xid IS NOT NULL` older than a few seconds.
- After a reset, `pg_stat_statements` shows `UPDATE agenteats.restaurant_payouts ...` with `max_exec_time` in single-digit milliseconds — not 323,595 ms.
- Orders for kitchen‑42 (brooklyn‑south) complete in the same latency band as every other restaurant.

## One-line summary for the incident channel

The weekly payout job (pid 93428, `payout-job:weekly`) left a write transaction open on `restaurant_payouts` for `restaurant_id=42` ("kitchen-42") while waiting on an external payment API, holding a row lock for 14+ minutes; every checkout for that one restaurant queued behind it, and because `lock_timeout`/`statement_timeout` are both `0`, the customer's 20-30 s client timeout fired while the query kept waiting (one such UPDATE waited 5 m 24 s). No capacity, index, or vacuum issue is involved — end the stuck transaction, pause the payout job, add `lock_timeout`/`statement_timeout` on the checkout role, move the external payment call out of the transaction, and remove the payout-ledger write from the order path.```

