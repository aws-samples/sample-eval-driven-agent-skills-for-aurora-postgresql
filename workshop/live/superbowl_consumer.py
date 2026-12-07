"""The ``orders_cdc`` consumer: forwards committed orders from the slot to the kitchen queue.

Owner ``orders_cdc``, interruption ``resume`` (C3). Its registered session is the
connection that reads the slot. It peeks complete wal2json batches, validates them against
the order schema versions its configuration supports, appends each order to the durable
queue, and only then advances the slot (the controller-host ``stream_delivery`` contract,
imported unchanged). It starts supporting schema 1, the version the column default gives
the checkout's orders. ``inject`` migrates the default to 2, so the next order stops the
consumer without acknowledging anything. ``resume`` writes the compatible configuration
(schemas 1 and 2) and continues from the preserved position, only after the owner finds the
consumed ``resume_consumer`` authorization for its own session, and only once.

Usage: ``superbowl_consumer.py <config.json>`` with the run's control key and the
database password on stdin, as one private input written like the Java checkout
worker's.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "experiments/scenarios/live-week"))

from slot_reader import SLOT, SlotReader
from stream_delivery import SchemaMismatch, StreamDelivery
from superbowl_ledger import AppendLedger
from superbowl_owner import (
    Owner,
    Refused,
    control_server,
    entry,
    now,
    run_until_stopped,
)

APPLICATION_NAME = "orders-cdc-consumer"
#: The order schema versions the consumer accepts before and after its repair.
PRE_MIGRATION = frozenset({1})
REPAIRED = frozenset({1, 2})
ORDERS = ("weekend", "checkout_orders")
BATCH = 1000
PEEK_SQL = (
    "SELECT lsn::text AS lsn, xid::text AS xid, data FROM pg_logical_slot_peek_changes("
    "%s, NULL, %s, 'format-version', '1', 'add-tables', 'weekend.checkout_orders')"
)


def _orders(record: dict) -> list[dict]:
    """The order rows inserted by one decoded transaction, as column-to-value maps."""
    try:
        changes = json.loads(record["data"]).get("change") or []
    except (TypeError, ValueError, AttributeError):
        return []
    return [
        dict(zip(change.get("columnnames", []), change.get("columnvalues", []), strict=False))
        for change in changes
        if (change.get("schema"), change.get("table")) == ORDERS and change.get("kind") == "insert"
    ]


def _versions(record: dict) -> set:
    """The schema versions of the orders inserted by one decoded transaction."""
    return {row.get("schema_version") for row in _orders(record)}


def rejected_orders(record: dict) -> list[dict]:
    """Each order of a rejected transaction with its schema version, for the pause record.

    ``inject`` reads them to decide whether the stop is the migration's: every rejected
    order must carry the migrated version and have been written after the migration.
    """
    return [
        {"order_id": row.get("order_id"), "schema_version": row.get("schema_version")}
        for row in _orders(record)
    ]


def deliverable(records: list[dict], supported: frozenset) -> tuple[list[dict], object]:
    """The longest prefix of ``records`` whose orders all carry one supported version.

    ``StreamDelivery`` validates a batch against one version, so the consumer hands it one
    version at a time; transactions without orders travel with their neighbours.

    Returns:
        The prefix and its version: None for a prefix without orders, or the first
        record's unsupported version when the prefix is empty.
    """
    prefix: list[dict] = []
    version = None
    for record in records:
        found = _versions(record)
        if not found:
            prefix.append(record)
            continue
        if len(found) > 1 or (version is not None and found != {version}):
            break
        (only,) = found
        if only not in supported:
            return prefix, version if prefix else only
        version = only
        prefix.append(record)
    return prefix, version


class Consumer(Owner):
    """The slot-reading owner; one delivery step at a time under the owner lock."""

    owner = "orders_cdc"
    interruption = "resume"
    tool = "resume_consumer"

    def __init__(self, config: dict, key: str, connection: Any) -> None:
        super().__init__(config, key, connection)
        self.supported = PRE_MIGRATION
        self.paused = False
        self.rejected: list[dict] = []
        self.reader = SlotReader(
            connection, Path(config["slot_marker"]), self.run_id, self.owns_run
        )
        self.delivery = StreamDelivery(self.folder / "consumer-delivery", self.run_id, SLOT)
        self.queue = AppendLedger(self.folder / "queue.jsonl", self.run_id, "delivery_queue")
        self.journal = self.folder / "consumer-journal.jsonl"

    def peek(self) -> list[dict]:
        """Return the next complete batch of order transactions without consuming it."""
        with self.connection.cursor() as cursor:
            cursor.execute(PEEK_SQL, (SLOT, BATCH))
            columns = [c.name for c in cursor.description]
            return [
                row if isinstance(row, dict) else dict(zip(columns, row, strict=True))
                for row in cursor
            ]

    def _journal(self, before: str, result: dict) -> None:
        entry = {
            "before": before,
            "target": result["confirmed_flush_lsn"],
            "at": now(),
            "queued": result["queued"],
        }
        with self.journal.open("a") as stream:
            stream.write(json.dumps(entry) + "\n")

    def step(self) -> bool:
        """Deliver one version's run of orders; True when more records may be waiting.

        Raises:
            SchemaMismatch: The next order carries a version the configuration rejects.
        """
        with self.lock:
            if self.paused or self.done.is_set():
                return False
            slot = self.reader.read()
            records = self.peek()
            prefix, version = deliverable(records, self.supported)
            if records and not prefix:
                self.rejected = rejected_orders(records[0])
                raise SchemaMismatch(f"the consumer does not support order schema {version}")
            before = slot["confirmed_flush_lsn"]
            result = self.delivery.deliver(
                prefix,
                before,
                version if version is not None else min(self.supported),
                queue=self.queue.record,
                advance=self.reader.advance,
                owns_run=self.owns_run,
            )
            if result["status"] == "ADVANCED":
                self._journal(before, result)
            if result["status"] == "UNCERTAIN":
                self.paused = True
            self.record(
                status=result["status"],
                confirmed_flush_lsn=result.get("confirmed_flush_lsn", before),
                queued_total=self.queue.count(),
                supported_schemas=sorted(self.supported),
            )
            return len(prefix) < len(records) or len(records) >= BATCH

    def _pause(self, status: str, error: str | None = None, **fields: Any) -> None:
        with self.lock:
            self.paused = True
            self.record(
                status=status, supported_schemas=sorted(self.supported), error=error, **fields
            )

    def loop(self) -> None:
        """Deliver until stopped; a schema mismatch or any fault pauses without acknowledging."""
        while not self.done.is_set():
            full = False
            try:
                full = self.step()
            except SchemaMismatch as error:
                self._pause("SCHEMA_MISMATCH", str(error), rejected=self.rejected)
            except Exception as error:  # broad: any fault preserves the slot and waits
                self._pause("RECONCILIATION_REQUIRED", type(error).__name__)
            if not full:
                self.done.wait(0.5)

    def resume(self) -> dict:
        """Write the compatible configuration and resume from the preserved position.

        Raises:
            Refused: The consumer already resumed, no consumed ``resume_consumer``
                authorization names this session, or the slot is missing or no longer at
                the position the delivery journal holds.
        """
        with self.lock:
            if self.state.get("resumed_at"):
                raise Refused(
                    "the consumer already resumed; a second resume would move its bookmark"
                )
            authorization = self.authorized()
            try:
                slot = self.reader.read()
                self.delivery.reconcile_position(slot["confirmed_flush_lsn"])
            except (RuntimeError, ValueError) as error:
                self.record(status="RECONCILIATION_REQUIRED", error=type(error).__name__)
                raise Refused(f"the preserved slot position cannot be resumed: {error}") from error
            self.supported = REPAIRED
            self.paused = False
            self.reregister()
            self.record(
                status="RESUMED",
                supported_schemas=sorted(REPAIRED),
                resumed_at=now(),
                resumed_from=slot["confirmed_flush_lsn"],
                authorization_id=authorization,
                error=None,
            )
            return {"status": "RESUMED", "supported_schemas": sorted(REPAIRED)}


def main() -> int:
    """Run the consumer until SIGTERM; its identity is its slot-reading session."""
    from psycopg.rows import dict_row
    from week_host import writer_connection

    config, key = entry(__file__)
    connection = writer_connection(APPLICATION_NAME)
    connection.row_factory = dict_row
    consumer = Consumer(config, key, connection)
    consumer.register()
    consumer.record(status="IDLE", supported_schemas=sorted(PRE_MIGRATION), queued_total=0)
    server = control_server(consumer, {"resume": consumer.resume})
    try:
        return run_until_stopped(consumer, server, consumer.loop)
    finally:
        consumer.queue.close()
        connection.close()


if __name__ == "__main__":
    raise SystemExit(main())
