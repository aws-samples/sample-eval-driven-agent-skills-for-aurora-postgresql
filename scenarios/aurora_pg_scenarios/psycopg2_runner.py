"""A StatementRunner over psycopg2, for the one host that can reach both endpoints.

This exists alongside :mod:`psycopg_runner` rather than replacing it, and the reason is an
environment constraint rather than a preference.

The reader-staleness lane has to compare what the writer committed against what the *reader
endpoint* returns. The RDS Data API cannot do that: it is writer-only and has no reader
routing. So that lane can only run somewhere with direct libpq access to both endpoints,
which on this workshop's infrastructure means the in-VPC scenario runner.

That host has no route to PyPI. Its egress reaches VPC interface endpoints and an S3 gateway
endpoint, and nothing else, so ``pip install psycopg[binary]`` fails and the only driver
available is the ``python3-psycopg2`` package from the Amazon Linux repositories, which are
S3-hosted and therefore reachable. Hence psycopg2 here and psycopg v3 there.

Like :class:`~aurora_pg_scenarios.psycopg_runner.PsycopgRunner`, this is deliberately
UNguarded operator tooling: it issues the DDL and DML that scenario setup needs and must
never be handed to anything the agent drives. Connection details come from standard libpq
environment variables; there are no secrets in the repo.
"""

from __future__ import annotations

from typing import Any

from aurora_pg_scenarios.base import Rows


class Psycopg2Runner:
    """Run scenario setup/reset statements in autocommit mode.

    One connection, reused. Unlike the v3 runner, which opens a connection per statement,
    this keeps one open: the reader lane issues hundreds of statements per cycle and a
    handshake per statement would dominate the measurement it exists to take.
    """

    def __init__(self, connect_timeout: int = 10):
        import psycopg2

        self._psycopg2 = psycopg2
        self._connect_timeout = connect_timeout
        self._conn = None

    def _connection(self):
        if self._conn is None or self._conn.closed:
            self._conn = self._psycopg2.connect(connect_timeout=self._connect_timeout)
            # Autocommit: several setup statements (VACUUM, CREATE INDEX CONCURRENTLY)
            # cannot run inside a transaction, and each one is independent anyway.
            self._conn.autocommit = True
        return self._conn

    def execute(self, sql: str) -> Rows:
        with self._connection().cursor() as cur:
            cur.execute(sql)
            if cur.description is None:
                return []
            columns = [column[0] for column in cur.description]
            return [dict(zip(columns, record, strict=True)) for record in cur.fetchall()]

    def close(self) -> None:
        if self._conn is not None and not self._conn.closed:
            self._conn.close()
        self._conn = None


class Psycopg2SessionClient:
    """A held-session transport over psycopg2, shaped like the RDS Data API client.

    :class:`~aurora_pg_scenarios.agenteats.sessions.SessionHolder` needs a transport that can
    open a transaction, run statements inside it, and later commit or roll it back. It asks for
    that through four method names borrowed from the Data API - ``begin_transaction``,
    ``execute_statement``, ``commit_transaction``, ``rollback_transaction`` - and nothing else.
    So this implements those four over real connections and the holder does not change.

    **Why it had to exist.** Held sessions were Data-API-only, and the reader-staleness lane is
    psycopg-only, because the Data API has no reader routing. That meant the compound event -
    which needs a pinned snapshot, a stalled counter row *and* a saturated replica at the same
    time - could not run on any single transport. The Data API is not reachable from the
    scenario runner's subnet either: its egress has interface endpoints for SSM and Secrets
    Manager and an S3 gateway endpoint, and no ``rds-data`` endpoint. So the choice was a new
    VPC endpoint or a transport adapter, and the adapter is the one that also serves the
    architectural requirement that the Data API must not be the only database transport.

    One connection per transaction, which is what a held session *is*: a backend with an open
    transaction, its own ``application_name`` and its own locks. The Data API multiplexes
    transactions over a shared pool and hands back an opaque id; here the id is the key to a
    connection this object owns.
    """

    def __init__(self, connect_timeout: int = 10):
        import itertools

        import psycopg2

        self._psycopg2 = psycopg2
        self._connect_timeout = connect_timeout
        self._transactions: dict[str, Any] = {}
        self._ids = itertools.count(1)

    def begin_transaction(self, **_kwargs: object) -> dict:
        conn = self._psycopg2.connect(connect_timeout=self._connect_timeout)
        # Explicitly *not* autocommit: the whole point of a holder is that its transaction stays
        # open, pinning a snapshot and holding its locks until somebody ends it.
        conn.autocommit = False
        txn_id = f"psycopg2-txn-{next(self._ids)}"
        self._transactions[txn_id] = conn
        return {"transactionId": txn_id}

    def _connection(self, transaction_id: str | None):
        if transaction_id is None or transaction_id not in self._transactions:
            raise KeyError(f"no held transaction {transaction_id!r}")
        return self._transactions[transaction_id]

    def execute_statement(
        self, *, sql: str, transactionId: str | None = None, **_kwargs: object
    ) -> dict:
        """Run one statement inside the held transaction.

        Returns rows under ``formattedRecords`` as a JSON string, because that is the shape the
        holder parses. Empty for a statement that returns nothing.
        """
        import json

        conn = self._connection(transactionId)
        with conn.cursor() as cur:
            cur.execute(sql)
            if cur.description is None:
                return {"formattedRecords": json.dumps([])}
            columns = [column[0] for column in cur.description]
            rows = [dict(zip(columns, record, strict=True)) for record in cur.fetchall()]
        return {"formattedRecords": json.dumps(rows, default=str)}

    def commit_transaction(self, *, transactionId: str, **_kwargs: object) -> dict:
        conn = self._transactions.pop(transactionId, None)
        if conn is None:
            return {}
        try:
            conn.commit()
        finally:
            conn.close()
        return {"transactionStatus": "committed"}

    def rollback_transaction(self, *, transactionId: str, **_kwargs: object) -> dict:
        conn = self._transactions.pop(transactionId, None)
        if conn is None:
            return {}
        try:
            conn.rollback()
        finally:
            conn.close()
        return {"transactionStatus": "rolled back"}

    def close(self) -> None:
        """Roll back and close anything still held. Idempotent."""
        for txn_id in list(self._transactions):
            self.rollback_transaction(transactionId=txn_id)
