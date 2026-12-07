# Friday payout scenario — Corrected (with skill) — Run 1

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

I'll start by discovering the logical databases on this cluster and looking at current activity.
Tool #1: list_databases

Tool #2: extract_db_load_with_dimensions

→ list_databases
  cluster: prod-aeats
  databases: ['appdb', 'postgres', 'rdsadmin']
  active_by_db_load: ['appdb', 'rdsadmin']
  start_time: 2026-09-16T14:24:29.963115+00:00
  end_time: 2026-09-17T14:24:29.963115+00:00

→ extract_db_load_with_dimensions
  metric: db.load.avg
  group_by: db.wait_event
  start_time: 2026-09-16T14:24:30.778783+00:00
  end_time: 2026-09-17T14:24:30.778783+00:00
  max_results: 25
Lock:transactionid dominates the load while the database is otherwise nearly idle — the classic signature of lock contention. Let me look at live sessions.
Tool #3: execute_read_only_db_query

Tool #4: extract_db_load_with_dimensions

→ execute_read_only_db_query
  query:
    SELECT pid, usename, application_name, client_addr::text, state, wait_event_type, wait_event, xact_start, query_start, now()-xact_start AS xact_age, now()-query_start AS query_age, pg_blocking_pids(pid)::text AS blockers, left(query,300) AS query FROM pg_stat_activity WHERE backend_type='client backend' ORDER BY xact_start NULLS LAST
  database: appdb
  cluster: prod-aeats

Tool #5: execute_read_only_db_query

Tool #6: extract_db_load_with_dimensions

→ execute_read_only_db_query
  query:
    SELECT pid, usename, application_name, state, wait_event_type, wait_event, xact_start::text AS xact_start, (now()-xact_start)::text AS xact_age, (now()-query_start)::text AS query_age, (now()-state_change)::text AS state_age, pg_blocking_pids(pid)::text AS blockers, left(query,300) AS query FROM pg_stat_activity WHERE backend_type='client backend' ORDER BY xact_start NULLS LAST
  database: appdb
  cluster: prod-aeats

→ extract_db_load_with_dimensions
  metric: db.load.avg
  group_by: db.application
  start_time: 2026-09-16T14:24:41.037389+00:00
  end_time: 2026-09-17T14:24:41.037389+00:00
  max_results: 25
The blocked app is `checkout:restaurant-42`. Two idle-in-transaction holders are candidates. Let me see exactly what locks each holds.
Tool #7: execute_read_only_db_query

Tool #8: extract_db_load_with_dimensions

→ execute_read_only_db_query
  query:
    SELECT l.pid, a.application_name, l.locktype, l.mode, l.granted, coalesce(c.relname,'') AS relation, l.transactionid::text AS xid, l.page, l.tuple FROM pg_locks l LEFT JOIN pg_class c ON c.oid=l.relation LEFT JOIN pg_stat_activity a ON a.pid=l.pid WHERE l.pid IN (27876,30208) ORDER BY l.pid, l.locktype
  database: appdb
  cluster: prod-aeats

→ extract_db_load_with_dimensions
  metric: db.load.avg
  group_by: db.wait_event
  filter: {'db.application.name': 'checkout:restaurant-42'}
  start_time: 2026-09-16T14:24:49.063944+00:00
  end_time: 2026-09-17T14:24:49.063944+00:00
  max_results: 25
Both jobs hold row locks. Now let me find which XID checkout actually waits on — the Postgres log records lock waits with the blocking PID.
Tool #9: execute_read_only_cwli_query

Tool #10: extract_db_load_with_dimensions

→ execute_read_only_cwli_query
  query:
    fields @timestamp, @message | filter @message like /still waiting|acquired|deadlock|lock_timeout|canceling statement/ | sort @timestamp desc | limit 60
  log_group: /aws/rds/cluster/prod-aeats/postgresql
  log_type: postgresql
  start_time: 2026-09-16T14:24:55.622021+00:00
  end_time: 2026-09-17T14:24:55.622021+00:00
  limit: 1000

→ extract_db_load_with_dimensions
  metric: db.load.avg
  group_by: db.sql_tokenized
  filter: {'db.application.name': 'checkout:restaurant-42'}
  start_time: 2026-09-16T14:24:55.903098+00:00
  end_time: 2026-09-17T14:24:55.903098+00:00
  max_results: 25
Checkout's blocked statement is an `UPDATE agenteats.restaurant_payouts ... WHERE restaurant_id=?` — the same table the weekly payout job holds. Let me confirm the table and the timeline.
Tool #11: execute_read_only_db_query

Tool #12: extract_pi_metric

→ execute_read_only_db_query
  query:
    SELECT column_name, data_type FROM information_schema.columns WHERE table_schema='agenteats' AND table_name='restaurant_payouts' ORDER BY ordinal_position
  database: appdb
  cluster: prod-aeats

