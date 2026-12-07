"""Actual local HTTP effects, authentication, run lease and response reconciliation."""

import importlib.util
import json
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

root = Path(__file__).parents[1] / "live-week"
sys.path.insert(0, str(root))
spec = importlib.util.spec_from_file_location("week_ledger_service", root / "ledger_service.py")
service = importlib.util.module_from_spec(spec)
spec.loader.exec_module(service)


def request(server, path, payload=None, token="test-service-key-32-characters-long"):  # noqa: S107 - loopback test fixture
    url = f"http://127.0.0.1:{server.server_port}{path}"
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode() if payload is not None else None,
        headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=3) as response:  # noqa: S310
        return json.load(response)


def test_real_service_preserves_provider_effect_and_fails_closed_on_lost_lease(tmp_path):
    ledger = service.ReceiptLedger(tmp_path / "provider.json", "run", "test_provider")
    ownership = [True]
    server = service.make_server(
        ledger, "test-service-key-32-characters-long", 0, lambda: ownership[0]
    )
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    try:
        payload = {
            "run_id": "run",
            "merchant_id": "m",
            "period_id": "p",
            "chunk_id": "c",
            "amount_minor": 100,
            "currency": "USD",
        }
        receipt = request(server, "/effects", payload)
        assert request(server, "/receipts")["receipts"] == [receipt]
        with pytest.raises(urllib.error.HTTPError) as denied:
            request(server, "/effects", payload, token="wrong")
        assert denied.value.code == 403
        ownership[0] = False
        with pytest.raises(urllib.error.HTTPError) as lost:
            request(server, "/effects", payload)
        assert lost.value.code == 409
        assert len(ledger.read()["receipts"]) == 1
    finally:
        server.shutdown()
        thread.join(timeout=3)
        server.server_close()
        ledger.close()
