"""Sunday's independent Aurora reads: the slot, the session table and the horizon census.

Every function reads on the lane's own observer session (autocommit, so each statement sees
fresh statistics) and writes nothing except ``vacuum_pass`` (a VACUUM with index cleanup and
an ANALYZE of ``user_sessions``) and ``churn_marker`` (one empty transaction that takes an
xid). The census follows lane A of ``aurora_pg_scenarios.agenteats.events.superbowl``: every
backend holding a snapshot or a transaction ID in this database, plus the non-backend holders
(prepared transactions, replication slots with an ``xmin``), ordered by ``age()`` read in one
statement so the ages are comparable. A backend's horizon is the older of its ``backend_xmin``
and its ``backend_xid``: a READ COMMITTED session that wrote and sits idle holds the horizon
with its xid alone. Autovacuum workers are left out: they never hold the horizon.
"""

from __future__ import annotations

from typing import Any

from psycopg.rows import dict_row

SLOT = "orders_cdc"
SESSIONS = "weekend.user_sessions"
SLOT_SQL = """
SELECT s.slot_name, s.plugin, s.slot_type, s.database,
       s.database = current_database() AS database_matches, s.active, s.active_pid,
       s.restart_lsn::text AS restart_lsn, s.confirmed_flush_lsn::text AS confirmed_flush_lsn,
       s.wal_status, pg_current_wal_lsn()::text AS current_lsn,
       pg_wal_lsn_diff(pg_current_wal_lsn(), s.restart_lsn)::bigint AS retained_wal_bytes
  FROM pg_replication_slots s WHERE s.slot_name = %s
"""
STATS_SQL = """
SELECT n_live_tup, n_dead_tup, n_tup_upd, n_tup_del, vacuum_count, autovacuum_count,
       last_vacuum::text AS last_vacuum, last_autovacuum::text AS last_autovacuum
  FROM pg_stat_user_tables WHERE schemaname = 'weekend' AND relname = 'user_sessions'
"""
CENSUS_SQL = """
SELECT json_build_object(
  'marker_age', CASE WHEN %(marker)s::text IS NULL THEN NULL
                     ELSE age((%(marker)s::text)::xid8::xid)::bigint END,
  'backends', coalesce((
    SELECT json_agg(json_build_object(
             'pid', a.pid, 'application_name', a.application_name, 'state', a.state,
             'backend_type', a.backend_type, 'backend_start', a.backend_start::text,
             'xmin_age', greatest(age(a.backend_xid), age(a.backend_xmin))::bigint,
             'xact_seconds', extract(epoch FROM clock_timestamp() - a.xact_start)::bigint)
           ORDER BY greatest(age(a.backend_xid), age(a.backend_xmin)) DESC)
      FROM pg_stat_activity a
     WHERE (a.backend_xmin IS NOT NULL OR a.backend_xid IS NOT NULL)
       AND a.pid <> pg_backend_pid()
       AND a.backend_type <> 'autovacuum worker'
       AND (a.datname = current_database() OR a.datname IS NULL)), '[]'::json),
  'non_backend', coalesce((
    SELECT json_agg(h ORDER BY h.xmin_age DESC) FROM (
      SELECT 'prepared_transaction' AS kind, gid AS identity,
             age(transaction)::bigint AS xmin_age
        FROM pg_prepared_xacts WHERE database = current_database()
      UNION ALL
      SELECT 'replication_slot', slot_name, age(xmin)::bigint
        FROM pg_replication_slots WHERE xmin IS NOT NULL) h), '[]'::json)
) AS census
"""


DECODING_SQL = """
SELECT current_setting('wal_level') AS wal_level,
       (SELECT setting FROM pg_settings WHERE name = 'output_plugin_libraries') AS plugins
"""


def decoding_problem(connection: Any) -> str | None:
    """Why this server cannot decode ``orders_cdc`` with wal2json, or None when it can.

    PostgreSQL 18.6 and later decode only with the output plugins named in
    ``output_plugin_libraries`` (``pgoutput`` and ``test_decoding`` by default in community
    PostgreSQL; Aurora 18.6 also lists ``wal2json``); earlier
    minors have no such setting.
    """
    row = _one(connection, DECODING_SQL) or {}
    if row.get("wal_level") != "logical":
        return (
            f"Logical decoding is off (wal_level is {row.get('wal_level')}). On Aurora, set "
            "rds.logical_replication to 1 in the cluster parameter group and reboot the writer."
        )
    plugins = row.get("plugins")
    if plugins is not None:
        allowed = {name.strip().strip('"') for name in plugins.split(",")}
        if "wal2json" not in allowed:
            return (
                "This server decodes only with the output plugins in output_plugin_libraries "
                f"({plugins}); wal2json must be listed there before the live run can start."
            )
    return None


def _one(connection: Any, sql: str, parameters: Any = None) -> dict | None:
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(sql, parameters)
        return cursor.fetchone()


