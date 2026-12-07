"""The Friday and Sunday participant schema, ``weekend``, created idempotently.

The four week tables keep the column names, types and constraints of the controller-host
lane in ``experiments/scenarios/live-week/database.py``; a live test pins that parity.
``worker_registry`` and ``authorizations`` come from ``week_registry.DDL`` unchanged, and
``user_sessions`` is the Sunday session table.
"""

from __future__ import annotations

from week_registry import DDL as REGISTRY_DDL
from week_registry import SCHEMA

#: Callers serialize on this advisory lock: concurrent ``CREATE TABLE IF NOT EXISTS``
#: statements on the same new table can fail on the catalog's unique index.
LOCK_KEY = f"{SCHEMA}.ensure_schema"

WEEK_TABLES: tuple[str, ...] = (
    f"""CREATE TABLE IF NOT EXISTS {SCHEMA}.merchants (
  run_id text NOT NULL, merchant_id text NOT NULL,
  balance_minor bigint NOT NULL, open_orders bigint NOT NULL DEFAULT 0,
  PRIMARY KEY (run_id, merchant_id)
)""",
    f"""CREATE TABLE IF NOT EXISTS {SCHEMA}.checkout_orders (
  run_id text NOT NULL, order_id text NOT NULL, event_id text NOT NULL,
  merchant_id text NOT NULL, schema_version integer NOT NULL,
  committed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  PRIMARY KEY (run_id, order_id), UNIQUE (run_id, event_id)
)""",
    f"""CREATE TABLE IF NOT EXISTS {SCHEMA}.settlement_obligations (
  run_id text NOT NULL, merchant_id text NOT NULL, period_id text NOT NULL,
  chunk_id text NOT NULL, amount_minor bigint NOT NULL CHECK (amount_minor > 0),
  currency text NOT NULL,
  PRIMARY KEY (run_id, merchant_id, period_id, chunk_id)
)""",
    f"""CREATE TABLE IF NOT EXISTS {SCHEMA}.settlement_completions (
  run_id text NOT NULL, merchant_id text NOT NULL, period_id text NOT NULL,
  chunk_id text NOT NULL, provider_receipt_id text NOT NULL,
  checkpoint_id text NOT NULL,
  PRIMARY KEY (run_id, merchant_id, period_id, chunk_id),
  FOREIGN KEY (run_id, merchant_id, period_id, chunk_id) REFERENCES
    {SCHEMA}.settlement_obligations (run_id, merchant_id, period_id, chunk_id)
)""",
)

USER_SESSIONS = f"""CREATE TABLE IF NOT EXISTS {SCHEMA}.user_sessions (
  run_id text, session_id uuid, user_id text, connected_at timestamptz,
  last_seen_at timestamptz, heartbeat bigint,
  PRIMARY KEY (run_id, session_id)
)"""

STATEMENTS: tuple[str, ...] = (
    f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}",
    *WEEK_TABLES,
    *REGISTRY_DDL,
    USER_SESSIONS,
)


def ensure_schema(connection) -> None:
    """Create every ``weekend`` table that does not exist yet, in one transaction.

    Idempotent: existing tables are left as they are. Concurrent callers serialize on
    an advisory transaction lock. Inside a caller's open transaction the statements
    run in a savepoint and commit with that transaction.

    Args:
        connection: An open psycopg connection that may create the schema.

    Raises:
        psycopg.Error: A statement failed; nothing was created.
    """
    with connection.transaction(), connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (LOCK_KEY,))
        for statement in STATEMENTS:
            cursor.execute(statement)
