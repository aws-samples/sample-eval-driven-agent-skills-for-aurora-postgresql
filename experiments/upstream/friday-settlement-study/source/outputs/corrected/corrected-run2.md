# Friday payout scenario — Corrected (with skill) — Run 2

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

I'll start by discovering the logical databases on this cluster and looking at current activity and wait events.
Tool #1: list_databases

Tool #2: extract_db_load_with_dimensions

→ list_databases
  cluster: prod-aeats
  databases: ['appdb', 'postgres', 'rdsadmin']
  active_by_db_load: ['appdb', 'rdsadmin']
  start_time: 2026-09-16T14:26:29.707262+00:00
  end_time: 2026-09-17T14:26:29.707262+00:00

→ extract_db_load_with_dimensions
  metric: db.load.avg
  group_by: db.wait_event
  start_time: 2026-09-16T14:27:31.418723+00:00
  end_time: 2026-09-17T14:27:31.418723+00:00
  max_results: 25
The database is nearly idle overall, yet the dominant wait is `Lock:Transactionid` — a lock contention pattern, not a capacity problem. Let me look at live sessions and blocking chains.
Tool #3: execute_read_only_db_query

Tool #4: extract_db_load_with_dimensions

→ execute_read_only_db_query
  query:
    SELECT pid, usename, application_name, state, wait_event_type||':'||coalesce(wait_event,'') AS wait, xact_start::text, query_start::text, (now()-query_start)::text AS query_age, (now()-xact_start)::text AS xact_age, pg_blocking_pids(pid)::text AS blockers, left(query, 300) AS query FROM pg_stat_activity WHERE backend_type='client backend' ORDER BY xact_start NULLS LAST
  database: appdb
  cluster: prod-aeats
A `payout-job:weekly` session has been **idle in transaction for 4+ minutes**. Let me see exactly what it holds and who has been waiting on it.
Tool #5: execute_read_only_db_query

Tool #6: extract_db_load_with_dimensions

→ execute_read_only_db_query
  query:
    SELECT l.pid, a.application_name, l.locktype, l.mode, l.granted, coalesce(c.relname::text,'-') AS rel, l.transactionid::text AS xid, l.page, l.tuple FROM pg_locks l LEFT JOIN pg_class c ON c.oid=l.relation LEFT JOIN pg_stat_activity a ON a.pid=l.pid WHERE l.pid <> pg_backend_pid() AND a.usename='svcadmin' ORDER BY l.pid, l.granted DESC
  database: appdb
  cluster: prod-aeats

→ extract_db_load_with_dimensions
  metric: db.load.avg
  group_by: db.application
  filter: {'db.wait_event.name': 'Lock:Transactionid'}
  start_time: 2026-09-16T14:28:14.454617+00:00
  end_time: 2026-09-17T14:28:14.454617+00:00
  max_results: 25
Confirmed the holder and the victim. Now let me check the Postgres logs for the lock waits and confirm what the checkout statement is actually blocking on.
Tool #7: execute_read_only_cwli_query

Tool #8: extract_db_load_with_dimensions

→ execute_read_only_cwli_query
  query:
    fields @timestamp, @message | filter @message like /still waiting|acquired lock|deadlock|lock_timeout|canceling statement/ | sort @timestamp desc | limit 60
  log_group: /aws/rds/cluster/prod-aeats/postgresql
  log_type: postgresql
  start_time: 2026-09-16T14:28:22.747220+00:00
  end_time: 2026-09-17T14:28:22.747220+00:00
  limit: 1000

→ extract_db_load_with_dimensions
  metric: db.load.avg
  group_by: db.sql_tokenized
  filter: {'db.application': 'checkout:restaurant-42'}
  start_time: 2026-09-16T14:28:22.960673+00:00
  end_time: 2026-09-17T14:28:22.960673+00:00
  max_results: 25
Postgres logs aren't exported to CloudWatch for this cluster. Let me get the blocked SQL from Performance Insights and the schema relationship instead.
Tool #9: extract_db_load_with_dimensions

Tool #10: execute_read_only_db_query

→ extract_db_load_with_dimensions
  metric: db.load.avg
  group_by: db.sql_tokenized
  filter: {'db.application.name': 'checkout:restaurant-42'}
  start_time: 2026-09-16T14:28:29.887170+00:00
  end_time: 2026-09-17T14:28:29.887170+00:00
  max_results: 25