def slot(connection: Any) -> dict | None:
    """Return the ``orders_cdc`` slot row with its retained WAL, or None when it is absent."""
    return _one(connection, SLOT_SQL, (SLOT,))


def session_stats(connection: Any, *, analyze: bool = True) -> dict:
    """Return ``user_sessions`` tuple and vacuum statistics, after an ANALYZE by default.

    The dead-tuple count is statistical: ANALYZE refreshes the estimate, and the census
    and the vacuum counters are what the checks relate it to.
    """
    if analyze:
        connection.execute(f"ANALYZE {SESSIONS}")
    row = _one(connection, STATS_SQL)
    return dict(row) if row else {}


def vacuum_pass(connection: Any) -> dict:
    """Run one VACUUM of ``user_sessions`` and return the statistics after it.

    ``INDEX_CLEANUP ON`` because a plain VACUUM skips index vacuuming when under 2% of the
    table's pages hold dead items, and the line pointers it then leaves are counted as dead by
    the ANALYZE after it. A table an earlier run bloated is that case: on Aurora a healthy
    start's VACUUM left 5,251 of them with nothing holding the horizon. A held horizon still
    leaves its tuples, which are not yet dead to every snapshot.
    """
    connection.execute(f"VACUUM (INDEX_CLEANUP ON) {SESSIONS}")
    return session_stats(connection)


def churn_marker(connection: Any) -> str:
    """Take and commit one transaction ID after the holder's snapshot; return it as text.

    The horizon counts as released only once every remaining snapshot is newer than this.
    """
    row = _one(connection, "SELECT pg_current_xact_id()::text AS xid")
    if row is None:
        raise RuntimeError("The database returned no transaction ID.")
    return str(row["xid"])


PRESENT_SQL = """
SELECT count(*) AS n FROM pg_stat_activity
 WHERE pid = %(pid)s
   AND (%(started)s::timestamptz IS NULL OR backend_start = %(started)s::timestamptz)
"""


def census(
    connection: Any,
    marker: str | None = None,
    holder_pid: int | None = None,
    holder_start: str | None = None,
) -> dict:
    """Read every horizon holder, oldest first, with the churn marker's age beside them.

    Args:
        connection: The observer session.
        marker: The churn marker transaction ID, or None before one exists.
        holder_pid: The registered export's pid, recorded beside the census.
        holder_start: The export's ``backend_start`` (ISO 8601); a reused pid with another
            start is not the holder.

    Returns:
        ``marker_age``, ``backends``, ``non_backend``, ``holder_pid`` and
        ``holder_pid_present`` (the holder's own session is still connected).
    """
    connection.execute("SELECT pg_stat_clear_snapshot()")
    row = _one(connection, CENSUS_SQL, {"marker": marker})
    result = dict(row["census"]) if row else {"backends": [], "non_backend": []}
    result["holder_pid"] = holder_pid
    present = _one(connection, PRESENT_SQL, {"pid": holder_pid, "started": holder_start})
    result["holder_pid_present"] = bool(present and present["n"])
    return result


def oldest_holder(result: dict) -> dict | None:
    """Return the oldest holder in a census, backend or not, or None when nothing holds."""
    holders = [*result["backends"], *result["non_backend"]]
    return max(holders, key=lambda row: int(row["xmin_age"])) if holders else None


def holder_name(holder: dict) -> str:
    """One census holder in words: a backend by pid, application and state, how long its
    transaction has been open; a prepared transaction or slot by its kind and name."""
    if "pid" not in holder:
        return f"{str(holder['kind']).replace('_', ' ')} {holder['identity']}"
    name = holder.get("application_name") or holder.get("backend_type") or "a session"
    seconds = holder.get("xact_seconds")
    open_for = "" if seconds is None else f", transaction open {seconds} s"
    return f"pid {holder['pid']} ({name}, {holder.get('state') or 'no state'}{open_for})"


def database_now(connection: Any) -> str:
    """The database's clock, so lane boundaries compare with ``committed_at`` directly."""
    row = _one(connection, "SELECT clock_timestamp() AS now")
    if row is None:
        raise RuntimeError("The database returned no time.")
    return str(row["now"].isoformat())


def committed_orders(connection: Any, run_id: str) -> list[dict]:
    """Return every committed order of the run with its schema version, oldest first."""
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            "SELECT order_id, event_id, schema_version, committed_at::text AS committed_at "
            "FROM weekend.checkout_orders WHERE run_id = %s ORDER BY committed_at",
            (run_id,),
        )
        return list(cursor.fetchall())


def registry(connection: Any, run_id: str) -> list[dict]:
    """Return the run's worker registry rows."""
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            "SELECT worker_run, owner, interruption, lifecycle, registry_version, restart_count, "
            "backend_pid, backend_start::text AS backend_start "
            "FROM weekend.worker_registry WHERE run_id = %s ORDER BY registered_at",
            (run_id,),
        )
        return list(cursor.fetchall())
