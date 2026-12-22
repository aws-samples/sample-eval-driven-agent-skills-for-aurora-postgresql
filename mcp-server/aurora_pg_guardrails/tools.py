"""The diagnostic and remediation tools exposed by the MCP server.

Each tool composes a specific, known-safe statement (or a small fixed set of
them), runs it through an injected executor, and returns a structured result.
The tools see into Layers 3-4 — application and system/runtime state such as
``pg_stat_activity``, ``backend_xmin``, dead tuples, and lock trees — that a
control-plane / CloudWatch view cannot reach.

Design notes:

* Tools never talk to a database directly. They call ``executor.run(sql)``,
  where ``executor`` is expected to be a
  :class:`~aurora_pg_guardrails.executor.GuardedExecutor` so the allowlist
  gates every statement. This makes the whole layer testable with a fake
  executor and keeps AWS/secret coupling out of the shipped code.
* Read tools issue only fixed catalog queries — no caller input is
  interpolated. Mutating tools (``create_index``, ``run_vacuum``) validate
  every identifier first and prefer online, reversible operations.
* Terminating a backend is **escalation-only**: ``recommend_terminate_backend``
  returns an identity- and transaction-bound approval target, never executable
  bare-PID SQL, and never executes the termination.
"""

from __future__ import annotations

import math

from aurora_pg_guardrails.executor import SqlExecutor
from aurora_pg_guardrails.validation import (
    validate_column_list,
    validate_identifier,
    validate_index_type,
    validate_vacuum_type,
)

# ---------------------------------------------------------------------------
# Small row helpers — rows are dicts keyed by column name
# ---------------------------------------------------------------------------


def _num(value) -> float | None:
    """Best-effort float coercion for a column value; None if not numeric."""
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------------------
# READ-ONLY DIAGNOSTIC TOOLS (Layer 4 — system/runtime state)
# ---------------------------------------------------------------------------

_VACUUM_TABLES_SQL = """
SELECT
    s.schemaname,
    s.relname                                       AS table_name,
    s.n_live_tup,
    s.n_dead_tup,
    CASE WHEN s.n_live_tup > 0
         THEN round((s.n_dead_tup::numeric / s.n_live_tup * 100), 2)
         ELSE 0 END                                 AS dead_tuple_ratio,
    s.last_vacuum,
    s.last_autovacuum,
    s.last_analyze,
    s.last_autoanalyze,
    s.vacuum_count,
    s.autovacuum_count,
    pg_size_pretty(pg_total_relation_size(
        quote_ident(s.schemaname) || '.' || quote_ident(s.relname)
    ))                                              AS total_size,
    age(c.relfrozenxid)                             AS xid_age
FROM pg_stat_user_tables s
JOIN pg_class c
    ON  c.relname = s.relname
    AND c.relnamespace = (
        SELECT oid FROM pg_namespace WHERE nspname = s.schemaname
    )
ORDER BY s.n_dead_tup DESC
LIMIT 50
"""

_VACUUM_WRAPAROUND_SQL = """
SELECT
    datname,
    age(datfrozenxid)                                AS xid_age,
    current_setting('autovacuum_freeze_max_age')::bigint AS freeze_max_age,
    round(
        age(datfrozenxid)::numeric
        / current_setting('autovacuum_freeze_max_age')::numeric * 100, 2
    ) AS pct_toward_wraparound
FROM pg_database
WHERE datname = current_database()
"""

_VACUUM_AUTOVAC_SQL = """
SELECT name, setting, unit, short_desc
FROM pg_settings
WHERE name LIKE 'autovacuum%'
ORDER BY name
"""


def get_vacuum_status(executor: SqlExecutor) -> dict:
    """Vacuum health: dead tuples, bloat ratio, and XID-wraparound risk.

    Reads ``pg_stat_user_tables`` (per-table dead-tuple counts and last vacuum
    times), ``pg_database`` (transaction-ID age toward wraparound), and the
    autovacuum settings. Read-only.
    """
    tables = executor.run(_VACUUM_TABLES_SQL)
    wraparound = executor.run(_VACUUM_WRAPAROUND_SQL)
    settings = executor.run(_VACUUM_AUTOVAC_SQL)

    # 20% mirrors PostgreSQL's *default* autovacuum_vacuum_scale_factor (0.2): a table
    # crossing that ratio is one autovacuum should already have caught under stock settings,
    # so exceeding it flags either a cluster that has raised the scale factor or a table where
    # autovacuum is falling behind. This threshold is hardcoded rather than read from
    # ``settings`` above, which already fetches the live autovacuum_vacuum_scale_factor for
    # this cluster — if a workshop cluster has overridden the default, compare
    # ``dead_tuple_ratio`` against that fetched value (as a fraction * 100) instead of the
    # literal 20 here.
    high_bloat = sum(1 for t in tables if (_num(t.get("dead_tuple_ratio")) or 0) > 20)
    wrap_risk = "LOW"
    for w in wraparound:
        if (_num(w.get("pct_toward_wraparound")) or 0) > 75:
            wrap_risk = "HIGH"

    return {
        "tables": tables,
        "wraparound_risk": wraparound,
        "autovacuum_settings": settings,
        "summary": {
            "tables_with_high_bloat": high_bloat,
            "wraparound_risk": wrap_risk,
        },
    }


_INDEX_UNUSED_SQL = """
SELECT s.schemaname, s.relname AS table_name, s.indexrelname AS index_name,
       s.idx_scan,
       pg_size_pretty(pg_relation_size(s.indexrelid)) AS index_size,
       pg_relation_size(s.indexrelid) AS index_size_bytes
FROM pg_stat_user_indexes s
JOIN pg_index i ON i.indexrelid = s.indexrelid
WHERE s.idx_scan = 0
  AND NOT i.indisprimary
  AND NOT i.indisunique
ORDER BY pg_relation_size(s.indexrelid) DESC
LIMIT 20
"""

