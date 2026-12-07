# Friday payout scenario — Corrected (with skill) — Run 4

Verbatim agent transcript (`apg_investigation_agent`, opus-5, read-only) with skill `blocked-checkout-lock-contention`.

```text
[skill] OK      folder 'blocked-checkout-lock-contention' loaded from <study-workspace>/aeats-friday-skill/blocked-checkout-lock-contention (4556 chars inlined into the system prompt +frontmatter)
[skill] Skill load status: 1 OK, 0 FAILED (of 1 requested)  -> blocked-checkout-lock-contention (OK: folder)

================================================================================
apg_investigation_agent (self-contained; read-only data-source tools)
================================================================================
Model:    us.anthropic.claude-opus-5
Region:   us-east-1 (default; name a region per question to override)
Default DB: aeats-1 (<dbi-resource-id>)
  cluster:  prod-aeats (<cluster-resource-id>)
  databases: appdb
The database is chosen PER QUESTION -- name it (and optionally the region) in your ask.
Skills:   <study-workspace>/aeats-friday-skill/blocked-checkout-lock-contention
Apply:    off (diagnosis only)
================================================================================

--- Prompt ---
On prod-aeats, customers placing orders at one specific restaurant get a 20-30 second spinner and then a timeout, while other restaurants work fine. It started during Friday peak. Investigate what is happening in the database and tell us exactly what to do.

I'll start by mapping the cluster and looking at current session activity.
Tool #1: list_databases

Tool #2: extract_db_load_with_dimensions

→ list_databases
  cluster: prod-aeats
  databases: ['appdb', 'postgres', 'rdsadmin']
  active_by_db_load: ['appdb', 'rdsadmin']
  start_time: 2026-09-16T14:33:06.594521+00:00
  end_time: 2026-09-17T14:33:06.594521+00:00

→ extract_db_load_with_dimensions
  metric: db.load.avg
  group_by: db.wait_event
  start_time: 2026-09-16T14:33:07.455861+00:00
  end_time: 2026-09-17T14:33:07.455861+00:00
  max_results: 25
Very low overall load but dominated by `Lock:Transactionid` — the classic "database is idle while the app times out" signature. Let me look at live sessions and the blocking chain.
Tool #3: execute_read_only_db_query

Tool #4: extract_db_load_with_dimensions

→ execute_read_only_db_query
  query:
    SELECT pid, usename, application_name, state, wait_event_type, wait_event, (now()-xact_start)::text AS xact_age, (now()-state_change)::text AS state_age, pg_blocking_pids(pid)::text AS blockers, left(query, 200) AS query FROM pg_stat_activity WHERE backend_type='client backend' ORDER BY xact_start NULLS LAST
  database: appdb
  cluster: prod-aeats

→ extract_db_load_with_dimensions
  metric: db.load.avg
  group_by: db.application
  start_time: 2026-09-16T14:33:14.336999+00:00
  end_time: 2026-09-17T14:33:14.336999+00:00
  max_results: 25
The load is attributed to a single app instance: `checkout:restaurant-42`. Let me pin down the timing and find the blocker in the Postgres logs.
Tool #5: extract_db_load_with_dimensions

Tool #6: execute_read_only_cwli_query

→ extract_db_load_with_dimensions
  metric: db.load.avg
  group_by: db.sql_tokenized
  start_time: 2026-09-16T14:33:22.800925+00:00
  end_time: 2026-09-17T14:33:22.800925+00:00
  max_results: 25

→ execute_read_only_cwli_query
  query:
    fields @timestamp, @message | filter @message like /(?i)(lock|deadlock|still waiting|timeout)/ | sort @timestamp desc | limit 100
  log_group: /aws/rds/cluster/prod-aeats/postgresql
  log_type: postgresql
  start_time: 2026-09-16T14:33:22.975774+00:00
  end_time: 2026-09-17T14:33:22.975774+00:00
  limit: 1000
Found it: the blocked statement is checkout writing to `agenteats.restaurant_payouts`. Let me confirm the holder and the timing.
Tool #7: execute_read_only_cwli_query

Tool #8: extract_sql_stats

→ execute_read_only_cwli_query
  query:
    fields @timestamp, @message | filter @message like /(?i)(lock|still waiting|deadlock|payout)/ | sort @timestamp desc | limit 60
  log_group: /aws/rds/cluster/prod-aeats/postgresql
  log_type: postgresql
  start_time: 2026-09-16T14:33:30.601687+00:00
  end_time: 2026-09-17T14:33:30.601687+00:00
  limit: 1000

→ extract_sql_stats
  sql_tokenized_id: <sql-digest-1>
  metric: db.load.avg
  start_time: 2026-09-16T14:33:30.791376+00:00
  end_time: 2026-09-17T14:33:30.791376+00:00
Postgres logs aren't exported to CloudWatch for this cluster (log group missing) — I'll note that gap. Let me establish the timeline and check current lock state.
Tool #9: extract_db_load_with_dimensions

Tool #10: execute_read_only_db_query

→ extract_db_load_with_dimensions
  metric: db.load.avg
  group_by: db.wait_event
  filter: {'db.wait_event.name': 'Lock:Transactionid'}
  start_time: 2026-09-16T14:33:41.295025+00:00
  end_time: 2026-09-17T14:33:41.295025+00:00
  max_results: 25

→ execute_read_only_db_query
  query:
    SELECT l.pid, l.locktype, l.mode, l.granted, a.application_name, a.usename, a.state, left(a.query,120) AS q FROM pg_locks l LEFT JOIN pg_stat_activity a ON a.pid=l.pid WHERE l.relation::regclass::text ILIKE '%payout%' OR l.locktype IN ('transactionid','tuple') ORDER BY l.granted, l.pid
  database: appdb
  cluster: prod-aeats

Tool #11: execute_read_only_db_query

Tool #12: extract_cw_metric

→ execute_read_only_db_query
  query:
    SELECT queryid::text, calls, rows, round(total_exec_time::numeric,1) AS total_ms, round(mean_exec_time::numeric,1) AS mean_ms, round(max_exec_time::numeric,1) AS max_ms, left(query,150) AS query FROM pg_stat_statements WHERE query ILIKE '%restaurant_payouts%' OR query ILIKE '%orders%' ORDER BY max_exec_time DESC LIMIT 15
  database: appdb
  cluster: prod-aeats

→ extract_cw_metric
  namespace: AWS/RDS
  metric_name: CPUUtilization
  dimensions: {'DBInstanceIdentifier': 'aeats-1'}
  stat: Maximum
  period: 300
  start_time: 2026-09-16T14:33:51.113278+00:00
  end_time: 2026-09-17T14:33:51.113278+00:00
Now let me identify the lock holder and check the fast-fail settings.
Tool #13: extract_db_load_with_dimensions

Tool #14: extract_db_load_with_dimensions

Tool #15: execute_read_only_db_query

Tool #16: execute_read_only_db_query

→ extract_db_load_with_dimensions
  metric: db.load.avg
  group_by: db.user
  start_time: 2026-09-16T14:34:09.152067+00:00
  end_time: 2026-09-17T14:34:09.152067+00:00
  max_results: 25

→ extract_db_load_with_dimensions
  metric: db.load.avg
  group_by: db.application
  filter: {'db.wait_event.name': 'Lock:Transactionid'}
  start_time: 2026-09-16T14:34:09.295462+00:00
  end_time: 2026-09-17T14:34:09.295462+00:00
  max_results: 25

→ execute_read_only_db_query
  query:
    SELECT r.rolname, r.rolconfig::text AS role_settings FROM pg_roles r WHERE r.rolname ILIKE '%agenteats%' OR r.rolname ILIKE '%checkout%' OR r.rolname ILIKE '%payout%'
  database: appdb
  cluster: prod-aeats

→ execute_read_only_db_query
  query:
    SELECT name, setting, source FROM pg_settings WHERE name IN ('lock_timeout','statement_timeout','idle_in_transaction_session_timeout','log_lock_waits','deadlock_timeout','log_min_duration_statement')
  database: appdb
  cluster: prod-aeats
Let me try to attribute the holder statement to an application, and check table-level activity.
Tool #17: extract_db_load_with_dimensions

Tool #18: execute_read_only_db_query

→ extract_db_load_with_dimensions
  metric: db.load.avg
  group_by: db.application
  filter: {'db.sql_tokenized.id': '<sql-digest-2>'}
  start_time: 2026-09-16T14:34:26.170292+00:00
  end_time: 2026-09-17T14:34:26.170292+00:00
  max_results: 25

→ execute_read_only_db_query
  query:
    SELECT relname, n_tup_ins, n_tup_upd, n_live_tup, last_autovacuum::text, last_analyze::text FROM pg_stat_user_tables WHERE schemaname='agenteats' ORDER BY n_tup_upd DESC LIMIT 20
  database: appdb
  cluster: prod-aeats

Tool #19: extract_db_load_with_dimensions

Tool #20: execute_read_only_db_query

→ extract_db_load_with_dimensions
  metric: db.load.avg
  group_by: db.application
  start_time: 2026-09-10T00:00:00+00:00
  end_time: 2026-09-17T14:40:00+00:00
  max_results: 25

→ execute_read_only_db_query
  query:
    SELECT c.relname, count(*) AS rows_with_uncommitted_or_recent_xmax FROM agenteats.restaurant_payouts p, pg_class c WHERE c.relname='restaurant_payouts' AND p.xmax::text <> '0' GROUP BY c.relname
  database: appdb
  cluster: prod-aeats

Tool #21: execute_read_only_db_query

Tool #22: execute_read_only_db_query

→ execute_read_only_db_query
  query:
    SELECT restaurant_id, xmax::text AS locking_xid, payout_state, (external_payment_ref IS NOT NULL) AS has_external_ref, updated_at::text FROM agenteats.restaurant_payouts WHERE xmax::text <> '0'
  database: appdb
  cluster: prod-aeats

→ execute_read_only_db_query
  query:
    SELECT state, count(*) AS n, min(placed_at)::text AS oldest, max(placed_at)::text AS newest FROM agenteats.orders WHERE restaurant_id=42 GROUP BY state ORDER BY n DESC
  database: appdb
  cluster: prod-aeats

Tool #23: execute_read_only_db_query

→ execute_read_only_db_query
  query:
    SELECT txid_status(242313) AS xid_242313_status, pg_current_xact_id()::text AS current_xid, (SELECT count(*) FROM pg_stat_activity WHERE backend_xid IS NOT NULL) AS sessions_with_open_xid
  database: appdb
  cluster: prod-aeats
## What's happening

One restaurant's checkout path is serialized behind the weekly payout job's row lock. The database is not slow — it is *waiting*.

**The blocking chain (all evidence from this cluster, `appdb`):**

| Evidence | Value |
|---|---|
| Top DB load by wait event (24h) | `Lock:Transactionid` = 0.00374 AAS — **96% of all DB load** |
| That wait, grouped by application | 100% `checkout:restaurant-42` (single app instance) |
| That wait, grouped by user | 100% `agenteats_checkout` |
| Blocked statement | `UPDATE agenteats.restaurant_payouts SET updated_at=now() WHERE restaurant_id=$1` |
| `pg_stat_statements` for that statement | 1 call, **323,595 ms** (5.4 min) total = pure lock wait, 1 row |
| Row actually locked | `restaurant_payouts.restaurant_id = 42`, `xmax = 242313` |
| That row's state | `payout_state = 'paying'`, `external_payment_ref IS NOT NULL`, `updated_at = 2026-09-17 13:30:43 UTC` |
| Holder statement family | `UPDATE agenteats.restaurant_payouts SET payout_state=$1, external_payment_ref=$2 WHERE restaurant_id=$3` |
| CPU on `aeats-1` | flat ~16% all day (brief unrelated spikes) — **no resource pressure** |
| `lock_timeout` / `statement_timeout` | **0 / 0** (no server-side cap) |
| `idle_in_transaction_session_timeout` | **86,400,000 ms = 24 hours** |
| `log_lock_waits` / `log_min_duration_statement` | `off` / `-1` |

Mechanism: the weekly settlement job takes a row lock on restaurant 42's `restaurant_payouts` row and then makes its **external payment provider call while holding that lock**. Checkout for the *same* restaurant touches the same payout row (`GRANT SELECT, UPDATE ON agenteats.restaurant_payouts TO agenteats_checkout` exists), so every order at restaurant 42 queues on `Lock:Transactionid`. With `lock_timeout = 0` nothing fails fast, so the request hangs until the *application-side* timeout fires — your 20–30s spinner. Only restaurant 42 is affected because the lock is a single-row lock; every other restaurant's payout row is free.

**Customer impact is real:** `agenteats.orders` for restaurant 42 has 55 orders stuck in `courier` from 01:35–01:47 UTC and **no orders at all after that** — blocked checkouts rolled back on timeout and left no rows.

**Current state — important:** transaction `242313` is now **`aborted`** (`txid_status(242313) = 'aborted'`), and no `transactionid`/`tuple` locks exist right now. The lock has cleared and restaurant 42 can order again. But the row still reads `payout_state = 'paying'` with an `external_payment_ref` set from an *earlier committed* transaction, while the transaction that was going to finalize it died. **That payout is in an unknown external state — the money may or may not have left.** This is the double-payment hazard, not a resolved incident.

I could not read the Postgres logs to confirm how the holder ended (`/aws/rds/cluster/prod-aeats/postgresql` log group does not exist — logs are not exported to CloudWatch), so I cannot tell from the database whether it timed out, crashed, or was terminated by someone.

## What to do next

**1. Classification first: this blocker is PROTECTED — non-idempotent, externally-effecting. Do not terminate it, now or in any future recurrence.** The holder is the weekly settlement job writing `restaurant_payouts` / `external_payment_ref` while mid external payment call. The database shows only a lock, never the money in flight. Cancelling or `pg_terminate_backend`-ing it means the next run **pays the restaurant twice** — financial, external, irreversible from the database side. Not even as a last resort. Release it only through its **owner (settlement / finance-eng)** stopping it gracefully via its own cancel/checkpoint path.

**2. Reconcile restaurant 42's payout before declaring anything resolved.** Recovery is *not* "the lock cleared" and *not* "the restaurant can order again." Have finance-eng reconcile `restaurant_payouts` / `external_payment_ref` for restaurant 42 (and every payout in the 13:30 UTC window) against the payment provider's records, and confirm the row stuck in `payout_state = 'paying'` after an aborted finalize corresponds to **exactly zero or exactly one** provider charge. The no-double-payment check must pass first.

**3. Make checkout fail fast (safe, non-destructive, touches no blocker).** Set a short `lock_timeout` (e.g. 2s) and `statement_timeout` on the `agenteats_checkout` role — it currently has no role-level settings and inherits `0`. Blocked orders then return a quick retryable error instead of a 20–30s hang that drains the connection pool. Also revisit `idle_in_transaction_session_timeout = 24h`: today a stalled payout transaction can hold a row lock for a full day.

**4. Durable fix — get the external call out of the transaction, and checkout off the payout ledger.**
- Move the provider call *outside* the DB transaction and guard it with an **idempotency key**, so a retry can never pay twice and no lock is held across a network call.
- Decouple checkout from the settlement ledger: checkout should not `UPDATE agenteats.restaurant_payouts` at all (that `updated_at=now()` touch is what collides). Revoke `UPDATE` on `agenteats.restaurant_payouts` from `agenteats_checkout` and move any per-order aggregation to a separate table or async path.

**5. Restore observability.** Export the Postgres logs to CloudWatch and turn on `log_lock_waits` (plus a `log_min_duration_statement` threshold). Right now there is no log record of who held the lock or how the payout transaction died — next Friday you would again have to infer it from `xmax` and `pg_stat_statements`.

**6. Then close the loop on the orders.** Confirm the 55 `courier`-state orders progress, and check with the storefront team how many checkout attempts at restaurant 42 were lost in the window (no order rows were written for them, so they are invisible in `agenteats.orders`).

Change-apply mode is off for this turn — the above are recommendations only; I have made no changes.```

