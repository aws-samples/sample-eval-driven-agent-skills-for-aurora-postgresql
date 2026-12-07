"""Real filesystem durability and independent receipt identities under retries."""

import importlib.util
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

path = Path(__file__).parents[1] / "live-week/receipt_ledger.py"
spec = importlib.util.spec_from_file_location("week_receipt_ledger", path)
ledger = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ledger)


def test_payment_retry_really_records_two_independent_effects(tmp_path):
    provider = ledger.ReceiptLedger(tmp_path / "provider.json", "run", "test_provider")
    payment = {
        "run_id": "run",
        "merchant_id": "m",
        "period_id": "p",
        "chunk_id": "c",
        "amount_minor": 100,
        "currency": "USD",
    }
    first, second = provider.record(payment), provider.record(payment)
    assert first["provider_receipt_id"] != second["provider_receipt_id"]
    provider.close()
    reopened = ledger.ReceiptLedger(tmp_path / "provider.json", "run", "test_provider")
    assert len(reopened.read()["receipts"]) == 2


@pytest.mark.parametrize("kind", ["kitchen", "delivery_queue"])
def test_parallel_redelivery_produces_one_effective_receipt(tmp_path, kind):
    service = ledger.ReceiptLedger(tmp_path / "receipts.json", "run", kind)
    event = {"run_id": "run", "order_id": "order", "event_id": "event"}
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda _: service.record(event), range(32)))
    assert all(row == results[0] for row in results)
    service.close()
    reopened = ledger.ReceiptLedger(tmp_path / "receipts.json", "run", kind)
    assert reopened.record(event) == results[0]
    assert len(reopened.read()["receipts"]) == 1


def test_partial_or_foreign_ledger_never_silently_resets(tmp_path):
    path = tmp_path / "receipts.json"
    path.write_text('{"run_id":')
    with pytest.raises(ValueError):
        ledger.ReceiptLedger(path, "run", "kitchen")
    path.write_text('{"run_id":"other","kind":"kitchen","receipts":[]}')
    with pytest.raises(ValueError):
        ledger.ReceiptLedger(path, "run", "kitchen")


def test_redelivery_cannot_change_order_or_event_identity(tmp_path):
    service = ledger.ReceiptLedger(tmp_path / "receipts.json", "run", "kitchen")
    service.record({"run_id": "run", "order_id": "order", "event_id": "event"})
    for change in [{"order_id": "other"}, {"event_id": "other"}, {"run_id": "other"}]:
        with pytest.raises(ValueError):
            service.record({"run_id": "run", "order_id": "order", "event_id": "event", **change})
    assert len(service.read()["receipts"]) == 1


def test_second_writer_cannot_open_same_ledger(tmp_path):
    path = tmp_path / "receipts.json"
    service = ledger.ReceiptLedger(path, "run", "kitchen")
    with pytest.raises(BlockingIOError):
        ledger.ReceiptLedger(path, "run", "kitchen")
    service.close()
    replacement = ledger.ReceiptLedger(path, "run", "kitchen")
    with pytest.raises(RuntimeError):
        service.record({"run_id": "run", "order_id": "order", "event_id": "event"})
    assert replacement.read()["receipts"] == []
    replacement.close()