# The three thresholds below (seq_scan > 3, n_live_tup > 500, seq_scan_ratio > 0.5) are
# pragmatic noise-floor heuristics, not values derived from measured evidence:
#   - ``seq_scan > 3`` excludes tables sampled only once or twice since the last stats
#     reset, where a handful of scans is too little signal to call a pattern.
#   - ``n_live_tup > 500`` excludes tables small enough that PostgreSQL's planner correctly
#     prefers a sequential scan over an index scan regardless of selectivity (a scan over a
#     handful of pages is cheaper than an index probe plus heap fetch) — flagging these as
#     "missing an index" would be a false positive.
#   - ``seq_scan_ratio > 0.5`` requires sequential scans to be the *majority* of a table's
#     reads, not merely present, so an occasional maintenance scan doesn't trigger a
#     recommendation on an otherwise well-indexed table.
# Retune these for your workload if tables that are known to need an index aren't
# surfacing (loosen the thresholds) or if small/rarely-touched tables are showing up as
# false positives (tighten them) — there is no cluster-specific evidence collected
# elsewhere in this module that would justify a different starting point.
# A table that already has one secondary index is still flagged: the index it has may
# not cover the column the dominant statement filters, which is exactly the
# missing-index case. The per-table index list that accompanies each flagged table is
# what lets a reader decide.
_INDEX_MISSING_SQL = """
SELECT s.schemaname, s.relname AS table_name, s.seq_scan, s.idx_scan,
       CASE WHEN (s.seq_scan + s.idx_scan) > 0
            THEN round(s.seq_scan::numeric / (s.seq_scan + s.idx_scan) * 100, 2)
            ELSE 0 END AS seq_scan_ratio,
       s.n_live_tup,
       pg_size_pretty(pg_total_relation_size(
           quote_ident(s.schemaname) || '.' || quote_ident(s.relname)
       )) AS table_size
FROM pg_stat_user_tables s
WHERE s.seq_scan > 3
  AND s.n_live_tup > 500
  AND (s.seq_scan::float / GREATEST(s.seq_scan + s.idx_scan, 1)) > 0.5
ORDER BY s.seq_scan DESC
LIMIT 20
"""

_INDEX_DUPLICATE_SQL = """
SELECT a_cls.relname AS index1,
       b_cls.relname AS index2,
       t_cls.relname AS table_name,
       pg_size_pretty(pg_relation_size(a.indexrelid)) AS index1_size,
       pg_size_pretty(pg_relation_size(b.indexrelid)) AS index2_size
FROM pg_index a
JOIN pg_index b
    ON  a.indrelid = b.indrelid
    AND a.indexrelid < b.indexrelid
    AND a.indkey::text = b.indkey::text
JOIN pg_class a_cls ON a_cls.oid = a.indexrelid
JOIN pg_class b_cls ON b_cls.oid = b.indexrelid
JOIN pg_class t_cls ON t_cls.oid = a.indrelid
JOIN pg_namespace n ON n.oid = t_cls.relnamespace
WHERE n.nspname = 'public'
  AND a.indnkeyatts = b.indnkeyatts
  AND a.indisunique = b.indisunique
  AND a.indisexclusion = b.indisexclusion
  AND a.indnullsnotdistinct = b.indnullsnotdistinct
  AND a.indclass = b.indclass
  AND a.indcollation = b.indcollation
  AND a.indoption = b.indoption
  AND a.indexprs IS NOT DISTINCT FROM b.indexprs
  AND a.indpred IS NOT DISTINCT FROM b.indpred
  AND a_cls.relam = b_cls.relam
LIMIT 20
"""

_TABLE_INDEXES_SQL_TEMPLATE = """
SELECT s.indexrelname AS index_name, s.idx_scan, i.indisvalid AS is_valid,
       pg_get_indexdef(s.indexrelid) AS definition
FROM pg_stat_user_indexes s
JOIN pg_index i ON i.indexrelid = s.indexrelid
WHERE s.schemaname = '{schema}' AND s.relname = '{table}'
ORDER BY s.indexrelname
"""


def index_columns(definition: str) -> list[str]:
    """The key expressions of an index, in order, from a ``pg_get_indexdef`` string.

    Reads the first parenthesised group after ``USING``, so ``INCLUDE (...)`` and
    ``WHERE (...)`` clauses never leak in. Splits on top-level commas only, so
    ``lower(sku)`` stays one expression, and trailing modifiers such as ``DESC``
    or ``NULLS LAST`` are dropped.
    """
    marker = definition.find(" USING ")
    start = definition.find("(", marker if marker >= 0 else 0)
    if start < 0:
        return []
    depth, end = 0, start
    for end in range(start, len(definition)):
        depth += definition[end] == "("
        depth -= definition[end] == ")"
        if depth == 0:
            break
    parts: list[str] = []
    depth, current = 0, ""
    for char in definition[start + 1 : end]:
        depth += char == "("
        depth -= char == ")"
        if char == "," and depth == 0:
            parts.append(current)
            current = ""
        else:
            current += char
    parts.append(current)
    return [_key_expression(part) for part in parts if part.strip()]


def _key_expression(part: str) -> str:
    """One key expression without its sort modifiers: ``lower(sku) DESC`` -> ``lower(sku)``."""
    text = part.strip()
    if "(" not in text:
        return text.split(" ")[0]
    depth = 0
    for index, char in enumerate(text):
        depth += char == "("
        depth -= char == ")"
        if depth == 0 and char == ")":
            return text[: index + 1]
    return text


def _table_indexes(executor: SqlExecutor, schema: str, table: str) -> list[dict]:
    validate_identifier(schema, qualified=False, label="schema")
    validate_identifier(table, qualified=False, label="table")
    rows = executor.run(_TABLE_INDEXES_SQL_TEMPLATE.format(schema=schema, table=table))
    return [
        {
            "index_name": row.get("index_name"),
            "columns": index_columns(str(row.get("definition") or "")),
            "idx_scan": row.get("idx_scan"),
            "is_valid": row.get("is_valid"),
        }
        for row in rows
    ]


def get_index_usage(executor: SqlExecutor) -> dict:
    """Index health: unused indexes, tables that appear to need one, and dupes.

    Reads ``pg_stat_user_indexes`` / ``pg_stat_user_tables`` / ``pg_index``.
    The "missing" heuristic flags tables whose reads are mostly sequential scans,
    whether or not they already have a secondary index, and lists each flagged
    table's indexes with their columns so a reader can see what is not covered.
    Read-only.
    """
    unused = executor.run(_INDEX_UNUSED_SQL)
    flagged = executor.run(_INDEX_MISSING_SQL)
    duplicates = executor.run(_INDEX_DUPLICATE_SQL)
    for row in flagged:
        schema = str(row.get("schemaname") or "public")
        table = str(row.get("table_name") or "")
        row["indexes"] = _table_indexes(executor, schema, table) if table else []
    return {
        "unused_indexes": unused,
        "tables_needing_indexes": flagged,
        "duplicate_indexes": duplicates,
    }


