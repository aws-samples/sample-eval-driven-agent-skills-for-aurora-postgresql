"""What the cluster knows about its own readers.

One module because three places need it and they must not disagree: the preflight
discovers whether a reader exists at all, the Super Bowl reader lane measures how far
behind it is, and the other two Super Bowl lanes assert that its lag is *not* what a
participant is looking at.

The reason this is not a two-line query lives in one measured fact:

    pg_stat_replication is EMPTY on Aurora, reader or no reader.

Aurora does not use PostgreSQL streaming replication. Replicas read the same storage
volume and are kept current by the storage layer, so none of the streaming views -
``pg_stat_replication``, ``pg_stat_wal_receiver``, ``replay_lag`` - has anything in it.
Checked on a 17.10 cluster with a healthy reader attached and 8ms of lag:
``SELECT count(*) FROM pg_stat_replication`` returned 0.

That mattered, because two lanes were already asserting "no replica is streaming" through
exactly that query as their proof that the reader-staleness mechanism was absent. The
assertion could never fail. It has been replaced with a lag reading from
``aurora_replica_status()``, which is Aurora's own view and does report the reader.

Aurora-only by construction, and that is consistent with the rest of this package: the
whole AgentEats runtime reaches the database over the RDS Data API, which is an Aurora
feature. On a plain PostgreSQL the function does not exist and the probe fails loudly
rather than reporting a comfortable zero.
"""

from __future__ import annotations

from dataclasses import dataclass

from aurora_pg_scenarios.base import Rows, StatementRunner

#: The writer's own row carries this instead of a session id, and its lag is NULL. Filtered
#: out of every lag calculation: a writer is not behind itself.
WRITER_SESSION_ID = "MASTER_SESSION_ID"

#: Aurora's own replica view. ``replica_lag_in_msec`` is the storage-layer lag - how far
#: behind the volume's current state a replica's visible snapshot is - which is the number
#: the ``AuroraReplicaLag`` CloudWatch metric reports.
REPLICA_STATUS_SQL = """
    SELECT server_id,
           session_id,
           replica_lag_in_msec,
           last_update_timestamp::text AS last_update_timestamp
      FROM aurora_replica_status()
     ORDER BY session_id
""".strip()


@dataclass(frozen=True)
class Replica:
    """One instance in the cluster, as the cluster describes it."""

    server_id: str
    session_id: str
    #: ``None`` for the writer, and for a replica that has not reported yet.
    lag_ms: float | None
    last_update: str | None

    @property
    def is_writer(self) -> bool:
        return self.session_id == WRITER_SESSION_ID


def read_replica_status(runner: StatementRunner) -> list[Replica]:
    """Every instance the cluster reports, writer included."""
    rows: Rows = runner.execute(REPLICA_STATUS_SQL)
    out: list[Replica] = []
    for row in rows:
        lag = row.get("replica_lag_in_msec")
        out.append(
            Replica(
                server_id=str(row.get("server_id") or ""),
                session_id=str(row.get("session_id") or ""),
                lag_ms=None if lag is None else float(lag),
                last_update=row.get("last_update_timestamp"),
            )
        )
    return out


def readers(runner: StatementRunner) -> list[Replica]:
    return [replica for replica in read_replica_status(runner) if not replica.is_writer]


def max_lag_ms(runner: StatementRunner) -> float:
    """The furthest behind any reader is, or 0.0 when there is no reader.

    Zero rather than ``None`` for the no-reader case, because every caller is asking "is a
    reader far enough behind to matter" and a cluster with no reader answers that with no.
    A reader that exists but has not reported a lag yet is treated the same way and its
    absence from the number is visible in :func:`readers`.
    """
    lags = [replica.lag_ms for replica in readers(runner) if replica.lag_ms is not None]
    return max(lags) if lags else 0.0
