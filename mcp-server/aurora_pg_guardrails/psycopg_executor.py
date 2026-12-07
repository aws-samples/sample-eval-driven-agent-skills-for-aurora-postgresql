"""A real PostgreSQL executor built on psycopg (v3).

Kept in its own module so the pure core (allowlist, validation, tool SQL) never
imports a database driver — the tests exercise everything through
``RecordingExecutor`` with no psycopg installed.

Connection details come entirely from standard libpq environment variables
(``PGHOST``, ``PGPORT``, ``PGDATABASE``, ``PGUSER``, ``PGPASSWORD``,
``PGSSLMODE``, …). There are no connection strings or secrets in this
repository; supply credentials through the environment or a secrets manager at
deploy time. See ``.env.example``.
"""

from __future__ import annotations

import os

from aurora_pg_guardrails.executor import Rows
from aurora_pg_guardrails.validation import is_non_transactional

#: Connection targets. ``writer`` keeps the historical behaviour of letting libpq
#: resolve the host; ``reader`` overrides it with the cluster reader endpoint.
_TARGETS = ("writer", "reader")

#: Environment variable holding the cluster reader endpoint. Provisioning writes
#: it; see ``.env.example``.
_READER_HOST_VAR = "PGHOST_READER"


class PsycopgExecutor:
    """Run one statement per call against a libpq-configured connection.

    Statements that cannot run inside a transaction block (VACUUM,
    ``CREATE INDEX CONCURRENTLY``, …) are issued in autocommit mode; everything
    else runs inside a short transaction with session-hygiene settings applied
    (bounded statement/lock/idle timeouts).

    Wrap an instance in :class:`~aurora_pg_guardrails.executor.GuardedExecutor`
    so the allowlist gates every statement before it reaches here.
    """

    #: Session hygiene applied to transactional statements. These bound how long
    #: any single statement, lock wait, or idle-in-transaction window can last.
    #: A tuple, not a list: these are a fixed safety floor shared by every
    #: instance, and a mutable class attribute would let any caller append a
    #: ``SET`` that loosens the timeouts for the whole process.
    SESSION_SETTINGS: tuple[str, ...] = (
        "SET application_name = 'aurora_pg_agent'",
        "SET statement_timeout = '300s'",
        "SET lock_timeout = '30s'",
        "SET idle_in_transaction_session_timeout = '60s'",
    )

    def __init__(self, connect_timeout: int = 5, target: str = "writer"):
        # Imported lazily so importing this module doesn't hard-require psycopg
        # until an executor is actually constructed.
        import psycopg

        if target not in _TARGETS:
            raise ValueError(f"unknown connection target {target!r}; expected one of {_TARGETS}")

        self._psycopg = psycopg
        self._connect_timeout = connect_timeout
        self.target = target
        self._host: str | None = None

        if target == "reader":
            # Fail fast rather than falling back to the writer. A "reader" query
            # that quietly runs on the writer can never return a stale row, so
            # stale-read evidence would read as healthy and the scenario would
            # look already fixed — a silent wrong answer, which is worse than an
            # error.
            host = (os.environ.get(_READER_HOST_VAR) or "").strip()
            if not host:
                raise ValueError(
                    f"target='reader' requires {_READER_HOST_VAR} to be set to the "
                    "cluster reader endpoint. Refusing to fall back to the writer, "
                    "which would silently invalidate any stale-read evidence."
                )
            self._host = host

    def _connect(self, *, autocommit: bool):
        # No DSN passed: psycopg reads PGHOST/PGDATABASE/PGUSER/… from the env.
        # Only the reader overrides the host, so the writer path is byte-for-byte
        # the call it has always made.
        if self._host is None:
            return self._psycopg.connect(
                autocommit=autocommit, connect_timeout=self._connect_timeout
            )
        return self._psycopg.connect(
            autocommit=autocommit,
            connect_timeout=self._connect_timeout,
            host=self._host,
        )

    @staticmethod
    def _rows(cur) -> Rows:
        if cur.description is None:
            return []
        columns = [c.name for c in cur.description]
        # strict=True: a row whose width disagrees with cur.description means the
        # driver contract is broken. Silently dropping columns would corrupt a
        # diagnostic result set, which is worse than raising.
        return [dict(zip(columns, record, strict=True)) for record in cur.fetchall()]

    def run(self, sql: str) -> Rows:
        if is_non_transactional(sql):
            with self._connect(autocommit=True) as conn:
                with conn.cursor() as cur:
                    cur.execute(sql)
                    return self._rows(cur)

        with self._connect(autocommit=False) as conn:
            with conn.cursor() as cur:
                for setting in self.SESSION_SETTINGS:
                    cur.execute(setting)
                cur.execute(sql)
                rows = self._rows(cur)
            conn.commit()
            return rows
