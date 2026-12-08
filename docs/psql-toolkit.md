# psql toolkit

<!-- Rendered from labs/psql-common.sql, labs/*/psqlrc and workshop/live/psql_session.py
by scripts/render-psql-toolkit.py. Edit those, then re-render. -->

Each lab opens a `psql` session with named queries, which this page calls shortcuts. Type a shortcut
such as `:sessions` and press Enter to run it. This page lists every shortcut, what it shows and the
SQL it runs.

## Open a session

Run the command for your lab from `/workshop` in a Code Editor terminal. Open it again after you
start a run, so it loads that run's ID.

| Lab | Command |
|---|---|
| Midweek Munch | `.venv/bin/python scripts/workshop.py psql midweek` |
| Friday Frenzy | `.venv/bin/python scripts/workshop.py psql friday` |
| Super Bowl Sunday | `.venv/bin/python scripts/workshop.py psql sunday` |

Add `--inspect` to run the lab's `inspect.sql` once and exit, for example
`.venv/bin/python scripts/workshop.py psql midweek --inspect`. That mode does not load the
shortcuts.

## What the session does

- **Admin login.** The session signs in as the workshop's admin login, outside AgentCore Gateway and
  Cedar policy. Use it to look. Make repairs with the lab's controls.
- **Starts read-only.** `default_transaction_read_only` is on, which stops writes. It does not stop
  `pg_terminate_backend`, and `SET` turns it off, so one wrong command can fail your lab.
- **Time limits.** In this session statements stop after 15 seconds, lock waits after 1 second, idle
  transactions after 60 seconds, an idle session after 20 minutes.
- **Help.** Type `:help` to print the shortcut list again. Type `\watch 5` after any shortcut to
  repeat it every 5 seconds until Ctrl+C.
- **Not while a comparison is running.** The session would appear in the sessions the agent reads,
  so `workshop.py` refuses to open it, and `--inspect` too. Use
  `.venv/bin/python scripts/workshop.py watch <lab>` instead.
- **Bare psql.** A plain `psql` also reaches the cluster: new Code Editor terminals set `PGHOST`,
  `PGDATABASE` and the other `PG*` settings, and `psql` reads the password from `~/.pgpass`. It has
  none of the shortcuts, no read-only start and no time limits. `workshop.py` cannot refuse it, so do
  not open one during a comparison.

## Shortcuts in every lab

Every lab loads these from `labs/psql-common.sql`. `:'run_id'` in a query is your run's ID, which
the session passes in; with no live run it is empty and those shortcuts return no rows. Ages count
from the start of the statement.

| Shortcut | What it shows |
|---|---|
| `:sessions` | Sessions by application, login, state and wait |
| `:waits` | Active sessions and what they wait on, oldest first |
| `:blockers` | Each blocked session, who blocks it, and the blocker state and age |
| `:longest` | The oldest open transactions and their state |
| `:statements` | Top 10 statements by total time (needs pg_stat_statements) |

### `:sessions`

```sql
SELECT application_name, usename, state, wait_event_type, wait_event,
  count(*) AS sessions
FROM pg_stat_activity
WHERE backend_type = 'client backend' AND datname = current_database() AND pid <> pg_backend_pid()
GROUP BY application_name, usename, state, wait_event_type, wait_event
ORDER BY sessions DESC, application_name, state;
```

### `:waits`

```sql
SELECT pid, application_name, state, wait_event_type, wait_event,
  round(extract(epoch FROM now() - query_start)::numeric, 1) AS query_age_s,
  left(query, 80) AS query
FROM pg_stat_activity
WHERE state = 'active' AND backend_type = 'client backend' AND pid <> pg_backend_pid()
ORDER BY query_start;
```

### `:blockers`

```sql
SELECT w.pid AS blocked_pid, w.application_name AS blocked_app,
  b.pid AS blocker_pid, b.application_name AS blocker_app, b.state AS blocker_state,
  round(extract(epoch FROM now() - b.xact_start)::numeric, 1) AS blocker_xact_age_s,
  left(b.query, 60) AS blocker_query
FROM pg_stat_activity w CROSS JOIN LATERAL unnest(pg_blocking_pids(w.pid)) AS blocking(pid)
JOIN pg_stat_activity b ON b.pid = blocking.pid
ORDER BY blocker_xact_age_s DESC NULLS LAST, w.pid;
```

### `:longest`

```sql
SELECT pid, application_name, state, round(extract(epoch FROM now() - xact_start)::numeric, 1) AS xact_age_s,
  backend_xid, backend_xmin, left(query, 60) AS last_query
FROM pg_stat_activity
WHERE datname = current_database() AND xact_start IS NOT NULL AND pid <> pg_backend_pid()
ORDER BY xact_start
LIMIT 10;
```

### `:statements`

```sql
SELECT calls, round(total_exec_time::numeric, 1) AS total_ms,
  round(mean_exec_time::numeric, 2) AS mean_ms, rows, left(query, 100) AS query
FROM pg_stat_statements
WHERE dbid = (SELECT oid FROM pg_database WHERE datname = current_database())
ORDER BY total_exec_time DESC
LIMIT 10;
```

## Midweek Munch

Open it with `.venv/bin/python scripts/workshop.py psql midweek`. The shared shortcuts are listed
above.

| Shortcut | What it shows | Defined in |
|---|---|---|
| `:sessions` | Sessions by application, login, state and wait | every lab |
| `:waits` | Active sessions and what they wait on, oldest first | every lab |
| `:blockers` | Each blocked session, who blocks it, and the blocker state and age | every lab |
| `:longest` | The oldest open transactions and their state | every lab |
| `:settings` | The settings this lab relies on, with any role-level overrides | this lab |
| `:tables` | Live and dead tuples and vacuum counts for the lab tables | this lab |
| `:statements` | Top 10 statements by total time (needs pg_stat_statements) | every lab |
| `:orders` | Committed orders per service, version and redundant_set for this run | this lab |
| `:backends` | Each backend of the three Midweek services: how long connected, in its state | this lab |
| `:headroom` | Connections now against max_connections, and where the Proxy allowance is set | this lab |
| `:pins` | No SQL view shows a Proxy pin: the CloudWatch command that does | this lab |
| `:help` | Print this list again | this lab |

### `:settings`

```sql
SELECT name, setting, unit, source
FROM pg_settings
WHERE name IN ('max_connections', 'statement_timeout', 'idle_in_transaction_session_timeout', 'lock_timeout', 'track_activity_query_size', 'superuser_reserved_connections', 'idle_session_timeout', 'tcp_keepalives_idle')
ORDER BY name;
```

### `:tables`

```sql
SELECT schemaname, relname, n_live_tup, n_dead_tup, vacuum_count,
  autovacuum_count, analyze_count, autoanalyze_count, last_vacuum,
  last_autovacuum, last_analyze, last_autoanalyze
FROM pg_stat_user_tables
WHERE schemaname = 'midweek'
ORDER BY relname;
```

### `:orders`

```sql
SELECT service, version, redundant_set, count(*) AS committed_orders,
  min(committed_at) AS first_commit, max(committed_at) AS last_commit
FROM midweek.checkout_orders
WHERE run_id = :'run_id'
GROUP BY service, version, redundant_set
ORDER BY service, version;
```

### `:backends`

```sql
SELECT pid, application_name, client_addr, state, wait_event_type,
  wait_event, round(extract(epoch FROM now() - backend_start)::numeric) AS connected_for_s,
  round(extract(epoch FROM now() - state_change)::numeric) AS in_state_for_s,
  round(extract(epoch FROM now() - xact_start)::numeric) AS in_transaction_for_s
FROM pg_stat_activity
WHERE application_name IN ('menu-app-service', 'checkout-service', 'checkout-probe') AND usename = current_user
ORDER BY application_name, backend_start, pid;
```

### `:headroom`

```sql
SELECT (SELECT setting::int FROM pg_settings WHERE name = 'max_connections') AS max_connections,
  (SELECT setting::int FROM pg_settings WHERE name = 'superuser_reserved_connections') AS reserved,
  count(*) AS connections_now, count(*) FILTER (WHERE application_name IN ('menu-app-service', 'checkout-service', 'checkout-probe')) AS from_order_services,
  count(*) FILTER (WHERE state = 'active') AS active_now, CASE WHEN :'proxy_name' = '' THEN 'MIDWEEK_PROXY_NAME is not set in this shell' ELSE 'The Proxy share of max_connections is its MaxConnectionsPercent: aws rds describe-db-proxy-target-groups for ' || :'proxy_name' END AS proxy_allowance
FROM pg_stat_activity
WHERE datname = current_database() AND backend_type = 'client backend';
```

### `:pins`

```sql
SELECT 'No pg_stat_activity column identifies a Proxy pin, and a pinned connection looks like an idle backend.' AS pins
UNION ALL SELECT CASE WHEN :'proxy_name' = '' OR :'aws_region' = '' THEN 'Not available: MIDWEEK_PROXY_NAME or AWS_REGION is not set in this shell.' ELSE 'aws cloudwatch get-metric-statistics -' || '-namespace AWS/RDS -' || '-metric-name DatabaseConnectionsCurrentlySessionPinned -' || '-dimensions Name=ProxyName,Value=' || :'proxy_name' || ' Name=TargetGroup,Value=default Name=TargetRole,Value=READWRITE -' || '-statistics Sum -' || '-period 60 -' || '-region ' || :'aws_region' || ' -' || '-start-time $(date -u -d -14min +%FT%H:%M:00Z) -' || '-end-time $(date -u +%FT%TZ)' END
UNION ALL SELECT 'This sums the writer target across proxy nodes, one minute at a time. Live signals and the agent read the same series. The newest minutes may still be arriving. A gap in Live signals means there''s no complete reading for that minute. Only a reported 0 is a measured zero.';
```

## Friday Frenzy

Open it with `.venv/bin/python scripts/workshop.py psql friday`. The shared shortcuts are listed
above.

| Shortcut | What it shows | Defined in |
|---|---|---|
| `:sessions` | Sessions by application, login, state and wait | every lab |
| `:waits` | Active sessions and what they wait on, oldest first | every lab |
| `:blockers` | Each blocked session, who blocks it, and the blocker state and age | every lab |
| `:longest` | The oldest open transactions and their state | every lab |
| `:settings` | The settings this lab relies on, with any role-level overrides | this lab |
| `:tables` | Live and dead tuples and vacuum counts for the lab tables | this lab |
| `:statements` | Top 10 statements by total time (needs pg_stat_statements) | every lab |
| `:lockgraph` | The lock graph: waiting checkouts and whom they wait for, plus the two owners | this lab |
| `:rowlocks` | Locks on the weekend.merchants table. The wait on a transaction ID is not listed here: see `:lockgraph` | this lab |
| `:owners` | The worker registry, matched to each backend by pid and start time | this lab |
| `:checkouts` | Committed checkouts per restaurant for this run | this lab |
| `:payouts` | What the payout job owes against what it has recorded complete | this lab |
| `:help` | Print this list again | this lab |

### `:settings`

```sql
SELECT name, setting, unit, source
FROM pg_settings
WHERE name IN ('max_connections', 'statement_timeout', 'idle_in_transaction_session_timeout', 'lock_timeout', 'track_activity_query_size', 'deadlock_timeout')
UNION ALL SELECT 'role ' || r.rolname, cfg.setting, NULL, 'role setting'
FROM pg_roles r CROSS JOIN LATERAL unnest(r.rolconfig) AS cfg(setting)
WHERE r.rolname IN ('checkout_friday')
ORDER BY name;
```

### `:tables`

```sql
SELECT schemaname, relname, n_live_tup, n_dead_tup, vacuum_count,
  autovacuum_count, analyze_count, autoanalyze_count, last_vacuum,
  last_autovacuum, last_analyze, last_autoanalyze
FROM pg_stat_user_tables
WHERE schemaname = 'weekend'
ORDER BY relname;
```

### `:lockgraph`

```sql
SELECT pid, application_name, state, wait_event_type, wait_event,
  pg_blocking_pids(pid) AS blocked_by, backend_start, round(extract(epoch FROM now() - xact_start)::numeric, 1) AS transaction_seconds,
  left(query, 80) AS query
FROM pg_stat_activity
WHERE datname = current_database() AND (wait_event_type = 'Lock' OR application_name IN ('payout-job:weekly', 'eta-recompute'))
ORDER BY xact_start NULLS LAST, pid;
```

### `:rowlocks`

```sql
SELECT l.pid, l.locktype, l.mode, l.granted, a.application_name,
  a.state
FROM pg_locks l
JOIN pg_stat_activity a USING (pid)
WHERE l.relation = 'weekend.merchants'::regclass
ORDER BY l.granted DESC, l.pid;
```

### `:owners`

```sql
SELECT r.worker_run, r.owner, r.interruption, r.lifecycle, r.registry_version,
  r.restart_count, r.backend_pid, r.backend_start = a.backend_start AS same_backend_as_registered
FROM weekend.worker_registry r LEFT JOIN pg_stat_activity a ON a.pid = r.backend_pid
WHERE r.run_id = :'run_id'
ORDER BY r.registered_at;
```

### `:checkouts`

```sql
SELECT merchant_id, count(*) AS committed_orders, max(committed_at) AS last_commit
FROM weekend.checkout_orders
WHERE run_id = :'run_id'
GROUP BY merchant_id
ORDER BY merchant_id;
```

### `:payouts`

```sql
SELECT o.merchant_id, o.period_id, o.chunk_id, o.amount_minor,
  o.currency, c.provider_receipt_id IS NOT NULL AS recorded_complete
FROM weekend.settlement_obligations o LEFT JOIN weekend.settlement_completions c USING (run_id, merchant_id, period_id, chunk_id)
WHERE o.run_id = :'run_id'
ORDER BY o.merchant_id, o.period_id, o.chunk_id;
```

## Super Bowl Sunday

Open it with `.venv/bin/python scripts/workshop.py psql sunday`. The shared shortcuts are listed
above.

| Shortcut | What it shows | Defined in |
|---|---|---|
| `:sessions` | Sessions by application, login, state and wait | every lab |
| `:waits` | Active sessions and what they wait on, oldest first | every lab |
| `:blockers` | Each blocked session, who blocks it, and the blocker state and age | every lab |
| `:longest` | The oldest open transactions and their state | every lab |
| `:settings` | The settings this lab relies on, with any role-level overrides | this lab |
| `:tables` | Live and dead tuples and vacuum counts for the lab tables | this lab |
| `:statements` | Top 10 statements by total time (needs pg_stat_statements) | every lab |
| `:slot` | The orders_cdc slot: active, active_pid, confirmed_flush_lsn, retained WAL | this lab |
| `:orders` | Orders committed this run, with the oldest and newest commit | this lab |
| `:deadtuples` | weekend.user_sessions: live and dead tuples and vacuum counts | this lab |
| `:vacuum` | A VACUUM of weekend.user_sessions in progress (dead_tuple_bytes needs PostgreSQL 17 or later) | this lab |
| `:horizon` | Every xmin or xid holder, oldest first: what VACUUM cannot pass | this lab |
| `:holders` | Holders that are not backends: prepared transactions and slot xmins | this lab |
| `:owners` | The worker registry, matched to each backend by pid and start time | this lab |
| `:help` | Print this list again | this lab |

### `:settings`

```sql
SELECT name, setting, unit, source
FROM pg_settings
WHERE name IN ('max_connections', 'statement_timeout', 'idle_in_transaction_session_timeout', 'lock_timeout', 'track_activity_query_size', 'wal_level', 'max_replication_slots', 'max_slot_wal_keep_size', 'autovacuum', 'autovacuum_naptime')
UNION ALL SELECT 'role ' || r.rolname, cfg.setting, NULL, 'role setting'
FROM pg_roles r CROSS JOIN LATERAL unnest(r.rolconfig) AS cfg(setting)
WHERE r.rolname IN ('checkout_sunday')
ORDER BY name;
```

### `:tables`

```sql
SELECT schemaname, relname, n_live_tup, n_dead_tup, vacuum_count,
  autovacuum_count, analyze_count, autoanalyze_count, last_vacuum,
  last_autovacuum, last_analyze, last_autoanalyze
FROM pg_stat_user_tables
WHERE schemaname = 'weekend'
ORDER BY relname;
```

### `:slot`

```sql
SELECT slot_name, plugin, active, active_pid, restart_lsn, confirmed_flush_lsn,
  wal_status, pg_size_pretty(pg_wal_lsn_diff(pg_current_wal_lsn(), restart_lsn)) AS retained_wal
FROM pg_replication_slots
WHERE slot_name = 'orders_cdc';
```

### `:orders`

```sql
SELECT count(*) AS committed_orders, min(committed_at) AS first_commit,
  max(committed_at) AS last_commit
FROM weekend.checkout_orders
WHERE run_id = :'run_id';
```

### `:deadtuples`

```sql
SELECT n_live_tup, n_dead_tup, vacuum_count, autovacuum_count,
  last_vacuum, last_autovacuum
FROM pg_stat_user_tables
WHERE schemaname = 'weekend' AND relname = 'user_sessions';
```

### `:vacuum`

```sql
SELECT pid, phase, heap_blks_total, heap_blks_scanned, dead_tuple_bytes
FROM pg_stat_progress_vacuum
WHERE relid = 'weekend.user_sessions'::regclass;
```

### `:horizon`

```sql
SELECT pid, application_name, state, backend_type, backend_xmin,
  backend_xid, greatest(age(backend_xid), age(backend_xmin)) AS xmin_age,
  round(extract(epoch FROM now() - xact_start)::numeric) AS transaction_age_s
FROM pg_stat_activity
WHERE (backend_xmin IS NOT NULL OR backend_xid IS NOT NULL) AND pid <> pg_backend_pid() AND backend_type <> 'autovacuum worker' AND (datname = current_database() OR datname IS NULL)
ORDER BY greatest(age(backend_xid), age(backend_xmin)) DESC;
```

### `:holders`

```sql
SELECT 'prepared transaction' AS kind, gid AS identity, age(transaction) AS xmin_age
FROM pg_prepared_xacts
WHERE database = current_database()
UNION ALL SELECT 'replication slot', slot_name, age(xmin)
FROM pg_replication_slots
WHERE xmin IS NOT NULL
ORDER BY xmin_age DESC;
```

### `:owners`

```sql
SELECT r.worker_run, r.owner, r.interruption, r.lifecycle, r.registry_version,
  r.restart_count, r.backend_pid, r.backend_start = a.backend_start AS same_backend_as_registered
FROM weekend.worker_registry r LEFT JOIN pg_stat_activity a ON a.pid = r.backend_pid
WHERE r.run_id = :'run_id'
ORDER BY r.registered_at;
```