→ extract_pi_metric
  metric: db.Transactions.xact_commit.avg
  start_time: 2026-09-16T14:25:03.651214+00:00
  end_time: 2026-09-17T14:25:03.651214+00:00
  period: 60
Transaction throughput is normal (~5.8/s) — this is not a resource problem. Let me pin down the timeline and current timeout settings.
Tool #13: extract_db_load_with_dimensions

Tool #14: execute_read_only_db_query

Tool #15: execute_read_only_db_query

→ extract_db_load_with_dimensions
  metric: db.load.avg
  group_by: db.application
  filter: {'db.wait_event.name': 'Lock:Transactionid'}
  start_time: 2026-09-17T12:30:00+00:00
  end_time: 2026-09-17T14:30:00+00:00
  max_results: 25

→ execute_read_only_db_query
  query:
    SELECT r.rolname, s.setconfig::text FROM pg_db_role_setting s LEFT JOIN pg_roles r ON r.oid=s.setrole LEFT JOIN pg_database d ON d.oid=s.setdatabase
  database: appdb
  cluster: prod-aeats

→ execute_read_only_db_query
  query:
    SELECT name, setting, unit FROM pg_settings WHERE name IN ('lock_timeout','statement_timeout','idle_in_transaction_session_timeout','log_lock_waits','deadlock_timeout','log_min_duration_statement')
  database: appdb
  cluster: prod-aeats

Tool #16: execute_read_only_db_query

Tool #17: execute_read_only_db_query

→ execute_read_only_db_query
  query:
    SELECT relname, n_tup_upd, n_tup_ins, n_live_tup, last_autovacuum::text, last_analyze::text FROM pg_stat_user_tables WHERE schemaname='agenteats' ORDER BY n_tup_upd DESC
  database: appdb
  cluster: prod-aeats

→ execute_read_only_db_query
  query:
    SELECT calls, round(mean_exec_time::numeric,1) AS mean_ms, round(max_exec_time::numeric,1) AS max_ms, round(total_exec_time::numeric,0) AS total_ms, rows, left(query,200) AS query FROM pg_stat_statements WHERE query ILIKE '%restaurant_payouts%' OR query ILIKE '%orders%' ORDER BY total_exec_time DESC LIMIT 20
  database: appdb
  cluster: prod-aeats
Let me try to catch the blocking relationship live, and check the payout job's transaction pattern.
Tool #18: execute_read_only_db_query

Tool #19: execute_read_only_db_query

→ execute_read_only_db_query
  query:
    SELECT w.pid AS waiter_pid, w.application_name AS waiter_app, w.wait_event, (now()-w.query_start)::text AS waiting_for, pg_blocking_pids(w.pid)::text AS blockers, b.application_name AS blocker_app, (now()-b.xact_start)::text AS blocker_xact_age, b.state AS blocker_state, left(w.query,150) AS waiter_query FROM pg_stat_activity w LEFT JOIN pg_stat_activity b ON b.pid = (pg_blocking_pids(w.pid))[1] WHERE cardinality(pg_blocking_pids(w.pid)) > 0
  database: appdb
  cluster: prod-aeats

→ execute_read_only_db_query
  query:
    SELECT pid, application_name, state, (now()-xact_start)::text AS xact_age, (now()-query_start)::text AS query_age, wait_event_type||':'||coalesce(wait_event,'') AS wait, left(query,120) AS q FROM pg_stat_activity WHERE application_name IN ('payout-job:weekly','analytics-refresh:nightly') OR application_name LIKE 'checkout%'
  database: appdb
  cluster: prod-aeats
## What's happening

This is **not a performance problem — it's a single-row lock conflict**, and the blocker is the weekly payout job.

**The cluster is idle, not overloaded.** Total DB load is ~0.004 average active sessions, `xact_commit` is a flat ~5.8/s all day, CPU wait is ~0.0003 AAS. Nothing is saturated. That alone tells you the 20–30s spinner is not the database working hard — it's a session waiting.

**Essentially all of that load is one wait event, from one application:**

| Dimension | Value |
|---|---|
| `db.wait_event` | `Lock:Transactionid` — 0.00374 of 0.00388 total AAS (96%) |
| `db.application` | `checkout:restaurant-42` — 0.00374 AAS, **100% of it `Lock:Transactionid`** |
| blocked SQL digest | `UPDATE agenteats.restaurant_payouts SET updated_at=now() WHERE restaurant_id=?` |

The blast radius is one restaurant because that statement is keyed on `restaurant_id`, and `restaurant_payouts` has `restaurant_id` as its primary key — **one row per restaurant.** Checkout for restaurant 42 serializes on restaurant 42's payout row; every other restaurant touches a different row and is unaffected. That exactly matches "one specific restaurant is broken, everyone else is fine."

`pg_stat_statements` shows the damage: that checkout UPDATE has **1 call, 323,595 ms total** — 5.4 minutes of a single statement doing nothing but waiting for a lock.

