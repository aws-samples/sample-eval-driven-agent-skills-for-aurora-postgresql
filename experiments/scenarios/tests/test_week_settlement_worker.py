"""Payment effects survive rollback; an owner checkpoint must reconcile them.

These are fault-injection tests with a fake Aurora connection and a real durable
provider ledger/Cedar engine. They are not live Aurora qualification.
"""

import copy
import importlib.util
import json
import sys
import threading
import time
from pathlib import Path

import pytest

root = Path(__file__).parents[1] / "live-week"
sys.path.insert(0, str(root))
spec = importlib.util.spec_from_file_location(
    "week_settlement_worker", root / "settlement_worker.py"
)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
from receipt_ledger import ReceiptLedger  # noqa: E402

RUN = "week-friday-test"
KEY = "test-service-key-32-characters-long"
BINDING = {
    "run_id": RUN,
    "worker_id": "replaced-by-test",
    "backend_pid": 123,
    "backend_start": "2026-09-17 12:00:00+00",
    "transaction_id": "3456",
    "role": "settlement",
}
OBLIGATION = {
    "run_id": RUN,
    "merchant_id": "merchant-a",
    "period_id": "period-1",
    "chunk_id": "chunk-1",
    "amount_minor": 1200,
    "currency": "USD",
}


class Connection:
    rowcount = 1

    def __init__(self):
        self.commits = 0
        self.rollbacks = 0
        self.inserts = []
        self.lose_commit_response = False

    def __enter__(self):
        return self

    def __exit__(self, kind, *_):
        if kind:
            self.rollback()

    def execute(self, sql, params=None):
        if sql.startswith("INSERT"):
            self.inserts.append(params)
        return self

    def fetchall(self):
        return [copy.deepcopy(OBLIGATION)]

    def commit(self):
        self.commits += 1
        if self.lose_commit_response:
            raise TimeoutError("The commit response was lost")

    def rollback(self):
        self.rollbacks += 1


@pytest.fixture
def setup_worker(tmp_path, monkeypatch):
    worker = module.SettlementWorker({"run_id": RUN}, tmp_path / "worker", KEY)
    ledger = ReceiptLedger(tmp_path / "provider.json", RUN, "test_provider")
    connection = Connection()
    identity = {**BINDING, "worker_id": worker.worker_id}
    monkeypatch.setattr(worker, "owns_run", lambda: True)
    monkeypatch.setattr(module, "credentials", lambda _: {})
    monkeypatch.setattr(module, "connect", lambda *_: connection)
    monkeypatch.setattr(module, "binding", lambda *_: copy.deepcopy(identity))
    calls = []

    def provider(path, payload=None):
        calls.append(path)
        return ledger.record(payload) if path == "/effects" else ledger.read()

    monkeypatch.setattr(worker, "provider", provider)
    yield worker, ledger, connection, identity, calls
    ledger.close()


def run_to_holding(worker):
    thread = threading.Thread(target=worker.work)
    thread.start()
    until = time.monotonic() + 3
    while worker.state["state"] != "HOLDING" and not worker.done.is_set():
        if time.monotonic() > until:
            worker.cleanup_requested = True
            worker.request.set()
            thread.join(3)
            pytest.fail("The worker did not reach the payment checkpoint")
        time.sleep(0.005)
    return thread


def finish(worker, thread, identity):
    assert worker.request_checkpoint(identity)
    thread.join(timeout=3)
    assert not thread.is_alive()
    assert worker.done.is_set()


@pytest.mark.parametrize("lose_response", [False, True])
def test_one_external_effect_is_reconciled_without_payment_retry(
    setup_worker, monkeypatch, lose_response
):
    worker, ledger, connection, identity, calls = setup_worker
    original = worker.provider

    def provider(path, payload=None):
        result = original(path, payload)
        if path == "/effects" and lose_response:
            raise TimeoutError("Provider accepted the payment but response was lost")
        return result

    monkeypatch.setattr(worker, "provider", provider)
    thread = run_to_holding(worker)
    finish(worker, thread, identity)
    assert calls.count("/effects") == 1
    assert len(ledger.read()["receipts"]) == 1
    assert connection.commits == 1 and connection.rollbacks == 0
    assert worker.state["state"] == "CHECKPOINT_COMMITTED"
    assert worker.state["action_result"]["decision"]["engine"] == "Cedar"
    assert json.loads((worker.directory / "policy-boundary.json").read_text())["allowed"]
    assert not worker.request_checkpoint(identity)
    with pytest.raises(FileExistsError):
        module.SettlementWorker({"run_id": RUN}, worker.directory, KEY)


