"""No WAL acknowledgement before durable queue storage; redelivery has one effect."""

import importlib.util
import json
import sys
from pathlib import Path

import pytest

root = Path(__file__).parents[1] / "live-week"
sys.path.insert(0, str(root))
spec = importlib.util.spec_from_file_location("week_stream_delivery", root / "stream_delivery.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
from receipt_ledger import ReceiptLedger  # noqa: E402


def records():
    return [
        {
            "lsn": "0/200",
            "xid": "123",
            "data": json.dumps(
                {
                    "change": [
                        {
                            "kind": "insert",
                            "schema": "weekend",
                            "table": "checkout_orders",
                            "columnnames": ["run_id", "order_id", "event_id", "schema_version"],
                            "columnvalues": ["week-superbowl-test", "order-1", "event-1", 2],
                        },
                    ]
                }
            ),
        }
    ]


def test_schema_mismatch_leaves_position_and_queue_untouched(tmp_path):
    consumer = module.StreamDelivery(tmp_path, "week-superbowl-test", "orders_cdc")
    queued, advanced = [], []
    with pytest.raises(module.SchemaMismatch):
        consumer.deliver(
            records(),
            "0/100",
            1,
            queue=queued.append,
            advance=lambda *args: advanced.append(args),
            owns_run=lambda: True,
        )
    assert not queued and not advanced and not consumer.intent.exists()


def test_queue_failure_never_advances_slot(tmp_path):
    consumer = module.StreamDelivery(tmp_path, "week-superbowl-test", "orders_cdc")
    advanced = []

    def unavailable(_):
        raise OSError("Durable queue is unavailable")

    with pytest.raises(OSError):
        consumer.deliver(
            records(),
            "0/100",
            2,
            queue=unavailable,
            advance=lambda *args: advanced.append(args),
            owns_run=lambda: True,
        )
    assert not advanced


def test_lost_advance_response_reconciles_and_redelivery_has_one_effect(tmp_path):
    run = "week-superbowl-test"
    queue = ReceiptLedger(tmp_path / "queue.json", run, "delivery_queue")
    kitchen = ReceiptLedger(tmp_path / "kitchen.json", run, "kitchen")
    consumer = module.StreamDelivery(tmp_path / "consumer", run, "orders_cdc")
    calls = []

    def lost_response(*args):
        assert queue.read()["receipts"]
        calls.append(args)
        raise TimeoutError("Advance succeeded but its response was lost")

    try:
        result = consumer.deliver(
            records(), "0/100", 2, queue=queue.record, advance=lost_response, owns_run=lambda: True
        )
        assert result["status"] == "UNCERTAIN" and len(calls) == 1
        consumer.reconcile_position("0/100")
        consumer.reconcile_position("0/200")
        with pytest.raises(ValueError, match="differs"):
            consumer.reconcile_position("0/300")
        # Simulate a restart where the first advance never happened. Re-peeking
        # the same durable records must not create a second queue effect.
        result = consumer.deliver(
            records(),
            "0/100",
            2,
            queue=queue.record,
            advance=lambda _, target: target,
            owns_run=lambda: True,
        )
        assert result["status"] == "ADVANCED" and len(queue.read()["receipts"]) == 1
        queued = queue.read()["receipts"]
        first = module.deliver_to_kitchen(
            run, queued, acknowledge=kitchen.record, owns_run=lambda: True
        )
        replay = module.deliver_to_kitchen(
            run, queued, acknowledge=kitchen.record, owns_run=lambda: True
        )
        assert first == replay and len(kitchen.read()["receipts"]) == 1
    finally:
        queue.close()
        kitchen.close()


def test_lost_ownership_after_queue_write_prevents_advance(tmp_path):
    consumer = module.StreamDelivery(tmp_path, "week-superbowl-test", "orders_cdc")
    owned, advanced = [True], []

    def queue(order):
        owned[0] = False
        return {**order, "queue_receipt_id": "durable"}

    with pytest.raises(RuntimeError, match="ownership"):
        consumer.deliver(
            records(),
            "0/100",
            2,
            queue=queue,
            advance=lambda *args: advanced.append(args),
            owns_run=lambda: owned[0],
        )
    assert not advanced
    assert json.loads(consumer.intent.read_text())["state"] == "DURABLE_BEFORE_ADVANCE"


def test_foreign_run_is_not_silently_consumed(tmp_path):
    consumer = module.StreamDelivery(tmp_path, "week-another-run", "orders_cdc")
    with pytest.raises(ValueError, match="another run"):
        consumer.deliver(
            records(),
            "0/100",
            2,
            queue=lambda _: None,
            advance=lambda *_: None,
            owns_run=lambda: True,
        )