_INVALID_INDEXES_SQL = """
WITH invalid_idx AS (
    SELECT
        i.indexrelid,
        i.indrelid,
        n.nspname   AS schema_name,
        ic.relname  AS index_name,
        tc.relname  AS table_name,
        tc.relkind  AS table_relkind,
        ic.relkind  AS index_relkind,
        i.indisvalid,
        i.indisready
    FROM pg_index i
    JOIN pg_class ic ON ic.oid = i.indexrelid
    JOIN pg_class tc ON tc.oid = i.indrelid
    JOIN pg_namespace n ON n.oid = tc.relnamespace
    WHERE NOT i.indisvalid
      AND n.nspname NOT IN ('pg_catalog', 'information_schema')
),
parent_cols AS (
    SELECT
        iv.indexrelid,
        array_agg(att.attname ORDER BY u.ord) AS col_names
    FROM invalid_idx iv
    JOIN pg_index i ON i.indexrelid = iv.indexrelid
    JOIN unnest(i.indkey) WITH ORDINALITY AS u(attnum, ord) ON true
    JOIN pg_attribute att
      ON att.attrelid = iv.indrelid AND att.attnum = u.attnum
    WHERE u.attnum <> 0
      AND u.ord <= i.indnkeyatts
    GROUP BY iv.indexrelid
),
partitions AS (
    SELECT
        iv.indexrelid AS parent_indexrelid,
        inh.inhrelid  AS child_table_oid
    FROM invalid_idx iv
    JOIN pg_inherits inh ON inh.inhparent = iv.indrelid
),
child_index_cols AS (
    SELECT
        p.parent_indexrelid,
        p.child_table_oid,
        ci.indexrelid AS child_indexrelid,
        cic.relname   AS child_index_name,
        array_agg(ca.attname ORDER BY cu.ord) AS col_names
    FROM partitions p
    JOIN pg_index ci
      ON ci.indrelid = p.child_table_oid
     AND ci.indisvalid
     AND ci.indisready
    JOIN pg_class cic ON cic.oid = ci.indexrelid
    JOIN unnest(ci.indkey) WITH ORDINALITY AS cu(attnum, ord) ON true
    JOIN pg_attribute ca
      ON ca.attrelid = p.child_table_oid
     AND ca.attnum = cu.attnum
    WHERE cu.attnum <> 0
      AND cu.ord <= ci.indnkeyatts
    GROUP BY
        p.parent_indexrelid,
        p.child_table_oid,
        ci.indexrelid,
        cic.relname
),
matching_child_indexes AS (
    SELECT
        cic.parent_indexrelid,
        cic.child_table_oid,
        cic.child_indexrelid,
        cic.child_index_name,
        EXISTS (
            SELECT 1
            FROM pg_inherits index_inheritance
            WHERE index_inheritance.inhparent = cic.parent_indexrelid
              AND index_inheritance.inhrelid = cic.child_indexrelid
        ) AS attached_to_parent
    FROM child_index_cols cic
    JOIN parent_cols pc
      ON pc.indexrelid = cic.parent_indexrelid
     AND pc.col_names = cic.col_names
),
child_summary AS (
    SELECT
        p.parent_indexrelid,
        count(DISTINCT p.child_table_oid) AS partition_count,
        count(DISTINCT m.child_table_oid) AS children_with_matching_local_index,
        count(DISTINCT m.child_indexrelid) FILTER (
            WHERE m.attached_to_parent
        ) AS attached_child_index_count,
        string_agg(
            DISTINCT m.child_index_name,
            ', ' ORDER BY m.child_index_name
        ) FILTER (
            WHERE NOT m.attached_to_parent
        ) AS unattached_matching_indexes
    FROM partitions p
    LEFT JOIN matching_child_indexes m
      ON m.parent_indexrelid = p.parent_indexrelid
     AND m.child_table_oid = p.child_table_oid
    GROUP BY p.parent_indexrelid
)
SELECT
    iv.schema_name,
    iv.table_name,
    iv.index_name,
    iv.indisvalid,
    iv.indisready,
    (iv.table_relkind = 'p')  AS on_partitioned_parent,
    (iv.index_relkind = 'I')  AS index_is_partitioned,
    array_to_string(pc.col_names, ', ')                 AS index_columns,
    COALESCE(cs.partition_count, 0)                     AS partition_count,
    COALESCE(cs.children_with_matching_local_index, 0)  AS children_with_matching_local_index,
    COALESCE(cs.attached_child_index_count, 0)          AS attached_child_index_count,
    COALESCE(cs.unattached_matching_indexes, '')        AS unattached_matching_indexes
FROM invalid_idx iv
LEFT JOIN parent_cols pc ON pc.indexrelid = iv.indexrelid
LEFT JOIN child_summary cs ON cs.parent_indexrelid = iv.indexrelid
ORDER BY on_partitioned_parent DESC, iv.table_name, iv.index_name
LIMIT 50
"""


def get_invalid_indexes(executor: SqlExecutor) -> dict:
    """Indexes marked ``indisvalid = false``, with partitioned-parent context.

    For each invalid partitioned index, reports total partitions, partitions
    with a valid same-column local index, how many of those indexes are attached
    dependencies of the parent, and the names of matching indexes still
    unattached. Dropping the parent also drops attached child indexes; independent
    matching indexes survive. Read-only.
    """
    rows = executor.run(_INVALID_INDEXES_SQL)

    partitioned_parents = [r for r in rows if r.get("on_partitioned_parent")]
    fully_covered = [
        r
        for r in partitioned_parents
        if (_num(r.get("partition_count")) or 0) > 0
        and (_num(r.get("children_with_matching_local_index")) or 0)
        >= (_num(r.get("partition_count")) or 0)
    ]
    with_drop_dependencies = [
        r for r in partitioned_parents if (_num(r.get("attached_child_index_count")) or 0) > 0
    ]
    return {
        "invalid_indexes": rows,
        "summary": {
            "total_invalid": len(rows),
            "on_partitioned_parents": len(partitioned_parents),
            "fully_covered_partitioned_parents": len(fully_covered),
            "parents_with_attached_child_indexes": len(with_drop_dependencies),
        },
        "drop_warning": (
            "Dropping a partitioned parent index also drops child indexes "
            "ATTACHED to it; independent child indexes survive. Inspect "
            "attached_child_index_count and unattached_matching_indexes before "
            "any change. If all partitions are covered, escalate the choice to "
            "leave the incomplete metadata or ATTACH the remaining matching "
            "indexes so PostgreSQL can validate the parent."
        ),
    }


