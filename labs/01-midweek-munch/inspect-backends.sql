-- Reference for the optional advanced exercise: write your SELECT first.
-- Inspect the writer directly. No session termination or parameter changes.
\set ON_ERROR_STOP on
\pset pager off
BEGIN READ ONLY;
SELECT clock_timestamp() AS observed_at, pid, application_name, client_addr,
       backend_start, state, state_change, xact_start,
       wait_event_type, wait_event
FROM pg_stat_activity
WHERE application_name IN ('menu-app-service', 'checkout-service', 'checkout-probe')
  AND usename = current_user
ORDER BY application_name, backend_start, pid;
COMMIT;

-- client_addr identifies the database's peer (the Proxy), not the end customer.
-- ClientRead means waiting for a client command. It does not establish pinning.
-- There is no pg_stat_activity column that identifies a Proxy pin.