→ execute_read_only_db_query
  query:
    SELECT c.relname::text AS tbl, a.attname::text AS col, format_type(a.atttypid,a.atttypmod) AS typ FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace JOIN pg_attribute a ON a.attrelid=c.oid AND a.attnum>0 AND NOT a.attisdropped WHERE n.nspname='public' AND c.relkind='r' AND c.relname IN ('restaurant_payouts','orders','order_items','restaurants') ORDER BY c.relname, a.attnum
  database: appdb
  cluster: prod-aeats
The checkout path itself updates `agenteats.restaurant_payouts` — that's the coupling. Let me confirm the table structure and the payout job's own statements.
Tool #11: execute_read_only_db_query

Tool #12: extract_sql_stats

→ execute_read_only_db_query
  query:
    SELECT c.relname::text AS tbl, a.attname::text AS col, format_type(a.atttypid,a.atttypmod) AS typ FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace JOIN pg_attribute a ON a.attrelid=c.oid AND a.attnum>0 AND NOT a.attisdropped WHERE n.nspname='agenteats' AND c.relkind='r' ORDER BY c.relname, a.attnum
  database: appdb
  cluster: prod-aeats

→ extract_sql_stats
  sql_tokenized_id: <sql-digest-1>
  metric: db.load.avg
  start_time: 2026-09-16T14:28:39.118757+00:00
  end_time: 2026-09-17T14:28:39.118757+00:00
Let me establish the timeline and confirm the payout job's statements via pg_stat_statements.
Tool #13: extract_pi_metric

Tool #14: execute_read_only_db_query

→ extract_pi_metric
  metric: db.Transactions.xact_commit.avg
  start_time: 2026-09-16T14:28:46.324480+00:00
  end_time: 2026-09-17T14:28:46.324480+00:00
  period: 60

→ execute_read_only_db_query
  query:
    SELECT calls, round(mean_exec_time::numeric,1) AS mean_ms, round(max_exec_time::numeric,1) AS max_ms, round(total_exec_time::numeric,0) AS total_ms, rows, left(query,200) AS query FROM pg_stat_statements WHERE query ILIKE '%restaurant_payouts%' OR query ILIKE '%external_payment_ref%' ORDER BY total_exec_time DESC LIMIT 20
  database: appdb
  cluster: prod-aeats
Let me confirm the in-flight payout state and check whether checkout has any lock timeout protection.
Tool #15: execute_read_only_db_query

Tool #16: execute_read_only_db_query

→ execute_read_only_db_query
  query:
    SELECT p.restaurant_id, p.payout_state, (p.external_payment_ref IS NOT NULL) AS has_ext_ref, p.period_start::text, p.updated_at::text, p.xmax::text AS row_xmax FROM agenteats.restaurant_payouts p WHERE p.xmax::text <> '0'
  database: appdb
  cluster: prod-aeats

→ execute_read_only_db_query
  query:
    SELECT r.rolname::text AS role, coalesce(array_to_string(s.setconfig,' | '),'(none)') AS settings FROM pg_roles r LEFT JOIN pg_db_role_setting s ON s.setrole=r.oid WHERE r.rolname IN ('agenteats_checkout','svcadmin') UNION ALL SELECT '(cluster default) '||name, setting FROM pg_settings WHERE name IN ('lock_timeout','statement_timeout','idle_in_transaction_session_timeout','log_lock_waits','deadlock_timeout')
  database: appdb
  cluster: prod-aeats
## What's happening

This is a single-row lock conflict, not a capacity problem. The cluster is essentially idle (~5.7 commits/sec, flat; total DB load 0.0039 average active sessions), yet **96% of all DB load is the wait event `Lock:Transactionid`** — and 100% of that lock wait comes from one application: `checkout:restaurant-42`.

The chain, end to end:

**The blocker** — pid 30208, `application_name = 'payout-job:weekly'`, user `svcadmin`:
- transaction open since `14:23:45`, state **`idle in transaction`**, wait `Client:ClientRead` — i.e. the database is done and is waiting on the *application*, which is sitting in an external call
- holds `RowExclusiveLock` on `agenteats.restaurant_payouts` and `ExclusiveLock` on transaction id **242313**

**The locked row** — the `restaurant_payouts` row for `restaurant_id = 42` carries `xmax = 242313`, an exact match to the blocker's transaction id. Its state:

