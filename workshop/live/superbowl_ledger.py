"""Sunday's durable delivery-queue and kitchen ledgers: append-only JSON lines, one owner each.

The consumer appends a queue receipt before it acknowledges WAL; the kitchen appends a
ticket for each queued order. Each ledger is its own file, independent of Aurora, and
redelivery of an order returns its existing receipt, so a retry never makes a second
ticket. A receipt is returned only after its whole line, terminator included, is written and
synced. A failed append is rolled back to the byte before it. Opening checks a complete header
before it changes anything, moves an interrupted final line to a ``.torn-<offset>`` sidecar
(synced, with its directory, before the ledger is cut), and syncs the ledger and its directory
before it trusts a receipt. Appending (rather than rewriting the file per receipt, as the
controller-host ``receipt_ledger`` does) keeps a surge-sized cohort cheap: one fsync per receipt.
"""

from __future__ import annotations

import errno
import fcntl
import json
import os
import uuid
from pathlib import Path
from typing import Any

SCHEMA = "sunday-ledger-v1"
RECEIPT_KEYS = {"delivery_queue": "queue_receipt_id", "kitchen": "kitchen_receipt_id"}
ORDER_FIELDS = frozenset({"run_id", "order_id", "event_id"})


def _identity(value: object) -> str:
    if not isinstance(value, str) or not value or len(value) > 128:
        raise ValueError("A receipt identity must be a string of 1 to 128 characters.")
    return value


def _header(run_id: str, kind: str) -> dict:
    return {"schema": SCHEMA, "run_id": run_id, "kind": kind}


def _require_kind(kind: str) -> str:
    if kind not in RECEIPT_KEYS:
        raise ValueError(f"Unknown ledger kind {kind!r}; kinds are {sorted(RECEIPT_KEYS)}.")
    return RECEIPT_KEYS[kind]


def read_receipts(
    path: Path, run_id: str, kind: str, *, offset: int = 0, with_offset: bool = False
) -> Any:
    """Read a ledger's receipts without owning it; a partial trailing line is ignored.

    Args:
        path: The ledger file.
        run_id: The run the ledger must belong to.
        kind: ``delivery_queue`` or ``kitchen``.
        offset: Byte offset of the first receipt line to read; 0 reads the header too.
        with_offset: Also return the offset just past the last complete line.

    Returns:
        The receipts, or ``(receipts, next_offset)`` when ``with_offset``.

    Raises:
        ValueError: The ledger belongs to another run or kind, or a line is not JSON.
    """
    _require_kind(kind)
    with path.open("rb") as stream:
        stream.seek(offset)
        data = stream.read()
    complete = data[: data.rfind(b"\n") + 1]
    lines = [line for line in complete.split(b"\n") if line]
    if offset == 0:
        if not lines or json.loads(lines[0]) != _header(run_id, kind):
            raise ValueError("The ledger belongs to another run or service.")
        lines = lines[1:]
    receipts = [json.loads(line) for line in lines]
    if with_offset:
        return receipts, offset + len(complete)
    return receipts


def _write_all(descriptor: int, data: bytes) -> None:
    """Write every byte, continuing after a short write; no progress is an error."""
    view = memoryview(data)
    while view:
        written = os.write(descriptor, view)
        if written <= 0:
            raise OSError(errno.EIO, "The ledger write made no progress.")
        view = view[written:]


def _sync(path: Path) -> None:
    """Sync a file or a directory through a descriptor of its own."""
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _set_aside(path: Path, start: int, tail: bytes) -> None:
    """Save ``tail`` beside the ledger without overwriting an earlier sidecar.

    The sidecar and then its directory are synced, so after a host crash the bytes are still
    there once the ledger has been cut; a failed sync raises before the ledger is touched.
    """
    for attempt in range(1000):
        suffix = f"{start}" if attempt == 0 else f"{start}-{attempt}"
        try:
            descriptor = os.open(
                path.with_name(f"{path.name}.torn-{suffix}"),
                os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                0o600,
            )
        except FileExistsError:
            continue
        try:
            _write_all(descriptor, tail)
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
        _sync(path.parent)
        return
    raise OSError(errno.EEXIST, f"Too many interrupted-line sidecars beside {path}.")