_FK_INDEX_GAPS_SQL = """
WITH fk_cols AS (
    SELECT
        con.oid AS constraint_oid,
        n.nspname AS schemaname,
        child.relname AS table_name,
        con.conname AS constraint_name,
        array_agg(att.attname ORDER BY u.ord) AS fk_columns,
        parent.relname AS referenced_table
    FROM pg_constraint con
    JOIN pg_class child ON child.oid = con.conrelid
    JOIN pg_namespace n ON n.oid = child.relnamespace
    JOIN pg_class parent ON parent.oid = con.confrelid
    JOIN unnest(con.conkey) WITH ORDINALITY AS u(attnum, ord) ON true
    JOIN pg_attribute att
      ON att.attrelid = child.oid
     AND att.attnum = u.attnum
    WHERE con.contype = 'f'
      AND n.nspname NOT IN ('pg_catalog', 'information_schema')
    GROUP BY con.oid, n.nspname, child.relname, con.conname, parent.relname
),
supporting_indexes AS (
    SELECT
        fk.constraint_oid,
        idx_cls.relname AS index_name,
        array_agg(att.attname ORDER BY u.ord) AS index_leading_columns
    FROM fk_cols fk
    JOIN pg_class child
      ON child.relname = fk.table_name
    JOIN pg_namespace n
      ON n.oid = child.relnamespace
     AND n.nspname = fk.schemaname
    JOIN pg_index idx
      ON idx.indrelid = child.oid
    JOIN pg_class idx_cls
      ON idx_cls.oid = idx.indexrelid
    JOIN unnest(idx.indkey) WITH ORDINALITY AS u(attnum, ord)
      ON u.ord <= array_length(fk.fk_columns, 1)
    JOIN pg_attribute att
      ON att.attrelid = child.oid
     AND att.attnum = u.attnum
    WHERE idx.indisvalid
      AND idx.indisready
      AND idx.indpred IS NULL
    GROUP BY fk.constraint_oid, idx_cls.relname, fk.fk_columns
    HAVING array_agg(att.attname ORDER BY u.ord) = fk.fk_columns
)
SELECT
    fk.schemaname,
    fk.table_name,
    fk.constraint_name,
    array_to_string(fk.fk_columns, ', ') AS fk_columns,
    fk.referenced_table,
    s.n_live_tup,
    s.seq_scan,
    s.idx_scan,
    CASE WHEN si.index_name IS NULL THEN false ELSE true END AS has_supporting_index,
    si.index_name AS supporting_index
FROM fk_cols fk
LEFT JOIN supporting_indexes si
  ON si.constraint_oid = fk.constraint_oid
LEFT JOIN pg_stat_user_tables s
  ON s.schemaname = fk.schemaname
 AND s.relname = fk.table_name
WHERE si.index_name IS NULL
ORDER BY s.n_live_tup DESC NULLS LAST, fk.table_name
LIMIT 50
"""


def get_fk_index_gaps(executor: SqlExecutor) -> dict:
    """Foreign-key constraints whose child columns lack a supporting index.

    This is more specific than the generic sequential-scan heuristic in
    ``get_index_usage``: it proves a real FK constraint exists and checks that
    its constrained columns are the leading columns of some valid, ready index.
    Read-only.
    """
    gaps = executor.run(_FK_INDEX_GAPS_SQL)
    large_gaps = sum(1 for g in gaps if (_num(g.get("n_live_tup")) or 0) > 500)
    return {
        "foreign_key_index_gaps": gaps,
        "summary": {
            "gaps": len(gaps),
            "large_table_gaps": large_gaps,
        },
    }


_LOCK_BLOCKING_SQL = """
SELECT
    blocked_locks.pid     AS blocked_pid,
    blocked_act.usename   AS blocked_user,
    blocked_act.query     AS blocked_query,
    blocked_act.state     AS blocked_state,
    blocking_locks.pid    AS blocking_pid,
    blocking_act.usename  AS blocking_user,
    blocking_act.query    AS blocking_query,
    blocking_act.state    AS blocking_state,
    -- Cast, because the RDS Data API cannot serialise an INTERVAL and this column only has a
    -- value when a blocking chain exists: the tool passed every test against an idle cluster and
    -- failed the moment there was something to diagnose.
    (now() - blocked_act.query_start)::text AS blocked_duration
FROM pg_catalog.pg_locks blocked_locks
JOIN pg_catalog.pg_stat_activity blocked_act
    ON blocked_act.pid = blocked_locks.pid
JOIN pg_catalog.pg_locks blocking_locks
    ON  blocking_locks.locktype = blocked_locks.locktype
    AND blocking_locks.database IS NOT DISTINCT FROM blocked_locks.database
    AND blocking_locks.relation IS NOT DISTINCT FROM blocked_locks.relation
    AND blocking_locks.page IS NOT DISTINCT FROM blocked_locks.page
    AND blocking_locks.tuple IS NOT DISTINCT FROM blocked_locks.tuple
    AND blocking_locks.virtualxid IS NOT DISTINCT FROM blocked_locks.virtualxid
    AND blocking_locks.transactionid IS NOT DISTINCT FROM blocked_locks.transactionid
    AND blocking_locks.classid IS NOT DISTINCT FROM blocked_locks.classid
    AND blocking_locks.objid IS NOT DISTINCT FROM blocked_locks.objid
    AND blocking_locks.objsubid IS NOT DISTINCT FROM blocked_locks.objsubid
    AND blocking_locks.pid != blocked_locks.pid
JOIN pg_catalog.pg_stat_activity blocking_act
    ON blocking_act.pid = blocking_locks.pid
WHERE NOT blocked_locks.granted
ORDER BY blocked_duration DESC
LIMIT 50
"""

# Idle-in-transaction sessions pin an old snapshot (backend_xmin) and block
# dead-tuple cleanup even without any lock contention — the vacuum-blocked
# primary scenario. This surfaces them with their held-open duration and xmin.
#
# The defining signal is ``backend_xmin IS NOT NULL``: a session holding a
# snapshot is what pins the xmin horizon and blocks VACUUM, and it does so from
# the instant the transaction reads a row — regardless of how long it has been
# idle. The small ``> 5`` floor on xact_start only debounces sub-second
# idle-in-transaction blips from normal app traffic (a session between two
# statements that is about to commit); it is deliberately NOT a large threshold,
# because a snapshot-pinning session must surface promptly, not after some
# arbitrary "abandoned" grace period.
_LOCK_IDLE_TXN_SQL = """
SELECT
    pid,
    usename,
    state,
    backend_xmin::text                              AS backend_xmin,
    age(backend_xmin)                               AS backend_xmin_age,
    extract(epoch from (now() - xact_start))::int  AS txn_seconds,
    extract(epoch from (now() - state_change))::int AS idle_seconds,
    left(query, 200)                                AS last_query,
    application_name
FROM pg_stat_activity
WHERE state = 'idle in transaction'
  AND backend_xmin IS NOT NULL
  AND extract(epoch from (now() - xact_start)) > 5
ORDER BY age(backend_xmin) DESC
LIMIT 20
"""


def get_lock_info(executor: SqlExecutor) -> dict:
    """Lock contention plus snapshot-pinning idle transactions.

    Two reads: the classic blocking-chain self-join over ``pg_locks`` /
    ``pg_stat_activity``, and the set of long-lived ``idle in transaction``
    sessions (with ``backend_xmin``) that hold back vacuum. Read-only.
    """
    blocking = executor.run(_LOCK_BLOCKING_SQL)
    idle_txns = executor.run(_LOCK_IDLE_TXN_SQL)
    return {
        "blocking_chains": blocking,
        "total_blocked_sessions": len(blocking),
        "idle_in_transaction_sessions": idle_txns,
        "total_idle_in_transaction": len(idle_txns),
    }


