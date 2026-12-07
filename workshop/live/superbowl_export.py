"""The halftime revenue export: a long ``REPEATABLE READ`` transaction left idle on the writer.

Owner ``reporting``, interruption ``release`` (C3). Its registered session is the one that
holds the transaction. It registers first, then opens the transaction and takes its
snapshot by reading the run's orders, and then sits idle in transaction: its
``backend_xmin`` pins the horizon, so VACUUM cannot remove the session table's dead
tuples. On ``release`` it ends its own transaction, re-registers as released and closes
the session. It is never terminated. Its own snapshot predates the authorization record,
so it checks that record on a short second session.

Usage: ``superbowl_export.py <config.json>`` with the run's control key and the database
password on stdin, as one private input written like the Java checkout worker's.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any

from superbowl_owner import Owner, control_server, entry, now, run_until_stopped

APPLICATION_NAME = "halftime-revenue-export"
VERIFY_APPLICATION_NAME = "halftime-revenue-export-verify"
SNAPSHOT_SQL = "SELECT count(*) AS orders FROM weekend.checkout_orders WHERE run_id = %s"
OWN_HORIZON_SQL = (
    "SELECT backend_xmin::text AS backend_xmin, state FROM pg_stat_activity "
    "WHERE pid = pg_backend_pid()"
)


class Export(Owner):
    """The horizon holder; releases only itself, only when authorized."""

    owner = "reporting"
    interruption = "release"
    tool = "release_horizon"

    def __init__(
        self, config: dict, key: str, connection: Any, verifier: Callable[[], Any]
    ) -> None:
        """Bind the export to its identity session and a factory for verification sessions."""
        super().__init__(config, key, connection)
        self.verifier = verifier
        self.stopping = threading.Event()

    def hold(self) -> dict:
        """Open the ``REPEATABLE READ`` transaction and take its snapshot; stay idle in it."""
        from psycopg import IsolationLevel

        self.connection.autocommit = False
        self.connection.isolation_level = IsolationLevel.REPEATABLE_READ
        with self.connection.cursor() as cursor:
            cursor.execute(SNAPSHOT_SQL, (self.run_id,))
            orders = _value(cursor.fetchone(), "orders")
            cursor.execute(OWN_HORIZON_SQL)
            horizon = cursor.fetchone()
        self.record(
            status="HOLDING",
            snapshot_orders=orders,
            holding_since=now(),
            backend_xmin=_value(horizon, "backend_xmin"),
        )
        return self.state

    def release(self) -> dict:
        """End its own transaction on request, then leave the database.

        Raises:
            Refused: No consumed ``release_horizon`` authorization names this binding.
        """
        with self.lock:
            verification = self.verifier()
            try:
                authorization = self.authorized(verification)
            finally:
                verification.close()
            self.connection.commit()
            self.connection.autocommit = True
            self.reregister(lifecycle="released", restart_step=0)
            self.connection.close()
            self.record(status="RELEASED", released_at=now(), authorization_id=authorization)
            self.done.set()
            return {"status": "RELEASED"}

    def abandon(self) -> None:
        """At the end of the run's lifetime, roll back and close without releasing."""
        if not self.connection.closed:
            self.connection.rollback()
            self.connection.close()


def _value(row: Any, key: str) -> Any:
    return row[key] if isinstance(row, dict) else row[0]


def main() -> int:
    """Hold the horizon until released or stopped."""
    from psycopg.rows import dict_row
    from week_host import writer_connection

    config, key = entry(__file__)
    connection = writer_connection(APPLICATION_NAME)
    connection.row_factory = dict_row
    export = Export(config, key, connection, lambda: writer_connection(VERIFY_APPLICATION_NAME))
    export.register()
    export.hold()
    server = control_server(export, {"release": export.release})
    try:
        return run_until_stopped(export, server, None)
    finally:
        export.abandon()


if __name__ == "__main__":
    raise SystemExit(main())
