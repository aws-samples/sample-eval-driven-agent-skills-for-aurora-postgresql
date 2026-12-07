"""Purchase retries retain their outcome without rerunning business operations."""

import json
import threading
from contextlib import contextmanager

import pytest
from aurora_pg_scenarios.data_api_runner import statement_arguments
from workshop_backend.models import CheckoutRequest
from workshop_backend.storefront_service import (
    InvalidStorefrontOrder,
    StorefrontService,
    StorefrontUnavailable,
)


class ReceiptStore:
    def __init__(self):
        self.lock = threading.Lock()
        self.rows = {}
        self.active_key = None
        self.fail_save = False

    @contextmanager
    def transaction(self):
        with self.lock:
            before = dict(self.rows)
            try:
                yield self
            except Exception:
                self.rows = before
                raise

    def execute(self, sql, params=None):
        statement_arguments(sql, params)  # the same statement must also run on the Data API
        if sql.startswith("SELECT request_fingerprint"):
            self.active_key = (params["subject"], params["request_id"])
            return [self.rows[self.active_key]] if self.active_key in self.rows else []
        if sql.startswith("UPDATE agenteats.storefront_orders"):
            if self.fail_save:
                raise RuntimeError("commit preparation interrupted")
            self.rows[self.active_key] = {
                "request_fingerprint": params["fingerprint"],
                "checkout_response": json.loads(params["response"]),
            }
        return []


def purchase():
    return CheckoutRequest(
        request_id="retry-request-0001",
        lines=[{"dish_id": "wings-40", "qty": 1}],
        address="Workshop",
        lead_dish_id="wings-40",
    )


def service_with_counter(monkeypatch, store):
    service = StorefrontService(make_runner=lambda: store)
    calls = []

    def place(**_kwargs):
        calls.append(1)
        return {
            "succeeded": True,
            "order_reference": "AE-000001",
            "sequence": len(calls),
            "database_ms": 1,
        }

    monkeypatch.setattr(service, "_place_once", place)
    return service, calls


def test_concurrent_retries_run_business_work_once_and_replay_after_restart(monkeypatch):
    store = ReceiptStore()
    service, calls = service_with_counter(monkeypatch, store)
    results = []
    threads = [
        threading.Thread(
            target=lambda: results.append(service.place_order(subject="a", request=purchase()))
        )
        for _ in range(4)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=2)
        assert not thread.is_alive()
    assert len(calls) == 1
    assert len(results) == 4
    assert all(result == results[0] for result in results)
    restarted, new_calls = service_with_counter(monkeypatch, store)
    assert restarted.place_order(subject="a", request=purchase()) == results[0]
    assert not new_calls


def test_changed_arguments_are_refused_and_participant_identity_is_separate(monkeypatch):
    service, calls = service_with_counter(monkeypatch, ReceiptStore())
    service.place_order(subject="a", request=purchase())
    changed = purchase().model_copy(update={"address": "Different"})
    with pytest.raises(InvalidStorefrontOrder, match="different bag"):
        service.place_order(subject="a", request=changed)
    service.place_order(subject="b", request=purchase())
    assert len(calls) == 2


def test_failed_persistence_does_not_publish_a_completed_receipt(monkeypatch):
    store = ReceiptStore()
    store.fail_save = True
    service, _ = service_with_counter(monkeypatch, store)
    with pytest.raises(StorefrontUnavailable, match="could not be confirmed"):
        service.place_order(subject="a", request=purchase())
    assert store.rows == {}
    assert service._latest == {}
    assert service._baselines == {}
    assert service._samples == {}