class AppendLedger:
    """One process's exclusive, append-only ledger of order receipts."""

    def __init__(self, path: Path, run_id: str, kind: str) -> None:
        """Open or create the ledger and take its exclusive lock.

        Raises:
            ValueError: Unknown kind, or an existing ledger of another run or kind.
            BlockingIOError: Another process owns this ledger.
        """
        self.key = _require_kind(kind)
        self.path, self.run_id, self.kind = path, _identity(run_id), kind
        self._unsafe = False
        self._lock: int | None = os.open(f"{path}.lock", os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(self._lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self._check_header()
            self._recover_tail()
            if not path.exists() or path.stat().st_size == 0:
                self._append(_header(run_id, kind))
            # A row an earlier process wrote but could not sync, or roll back, looks complete.
            # Trust no receipt until the ledger and its directory sync now.
            _sync(path)
            _sync(path.parent)
            self._rows = read_receipts(path, run_id, kind)
        except BaseException:
            self.close()
            raise
        self._orders = {row["order_id"]: row for row in self._rows}
        self._events = {row["event_id"]: row["order_id"] for row in self._rows}

    def close(self) -> None:
        """Release the ledger's lock."""
        if self._lock is not None:
            os.close(self._lock)
            self._lock = None

    def receipts(self) -> list[dict]:
        """Return every receipt, in the order they were recorded."""
        return list(self._rows)

    def count(self) -> int:
        """Return how many receipts the ledger holds."""
        return len(self._rows)

    def has(self, order_id: str) -> bool:
        """Return whether the ledger holds a receipt for ``order_id``."""
        return order_id in self._orders

    def _check_header(self) -> None:
        """Refuse a ledger whose complete first line is not this run's and kind's header.

        It runs before anything else touches the file, so another run's ledger is left byte for
        byte. A first line with no terminator is a header cut short, which the tail recovery
        sets aside.

        Raises:
            ValueError: The header names another run or kind, or is not JSON.
        """
        if not self.path.exists():
            return
        with self.path.open("rb") as stream:
            first = stream.readline()
        if first.endswith(b"\n") and json.loads(first) != _header(self.run_id, self.kind):
            raise ValueError("The ledger belongs to another run or service.")

    def _recover_tail(self) -> None:
        """Set aside a final line with no terminator, so the next append starts a clean line.

        A crash or a failure during an append leaves one. This writer returns no receipt for
        such a line, so the slot's redelivery records the order again. A ledger written before
        this rule can end in a line whose receipt was already returned and acknowledged: that
        order then counts only through its kitchen ticket, and the full receipt still needs its
        queue evidence. Either way the bytes move to ``<ledger>.torn-<offset>`` (the sidecar and
        its directory synced before the ledger is cut), where they stay for inspection, and the
        ledger never parses them as a receipt.
        """
        if not self.path.exists():
            return
        data = self.path.read_bytes()
        keep = data.rfind(b"\n") + 1
        if keep == len(data):
            return
        _set_aside(self.path, keep, data[keep:])
        descriptor = os.open(self.path, os.O_WRONLY)
        try:
            os.ftruncate(descriptor, keep)
            os.fsync(descriptor)
        finally:
            os.close(descriptor)

    def _append(self, row: dict) -> None:
        """Write one complete line and sync it, or leave the ledger as it was and raise.

        A failed write is rolled back to the file's size before the append. After a failed
        sync, or a failed rollback, what is on disk is unknown: the ledger refuses further
        receipts until it is reopened, which recovers the tail.
        """
        data = (json.dumps(row, sort_keys=True) + "\n").encode()
        descriptor = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        try:
            start = os.fstat(descriptor).st_size
            try:
                _write_all(descriptor, data)
            except BaseException:
                self._unsafe = True
                os.ftruncate(descriptor, start)
                os.fsync(descriptor)
                self._unsafe = False
                raise
            try:
                os.fsync(descriptor)
            except BaseException:
                self._unsafe = True
                os.ftruncate(descriptor, start)
                raise
        finally:
            os.close(descriptor)

    def record(self, payload: dict) -> dict:
        """Record one order's receipt durably, or return the receipt it already has.

        Raises:
            ValueError: The payload is not exactly this run's order identity, or it
                changes the event of a recorded order or reuses a recorded event.
            RuntimeError: The ledger was closed.
        """
        if self._lock is None:
            raise RuntimeError("This process no longer owns the ledger.")
        if self._unsafe:
            raise RuntimeError("A ledger write failed and its state is unknown; reopen the ledger.")
        if not isinstance(payload, dict) or set(payload) != ORDER_FIELDS:
            raise ValueError("A receipt names exactly run_id, order_id and event_id.")
        if payload["run_id"] != self.run_id:
            raise ValueError("A receipt must belong to this run.")
        order, event = _identity(payload["order_id"]), _identity(payload["event_id"])
        existing = self._orders.get(order)
        if existing is not None:
            if existing["event_id"] != event:
                raise ValueError("An order cannot change its event identity on retry.")
            return dict(existing)
        if event in self._events:
            raise ValueError("An event cannot refer to another order on retry.")
        row = {**payload, self.key: str(uuid.uuid4())}
        self._append(row)
        self._rows.append(row)
        self._orders[order], self._events[event] = row, order
        return dict(row)