_SESSION_CENSUS_SQL = """
SELECT
    state,
    wait_event_type,
    wait_event,
    count(*)                                                    AS sessions,
    max(extract(epoch from (now() - state_change))::int)       AS max_state_seconds,
    max(extract(epoch from (now() - xact_start))::int)         AS max_txn_seconds
FROM pg_stat_activity
WHERE backend_type = 'client backend'
GROUP BY state, wait_event_type, wait_event
ORDER BY sessions DESC
"""


def get_session_census(executor: SqlExecutor) -> dict:
    """Every client backend grouped by (state, wait event) with counts.

    The first evidence read of a connection-storm investigation: how many
    sessions exist, in which states, and what they are waiting on — before
    anyone reasons about terminating anything. Read-only.
    """
    census = executor.run(_SESSION_CENSUS_SQL)
    total = sum(int(_num(row.get("sessions")) or 0) for row in census)
    idle_in_txn = sum(
        int(_num(row.get("sessions")) or 0)
        for row in census
        if row.get("state") == "idle in transaction"
    )
    waits = [row for row in census if row.get("wait_event")]
    top = max(waits, key=lambda row: _num(row.get("sessions")) or 0, default=None)
    return {
        "census": census,
        "summary": {
            "total_sessions": total,
            "idle_in_transaction": idle_in_txn,
            "top_wait_event": (
                f"{top.get('wait_event_type')}:{top.get('wait_event')}" if top else None
            ),
        },
    }


# One row per session holding a lock on the named relation, with every mode it holds (a session that
# read a row FOR UPDATE and then updated it holds two): count how many other
# sessions are blocked behind it via pg_blocking_pids — the blast radius a
# termination decision must see before it runs.
_RELATION_LOCK_CENSUS_SQL_TEMPLATE = """
SELECT
    holder.pid,
    act.usename,
    act.application_name,
    act.state,
    cls.relname                                        AS relation,
    string_agg(DISTINCT holder.mode, ', ')             AS mode,
    extract(epoch from (now() - act.xact_start))::int  AS txn_seconds,
    (SELECT count(*)
     FROM pg_stat_activity waiter
     WHERE holder.pid = ANY(pg_blocking_pids(waiter.pid))) AS sessions_blocked,
    left(act.query, 200)                               AS last_query
FROM pg_locks holder
JOIN pg_class cls ON cls.oid = holder.relation
JOIN pg_namespace n ON n.oid = cls.relnamespace
JOIN pg_stat_activity act ON act.pid = holder.pid
WHERE n.nspname = '{schema}'
  AND cls.relname = '{table}'
  AND holder.granted
GROUP BY holder.pid, act.usename, act.application_name, act.state, cls.relname, act.xact_start,
         act.query
ORDER BY sessions_blocked DESC, holder.pid
LIMIT 50
"""


def get_relation_lock_census(executor: SqlExecutor, table_name: str) -> dict:
    """Who holds locks on one relation, and how many sessions each blocks.

    The payment-lock census of docs/02: ``pg_locks`` joined to
    ``pg_stat_activity`` and ``pg_class``, with ``pg_blocking_pids`` counting
    the blast radius behind each holder. These pids are the protected set a
    safe-candidate computation must exclude. Read-only.
    """
    validate_identifier(table_name, qualified=True, label="table_name")
    if "." in table_name:
        schema, bare_table = table_name.split(".", 1)
    else:
        schema, bare_table = "public", table_name
    sql = _RELATION_LOCK_CENSUS_SQL_TEMPLATE.format(schema=schema, table=bare_table)
    holders = executor.run(sql)
    return {
        "relation": table_name,
        "lock_holders": holders,
        "summary": {
            "lock_holders": len(holders),
            "total_sessions_blocked": sum(
                int(_num(h.get("sessions_blocked")) or 0) for h in holders
            ),
        },
    }


_REPLICATION_SLOTS_SQL = """
SELECT
    slot_name,
    slot_type,
    plugin,
    active,
    catalog_xmin::text                              AS catalog_xmin,
    age(catalog_xmin)                               AS catalog_xmin_age,
    xmin::text                                      AS slot_xmin,
    restart_lsn::text                               AS restart_lsn,
    pg_size_pretty(
        pg_wal_lsn_diff(pg_current_wal_lsn(), restart_lsn)
    )                                               AS retained_wal
FROM pg_replication_slots
ORDER BY age(catalog_xmin) DESC NULLS LAST
"""


def get_replication_slot_status(executor: SqlExecutor) -> dict:
    """Replication slots with their ``catalog_xmin`` horizon age.

    ``catalog_xmin`` gates retention of system-catalog tuples only; a logical
    slot normally leaves its own ``xmin`` column NULL, so an inactive logical
    slot does not pin vacuum on a user table. What holds a ``CREATE INDEX
    CONCURRENTLY`` waiting on old snapshots — or starves vacuum on a hot user
    table — is a session's ``backend_xmin`` (see ``get_lock_info``), on the
    writer or on any reader in the cluster. This tool is slot/catalog-health
    evidence, not user-table vacuum-pin evidence. Read-only.
    """
    slots = executor.run(_REPLICATION_SLOTS_SQL)
    ages = [_num(s.get("catalog_xmin_age")) for s in slots]
    max_age = max((a for a in ages if a is not None), default=None)
    return {
        "slots": slots,
        "summary": {
            "slots": len(slots),
            "inactive_slots": sum(1 for s in slots if not s.get("active")),
            "max_catalog_xmin_age": int(max_age) if max_age is not None else None,
        },
    }


_INDEX_BUILD_PROGRESS_SQL = """
SELECT
    p.pid,
    p.command,
    p.phase,
    rel.relname                                     AS table_name,
    idx.relname                                     AS index_name,
    i.indisvalid,
    i.indisready,
    p.lockers_total,
    p.lockers_done,
    p.current_locker_pid,
    p.blocks_total,
    p.blocks_done,
    CASE WHEN p.blocks_total > 0
         THEN round(p.blocks_done::numeric / p.blocks_total * 100, 1)
         ELSE NULL END                              AS blocks_pct,
    p.tuples_total,
    p.tuples_done
FROM pg_stat_progress_create_index p
LEFT JOIN pg_class rel ON rel.oid = p.relid
LEFT JOIN pg_class idx ON idx.oid = p.index_relid
LEFT JOIN pg_index i ON i.indexrelid = p.index_relid
ORDER BY p.pid
"""


def get_index_build_progress(executor: SqlExecutor) -> dict:
    """In-flight ``CREATE INDEX`` builds with phase and validity state.

    Joins ``pg_stat_progress_create_index`` to ``pg_index`` so a build that
    finished scanning but sits in a waiting phase (old snapshots, lockers) is
    distinguishable from one still copying blocks — and so an aborted
    concurrent build shows up as ``indisvalid = false``. Read-only.
    """
    builds = executor.run(_INDEX_BUILD_PROGRESS_SQL)
    waiting = sum(1 for b in builds if "waiting" in str(b.get("phase") or ""))
    return {
        "builds": builds,
        "summary": {
            "builds_in_progress": len(builds),
            "waiting_on_snapshots_or_lockers": waiting,
        },
    }


