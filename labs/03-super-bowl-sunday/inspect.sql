-- Run from the Code Editor with psql -X -v run_id=YOUR_RUN_ID -f this-file.
-- Read-only: one census of both Sunday mechanisms on the writer. It never drops the slot,
-- ends a session, vacuums or changes a setting.
\set ON_ERROR_STOP on
\pset pager off

BEGIN READ ONLY;
SELECT clock_timestamp() AS observed_at, current_database(), current_user,
       pg_is_in_recovery() AS connected_to_reader;

-- The CDC forwarder: is the slot there, is anyone reading it, how far behind is it?
SELECT slot_name, plugin, active, active_pid, restart_lsn, confirmed_flush_lsn, wal_status,
       pg_size_pretty(pg_wal_lsn_diff(pg_current_wal_lsn(), restart_lsn)) AS retained_wal
FROM pg_replication_slots
WHERE slot_name = 'orders_cdc';

-- Orders committed in this run, oldest and newest.
SELECT count(*) AS committed_orders, min(committed_at) AS first_commit,
       max(committed_at) AS last_commit
FROM weekend.checkout_orders
WHERE run_id = :'run_id';

-- The session table: dead tuples against the vacuums that ran.
SELECT n_live_tup, n_dead_tup, vacuum_count, autovacuum_count, last_vacuum, last_autovacuum
FROM pg_stat_user_tables
WHERE schemaname = 'weekend' AND relname = 'user_sessions';

SELECT pid, phase, heap_blks_total, heap_blks_scanned, dead_tuple_bytes
FROM pg_stat_progress_vacuum
WHERE relid = 'weekend.user_sessions'::regclass;

-- The horizon census: every snapshot or transaction-ID holder in this database, oldest
-- first (a session that wrote holds the horizon with its xid alone). The holder's
-- kind decides the action: only an idle-in-transaction backend is asked, through its
-- owner, to end its transaction.
SELECT pid, application_name, state, backend_type, backend_xmin, backend_xid,
       greatest(age(backend_xid), age(backend_xmin)) AS xmin_age,
       clock_timestamp() - xact_start AS transaction_age
FROM pg_stat_activity
WHERE (backend_xmin IS NOT NULL OR backend_xid IS NOT NULL) AND pid <> pg_backend_pid()
  AND backend_type <> 'autovacuum worker'
  AND (datname = current_database() OR datname IS NULL)
ORDER BY greatest(age(backend_xid), age(backend_xmin)) DESC;

-- Holders that are not backends: never ended by this lab, only reported.
SELECT 'prepared transaction' AS kind, gid AS identity, age(transaction) AS xmin_age
FROM pg_prepared_xacts WHERE database = current_database()
UNION ALL
SELECT 'replication slot', slot_name, age(xmin)
FROM pg_replication_slots WHERE xmin IS NOT NULL
ORDER BY xmin_age DESC;

-- Who owns what: the registry each owner wrote for its own session.
SELECT worker_run, owner, interruption, lifecycle, registry_version, restart_count, backend_pid,
       backend_start
FROM weekend.worker_registry
WHERE run_id = :'run_id'
ORDER BY registered_at;
COMMIT;
