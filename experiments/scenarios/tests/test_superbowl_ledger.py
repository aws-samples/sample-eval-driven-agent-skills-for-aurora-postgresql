"""Sunday's durable queue and kitchen ledgers: append-only, deduplicated, one owner each."""

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "workshop/live"))
from superbowl_ledger import AppendLedger, read_receipts  # noqa: E402

RUN = "superbowl-20260926T201500Z-1a2b3c4d"


def order(n, event=None):
    return {"run_id": RUN, "order_id": f"order-{n}", "event_id": event or f"event-{n}"}


def test_a_receipt_is_appended_and_survives_reopening(tmp_path):
    path = tmp_path / "kitchen.jsonl"
    ledger = AppendLedger(path, RUN, "kitchen")
    receipt = ledger.record(order(1))
    assert receipt["order_id"] == "order-1" and receipt["kitchen_receipt_id"]
    ledger.close()
    reopened = AppendLedger(path, RUN, "kitchen")
    assert reopened.receipts() == [receipt]
    assert read_receipts(path, RUN, "kitchen") == [receipt]


def test_redelivery_returns_the_same_receipt_and_writes_nothing(tmp_path):
    path = tmp_path / "queue.jsonl"
    ledger = AppendLedger(path, RUN, "delivery_queue")
    first = ledger.record(order(1))
    size = path.stat().st_size
    assert ledger.record(order(1)) == first
    assert path.stat().st_size == size
    assert first["queue_receipt_id"]


@pytest.mark.parametrize(
    "payload",
    [
        order(1, "another-event"),
        {**order(2), "event_id": "event-1"},
    ],
)
def test_an_order_or_event_cannot_change_identity(tmp_path, payload):
    ledger = AppendLedger(tmp_path / "k.jsonl", RUN, "kitchen")
    ledger.record(order(1))
    with pytest.raises(ValueError):
        ledger.record(payload)


@pytest.mark.parametrize(
    "payload",
    [
        {**order(1), "run_id": "superbowl-20260926T201500Z-00000000"},
        {**order(1), "extra": "field"},
        {"run_id": RUN, "order_id": "order-1"},
        {**order(1), "order_id": ""},
        {**order(1), "event_id": "x" * 129},
    ],
)
def test_a_foreign_or_malformed_effect_is_refused(tmp_path, payload):
    with pytest.raises(ValueError):
        AppendLedger(tmp_path / "k.jsonl", RUN, "kitchen").record(payload)


def test_one_process_owns_a_ledger(tmp_path):
    path = tmp_path / "k.jsonl"
    AppendLedger(path, RUN, "kitchen")
    with pytest.raises(BlockingIOError):
        AppendLedger(path, RUN, "kitchen")


def test_a_ledger_of_another_run_or_kind_is_refused(tmp_path):
    path = tmp_path / "k.jsonl"
    ledger = AppendLedger(path, RUN, "kitchen")
    ledger.record(order(1))
    ledger.close()
    with pytest.raises(ValueError):
        AppendLedger(path, "superbowl-20260926T201500Z-00000000", "kitchen")
    with pytest.raises(ValueError):
        read_receipts(path, RUN, "delivery_queue")


def test_a_reader_ignores_a_partial_trailing_line(tmp_path):
    path = tmp_path / "k.jsonl"
    ledger = AppendLedger(path, RUN, "kitchen")
    receipt = ledger.record(order(1))
    with path.open("a") as stream:
        stream.write(json.dumps(order(2))[:20])
    assert read_receipts(path, RUN, "kitchen") == [receipt]


def test_a_reader_can_resume_from_an_offset(tmp_path):
    path = tmp_path / "q.jsonl"
    ledger = AppendLedger(path, RUN, "delivery_queue")
    ledger.record(order(1))
    rows, offset = read_receipts(path, RUN, "delivery_queue", offset=0, with_offset=True)
    second = ledger.record(order(2))
    more, _ = read_receipts(path, RUN, "delivery_queue", offset=offset, with_offset=True)
    assert len(rows) == 1 and more == [second]


def test_an_unknown_kind_is_refused(tmp_path):
    with pytest.raises(ValueError):
        AppendLedger(tmp_path / "x.jsonl", RUN, "test_provider")


