"""Durable test-provider and kitchen receipts, independent of Aurora transactions.

Each service owns one ledger on encrypted persistent runner storage. This is a
bounded workload component, not a production payment provider or an HA queue.
Atomic, fsynced snapshots make a response loss distinguishable from a missing
effect. No real payment network is contacted.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import tempfile
import threading
import uuid
from pathlib import Path


def atomic_json(path: Path, value: dict) -> None:
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as stream:
            temporary = stream.name
            os.chmod(temporary, 0o600)
            json.dump(value, stream, sort_keys=True)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    finally:
        if temporary and os.path.exists(temporary):
            os.unlink(temporary)


def _text(value) -> str:
    if not isinstance(value, str) or not value or len(value) > 128:
        raise ValueError("Receipt identity is invalid.")
    return value


class ReceiptLedger:
    """One service process per ledger; callers may concurrently use its threads."""

    def __init__(self, path: Path, run_id: str, kind: str):
        if kind not in {"test_provider", "kitchen", "delivery_queue"}:
            raise ValueError("Unknown ledger kind.")
        self.path, self.run_id, self.kind = path, _text(run_id), kind
        self.lock = threading.Lock()
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        self._lease = os.open(str(path) + ".lock", os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(self._lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if path.exists():
                self._read()
            else:
                # The controller claims the run directory exclusively before
                # creating a ledger. An existing directory is never a fresh trial.
                atomic_json(path, {"run_id": run_id, "kind": kind, "receipts": []})
        except BaseException:
            self.close()
            raise

    def close(self) -> None:
        if self._lease is not None:
            os.close(self._lease)
            self._lease = None

    def _read(self) -> dict:
        if self._lease is None:
            raise RuntimeError("The service no longer owns this ledger.")
        value = json.loads(self.path.read_text())
        if value.get("run_id") != self.run_id or value.get("kind") != self.kind:
            raise ValueError("Ledger belongs to another run or service.")
        if not isinstance(value.get("receipts"), list):
            raise ValueError("Ledger receipt collection is invalid.")
        return value

    def read(self) -> dict:
        with self.lock:
            value = self._read()
            return {**value, "sha256": hashlib.sha256(self.path.read_bytes()).hexdigest()}

    def record(self, payload: dict) -> dict:
        if payload.get("run_id") != self.run_id:
            raise ValueError("A receipt must belong to this run.")
        with self.lock:
            value = self._read()
            if self.kind == "test_provider":
                required = {
                    "run_id",
                    "merchant_id",
                    "period_id",
                    "chunk_id",
                    "amount_minor",
                    "currency",
                }
                if set(payload) != required:
                    raise ValueError("The provider request has unexpected fields.")
                for key in ("merchant_id", "period_id", "chunk_id"):
                    _text(payload[key])
                if type(payload["amount_minor"]) is not int or payload["amount_minor"] <= 0:
                    raise ValueError("The provider requires positive integer minor units.")
                currency = payload["currency"]
                if not isinstance(currency, str) or len(currency) != 3 or not currency.isupper():
                    raise ValueError("The provider requires a currency.")
                # Deliberately no provider idempotency key: retrying after an
                # Aurora rollback demonstrates the real external-effect risk.
                row = {**payload, "provider_receipt_id": str(uuid.uuid4()), "status": "paid"}
            else:
                if set(payload) != {"run_id", "order_id", "event_id"}:
                    raise ValueError("The delivery request has unexpected fields.")
                _text(payload["order_id"])
                _text(payload["event_id"])
                for existing in value["receipts"]:
                    if existing["order_id"] == payload["order_id"]:
                        if existing["event_id"] != payload["event_id"]:
                            raise ValueError("An order cannot change its event identity on retry.")
                        return existing
                    if existing["event_id"] == payload["event_id"]:
                        raise ValueError("An event cannot refer to another order on retry.")
                key = "kitchen_receipt_id" if self.kind == "kitchen" else "queue_receipt_id"
                row = {**payload, key: str(uuid.uuid4())}
            value["receipts"].append(row)
            atomic_json(self.path, value)
            return row
