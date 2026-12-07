"""The kitchen-ticket service: turns queued orders into exactly one kitchen ticket each.

Owner ``kitchen``, interruption ``resume`` (C3). The kitchen needs no database access to
deliver, so it holds a dedicated identity session (``application_name``
``kitchen-ticket-service``) only to be bound and authorized. It reads the consumer's durable
queue, and its own ledger deduplicates by order and event, so redelivery never makes a
second ticket (the controller-host ``deliver_to_kitchen`` contract, imported unchanged). The
advanced variant stops it at injection; ``resume`` restarts it only after it finds the
consumed ``resume_kitchen`` authorization for its own session.

Usage: ``superbowl_kitchen.py <config.json>`` with the run's control key and the
database password on stdin, as one private input written like the Java checkout
worker's.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "experiments/scenarios/live-week"))

from stream_delivery import deliver_to_kitchen
from superbowl_ledger import AppendLedger, read_receipts
from superbowl_owner import Owner, Refused, control_server, entry, now, run_until_stopped

APPLICATION_NAME = "kitchen-ticket-service"


class Kitchen(Owner):
    """The ticket owner; reads the queue incrementally and records tickets durably."""

    owner = "kitchen"
    interruption = "resume"
    tool = "resume_kitchen"

    def __init__(self, config: dict, key: str, connection: Any) -> None:
        super().__init__(config, key, connection)
        self.paused = False
        self.ledger = AppendLedger(self.folder / "kitchen.jsonl", self.run_id, "kitchen")
        self.queue_path = self.folder / "queue.jsonl"
        self.offset = 0
        self.pending: list[dict] = []

    def step(self) -> int:
        """Deliver every queued order that has no ticket yet; return how many were delivered."""
        with self.lock:
            if self.paused or self.done.is_set() or not self.queue_path.exists():
                return 0
            rows, self.offset = read_receipts(
                self.queue_path,
                self.run_id,
                "delivery_queue",
                offset=self.offset,
                with_offset=True,
            )
            self.pending.extend(row for row in rows if not self.ledger.has(row["order_id"]))
            delivered = deliver_to_kitchen(
                self.run_id, self.pending, acknowledge=self.ledger.record, owns_run=self.owns_run
            )
            self.pending = []
            self.record(
                status="DELIVERING" if delivered else "IDLE",
                tickets_total=self.ledger.count(),
                queue_offset=self.offset,
            )
            return len(delivered)

    def loop(self) -> None:
        """Deliver until stopped; any fault stops delivery and is recorded."""
        while not self.done.is_set():
            try:
                self.step()
            except Exception as error:  # broad: a fault stops tickets until inspected
                with self.lock:
                    self.paused = True
                    self.record(status="UNAVAILABLE", error=type(error).__name__)
            self.done.wait(0.5)

    def fault(self) -> dict:
        """Stop issuing tickets (the advanced variant's kitchen outage)."""
        with self.lock:
            self.paused = True
            self.record(status="STOPPED", stopped_at=now())
            return {"status": "STOPPED"}

    def resume(self) -> dict:
        """Resume issuing tickets from the queue, after the owner finds its authorization.

        Raises:
            Refused: The kitchen already resumed or is not stopped, or no consumed
                ``resume_kitchen`` authorization names this session.
        """
        with self.lock:
            if self.state.get("resumed_at"):
                raise Refused("the kitchen already resumed")
            if not self.paused:
                raise Refused("the kitchen is not stopped; there is nothing to resume")
            authorization = self.authorized()
            self.paused = False
            self.reregister()
            self.record(
                status="RESUMED", resumed_at=now(), authorization_id=authorization, error=None
            )
            return {"status": "RESUMED"}


def main() -> int:
    """Run the kitchen until SIGTERM; its identity is a dedicated idle session."""
    from psycopg.rows import dict_row
    from week_host import writer_connection

    config, key = entry(__file__)
    connection = writer_connection(APPLICATION_NAME)
    connection.row_factory = dict_row
    kitchen = Kitchen(config, key, connection)
    kitchen.register()
    kitchen.record(status="IDLE", tickets_total=kitchen.ledger.count())
    server = control_server(kitchen, {"fault": kitchen.fault, "resume": kitchen.resume})
    try:
        return run_until_stopped(kitchen, server, kitchen.loop)
    finally:
        kitchen.ledger.close()
        connection.close()


if __name__ == "__main__":
    raise SystemExit(main())