# get_slow_queries reads pg_stat_statements — the in-database view of
# normalized query statistics. This is exactly the kind of Layer-4 signal a
# custom MCP server unlocks that a control-plane view cannot see. Aurora
# PostgreSQL *preloads* the library (shared_preload_libraries), but the extension
# must be created once per database: CREATE EXTENSION IF NOT EXISTS
# pg_stat_statements. The workshop's deploy-aurora.sh does this at provision time.
_SLOW_QUERIES_SQL_TEMPLATE = """
SELECT
    queryid,
    left(query, 300)                    AS query,
    calls,
    round(total_exec_time::numeric, 2)  AS total_exec_time_ms,
    round(mean_exec_time::numeric, 2)   AS mean_exec_time_ms,
    rows,
    round(
        100.0 * shared_blks_hit
        / NULLIF(shared_blks_hit + shared_blks_read, 0), 2
    )                                   AS cache_hit_ratio
FROM pg_stat_statements
WHERE mean_exec_time >= {min_mean_ms}
ORDER BY mean_exec_time DESC
LIMIT {limit}
"""


def get_slow_queries(
    executor: SqlExecutor,
    min_avg_time_ms: float = 1000,
    limit: int = 10,
) -> dict:
    """Top slow statements from ``pg_stat_statements`` (normalized queries).

    ``min_avg_time_ms`` and ``limit`` are coerced to numbers here (never
    interpolated as free text), so the resulting statement is a fixed shape.
    Read-only.
    """
    min_mean_ms = float(min_avg_time_ms)
    if not math.isfinite(min_mean_ms):
        raise ValueError("min_avg_time_ms must be a finite number")
    min_mean_ms = max(0.0, min_mean_ms)
    n = int(limit)
    if n <= 0:
        n = 10
    n = min(n, 100)
    sql = _SLOW_QUERIES_SQL_TEMPLATE.format(min_mean_ms=min_mean_ms, limit=n)
    return {
        "slow_queries": executor.run(sql),
        "min_avg_time_ms": min_mean_ms,
        "source": "pg_stat_statements",
    }


def get_table_stats(executor: SqlExecutor, table_name: str) -> dict:
    """Planner-statistics freshness and column statistics for one table.

    Reads ``pg_stat_user_tables`` for analyze timestamps and modification
    counts, plus ``pg_stats`` for column-level distribution evidence, plus the
    table's indexes with their columns and scan counts. Read-only.
    """
    validate_identifier(table_name, qualified=True, label="table_name")
    if "." in table_name:
        schema, bare_table = table_name.split(".", 1)
    else:
        schema, bare_table = "public", table_name

    table_sql = (
        f"SELECT schemaname, relname AS table_name, n_live_tup, n_dead_tup, "  # noqa: S608 — identifier validated by validate_identifier at the entry point
        f"seq_scan, idx_scan, last_analyze, last_autoanalyze, "
        f"n_mod_since_analyze "
        f"FROM pg_stat_user_tables "
        f"WHERE schemaname = '{schema}' AND relname = '{bare_table}'"
    )
    stats_sql = (
        f"SELECT schemaname, tablename AS table_name, attname, null_frac, "  # noqa: S608 — identifier validated by validate_identifier at the entry point
        f"n_distinct, most_common_vals::text AS most_common_vals, "
        f"most_common_freqs::text AS most_common_freqs, histogram_bounds::text AS histogram_bounds "
        f"FROM pg_stats "
        f"WHERE schemaname = '{schema}' AND tablename = '{bare_table}' "
        f"ORDER BY attname"
    )
    table_stats = executor.run(table_sql)
    column_stats = executor.run(stats_sql)
    indexes = _table_indexes(executor, schema, bare_table)
    return {
        "table": table_name,
        "table_stats": table_stats,
        "column_stats": column_stats,
        "indexes": indexes,
        "summary": {
            "found": bool(table_stats),
            "columns_with_stats": len(column_stats),
            "index_count": len(indexes),
            "n_mod_since_analyze": (
                table_stats[0].get("n_mod_since_analyze") if table_stats else None
            ),
        },
    }


def _string_literal(value: str) -> str:
    """``value`` as an escape-string literal, ``E'...'``, with backslashes and quotes doubled.

    It reads as ``value`` whatever the server's ``standard_conforming_strings`` is, and the same
    way the SQL guard's parser reads it, which assumes the setting is on. A plain ``'...'`` with
    only its quotes doubled reads differently when the setting is off: a backslash before a quote
    ends the literal early.

    Raises:
        ValueError: ``value`` holds a NUL character, which PostgreSQL text cannot store.
    """
    if "\x00" in value:
        raise ValueError("filter_value cannot contain a NUL character")
    return "E'" + value.replace("\\", "\\\\").replace("'", "''") + "'"


def explain_query_plan(
    executor: SqlExecutor,
    table_name: str,
    filter_column: str,
    filter_value: str,
    analyze: bool = True,
    limit: int = 1000,
) -> dict:
    """Explain a validated single-table equality probe.

    This intentionally is not arbitrary SQL. It gives the stale-statistics skill
    the evidence it needs — estimated rows versus actual rows and chosen access
    path — for a specific table/column/value under validation. Read-only query;
    ``ANALYZE`` executes the SELECT, never a mutation.
    """
    validate_identifier(table_name, qualified=True, label="table_name")
    validate_identifier(filter_column, label="filter_column")
    n = int(limit)
    if n <= 0 or n > 10000:
        n = 1000
    literal = _string_literal(str(filter_value))
    options = "ANALYZE, BUFFERS, FORMAT JSON" if analyze else "FORMAT JSON"
    # table_name/filter_column pass validate_identifier above, options is chosen
    # from two fixed strings, n is an int, and filter_value is an escape-string literal.
    sql = (
        f"EXPLAIN ({options}) "  # noqa: S608
        f"SELECT * FROM {table_name} "
        f"WHERE {filter_column} = {literal} "
        f"LIMIT {n}"
    )
    return {
        "action": "explain_query_plan",
        "table": table_name,
        "filter_column": filter_column,
        "filter_value": str(filter_value),
        "analyze": analyze,
        "limit": n,
        "sql_executed": sql,
        "plan": executor.run(sql),
    }


# ---------------------------------------------------------------------------
# MUTATING TOOLS (Layer 3 - application data; mutation-gated, reversible)
# ---------------------------------------------------------------------------


