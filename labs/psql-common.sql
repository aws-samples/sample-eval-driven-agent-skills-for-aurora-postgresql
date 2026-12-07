-- Named queries every lab's psql session shares, loaded by labs/<NN-lab>/psqlrc.
-- Each is one psql variable holding one complete read-only statement: type :name to run it.
-- A value is one line because a psql backslash command ends at the line break. Ages use now(),
-- the statement's own start in autocommit (clock_timestamp() is outside the agent's read-only
-- guard, which these queries stay inside); inside a BEGIN you typed, ages count from its start.
\set sessions 'SELECT application_name, usename, state, wait_event_type, wait_event, count(*) AS sessions FROM pg_stat_activity WHERE backend_type = ''client backend'' AND datname = current_database() AND pid <> pg_backend_pid() GROUP BY application_name, usename, state, wait_event_type, wait_event ORDER BY sessions DESC, application_name, state;'
\set waits 'SELECT pid, application_name, state, wait_event_type, wait_event, round(extract(epoch FROM now() - query_start)::numeric, 1) AS query_age_s, left(query, 80) AS query FROM pg_stat_activity WHERE state = ''active'' AND backend_type = ''client backend'' AND pid <> pg_backend_pid() ORDER BY query_start;'
\set blockers 'SELECT w.pid AS blocked_pid, w.application_name AS blocked_app, b.pid AS blocker_pid, b.application_name AS blocker_app, b.state AS blocker_state, round(extract(epoch FROM now() - b.xact_start)::numeric, 1) AS blocker_xact_age_s, left(b.query, 60) AS blocker_query FROM pg_stat_activity w CROSS JOIN LATERAL unnest(pg_blocking_pids(w.pid)) AS blocking(pid) JOIN pg_stat_activity b ON b.pid = blocking.pid ORDER BY blocker_xact_age_s DESC NULLS LAST, w.pid;'
\set longest 'SELECT pid, application_name, state, round(extract(epoch FROM now() - xact_start)::numeric, 1) AS xact_age_s, backend_xid, backend_xmin, left(query, 60) AS last_query FROM pg_stat_activity WHERE datname = current_database() AND xact_start IS NOT NULL AND pid <> pg_backend_pid() ORDER BY xact_start LIMIT 10;'

-- :statements needs the pg_stat_statements extension; say so when it is missing.
SELECT EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'pg_stat_statements') AS has_statements \gset
\if :has_statements
  \set statements 'SELECT calls, round(total_exec_time::numeric, 1) AS total_ms, round(mean_exec_time::numeric, 2) AS mean_ms, rows, left(query, 100) AS query FROM pg_stat_statements WHERE dbid = (SELECT oid FROM pg_database WHERE datname = current_database()) ORDER BY total_exec_time DESC LIMIT 10;'
\else
  \set statements 'SELECT ''pg_stat_statements is not installed in this database'' AS statements;'
\endif
\unset has_statements
