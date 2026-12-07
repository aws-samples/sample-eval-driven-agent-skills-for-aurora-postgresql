"""Friday's lock sample must find the blocker whatever case the server spells the wait in.

Aurora PostgreSQL 18.4 reports the row-lock wait as ``Transactionid``; community
PostgreSQL reports ``transactionid``. This test runs the shipped ``LOCK_SAMPLE_SQL``
against a stand-in ``pg_stat_activity`` (a view in a schema searched before
``pg_catalog``) so both spellings reach the real query text.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "workshop/live"))
import friday_evidence  # noqa: E402
import friday_runtime  # noqa: E402

LIVE = os.environ.get("AURORA_LIVE_PG_TESTS") == "1"
BLOCKER_PID = 4255

STAND_IN = (
    "CREATE SCHEMA IF NOT EXISTS {schema}",
    """CREATE OR REPLACE FUNCTION {schema}.pg_blocking_pids(integer) RETURNS integer[]
  LANGUAGE sql IMMUTABLE AS $$ SELECT CASE WHEN $1 = {blocker} THEN ARRAY[]::integer[]
                                          ELSE ARRAY[{blocker}] END $$""",
    """CREATE OR REPLACE VIEW {schema}.pg_stat_activity AS
  SELECT * FROM (VALUES
    ({blocker}, '2026-09-27 10:49:12+00'::timestamptz, current_database()::name,
     'payout-job:weekly'::text, 'idle in transaction'::text, NULL::text, NULL::text,
     now() - interval '5 minutes'),
    (4300, now(), current_database()::name, {service}::text, 'active'::text,
     'Lock'::text, {wait}::text, now()),
    (4301, now(), current_database()::name, {service}::text, 'active'::text,
     'Lock'::text, {wait}::text, now())
  ) AS rows(pid, backend_start, datname, application_name, state, wait_event_type,
            wait_event, xact_start)""",
)


@pytest.mark.skipif(not LIVE, reason="needs AURORA_LIVE_PG_TESTS=1 and a PostgreSQL 18")
@pytest.mark.parametrize("wait", ["transactionid", "Transactionid"])
def test_lock_sample_names_the_blocker_in_either_spelling(wait: str) -> None:
    import psycopg
    from psycopg import sql
    from psycopg.rows import dict_row

    schema = f"friday_lock_sample_{wait.lower()}_{wait[0].isupper():d}"
    with psycopg.connect(autocommit=True, row_factory=dict_row) as connection:
        try:
            for statement in STAND_IN:
                text = sql.SQL(statement).format(
                    schema=sql.Identifier(schema),
                    blocker=sql.Literal(BLOCKER_PID),
                    service=sql.Literal(friday_evidence.AFFECTED),
                    wait=sql.Literal(wait),
                )
                connection.execute(text)
            connection.execute(
                sql.SQL("SET search_path = {}, pg_catalog").format(sql.Identifier(schema))
            )
            row = connection.execute(
                friday_runtime.LOCK_SAMPLE_SQL,
                {"pid": BLOCKER_PID, "started": None, "service": friday_evidence.AFFECTED},
            ).fetchone()
        finally:
            connection.execute("RESET search_path")
            connection.execute(
                sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(schema))
            )
    assert row is not None
    assert row["waiters"] == 2
    assert row["blocked_by_blocker"] == 2
    assert row["blocker_pid"] == BLOCKER_PID