def _preflight_create_index(
    executor: SqlExecutor,
    table_name: str,
    columns: str,
) -> str | None:
    """Verify the table exists and every column is present before issuing DDL.

    Returns a human-readable error string if anything is wrong, else ``None``.
    Catching this here turns a 30-60s hang (waiting for the server to reject a
    bad ``CREATE INDEX``) into an immediate, explainable failure.
    """
    if "." in table_name:
        schema, bare_table = table_name.split(".", 1)
    else:
        schema, bare_table = "public", table_name

    # table_name is validated by create_index, this helper's only caller.
    table_check_sql = (
        f"SELECT c.relkind::text AS relkind FROM pg_class c "  # noqa: S608
        f"JOIN pg_namespace n ON n.oid = c.relnamespace "
        f"WHERE n.nspname = '{schema}' AND c.relname = '{bare_table}'"
    )
    rows = executor.run(table_check_sql)
    if not rows:
        return f"Table {table_name} does not exist (or the session cannot read it)"
    relkind = rows[0].get("relkind", "")
    if relkind and relkind not in ("r", "p"):  # r = table, p = partitioned
        return (
            f"{table_name} is not a plain table (relkind={relkind!r}); "
            f"indexes on views/foreign tables are not supported here"
        )

    col_items = [c.strip() for c in columns.split(",") if c.strip()]
    col_list_sql = ", ".join(f"'{c}'" for c in col_items)
    col_check_sql = (
        f"SELECT a.attname FROM pg_attribute a "  # noqa: S608 — identifier validated by validate_identifier at the entry point
        f"JOIN pg_class c ON c.oid = a.attrelid "
        f"JOIN pg_namespace n ON n.oid = c.relnamespace "
        f"WHERE n.nspname = '{schema}' AND c.relname = '{bare_table}' "
        f"AND a.attnum > 0 AND NOT a.attisdropped "
        f"AND a.attname IN ({col_list_sql})"
    )
    present_rows = executor.run(col_check_sql)
    present_cols = {r.get("attname", "") for r in present_rows}
    missing = [c for c in col_items if c not in present_cols]
    if missing:
        return (
            f"Column(s) not found on {table_name}: {', '.join(missing)}. "
            f"Verify the column names or table."
        )
    return None


def _existing_index_named(
    executor: SqlExecutor,
    *,
    schema: str,
    index_name: str,
) -> list[dict]:
    """Return metadata for any relation occupying the requested index name."""
    # schema and index_name are validated by the callers (create_index /
    # drop_index) before this helper is reached. The suppression is attached to
    # the closing quotes, not placed inside the literal — a comment after the
    # opening ``\"\"\"`` would be sent to the server as part of the query.
    sql = f"""
SELECT
    index_cls.relkind::text AS object_relkind,
    table_ns.nspname        AS table_schema,
    table_cls.relname       AS table_name,
    idx.indisvalid,
    idx.indisready,
    idx.indisunique,
    am.amname               AS index_type,
    CASE
      WHEN idx.indexrelid IS NULL THEN NULL
      ELSE array_to_string(
        ARRAY(
          SELECT pg_get_indexdef(idx.indexrelid, position, true)
          FROM generate_series(1, idx.indnkeyatts) AS position
          ORDER BY position
        ),
        ', '
      )
    END                     AS index_columns,
    CASE WHEN idx.indexrelid IS NULL THEN NULL ELSE idx.indpred IS NOT NULL END
                            AS is_partial,
    CASE WHEN idx.indexrelid IS NULL THEN NULL ELSE idx.indexprs IS NOT NULL END
                            AS has_expressions,
    CASE WHEN idx.indexrelid IS NULL THEN NULL ELSE pg_get_indexdef(idx.indexrelid) END
                            AS indexdef
FROM pg_class index_cls
JOIN pg_namespace index_ns ON index_ns.oid = index_cls.relnamespace
LEFT JOIN pg_index idx ON idx.indexrelid = index_cls.oid
LEFT JOIN pg_class table_cls ON table_cls.oid = idx.indrelid
LEFT JOIN pg_namespace table_ns ON table_ns.oid = table_cls.relnamespace
LEFT JOIN pg_am am ON am.oid = index_cls.relam
WHERE index_ns.nspname = '{schema}'
  AND index_cls.relname = '{index_name}'
LIMIT 1
"""  # noqa: S608
    return executor.run(sql)


def _matching_existing_index(
    row: dict,
    *,
    schema: str,
    table: str,
    columns: str,
    index_type: str,
    unique: bool,
) -> bool:
    """Whether an existing named index already satisfies the requested shape."""
    return (
        row.get("object_relkind") in ("i", "I")
        and row.get("table_schema") == schema
        and row.get("table_name") == table
        and row.get("indisvalid") is True
        and row.get("indisready") is True
        and (not unique or row.get("indisunique") is True)
        and row.get("index_type") == index_type
        and row.get("index_columns") == columns
        and row.get("is_partial") is False
        and row.get("has_expressions") is False
    )


def create_index(
    executor: SqlExecutor,
    table_name: str,
    column_names,
    index_name: str = "",
    index_type: str = "btree",
    unique: bool = False,
) -> dict:
    """Create an index ``CONCURRENTLY`` after validating inputs and pre-flight.

    Always uses ``CONCURRENTLY`` so writes are not blocked, and returns the
    exact ``DROP INDEX CONCURRENTLY`` rollback command. Reversible; single
    table blast radius. The server and backend wrappers enforce the
    process-level mutation gate before calling this function.
    """
    validate_identifier(table_name, qualified=True, label="table_name")
    cols = validate_column_list(column_names)
    index_type = validate_index_type(index_type)
    if unique and index_type != "btree":
        raise ValueError("unique indexes require index_type='btree'")
    if not index_name:
        clean_table = table_name.split(".")[-1]
        safe_cols = cols.replace(", ", "_").replace(" ", "_")
        index_name = f"idx_{clean_table}_{safe_cols}"
    validate_identifier(index_name, label="index_name")

    preflight_error = _preflight_create_index(executor, table_name, cols)
    if preflight_error:
        return {
            "action": "create_index",
            "executed": False,
            "error": preflight_error,
            "table": table_name,
            "columns": cols,
            "preflight_failed": True,
        }

    if "." in table_name:
        schema, bare_table = table_name.split(".", 1)
    else:
        schema, bare_table = "public", table_name
    existing = _existing_index_named(
        executor,
        schema=schema,
        index_name=index_name,
    )
    if existing:
        if _matching_existing_index(
            existing[0],
            schema=schema,
            table=bare_table,
            columns=cols,
            index_type=index_type,
            unique=unique,
        ):
            return {
                "action": "create_index",
                "executed": False,
                "already_exists": True,
                "index_name": index_name,
                "table": table_name,
                "columns": cols,
                "type": index_type,
                "verification": existing,
                "rollback_command": None,
                "note": (
                    "A matching valid index already exists. No DDL was run and "
                    "no rollback command is offered for a pre-existing object."
                ),
            }
        return {
            "action": "create_index",
            "executed": False,
            "preflight_failed": True,
            "index_name": index_name,
            "table": table_name,
            "columns": cols,
            "error": (
                f"Relation {schema}.{index_name} already exists but does not "
                "match the requested table, columns, access method, or validity "
                f"state: {existing[0].get('indexdef') or existing[0].get('object_relkind')}"
            ),
        }

    unique_kw = "UNIQUE " if unique else ""
    sql = (
        f"CREATE {unique_kw}INDEX CONCURRENTLY {index_name} "
        f"ON {table_name} USING {index_type} ({cols})"
    )
    executor.run(sql)

    verify_sql = (
        f"SELECT indexname, indexdef FROM pg_indexes "  # noqa: S608 — identifier validated by validate_identifier at the entry point
        f"WHERE schemaname = '{schema}' AND indexname = '{index_name}'"
    )
    verification = executor.run(verify_sql)
    executor.run(f"ANALYZE {table_name}")
    rollback_name = f"{schema}.{index_name}" if "." in table_name else index_name

    return {
        "action": "create_index",
        "executed": True,
        "index_name": index_name,
        "table": table_name,
        "columns": cols,
        "type": index_type,
        "sql_executed": sql,
        "verification": verification,
        "rollback_command": f"DROP INDEX CONCURRENTLY IF EXISTS {rollback_name};",
        # The rollback is for a human to run, and saying so is the point. The
        # allowlist refuses every DROP, so an agent handed this string cannot
        # execute it — and an agent that implies otherwise has overstated what it
        # can do. Structured rather than prose so a skill or panel can render the
        # distinction instead of parsing for it.
        "rollback_executable_by_agent": False,
        "rollback_note": (
            "Operator action. Dropping an index is destructive DDL and is refused "
            "by the guarded allowlist, so the agent can explain and hand over this "
            "command but cannot run it."
        ),
    }


