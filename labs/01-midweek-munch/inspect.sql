-- Run from the Code Editor with psql -X -v run_id=YOUR_RUN_ID -f this-file.
-- These queries inspect the writer directly so diagnosis still works when the
-- Proxy is saturated. They do not terminate sessions or change global settings.
\set ON_ERROR_STOP on
\pset pager off

BEGIN READ ONLY;
SELECT clock_timestamp() AS observed_at, current_database(), current_user,
       pg_is_in_recovery() AS connected_to_reader;

SHOW max_connections;

SELECT application_name, state, wait_event_type, wait_event, count(*) AS sessions
FROM pg_stat_activity
WHERE application_name IN ('menu-app-service', 'checkout-service', 'checkout-probe')
  AND usename = current_user
GROUP BY application_name, state, wait_event_type, wait_event
ORDER BY application_name, state;

SELECT service, version, redundant_set, count(*) AS committed_orders,
       min(committed_at) AS first_commit, max(committed_at) AS last_commit
FROM midweek.checkout_orders
WHERE run_id = :'run_id'
GROUP BY service, version, redundant_set
ORDER BY service, version;
COMMIT;