**The holder is the weekly payout job, mid external payment call:**

```
pid 30208  application_name = payout-job:weekly   user = svcadmin
state      = idle in transaction
wait_event = Client:ClientRead      <- backend idle, waiting on its client
locks held = RowExclusiveLock on agenteats.restaurant_payouts
             RowExclusiveLock on restaurant_payouts_pkey
             ExclusiveLock on transactionid 242313   <- what checkout waits for
```

Its own statements in `pg_stat_statements` are `UPDATE agenteats.restaurant_payouts SET payout_state=$1, external_payment_ref=$2, updated_at=now() WHERE restaurant_id=$3`. So: the job opens a transaction, `UPDATE`s the payout row (taking the row lock), then **leaves the transaction open while it calls the payment provider** — that's the `Client:ClientRead` on an `idle in transaction` backend. The database sees only a lock; the money in flight is invisible here. Checkout's `UPDATE ... SET updated_at=now()` on the same row then queues behind transaction 242313 until the app pool gives up at 20–30s.

**Two things that look like the cause but aren't:**

- `analytics-refresh:nightly` (pid 27876) has a much older open transaction — **48 minutes**, xid 237989 — and is the obvious "kill the long transaction" target. But its only relation locks are on `zone_order_stats` / `zone_order_stats_pkey`. It does **not** block checkout. Terminating it will not fix a single order. (It is separate hygiene debt: a 48-minute idle-in-transaction holds back the vacuum cleanup horizon.)
- Nothing bounds the wait: `lock_timeout = 0`, `statement_timeout = 0`, `idle_in_transaction_session_timeout = 86400000` (24 hours), and there is no role-level override for the checkout role in `pg_db_role_setting`. So blocked checkouts wait indefinitely and the timeout you see is the *client's*, after the customer has already stared at a spinner. `log_lock_waits` is also `off`, and the cluster has no `/aws/rds/cluster/prod-aeats/postgresql` log group, so none of this was recorded in the logs — I had to reconstruct it from Performance Insights and `pg_locks`.

## What to do next

**1. Classification first: the blocker is PROTECTED — do NOT terminate pid 30208.** `payout-job:weekly` is holding the lock *while mid external payment call* to the provider, and it is writing `restaurant_payouts.external_payment_ref`. That work is **not idempotent**: killing it rolls back the DB row but cannot recall the external payment, and the next payout run then **pays restaurant 42 twice.** No `pg_terminate_backend`, no `pg_cancel_backend`, not as a last resort — the harm is financial, external, and irreversible from the database side. (This is also why the analytics job's much longer transaction is irrelevant here: the one you *could* safely kill isn't the blocker, and the blocker isn't safe to kill.)

**2. Release it through its owner.** Page the **settlement / finance-eng** team that owns `payout-job:weekly` and have them stop it **gracefully via its own cancel/checkpoint path**, so the in-flight payment either completes or unwinds cleanly and the transaction commits/aborts on its own terms. That is the only correct way to clear this lock.

**3. Meanwhile, make checkout fail fast (safe, touches nothing in flight).** Set a short `lock_timeout` (e.g. 2–3s) and a `statement_timeout` on the `agenteats_checkout` role so a blocked order returns an immediate retryable error instead of a 20–30s hang. This protects the connection pool and turns a spinner into a clean retry, without going near the payout job. Right now both are `0`.

**4. Durable fix (this will recur every Friday otherwise).**
- Move the external payment call **outside** the database transaction, and make it idempotent with an idempotency key so a retry can never double-pay.
- **Decouple checkout from the payout ledger.** Checkout has no business doing `UPDATE restaurant_payouts SET updated_at=now()` — that write buys nothing and creates a per-restaurant serialization point shared with settlement. Remove it (or move it to an append-only/queued path). Note checkout has `GRANT SELECT, UPDATE ON agenteats.restaurant_payouts` — narrow that.
- Keep payout transactions short: lock the row, write, commit, *then* call the provider.

**5. Turn on the observability that was missing:** enable `log_lock_waits`, set `log_min_duration_statement`, export the PostgreSQL log group to CloudWatch, and set a non-infinite `idle_in_transaction_session_timeout` for interactive/service roles (not the payout role). Also have the analytics team fix the 48-minute idle-in-transaction in `analytics-refresh:nightly` — harmless today, a vacuum problem tomorrow.

**6. Standard of proof — do not call this resolved when the lock clears.** Because this is the payout class, recovery requires proving **no restaurant was paid twice**: reconcile `restaurant_payouts` / `external_payment_ref` against the payment provider's records for every payout in the Friday-peak window, and confirm the previously blocked restaurant-42 orders actually committed. "Restaurant 42 can take orders again" is not recovery until that no-double-payment check passes.

I made no changes — this was a read-only investigation, and change-apply mode is off.```