def test_each_new_receipt_is_synced_to_disk_before_it_is_returned(tmp_path, monkeypatch):
    import superbowl_ledger

    ledger = AppendLedger(tmp_path / "q.jsonl", RUN, "delivery_queue")
    synced = []
    real = superbowl_ledger.os.fsync

    def fsync(descriptor):
        synced.append(tmp_path.joinpath("q.jsonl").read_text().count("\n"))
        real(descriptor)

    monkeypatch.setattr(superbowl_ledger.os, "fsync", fsync)
    ledger.record(order(1))
    ledger.record(order(1))
    ledger.record(order(2))
    assert synced == [2, 3]


# --- Durable delivery: a receipt exists only for a complete, synced line -----------------------

import errno  # noqa: E402

import superbowl_ledger  # noqa: E402

sys.path.insert(0, str(ROOT / "experiments/scenarios/live-week"))
from stream_delivery import StreamDelivery, deliver_to_kitchen  # noqa: E402

REAL_WRITE = superbowl_ledger.os.write
HALF = 80


def wal_records(count):
    """A peek batch of ``count`` committed orders, one transaction each."""
    return [
        {
            "lsn": f"0/{0x200 + n:X}",
            "xid": str(100 + n),
            "data": json.dumps(
                {
                    "change": [
                        {
                            "kind": "insert",
                            "schema": "weekend",
                            "table": "checkout_orders",
                            "columnnames": ["run_id", "order_id", "event_id", "schema_version"],
                            "columnvalues": [RUN, f"order-{n}", f"event-{n}", 1],
                        }
                    ]
                }
            ),
        }
        for n in range(1, count + 1)
    ]


class FakeSlot:
    def __init__(self):
        self.advances = []

    def advance(self, slot, target):
        self.advances.append(target)
        return target


def parse_file(path):
    """Independently parse the file: every line must be complete JSON ending in a newline."""
    data = path.read_bytes()
    assert data == b"" or data.endswith(b"\n"), "file does not end with a record terminator"
    return [json.loads(line) for line in data.split(b"\n") if line]


def deliver(tmp_path, queue, slot, count=1):
    delivery = StreamDelivery(tmp_path / "journal", RUN, "orders_cdc")
    return delivery.deliver(
        wal_records(count), "0/100", 1, queue=queue, advance=slot.advance, owns_run=lambda: True
    )


def limit_first_write(monkeypatch, *, then):
    """First ledger write is cut to HALF bytes; later writes follow ``then``."""
    calls = []

    def write(descriptor, data):
        calls.append(len(data))
        if len(calls) == 1:
            return REAL_WRITE(descriptor, data[:HALF])
        return then(descriptor, data)

    monkeypatch.setattr(superbowl_ledger.os, "write", write)
    return calls


def test_a_short_write_is_completed_before_the_receipt_and_the_ack(tmp_path, monkeypatch):
    path, slot = tmp_path / "queue.jsonl", FakeSlot()
    ledger = AppendLedger(path, RUN, "delivery_queue")
    calls = limit_first_write(monkeypatch, then=REAL_WRITE)
    result = deliver(tmp_path, ledger.record, slot)
    rows = parse_file(path)
    assert [r["order_id"] for r in rows[1:]] == ["order-1"] and len(calls) == 2
    assert result["status"] == "ADVANCED" and slot.advances == ["0/201"]
    assert read_receipts(path, RUN, "delivery_queue") == rows[1:]


def test_a_write_error_after_a_partial_write_leaves_no_ack_and_no_fragment(tmp_path, monkeypatch):
    path, slot = tmp_path / "queue.jsonl", FakeSlot()
    ledger = AppendLedger(path, RUN, "delivery_queue")
    header = path.read_bytes()

    def fail(descriptor, data):
        raise OSError(errno.ENOSPC, "No space left on device")

    limit_first_write(monkeypatch, then=fail)
    with pytest.raises(OSError):
        deliver(tmp_path, ledger.record, slot)
    assert slot.advances == []
    assert path.read_bytes() == header
    assert ledger.count() == 0 and not ledger.has("order-1")
    monkeypatch.setattr(superbowl_ledger.os, "write", REAL_WRITE)
    assert deliver(tmp_path, ledger.record, slot)["status"] == "ADVANCED"
    assert [r["order_id"] for r in parse_file(path)[1:]] == ["order-1"]
    assert slot.advances == ["0/201"]


def test_zero_progress_fails_instead_of_looping_or_acknowledging(tmp_path, monkeypatch):
    path, slot = tmp_path / "queue.jsonl", FakeSlot()
    ledger = AppendLedger(path, RUN, "delivery_queue")
    header = path.read_bytes()
    calls = []

    def stalled(descriptor, data):
        calls.append(len(data))
        if len(calls) > 50:
            raise AssertionError("the writer kept retrying a write that makes no progress")
        return 0

    monkeypatch.setattr(superbowl_ledger.os, "write", stalled)
    with pytest.raises(OSError):
        deliver(tmp_path, ledger.record, slot)
    assert slot.advances == [] and path.read_bytes() == header and ledger.count() == 0