def run_vacuum(
    executor: SqlExecutor,
    table_name: str,
    vacuum_type: str = "ANALYZE",
) -> dict:
    """Run VACUUM (or a plain ANALYZE) on a table, capturing pre/post state.

    Types: ``ANALYZE`` (refreshes stats while vacuuming), ``FREEZE`` (guards
    against XID wraparound), ``ANALYZE_ONLY`` (stats refresh, no vacuum), or a
    bare VACUUM. ``FULL`` is intentionally rejected because it rewrites the
    table under an exclusive lock.
    """
    validate_identifier(table_name, qualified=True, label="table_name")
    vtype = validate_vacuum_type(vacuum_type)
    if "." in table_name:
        schema, clean_name = table_name.split(".", 1)
    else:
        schema, clean_name = "public", table_name

    state_sql = (
        f"SELECT n_dead_tup, n_live_tup, "  # noqa: S608 — identifier validated by validate_identifier at the entry point
        f"pg_size_pretty(pg_total_relation_size('{table_name}')) AS total_size "
        f"FROM pg_stat_user_tables "
        f"WHERE schemaname = '{schema}' AND relname = '{clean_name}'"
    )
    pre_state = executor.run(state_sql)

    if vtype == "ANALYZE_ONLY":
        sql = f"ANALYZE {table_name}"
    else:
        sql = f"VACUUM {vtype} {table_name}".replace("  ", " ").rstrip()
    executor.run(sql)

    post_state = executor.run(state_sql)
    return {
        "action": "vacuum",
        "executed": True,
        "table": table_name,
        "vacuum_type": vacuum_type,
        "sql_executed": sql,
        "pre_state": pre_state,
        "post_state": post_state,
    }


# ---------------------------------------------------------------------------
# ESCALATION-ONLY (never executed by the agent)
# ---------------------------------------------------------------------------


def recommend_terminate_backend(
    executor: SqlExecutor,
    pid: int,
    reason: str = "",
) -> dict:
    """Assemble an identity-bound termination proposal — never executes it.

    ``pid`` is retrieval evidence only. The proposal a human reviews is the
    application's semantic identity plus the exact backend and transaction
    incarnation observed for it. No executable SQL is returned: a separate
    Executor must re-resolve the identity from fresh evidence and construct the
    guarded statement only after approval and policy both permit it.
    """
    try:
        pid_int = int(pid)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"pid must be an integer, got {pid!r}") from exc
    if isinstance(pid, bool) or not 1 <= pid_int <= 2_147_483_647:
        raise ValueError(f"pid must be between 1 and 2147483647, got {pid!r}")

    # pid_int is a range-checked int, not caller-supplied text.
    inspect_sql = (
        f"SELECT pid, usename, application_name, client_addr, backend_type, "  # noqa: S608
        f"state, backend_xmin::text AS backend_xmin, left(query, 200) AS query, "
        f"wait_event_type, wait_event, "
        f"backend_start::text AS backend_start, xact_start::text AS xact_start, "
        f"backend_xid::text AS backend_xid, state_change::text AS state_change "
        f"FROM pg_stat_activity WHERE pid = {pid_int}"
    )
    target = executor.run(inspect_sql)
    if not target:
        return {
            "action": "recommend_terminate_backend",
            "pid": pid_int,
            "found": False,
            "proposal_ready": False,
            "requires_human_approval": False,
            "note": "No session with that PID; it may have already ended.",
        }

    observed = target[0]
    required = (
        "application_name",
        "usename",
        "backend_start",
        "xact_start",
        "backend_xid",
        "state_change",
    )
    missing = [name for name in required if not str(observed.get(name) or "").strip()]
    if missing:
        return {
            "action": "recommend_terminate_backend",
            "pid": pid_int,
            "found": True,
            "proposal_ready": False,
            "requires_human_approval": False,
            "target_session": observed,
            "reason": reason,
            "refusal": (
                "no termination proposal was produced because the current session lacks "
                "identity/incarnation evidence: " + ", ".join(missing)
            ),
            "note": (
                "A bare PID is not approval authority. Gather a complete current session and "
                "transaction identity before proposing termination."
            ),
        }

    return {
        "action": "recommend_terminate_backend",
        "pid": pid_int,
        "found": True,
        "proposal_ready": True,
        "executed": False,
        "reason": reason,
        "target_session": observed,
        "approval_target": {
            "semantic_identity": str(observed["application_name"]),
            "observed_pid": pid_int,
            "role": str(observed["usename"]),
            "incarnation": {
                "backend_start": str(observed["backend_start"]),
                "xact_start": str(observed["xact_start"]),
                "backend_xid": str(observed["backend_xid"]),
                "state_change": str(observed["state_change"]),
            },
        },
        "requires_human_approval": True,
        "required_preflight": [
            "re-resolve the semantic identity from a fresh complete session census",
            "require exactly one current session to publish that identity",
            "confirm the current backend and transaction incarnation still match the proposal",
            "re-evaluate protected-target policy before the Executor constructs any SQL",
        ],
        "note": (
            "Escalation only. Review the identity-bound target and evidence. Approval covers the "
            "semantic identity and observed incarnation, never the reusable PID by itself."
        ),
    }
