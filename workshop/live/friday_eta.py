"""The Friday ETA recompute owner, ``eta-recompute``: the advanced track's blocker.

It registers its own backend (owner ``eta``, interruption ``permitted``), takes restaurant
42's merchant row in a recompute transaction that moves no money, and holds it. Its work
can always be recomputed, so its registry entry permits termination: when the lane's
authorized ``terminate --owner eta`` ends its backend, the owner records the lost
connection and exits without retrying. SIGTERM rolls back and exits.

Usage: ``friday_eta.py <config.json>`` with ``{"database_password": ...}`` on stdin; its
environment carries no credential. The config names ``run_id``, ``worker_run``,
``merchant_id``, ``hold_seconds``, ``state`` and ``events``.
"""

from __future__ import annotations

import sys
import time
from typing import Any

import week_host
from friday_owner import (
    ConnectionLost,
    OwnerLog,
    close_quietly,
    hold,
    install_stop,
    load_config,
    mark_lifecycle,
    read_private,
)
from week_registry import SCHEMA, register_self

APPLICATION = "eta-recompute"


def recompute(config: dict, log: OwnerLog, stop: Any) -> None:
    """Hold the merchant row until terminated, stopped or out of time; never retry."""
    connection = week_host.writer_connection(APPLICATION, autocommit=False)
    fields: dict = {}
    try:
        fields = register_self(
            connection,
            run_id=config["run_id"],
            worker_run=config["worker_run"],
            owner="eta",
            interruption="permitted",
            registry_version=1,
            restart_count=1,
        )
        log.event("registered", 1, registry_version=1)
        updated = connection.execute(
            f"UPDATE {SCHEMA}.merchants SET open_orders = open_orders "  # noqa: S608
            "WHERE run_id = %s AND merchant_id = %s",
            (config["run_id"], config["merchant_id"]),
        )
        if updated.rowcount != 1:
            raise RuntimeError("The run's merchant row is missing.")
        log.event("holding", 1)
        log.state(state="HOLDING", restart_count=1)
        deadline = time.monotonic() + float(config["hold_seconds"])
        outcome = hold(connection, stop=stop, request=None, deadline=deadline)
        connection.rollback()
        log.event("rolled_back", 1, reason=outcome)
        mark_lifecycle(log, fields, lifecycle="stopped", version=2)
        log.state(state="STOPPED")
    except ConnectionLost:
        log.event("connection_lost", 1)
        if fields:
            mark_lifecycle(log, fields, lifecycle="terminated", version=2)
        log.state(state="TERMINATED")
    finally:
        close_quietly(connection)


def main(argv: list[str] | None = None) -> int:
    """Run the recompute once and exit."""
    config = load_config(sys.argv[1:] if argv is None else argv)
    read_private(sys.stdin)
    log = OwnerLog(config, run_id=config["run_id"], worker_run=config["worker_run"])
    log.state(state="STARTING", restart_count=0)
    stop = install_stop()
    try:
        recompute(config, log, stop)
    finally:
        log.event("stopped", 1)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
