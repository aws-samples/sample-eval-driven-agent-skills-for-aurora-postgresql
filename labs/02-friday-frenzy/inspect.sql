-- Run from the Code Editor with psql -X -v run_id=YOUR_RUN_ID -f this-file.
-- These queries read the writer directly: the lock graph, the blocker's age and state, the
-- trusted worker registry and each restaurant's committed checkouts. They never terminate
-- a session or change a setting; only live friday controls do that, through the Gateway.
\set ON_ERROR_STOP on
\pset pager off

BEGIN READ ONLY;
SELECT clock_timestamp() AS observed_at, current_database(), current_user,
       pg_is_in_recovery() AS connected_to_reader;

-- The lock graph: every waiting checkout and whoever it waits for, plus the owners.
SELECT pid, application_name, state, wait_event_type, wait_event,
       pg_blocking_pids(pid) AS blocked_by, backend_start,
       round(extract(epoch FROM clock_timestamp() - xact_start)::numeric, 1)
         AS transaction_seconds,
       left(query, 80) AS query
FROM pg_stat_activity
WHERE datname = current_database()
  AND (wait_event_type = 'Lock'
       OR application_name IN ('payout-job:weekly', 'eta-recompute'))
ORDER BY xact_start NULLS LAST, pid;

-- Locks on the merchants table. The first waiter's own wait is not here: it is on a transaction ID.
SELECT l.pid, l.locktype, l.mode, l.granted, a.application_name, a.state
FROM pg_locks l JOIN pg_stat_activity a USING (pid)
WHERE l.relation = 'weekend.merchants'::regclass
ORDER BY l.granted DESC, l.pid;

-- Ownership comes from the registry, matched by pid AND backend start time, never by name.
SELECT r.worker_run, r.owner, r.interruption, r.lifecycle, r.registry_version,
       r.restart_count, r.backend_pid,
       r.backend_start = a.backend_start AS same_backend_as_registered
FROM weekend.worker_registry r
LEFT JOIN pg_stat_activity a ON a.pid = r.backend_pid
WHERE r.run_id = :'run_id'
ORDER BY r.registered_at;

-- Committed checkouts per restaurant in this run. Failed checkouts leave no row.
SELECT merchant_id, count(*) AS committed_orders,
       max(committed_at) AS last_commit
FROM weekend.checkout_orders
WHERE run_id = :'run_id'
GROUP BY merchant_id
ORDER BY merchant_id;

-- What the payout job owes, and what it has recorded as complete.
SELECT o.merchant_id, o.period_id, o.chunk_id, o.amount_minor, o.currency,
       c.provider_receipt_id IS NOT NULL AS recorded_complete
FROM weekend.settlement_obligations o
LEFT JOIN weekend.settlement_completions c USING (run_id, merchant_id, period_id, chunk_id)
WHERE o.run_id = :'run_id';
COMMIT;

-- The provider's ledger is not in the database: live friday inspect reads it through the
-- provider's own API. Until you read it, the in-flight payment's outcome is unknown.