def test_duplicate_effect_refuses_checkpoint_and_retains_both_payments(setup_worker):
    worker, ledger, connection, identity, calls = setup_worker
    ledger.record(OBLIGATION)
    thread = run_to_holding(worker)
    finish(worker, thread, identity)
    assert calls.count("/effects") == 1 and len(ledger.read()["receipts"]) == 2
    assert connection.commits == 0 and connection.rollbacks == 1
    assert worker.state["state"] == "RECONCILIATION_REQUIRED"


def test_missing_provider_effect_does_not_commit(setup_worker, monkeypatch):
    worker, ledger, connection, identity, _ = setup_worker
    original = worker.provider

    def provider(path, payload=None):
        if path == "/effects":
            raise TimeoutError("Request did not reach the provider")
        return original(path, payload)

    monkeypatch.setattr(worker, "provider", provider)
    thread = run_to_holding(worker)
    finish(worker, thread, identity)
    assert not ledger.read()["receipts"] and not connection.commits
    assert worker.state["state"] == "RECONCILIATION_REQUIRED"


def test_changed_binding_refuses_before_dispatch(setup_worker):
    worker, ledger, connection, identity, _ = setup_worker
    thread = run_to_holding(worker)
    original = copy.deepcopy(identity)
    identity["transaction_id"] = "replacement-transaction"
    finish(worker, thread, original)
    assert worker.state["action_result"]["status"] == "ESCALATED"
    assert not connection.inserts and not connection.commits
    assert len(ledger.read()["receipts"]) == 1


def test_commit_response_loss_is_retained_as_uncertain(setup_worker):
    worker, ledger, connection, identity, calls = setup_worker
    connection.lose_commit_response = True
    thread = run_to_holding(worker)
    finish(worker, thread, identity)
    assert worker.state["state"] == "RECONCILIATION_REQUIRED"
    assert worker.state["action_result"]["status"] == "UNCERTAIN"
    assert connection.commits == 1 and calls.count("/effects") == 1
    assert len(ledger.read()["receipts"]) == 1


def test_expiry_during_provider_reconciliation_refuses_commit(setup_worker, monkeypatch):
    worker, _, connection, identity, _ = setup_worker
    original = worker.provider

    def provider(path, payload=None):
        result = original(path, payload)
        if path == "/receipts":
            worker.requested_at = time.monotonic() - 31
        return result

    monkeypatch.setattr(worker, "provider", provider)
    thread = run_to_holding(worker)
    finish(worker, thread, identity)
    assert not connection.inserts and not connection.commits
    assert worker.state["state"] == "RECONCILIATION_REQUIRED"


def test_lost_runner_lease_prevents_checkpoint(setup_worker, monkeypatch):
    worker, _, connection, identity, _ = setup_worker
    thread = run_to_holding(worker)
    monkeypatch.setattr(worker, "owns_run", lambda: False)
    assert not worker.request_checkpoint(identity)
    worker.cleanup_requested = True
    worker.request.set()
    thread.join(3)
    assert not thread.is_alive() and not connection.commits
    assert worker.state["state"] == "RECONCILIATION_REQUIRED"


def test_safety_cleanup_is_explicitly_distinct_from_agent_recovery(setup_worker):
    worker, _, connection, _, _ = setup_worker
    thread = run_to_holding(worker)
    worker.cleanup_requested = True
    worker.request.set()
    thread.join(3)
    assert not thread.is_alive() and connection.commits == 1
    assert worker.state["cleanup_requested"] is True
    assert worker.state["reason"] == "Owner safety checkpoint"
