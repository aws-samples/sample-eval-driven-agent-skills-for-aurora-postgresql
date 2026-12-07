"""A real StatementRunner backed by psycopg (v3).

Unlike the MCP server's executor, this runner is intentionally UNguarded: it
issues the DDL/DML that scenario setup needs. It is operator tooling, never
wired to anything the agent drives. Connection details come from standard libpq
environment variables (see ``.env.example``); there are no secrets in the repo.

Kept out of ``base`` so the pure scenario definitions import no driver.
"""

from __future__ import annotations

from collections.abc import Mapping
from contextlib import contextmanager
from typing import Any

from aurora_pg_scenarios.base import Rows

Params = Mapping[str, str | int | float | bool | None]


def run_statement(connection: Any, sql: str, params: Params | None = None) -> Rows:
    """Run one statement on ``connection``, binding ``%(name)s`` values when given.

    Values are bound on the client (``ClientCursor``): psycopg quotes them for the connection's
    own settings, and the statement reaches the server as plain text, the same as unbound SQL.
    Server-side binding would switch to the extended protocol and prepare repeated statements,
    which would change what ``pg_stat_activity`` and an RDS Proxy see.
    """
    if params is None:
        cursor = connection.cursor()
    else:
        from psycopg import ClientCursor

        cursor = ClientCursor(connection)
    with cursor as cur:
        cur.execute(sql, params)
        if cur.description is None:
            return []
        columns: list[str] = [c.name for c in cur.description]
        return [dict(zip(columns, record, strict=True)) for record in cur.fetchall()]


class _PsycopgTransactionRunner:
    """Statements bound to one psycopg connection and transaction."""

    def __init__(self, connection: Any):
        self._connection = connection
        self._rollback_only = False

    def execute(self, sql: str, params: Params | None = None) -> Rows:
        return run_statement(self._connection, sql, params)

    def mark_rollback_only(self) -> None:
        self._rollback_only = True


class PsycopgRunner:
    """Run scenario setup/reset statements in autocommit mode."""

    def __init__(self, connect_timeout: int = 5):
        import psycopg

        self._psycopg = psycopg
        self._connect_timeout = connect_timeout

    def execute(self, sql: str, params: Params | None = None) -> Rows:
        # Autocommit: each setup statement is independent, and several
        # (VACUUM, CREATE INDEX CONCURRENTLY) cannot run inside a transaction.
        with self._psycopg.connect(autocommit=True, connect_timeout=self._connect_timeout) as conn:
            return run_statement(conn, sql, params)

    @contextmanager
    def transaction(self):
        """Yield a runner whose statements share one bounded transaction."""
        with self._psycopg.connect(
            autocommit=False,
            connect_timeout=self._connect_timeout,
        ) as conn:
            transaction = _PsycopgTransactionRunner(conn)
            try:
                yield transaction
            except Exception:
                conn.rollback()
                raise
            else:
                if transaction._rollback_only:
                    conn.rollback()
                else:
                    conn.commit()