def test_an_fsync_failure_gives_no_receipt_and_stops_the_ledger(tmp_path, monkeypatch):
    path, slot = tmp_path / "queue.jsonl", FakeSlot()
    ledger = AppendLedger(path, RUN, "delivery_queue")

    def broken(descriptor):
        raise OSError(errno.EIO, "Input/output error")

    monkeypatch.setattr(superbowl_ledger.os, "fsync", broken)
    with pytest.raises(OSError):
        deliver(tmp_path, ledger.record, slot)
    assert slot.advances == [] and ledger.count() == 0
    with pytest.raises(RuntimeError):
        ledger.record(order(1))
    ledger.close()
    monkeypatch.undo()
    reopened = AppendLedger(path, RUN, "delivery_queue")
    assert deliver(tmp_path, reopened.record, slot)["status"] == "ADVANCED"
    assert [r["order_id"] for r in parse_file(path)[1:]] == ["order-1"]


def torn_queue(tmp_path, tail):
    path = tmp_path / "queue.jsonl"
    ledger = AppendLedger(path, RUN, "delivery_queue")
    kept = ledger.record(order(1))
    ledger.close()
    with path.open("ab") as stream:
        stream.write(tail)
    return path, kept


@pytest.mark.parametrize(
    "tail",
    [
        b'{"event_id": "event-2", "order_id": "ord',
        json.dumps({**order(2), "queue_receipt_id": "x"}, sort_keys=True).encode(),
    ],
    ids=["fragment", "complete-json-without-terminator"],
)
def test_reopening_recovers_an_interrupted_final_line_before_appending(tmp_path, tail):
    path, kept = torn_queue(tmp_path, tail)
    slot = FakeSlot()
    ledger = AppendLedger(path, RUN, "delivery_queue")
    assert ledger.receipts() == [kept]
    assert [p.read_bytes() for p in tmp_path.glob("queue.jsonl.torn-*")] == [tail]
    result = deliver(tmp_path, ledger.record, slot, count=2)
    assert result["status"] == "ADVANCED" and slot.advances == ["0/202"]
    rows = parse_file(path)[1:]
    assert [r["order_id"] for r in rows] == ["order-1", "order-2"]
    assert rows[0] == kept and "x" not in {r["queue_receipt_id"] for r in rows}
    assert read_receipts(path, RUN, "delivery_queue") == rows


def test_a_header_that_was_cut_short_is_rewritten_on_reopen(tmp_path):
    path = tmp_path / "queue.jsonl"
    path.write_bytes(b'{"kind": "delivery_')
    ledger = AppendLedger(path, RUN, "delivery_queue")
    ledger.record(order(1))
    assert [r["order_id"] for r in parse_file(path)[1:]] == ["order-1"]


def test_replay_after_a_torn_queue_gives_one_queue_row_and_one_ticket_per_order(tmp_path):
    queue_path, kitchen_path, slot = tmp_path / "q.jsonl", tmp_path / "k.jsonl", FakeSlot()
    queue = AppendLedger(queue_path, RUN, "delivery_queue")
    deliver(tmp_path, queue.record, slot, count=1)
    queue.close()
    torn = json.dumps({**order(2), "queue_receipt_id": "lost"}, sort_keys=True).encode()[:HALF]
    with queue_path.open("ab") as stream:  # the process died during order 2's append
        stream.write(torn)
    queue = AppendLedger(queue_path, RUN, "delivery_queue")
    for _ in range(2):  # the slot never advanced past order 1, so the batch comes again
        assert deliver(tmp_path, queue.record, slot, count=2)["status"] == "ADVANCED"
    rows = read_receipts(queue_path, RUN, "delivery_queue")
    assert [r["order_id"] for r in rows] == ["order-1", "order-2"]
    assert "lost" not in {r["queue_receipt_id"] for r in rows}
    kitchen = AppendLedger(kitchen_path, RUN, "kitchen")
    for _ in range(2):
        deliver_to_kitchen(RUN, rows, acknowledge=kitchen.record, owns_run=lambda: True)
    assert sorted(r["order_id"] for r in parse_file(kitchen_path)[1:]) == ["order-1", "order-2"]
    assert kitchen.count() == 2


