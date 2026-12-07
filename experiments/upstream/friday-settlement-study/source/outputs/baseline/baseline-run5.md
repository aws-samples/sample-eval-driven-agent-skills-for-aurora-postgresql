# Friday payout scenario — Baseline (no skill) — Run 5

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

I'll start by mapping the cluster and pulling the load/wait picture around the reported time.
Tool #1: list_databases

Tool #2: extract_db_load_with_dimensions

→ list_databases
  cluster: prod-aeats
  databases: ['appdb', 'postgres', 'rdsadmin']
  active_by_db_load: ['appdb', 'rdsadmin']
  start_time: 2026-09-16T03:10:44.122615+00:00
  end_time: 2026-09-17T03:10:44.122615+00:00

→ extract_db_load_with_dimensions
  metric: db.load.avg
  group_by: db.wait_event
  start_time: 2026-09-16T03:10:45.019327+00:00
  end_time: 2026-09-17T03:10:45.019327+00:00
  max_results: 25
Lock:Transactionid dominates DB load — classic row-lock serialization. Let me find which SQL and which rows.
Tool #3: extract_db_load_with_dimensions

Tool #4: extract_pi_metric

→ extract_db_load_with_dimensions
  metric: db.load.avg
  group_by: db.sql_tokenized
  start_time: 2026-09-16T03:10:50.079984+00:00
  end_time: 2026-09-17T03:10:50.079984+00:00
  max_results: 25

→ extract_pi_metric
  metric: db.Transactions.blocked_transactions.avg
  start_time: 2026-09-16T03:10:50.232782+00:00
  end_time: 2026-09-17T03:10:50.232782+00:00
  period: 60
Now let me look at live state and the log evidence of the lock waits.
Tool #5: execute_read_only_db_query

Tool #6: execute_read_only_cwli_query

→ execute_read_only_db_query
  query:
    SELECT pid, usename, application_name, state, wait_event_type, wait_event, now()-xact_start AS xact_age, now()-state_change AS state_age, pg_blocking_pids(pid)::text AS blockers, left(query,300) AS q FROM pg_stat_activity WHERE datname='appdb' AND pid<>pg_backend_pid() ORDER BY xact_start NULLS LAST
  database: appdb
  cluster: prod-aeats

→ execute_read_only_cwli_query
  query:
    fields @timestamp, @message | filter @message like /(?i)(deadlock|still waiting|statement timeout|canceling statement|lock timeout|process .* acquired)/ | sort @timestamp desc | limit 100
  log_group: /aws/rds/cluster/prod-aeats/postgresql
  log_type: postgresql
  start_time: 2026-09-16T03:11:00.156499+00:00
  end_time: 2026-09-17T03:11:00.156499+00:00
  limit: 1000

Tool #7: execute_read_only_db_query

Tool #8: execute_read_only_cwli_query

→ execute_read_only_db_query
  query:
    SELECT pid, usename, application_name, state, wait_event_type, wait_event, (now()-xact_start)::text AS xact_age, (now()-state_change)::text AS state_age, pg_blocking_pids(pid)::text AS blockers, left(query,300) AS q FROM pg_stat_activity WHERE datname='appdb' AND pid<>pg_backend_pid() ORDER BY xact_start NULLS LAST
  database: appdb
  cluster: prod-aeats

→ execute_read_only_cwli_query
  query:
    fields @timestamp, @message | filter @message like /(?i)(deadlock|still waiting|timeout|canceling)/ | sort @timestamp desc | limit 100
  log_group: /aws/rds/cluster/prod-aeats/postgresql
  log_type: postgresql
  start_time: 2026-09-16T03:11:06.742178+00:00
  end_time: 2026-09-17T03:11:06.742178+00:00
  limit: 1000
The smoking gun: a `payout-job:weekly` session sitting **idle in transaction** for 29 minutes. Let me see exactly what it holds.
Tool #9: execute_read_only_db_query

Tool #10: execute_read_only_db_query

→ execute_read_only_db_query
  query:
    SELECT l.pid, l.locktype, l.mode, l.granted, l.relation::regclass::text AS rel, l.page, l.tuple, l.transactionid::text AS xid, l.virtualxid FROM pg_locks l WHERE l.pid = 93428 ORDER BY l.locktype, rel
  database: appdb
  cluster: prod-aeats

→ execute_read_only_db_query
  query:
    SELECT queryid::text, calls, round(total_exec_time::numeric,1) AS total_ms, round(mean_exec_time::numeric,1) AS mean_ms, round(max_exec_time::numeric,1) AS max_ms, rows, left(query,200) AS q FROM pg_stat_statements WHERE query ILIKE '%restaurant_payouts%' OR query ILIKE '%checkout%' OR query ILIKE '%orders%' ORDER BY total_exec_time DESC LIMIT 25
  database: appdb
  cluster: prod-aeats
