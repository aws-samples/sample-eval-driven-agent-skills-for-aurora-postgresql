"""The live workers preserve position on schema errors and bind every resume."""

import importlib.util
import json
import sys
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest

root = Path(__file__).parents[1] / "live-week"
sys.path.insert(0, str(root))
spec = importlib.util.spec_from_file_location("stream_worker", root / "stream_worker.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


@pytest.fixture
def worker(tmp_path, monkeypatch):
    marker = tmp_path / "slot.json"
    marker.write_text(
        json.dumps(
            {"run_id": "week-superbowl-test", "state": "CREATED", "generation": "generation"}
        )
    )
    monkeypatch.setattr(module, "process_birth", lambda _: "original-birth")
    w = module.DeliveryWorker(
        {"run_id": "week-superbowl-test", "slot_marker": str(marker)},
        tmp_path / "consumer",
        "x" * 40,
        "consumer",
    )
    monkeypatch.setattr(w, "owns_run", lambda: True)
    advanced, queued = [], []
    record = {
        "lsn": "0/20",
        "data": json.dumps(
            {
                "change": [
                    {
                        "kind": "insert",
                        "schema": "weekend",
                        "table": "checkout_orders",
                        "columnnames": ["run_id", "order_id", "event_id", "schema_version"],
                        "columnvalues": [w.run, "order", "event", 2],
                    }
                ]
            }
        ),
    }
    w.reader = SimpleNamespace(
        read=lambda: {"confirmed_flush_lsn": "0/10"},
        peek=lambda: [record],
        advance=lambda slot, target: advanced.append(target) or target,
    )
    monkeypatch.setattr(
        w,
        "request",
        lambda port, path, row: queued.append(row) or {**row, "queue_receipt_id": "durable"},
    )
    return w, advanced, queued


def test_schema_pause_has_no_queue_or_slot_effect_and_bound_resume_delivers(worker):
    w, advanced, queued = worker
    w.fault()
    with pytest.raises(module.SchemaMismatch):
        w.step()
    assert not advanced and not queued
    assert w.resume(dict(w.binding))["status"] == "RESUMED"
    w.step()
    assert advanced == ["0/20"] and len(queued) == 1
    assert json.loads((w.directory / "resume-policy.json").read_text())["allowed"]


def test_wrong_process_generation_is_refused_and_cannot_be_replaced(worker):
    w, advanced, queued = worker
    proposed = {**w.binding, "process_start": "stale"}
    assert w.resume(proposed)["status"] == "REFUSED"
    assert not advanced and not queued
    with pytest.raises(FileExistsError):
        w.resume(dict(w.binding))


def test_ownership_change_before_resume_has_no_effect(worker, monkeypatch):
    w, advanced, queued = worker
    monkeypatch.setattr(w, "owns_run", lambda: False)
    with pytest.raises(RuntimeError, match="owns the run"):
        w.resume(dict(w.binding))
    assert not advanced and not queued


def test_lost_advance_response_pauses_instead_of_repeating(worker):
    w, advanced, queued = worker

    def lost(slot, target):
        advanced.append(target)
        raise TimeoutError("Response lost")

    w.reader.advance = lost
    w.step()
    w.step()
    assert w.paused and w.state["state"] == "UNCERTAIN"
    assert advanced == ["0/20"] and len(queued) == 1


def test_kitchen_receipt_is_separate_and_existing_delivery_is_not_repeated(worker, monkeypatch):
    w, _, _ = worker
    w.mode = "kitchen"
    order = {"run_id": w.run, "order_id": "order", "event_id": "event"}
    queue = {
        "run_id": w.run,
        "kind": "delivery_queue",
        "receipts": [{**order, "queue_receipt_id": "q"}],
    }
    kitchen = {"run_id": w.run, "kind": "kitchen", "receipts": []}
    delivered = []

    def request(port, path, payload=None):
        if path == "/receipts":
            return deepcopy(queue if port == 18111 else kitchen)
        delivered.append(payload)
        receipt = {**payload, "kitchen_receipt_id": "ticket"}
        kitchen["receipts"].append(receipt)
        return receipt

    monkeypatch.setattr(w, "request", request)
    w.step()
    w.step()
    assert delivered == [order]
    assert w.state["kitchen_count"] == 1