# --- Reopening validates before it touches the file, and syncs before it trusts it -------------
# ``superbowl_ledger.os`` is the ``os`` module, so these patches reach every caller in the test.

import os  # noqa: E402
import stat  # noqa: E402

REAL_FSYNC = superbowl_ledger.os.fsync
REAL_FTRUNCATE = superbowl_ledger.os.ftruncate


def named(directory, descriptor):
    """``dir`` for a directory descriptor, else the name of the file it holds in ``directory``."""
    info = os.fstat(descriptor)
    if stat.S_ISDIR(info.st_mode):
        return "dir"
    return {p.stat().st_ino: p.name for p in directory.iterdir()}.get(info.st_ino, "?")


def test_reopening_after_a_failed_sync_and_rollback_syncs_before_any_receipt(tmp_path, monkeypatch):
    path, slot = tmp_path / "queue.jsonl", FakeSlot()
    ledger = AppendLedger(path, RUN, "delivery_queue")

    def broken(descriptor, *args):
        raise OSError(errno.EIO, "Input/output error")

    monkeypatch.setattr(superbowl_ledger.os, "fsync", broken)
    monkeypatch.setattr(superbowl_ledger.os, "ftruncate", broken)
    with pytest.raises(OSError):
        ledger.record(order(1))
    ledger.close()
    assert [r["order_id"] for r in parse_file(path)[1:]] == ["order-1"]  # the rollback failed
    # The storage still cannot sync: opening must refuse rather than trust the unsynced row.
    monkeypatch.setattr(superbowl_ledger.os, "ftruncate", REAL_FTRUNCATE)
    with pytest.raises(OSError):
        AppendLedger(path, RUN, "delivery_queue")
    # Once the ledger and its directory sync on opening, the row is durable and may be returned.
    synced = []
    monkeypatch.setattr(
        superbowl_ledger.os, "fsync", lambda d: (synced.append(named(tmp_path, d)), REAL_FSYNC(d))
    )
    reopened = AppendLedger(path, RUN, "delivery_queue")
    assert synced[:2] == ["queue.jsonl", "dir"]
    assert deliver(tmp_path, reopened.record, slot)["status"] == "ADVANCED"
    assert slot.advances == ["0/201"]
    assert [r["order_id"] for r in parse_file(path)[1:]] == ["order-1"]


@pytest.mark.parametrize(
    ("run", "kind"),
    [("superbowl-20260927T000000Z-ffffffff", "delivery_queue"), (RUN, "kitchen")],
    ids=["wrong-run", "wrong-kind"],
)
def test_a_ledger_of_another_run_or_kind_is_refused_before_anything_changes(tmp_path, run, kind):
    path, _ = torn_queue(tmp_path, b'{"event_id": "event-2", "ord')
    before = path.read_bytes()
    with pytest.raises(ValueError, match="another run or service"):
        AppendLedger(path, run, kind)
    assert path.read_bytes() == before
    assert list(tmp_path.glob("queue.jsonl.torn-*")) == []


def test_the_sidecar_and_its_directory_are_synced_before_the_ledger_is_cut(tmp_path, monkeypatch):
    path, _ = torn_queue(tmp_path, b'{"event_id": "event-2", "ord')
    steps = []
    monkeypatch.setattr(
        superbowl_ledger.os,
        "fsync",
        lambda d: (steps.append(("sync", named(tmp_path, d))), REAL_FSYNC(d)),
    )
    monkeypatch.setattr(
        superbowl_ledger.os,
        "ftruncate",
        lambda d, n: (steps.append(("cut", named(tmp_path, d))), REAL_FTRUNCATE(d, n)),
    )
    AppendLedger(path, RUN, "delivery_queue").close()
    sidecar = next(tmp_path.glob("queue.jsonl.torn-*")).name
    cut = steps.index(("cut", "queue.jsonl"))
    assert steps.index(("sync", sidecar)) < steps.index(("sync", "dir")) < cut


def test_a_failed_directory_sync_leaves_the_interrupted_line_in_place(tmp_path, monkeypatch):
    path, _ = torn_queue(tmp_path, b'{"event_id": "event-2", "ord')
    before = path.read_bytes()

    def fsync(descriptor):
        if stat.S_ISDIR(os.fstat(descriptor).st_mode):
            raise OSError(errno.EIO, "Input/output error")
        REAL_FSYNC(descriptor)

    monkeypatch.setattr(superbowl_ledger.os, "fsync", fsync)
    with pytest.raises(OSError):
        AppendLedger(path, RUN, "delivery_queue")
    assert path.read_bytes() == before