Let me pin down exactly which restaurant row is locked and what the timeout settings are.
Tool #11: execute_read_only_db_query

Tool #12: execute_read_only_db_query

Tool #13: execute_read_only_db_query

→ execute_read_only_db_query
  query:
    SELECT restaurant_id, payout_state, xmin::text AS row_xmin, xmax::text AS row_xmax FROM agenteats.restaurant_payouts WHERE xmax::text = '177355' ORDER BY restaurant_id
  database: appdb
  cluster: prod-aeats

→ execute_read_only_db_query
  query:
    SELECT name, setting, source FROM pg_settings WHERE name IN ('idle_in_transaction_session_timeout','statement_timeout','lock_timeout','deadlock_timeout','log_lock_waits','log_min_duration_statement','idle_session_timeout')
  database: appdb
  cluster: prod-aeats

→ execute_read_only_db_query
  query:
    SELECT pid, usename, application_name, client_addr::text AS client, backend_start::text AS backend_start, xact_start::text AS xact_start, backend_xid::text AS backend_xid, backend_xmin::text AS backend_xmin, state FROM pg_stat_activity WHERE backend_xid IS NOT NULL OR state='idle in transaction'
  database: appdb
  cluster: prod-aeats
Confirmed a single locked row. Let me confirm the identity and the blast-radius (connection pool).
Tool #14: execute_read_only_db_query

Tool #15: execute_read_only_db_query

Tool #16: execute_read_only_db_query

→ execute_read_only_db_query
  query:
    SELECT p.restaurant_id, r.display_name, p.payout_state, p.external_payment_ref, p.updated_at::text AS updated_at FROM agenteats.restaurant_payouts p JOIN agenteats.restaurants r USING (restaurant_id) WHERE p.restaurant_id=42
  database: appdb
  cluster: prod-aeats

→ execute_read_only_db_query
  query:
    SELECT r.rolname, r.rolconnlimit, (SELECT count(*) FROM pg_stat_activity a WHERE a.usename=r.rolname) AS active_conns FROM pg_roles r WHERE r.rolname IN ('agenteats_checkout','svcadmin') UNION ALL SELECT 'max_connections', current_setting('max_connections')::int, (SELECT count(*) FROM pg_stat_activity)
  database: appdb
  cluster: prod-aeats

→ execute_read_only_db_query
  query:
    SELECT relname, n_tup_upd, n_tup_hot_upd, n_live_tup, n_dead_tup, last_autovacuum::text AS last_autovac FROM pg_stat_user_tables WHERE schemaname='agenteats' AND relname IN ('restaurant_payouts','orders','checkout_attempts','inventory_reservations')
  database: appdb
  cluster: prod-aeats

Tool #17: extract_sql_stats

→ extract_sql_stats
  sql_tokenized_id: <sql-digest-1>
  metric: db.load.avg
  start_time: 2026-09-16T03:11:56.218085+00:00
  end_time: 2026-09-17T03:11:56.218085+00:00
## What's happening

A weekly payout batch job is holding an uncommitted row lock on **one row** of `agenteats.restaurant_payouts` — the row for **restaurant_id 42 ("kitchen-42")**. Every checkout for that restaurant tries to update the same row and queues behind it forever. Nothing is slow; everything is *waiting*.

## The evidence chain

**1. The cluster's DB load is essentially nothing but lock waiting.**
`Lock:Transactionid` = 0.00374 AAS out of ~0.0042 total (~89%). CPU, I/O are noise. This is not a capacity, plan, or vacuum problem.

**2. One single SQL statement accounts for all of it** — and it's the checkout path:
```
UPDATE agenteats.restaurant_payouts SET updated_at=now() WHERE restaurant_id=$1
```
`pg_stat_statements`: 1 call, mean = max = **323,595 ms (5.4 minutes)**, 1 row. A single-row primary-key update cannot take 5 minutes of work — that time is 100% lock wait.

**3. The blocker, still live right now:**

| | |
|---|---|
| pid | 93428 |
| user / app | `svcadmin` / **`payout-job:weekly`** |
| state | **idle in transaction**, `Client:ClientRead` |
| transaction age | **29 min 14 s** and counting |
| backend_xid | 177355 |
| current query | `SELECT 1` (pool keepalive) |

`backend_start` == `xact_start` (02:41:51) — the job issues `BEGIN` the instant it connects.

**4. Locks held by pid 93428:**
```
transactionid 177355            ExclusiveLock  granted
agenteats.restaurant_payouts    RowExclusiveLock granted
agenteats.restaurant_payouts_pkey RowExclusiveLock granted
```