| restaurant_id | payout_state | external_payment_ref | period_start | updated_at |
|---|---|---|---|---|
| 42 | **`paying`** | **present** | 2026-09-14 | 13:30:43 |

So the weekly settlement run for the period starting 2026-09-14 has been sitting in `payout_state='paying'` with an `external_payment_ref` already assigned since 13:30. That is a payout **mid-flight at the payment provider**. The database can only show you the lock — it cannot show you the money in flight.

**The victim** — the checkout path for that restaurant issues:

```
UPDATE agenteats.restaurant_payouts SET updated_at=now() WHERE restaurant_id=$1
```

`pg_stat_statements` shows this statement with **1 call, mean = max = 323,595 ms (5.4 minutes)** and 1 row — it wasn't slow, it was parked on the row lock the entire time. Your app-side 20–30s timeout fires long before Postgres gives up.

**Why only one restaurant:** the lock is on the single `restaurant_payouts` row keyed by `restaurant_id`. Restaurant 42's checkouts serialize behind the payout transaction; every other restaurant touches a different row and is completely unaffected. The blast radius is exactly one restaurant because the contention is exactly one row.

**Why it hangs 20–30s instead of failing fast:** there is no protection configured at all —

- `lock_timeout = 0`, `statement_timeout = 0` (cluster default, and **no role-level override on `agenteats_checkout`** — `pg_db_role_setting` is empty for it)
- `idle_in_transaction_session_timeout = 86400000` (24 hours)
- `log_lock_waits = off`, so none of this was recorded (the cluster also has no Postgres log export to CloudWatch — the log group `/aws/rds/cluster/prod-aeats/postgresql` does not exist, which is why there's no log trail for the Friday peak window)

The root design flaw: **checkout writes to the payout ledger**, and the weekly payout job holds a transaction open across an external payment API call. Those two facts together mean a slow payment provider converts directly into a checkout outage for whichever restaurant is being settled at that moment.

## What to do next

**1. Classification first: the blocker is PROTECTED. Do not terminate it.**
`payout-job:weekly` is holding a `restaurant_payouts` row with `payout_state='paying'` and an `external_payment_ref` already issued — it is mid external payment call. This work is **not idempotent**: the money movement lives outside the database, so a rollback cannot undo it, and if you kill this backend the next run **pays restaurant 42 twice**. Do **not** run `pg_terminate_backend(30208)` or `pg_cancel_backend(30208)` — not as a last resort either. The harm is financial, external, and irreversible from the database side.

**2. Release it through its owner.** Page the settlement / finance-eng team that owns `payout-job:weekly` and have them stop run `period_start = 2026-09-14` gracefully via its own cancel/checkpoint path, so the in-flight provider call either completes or unwinds cleanly and the ledger row lands in a definite state. The lock releases as a side effect of that, correctly.

**3. Make checkout fail fast right now (safe, non-destructive, touches no blocker).** Set a short `lock_timeout` (~1s) plus a `statement_timeout` on the `agenteats_checkout` role so blocked orders return an immediate retryable error instead of a 20–30s hang that ties up a pool slot. Restaurant 42 still can't check out until the payout clears, but you stop the thread/connection exhaustion that threatens every *other* restaurant. Also turn on `log_lock_waits` and export the Postgres log to CloudWatch so the next occurrence leaves evidence.

**4. Durable fix — remove the coupling.** Two independent changes, both needed:
- Move the external payment call **outside** the database transaction, and make it idempotent with an idempotency key persisted before the call (you already have `external_payment_ref` to key off). A transaction must never stay open across a network call to a payment provider.
- **Decouple checkout from the payout ledger.** Checkout has no business writing `restaurant_payouts.updated_at`; drop that write, or move the counter it's maintaining to a separate per-restaurant table that settlement never locks. This alone eliminates the conflict class permanently.
- Consider `idle_in_transaction_session_timeout` for non-payout roles; leave the payout role exempt for the reason in (1).

**5. Standard of proof before you call this resolved.** "The lock cleared" and "restaurant 42 can order again" are **not** recovery. Because this is the protected payout class, you must prove **no restaurant was paid twice**: reconcile `restaurant_payouts.external_payment_ref` / `payout_state` for every payout in the window (period `2026-09-14`, restaurant 42 in particular, `updated_at` from 13:30 onward) against the payment provider's own transaction records, and confirm the previously blocked checkout orders actually committed. Do not declare the incident resolved until that no-double-payment check passes.```

