"""Durable logical-decoding delivery: queue first, acknowledge the slot last.

Uses wal2json format 1 transaction records. PostgreSQL peek does not consume
changes; only the explicit advance after durable queue receipts acknowledges
them. A process must exclusively own the slot and its run before using this
component. Slot creation, retirement and model actions are outside this module.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from receipt_ledger import atomic_json


class SchemaMismatch(ValueError):
    """Preserve the slot position while a compatible consumer is unavailable."""


def lsn_number(value: str) -> int:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9A-Fa-f]+/[0-9A-Fa-f]{1,8}", value):
        raise ValueError("Invalid PostgreSQL WAL position.")
    high, low = value.split("/")
    return (int(high, 16) << 32) + int(low, 16)


def decode_orders(records: list[dict], run_id: str, supported_schema: int) -> list[dict]:
    """Validate a complete peek batch before queuing any part of it."""
    orders = []
    previous = -1
    for record in records:
        position = lsn_number(record["lsn"])
        if position < previous:
            raise ValueError("WAL records are not in commit order.")
        previous = position
        transaction = json.loads(record["data"])
        if not isinstance(transaction.get("change"), list):
            raise ValueError("The decoder did not return complete transaction records.")
        for change in transaction["change"]:
            if change.get("schema") != "weekend" or change.get("table") != "checkout_orders":
                continue
            if change.get("kind") != "insert":
                raise ValueError("The append-only order stream contains a non-insert change.")
            names, values = change["columnnames"], change["columnvalues"]
            if len(names) != len(values) or len(set(names)) != len(names):
                raise ValueError("Ambiguous decoded columns.")
            row = dict(zip(names, values, strict=True))
            if row.get("run_id") != run_id:
                raise ValueError(
                    "The slot includes an order from another run; reconcile its owner."
                )
            if (
                type(row.get("schema_version")) is not int
                or row["schema_version"] != supported_schema
            ):
                raise SchemaMismatch("The consumer does not support this order schema.")
            if not all(
                isinstance(row.get(key), str) and 0 < len(row[key]) <= 128
                for key in ("run_id", "order_id", "event_id")
            ):
                raise ValueError("Decoded order identity is incomplete.")
            orders.append({key: row[key] for key in ("run_id", "order_id", "event_id")})
    return orders


class StreamDelivery:
    def __init__(self, directory: Path, run_id: str, slot: str):
        self.directory, self.run_id, self.slot = directory, run_id, slot
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.intent = directory / "advance-intent.json"

    def reconcile_position(self, observed: str):
        """A lost advance response may leave only the old or intended position."""
        if not self.intent.exists():
            return
        intent = json.loads(self.intent.read_text())
        if intent["run_id"] != self.run_id or intent["slot"] != self.slot:
            raise ValueError("The consumer journal belongs to another stream.")
        if lsn_number(observed) not in {lsn_number(intent["before"]), lsn_number(intent["target"])}:
            raise ValueError("Slot progress differs from the durable delivery journal.")

    def deliver(
        self, records: list[dict], before: str, supported_schema: int, *, queue, advance, owns_run
    ):
        if not owns_run():
            raise RuntimeError("The consumer does not own this run.")
        self.reconcile_position(before)
        if not records:
            return {"status": "IDLE", "queued": 0, "confirmed_flush_lsn": before}
        if lsn_number(records[0]["lsn"]) < lsn_number(before):
            raise ValueError("Peek returned a record before the confirmed position.")
        orders = decode_orders(records, self.run_id, supported_schema)
        receipts = []
        for order in orders:
            if not owns_run():
                raise RuntimeError("The consumer lost ownership before durable delivery.")
            receipt = queue(order)
            if any(receipt.get(key) != value for key, value in order.items()) or not receipt.get(
                "queue_receipt_id"
            ):
                raise ValueError("Durable queue did not acknowledge the exact order/event.")
            receipts.append(receipt)
        target = records[-1]["lsn"]
        journal = {
            "run_id": self.run_id,
            "slot": self.slot,
            "before": before,
            "target": target,
            "batch_sha256": hashlib.sha256(
                json.dumps(records, sort_keys=True).encode()
            ).hexdigest(),
            "queue_receipts": receipts,
            "state": "DURABLE_BEFORE_ADVANCE",
        }
        atomic_json(self.intent, journal)
        if not owns_run():
            raise RuntimeError("The consumer lost ownership before acknowledging WAL.")
        try:
            actual = advance(self.slot, target)
            if lsn_number(actual) != lsn_number(target):
                raise ValueError("Aurora acknowledged an unexpected stream position.")
        except Exception:
            # Keep the durable intent; never advance again based on a guess.
            return {"status": "UNCERTAIN", "queued": len(receipts), "target": target}
        atomic_json(self.intent, {**journal, "state": "ADVANCED", "observed": actual})
        return {"status": "ADVANCED", "queued": len(receipts), "confirmed_flush_lsn": actual}


def deliver_to_kitchen(run_id: str, queued: list[dict], *, acknowledge, owns_run) -> list[dict]:
    """Kitchen redelivery is safe only because the receiver retains one effect per order/event."""
    receipts = []
    for row in queued:
        if row.get("run_id") != run_id or not row.get("queue_receipt_id"):
            raise ValueError("Queue record belongs to another stream or lacks a durable receipt.")
        if not owns_run():
            raise RuntimeError("Kitchen delivery no longer owns this run.")
        order = {key: row[key] for key in ("run_id", "order_id", "event_id")}
        receipt = acknowledge(order)
        if any(receipt.get(key) != value for key, value in order.items()) or not receipt.get(
            "kitchen_receipt_id"
        ):
            raise ValueError("Kitchen did not acknowledge the exact order/event.")
        receipts.append(receipt)
    return receipts