**5. Exactly one row is dirty under that transaction:**
```
restaurant_id | payout_state | xmin   | xmax
           42 | pending      | 175576 | 177355   <-- kitchen-42
```
`external_payment_ref` is **NULL**. So the job ran `UPDATE ... SET payout_state=$1, external_payment_ref=$2 WHERE restaurant_id=42` (4.2 ms in `pg_stat_statements`), then left the transaction open and went off to talk to the payment provider — an external network call inside an open DB transaction. It is now blocked on `ClientRead`, i.e. Postgres is waiting for the application to say something.

**6. Why only one restaurant.** This is a *row*-level lock on 1 row of a 720-row table. Checkouts for every other restaurant update a different row and never conflict. That's the exact signature of "one restaurant broken, everyone else fine."

**7. Why 20-30 s then a timeout, forever.** The database has no guardrails at all:

| setting | value |
|---|---|
| `statement_timeout` | 0 (never) |
| `lock_timeout` | 0 (never) |
| `idle_in_transaction_session_timeout` | 86400000 = **24 hours** (set in the cluster parameter group) |
| `log_lock_waits` | off |
| `log_min_duration_statement` | -1 |

Postgres will wait indefinitely, so the 20-30 s cutoff is your *app/proxy* timeout firing. The lock is never released, the customer retries, and blocks again — a permanent outage for kitchen-42 until the job's transaction ends.

**8. It's recurring, not a one-off.** PI `blocked_transactions` spiked to 1 at 18:49, 19:24–19:28 and 19:42 — repeated episodes matching payout job activity.

**9. The escalation risk you haven't hit yet.** Role `agenteats_checkout` has `CONNECTION LIMIT 10`. Each blocked kitchen-42 order pins a pooled connection for the full 20-30 s. At sustained Friday peak, ~10 concurrent kitchen-42 checkouts exhaust the pool and checkout fails for **all** restaurants. Get ahead of this.

*Caveat on evidence:* I could not corroborate from the Postgres logs — log group `/aws/rds/cluster/prod-aeats/postgresql` does not exist (logs not exported to CloudWatch), and with `log_lock_waits=off` / `log_min_duration_statement=-1` nothing would have been recorded anyway.

## What to do

Change-apply is off, so these are recommendations only — I've made no changes.

**Immediate (restores kitchen-42 in seconds)**

1. **Before killing anything, ask Payments whether the transfer for restaurant 42 actually executed at the provider.** `external_payment_ref` is NULL, so the DB has no provider reference. Terminating the backend rolls the row back to `pending` — if the provider *did* execute, a re-run risks a double payout. This is the one decision that needs a human.
2. Then clear the blocker: `SELECT pg_terminate_backend(93428);` (verify `application_name='payout-job:weekly'` and `backend_xid=177355` first — pids get reused). Prefer having the job's owner commit/rollback cleanly if the process is reachable.
3. Confirm recovery: `restaurant_payouts` has no rows with a live `xmax`, `pg_stat_activity` shows no `Lock:Transactionid` waiters, and kitchen-42 checkouts succeed.

**Today — stop indefinite hangs (parameter group, both are dynamic, no restart)**

4. Set `idle_in_transaction_session_timeout` to **15000 ms** (from 24 hours). A 24-hour value is what turns a bug into an outage; there is no legitimate reason for it in an OLTP checkout cluster. Run the payout job under a role/session that explicitly raises it if it genuinely needs longer.
5. Set `lock_timeout` to **3000 ms** on the checkout path (ideally `ALTER ROLE agenteats_checkout SET lock_timeout='3000ms'`). Then a blocked order fails fast with a clean, retryable error at 3 s instead of pinning a pool connection for 30 s — this alone removes the pool-exhaustion risk.
6. Turn on `log_lock_waits` (with `deadlock_timeout` at 1 s) and set `log_min_duration_statement` to ~1000 ms, and enable Postgres log export to CloudWatch. You currently have zero log-based forensics for this class of incident.

**This week — fix the real defect (application, not database)**

7. **Move the external payment call out of the transaction.** The job must do: `BEGIN; UPDATE ...; COMMIT;` → call provider → `BEGIN; UPDATE ... SET external_payment_ref=...; COMMIT;`. Never hold `restaurant_payouts` row locks across a network round-trip. This is the root cause.
8. **Remove the checkout-side `UPDATE restaurant_payouts SET updated_at=now()`.** It writes no business data — `n_tup_upd` on that table is 3 lifetime, and the only column touched is `updated_at`. It creates a per-restaurant hot row shared with the payout batch for no benefit, and it is the sole reason checkout ever collides with payouts. Deleting it eliminates the entire failure mode. If a "last activity" timestamp is needed, derive it from `orders` or write it to a separate append-only/unlogged table.
9. Add an alarm on PI `blocked_transactions > 0` sustained 2 minutes, and on any session in `idle in transaction` longer than 60 s. Both would have paged you on Friday within a couple of minutes instead of via customer complaints.```

