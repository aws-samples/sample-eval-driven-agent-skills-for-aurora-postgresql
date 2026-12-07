"""The session service: game-day fans connecting, heartbeating and disconnecting.

Each tick is one short transaction on ``weekend.user_sessions``: a few new sessions,
a heartbeat update for the least recently seen ones, and a disconnect for the oldest once
the run holds more than ``LIVE_SESSIONS``. Every update and delete leaves a dead tuple, so
the table churns fast enough that a VACUUM has real work, and a pinned horizon leaves that
work undone. The service is not a registered owner: nothing controls it.

Once the epoch second in the run's surge file has passed (``inject`` writes it,
``superbowl_runtime.SURGE_SECONDS`` after the migration), it stops churning and keeps running,
so a repair at any time reclaims a bounded number of dead tuples.

Usage: ``superbowl_churn.py <config.json>`` with the run's control key (unused except as
proof the lane launched it) and the database password on stdin, as one private input
written like the Java checkout worker's.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from superbowl_owner import Owner, entry, run_until_stopped

APPLICATION_NAME = "session-service"
TICK_SECONDS = 0.25
CONNECTS_PER_TICK = 2
HEARTBEATS_PER_TICK = 40
LIVE_SESSIONS = 200
_TABLE = "weekend.user_sessions"
CONNECT_SQL = f"""
INSERT INTO {_TABLE} (run_id, session_id, user_id, connected_at, last_seen_at, heartbeat)
SELECT %(run)s, gen_random_uuid(), 'fan-' || (random() * 100000)::int,
       clock_timestamp(), clock_timestamp(), 0
  FROM generate_series(1, %(connects)s)
"""  # noqa: S608 - fixed table name; values bound
HEARTBEAT_SQL = f"""
UPDATE {_TABLE} SET heartbeat = heartbeat + 1, last_seen_at = clock_timestamp()
 WHERE run_id = %(run)s AND session_id IN (
   SELECT session_id FROM {_TABLE} WHERE run_id = %(run)s
    ORDER BY last_seen_at LIMIT %(heartbeats)s)
"""  # noqa: S608 - fixed table name; values bound
DISCONNECT_SQL = f"""
DELETE FROM {_TABLE}
 WHERE run_id = %(run)s AND session_id IN (
   SELECT session_id FROM {_TABLE} WHERE run_id = %(run)s
    ORDER BY connected_at
    LIMIT greatest((SELECT count(*) FROM {_TABLE} WHERE run_id = %(run)s) - %(live)s, 0))
"""  # noqa: S608 - fixed table name; values bound


class Churn(Owner):
    """Runs one churn transaction per tick until stopped; never holds a snapshot between."""

    owner = "session-service"

    def __init__(self, config: dict, key: str, connection: Any) -> None:
        super().__init__(config, key, connection)
        self.ticks = 0
        self.surge_file = Path(config["surge_file"]) if config.get("surge_file") else None

    def surge_over(self) -> bool:
        """Whether the surge file exists and the epoch second it holds has passed."""
        if self.surge_file is None:
            return False
        try:
            return time.time() >= int(self.surge_file.read_text().strip())
        except (OSError, ValueError):
            return False

    def tick(self) -> None:
        """One short transaction: connect, heartbeat, disconnect."""
        parameters = {
            "run": self.run_id,
            "connects": CONNECTS_PER_TICK,
            "heartbeats": HEARTBEATS_PER_TICK,
            "live": LIVE_SESSIONS,
        }
        with self.connection.transaction(), self.connection.cursor() as cursor:
            cursor.execute(CONNECT_SQL, parameters)
            cursor.execute(HEARTBEAT_SQL, parameters)
            cursor.execute(DISCONNECT_SQL, parameters)
        self.ticks += 1

    def loop(self) -> None:
        """Churn until stopped; a failure is recorded and churn keeps trying."""
        failures = 0
        while not self.done.is_set():
            if self.surge_over():
                self.record(status="QUIET", ticks=self.ticks, failures=failures)
                self.done.wait(TICK_SECONDS * 20)
                continue
            try:
                self.tick()
            except Exception as error:  # broad: churn is load, and load retries
                failures += 1
                self.record(status="RETRYING", error=type(error).__name__, failures=failures)
            if self.ticks % 20 == 0:
                self.record(status="CHURNING", ticks=self.ticks, failures=failures)
            self.done.wait(TICK_SECONDS)


def main() -> int:
    """Churn sessions until SIGTERM."""
    from week_host import writer_connection

    config, key = entry(__file__)
    connection = writer_connection(APPLICATION_NAME)
    churn = Churn(config, key, connection)
    churn.tick()
    churn.record(status="CHURNING", ticks=churn.ticks, failures=0)
    try:
        return run_until_stopped(churn, None, churn.loop)
    finally:
        connection.close()


if __name__ == "__main__":
    raise SystemExit(main())
