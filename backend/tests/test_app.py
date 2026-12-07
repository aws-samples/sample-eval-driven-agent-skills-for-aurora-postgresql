"""HTTP contract for the participant-facing workshop backend."""

from __future__ import annotations

import asyncio
import os
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from workshop_backend.agenteats_evidence import LiveActivityEvidence
from workshop_backend.app import create_app, main
from workshop_backend.models import CheckoutResult, CheckoutStage
from workshop_backend.request_limit import PartitionedRequestLimiter
from workshop_backend.storefront_service import StorefrontUnavailable

CHECKOUT_BODY = {
    "lines": [{"dish_id": "wings-40", "qty": 1}],
    "address": "123 Workshop Way",
    "promo_code": None,
    "lead_dish_id": "wings-40",
}


def post_checkout(client, *, with_promo: bool = False, **kwargs):
    body = {
        **CHECKOUT_BODY,
        "promo_code": "GAMEDAY40" if with_promo else None,
    }
    return client.post("/storefront/checkout", json=body, **kwargs)


class FakeHealthService:
    def snapshot(self):
        return {
            "agent_ready": True,
            "database_ready": True,
            "checks": {
                "database": {"status": "ok", "detail": "fake database"},
                "agent_model": {"status": "ok", "detail": "fake specialist"},
                "judge_model": {"status": "ok", "detail": "fake judge"},
                "execution_gate": {"status": "disabled", "detail": "fake gate"},
            },
        }


class FakeSkillService:
    def list_skills(self):
        return [
            {
                "name": "connection-and-session",
                "title": "Recover checkout headroom safely",
                "path": "skills/connection-and-session/SKILL.md",
                "version": "1.0.0",
                "sections": [{"title": "Pre-flight checks", "body": "Classify twice."}],
            }
        ]


class FakeStorefrontService:
    unavailable = False

    @staticmethod
    def order():
        return {
            "id": "AE-000001",
            "placed_at": "2026-08-31T12:00:00+00:00",
            "address": "123 Workshop Way",
            "promo_code": None,
            "lead_dish_id": "wings-40",
            "lines": [
                {
                    "dish_id": "wings-40",
                    "qty": 1,
                    "unit_price": 58.0,
                    "line_total": 58.0,
                }
            ],
            "subtotal": 58.0,
            "discount": 0.0,
            "total": 58.0,
        }

    def place_order(self, *, subject, request):
        if self.unavailable:
            raise StorefrontUnavailable("database unavailable")
        with_promo = request.promo_code is not None
        order = {
            **self.order(),
            "promo_code": request.promo_code,
            "address": request.address,
            "lead_dish_id": request.lead_dish_id,
        }
        return {
            "succeeded": True,
            "database_ms": 4.7,
            "transport": "fake",
            "with_promo": with_promo,
            "promo_code": "GAMEDAY40" if with_promo else None,
            "customer": "Workshop participant",
            "order_reference": order["id"],
            "description": "1x 40-piece wings",
            "stages": [{"name": "write-order", "exposes": "checkout", "ms": 4.7}],
            "slowest_stage": "write-order",
            "failed_stage": None,
            "error": None,
            "sequence": 1,
            "captured_baseline": True,
            "baseline_samples": 1,
            "order": order,
        }

    def latest_order(self, subject):
        if self.unavailable:
            raise StorefrontUnavailable("database unavailable")
        return self.order()

    def tracker(self, subject, order_reference):
        if self.unavailable:
            raise StorefrontUnavailable("database unavailable")
        return {
            "order_reference": order_reference,
            "customer": "Workshop participant",
            "endpoint": "reader",
            "staleness_observable": True,
            "writer_error": "postgresql://secret-writer/private-db",
            "cohort_order_id": 4821,
            "stages": [
                {
                    "stage": 1,
                    "state": "checkout",
                    "noted_at": "2026-08-31 12:00:00+00",
                    "reached": True,
                },
                {
                    "stage": 2,
                    "state": "confirmed",
                    "noted_at": "2026-08-31 12:00:45+00",
                    "reached": False,
                },
            ],
            "current_state": "checkout",
            "order": self.order(),
        }


@pytest.fixture
def client():
    app = create_app(local_bind_host="127.0.0.1")
    with TestClient(app) as test_client:
        app.state.health_service = FakeHealthService()
        app.state.skill_service = FakeSkillService()
        app.state.storefront_service = FakeStorefrontService()
        yield test_client


def _scope(path: str, headers: list[tuple[bytes, bytes]]) -> dict:
    return {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "headers": [(b"host", b"testserver"), *headers],
        "client": ("127.0.0.1", 50000),
        "server": ("testserver", 80),
        "root_path": "",
    }


async def _raw_get(app, path: str, headers: list[tuple[bytes, bytes]]) -> list[dict]:
    messages: list[dict] = []
    sent = False

    async def receive() -> dict:
        nonlocal sent
        if not sent:
            sent = True
            return {"type": "http.request", "body": b"", "more_body": False}
        return {"type": "http.disconnect"}

    async def send(message: dict) -> None:
        messages.append(message)

    await app(_scope(path, headers), receive, send)
    return messages


def test_ping_is_open_and_structured(client):
    response = client.get("/ping")
    assert response.status_code == 200
    assert response.json()["database_ready"] is True
    assert response.json()["checks"]["database"]["status"] == "ok"


def test_skills_are_read_only_and_api_key_guarded(client):
    response = client.get("/skills")
    assert response.json()["skills"][0]["version"] == "1.0.0"
    assert response.status_code == 200
    assert response.json()["skills"][0]["name"] == "connection-and-session"

    client.app.state.settings.api_key = "secret"
    assert client.get("/skills").status_code == 401
    assert client.get("/skills", headers={"X-API-Key": "secret"}).status_code == 200


def test_storefront_checkout_and_reads_are_open(client):
    checkout = post_checkout(client, with_promo=True)
    assert checkout.status_code == 200
    assert checkout.json()["with_promo"] is True
    assert checkout.json()["database_ms"] == 4.7
    assert client.get("/storefront/orders/latest").status_code == 200
    assert client.get("/storefront/orders/AE-000001/tracker").json()["endpoint"] == "reader"
    tracker = client.get("/storefront/orders/AE-000001/tracker").json()
    assert tracker["cohort_order_id"] == 4821
    assert tracker["current_state"] == "checkout"
    assert [stage["reached"] for stage in tracker["stages"]] == [True, False]


def test_storefront_checkout_has_a_process_local_admission_bound(client):
    client.app.state.checkout_limiter = PartitionedRequestLimiter(
        label="storefront checkout",
        global_max_concurrent=0,
        global_max_per_minute=0,
        subject_max_concurrent=0,
        subject_max_per_minute=1,
    )
    assert post_checkout(client).status_code == 200
    refused = post_checkout(client)
    assert refused.status_code == 429
    assert int(refused.headers["Retry-After"]) >= 1
    assert "storefront checkout" in refused.json()["detail"]


def test_storefront_checkout_isolates_direct_callers_by_socket_peer(client):
    client.app.state.checkout_limiter = PartitionedRequestLimiter(
        label="storefront checkout",
        global_max_concurrent=0,
        global_max_per_minute=0,
        subject_max_concurrent=0,
        subject_max_per_minute=1,
    )
    caller_a = TestClient(client.app, client=("198.51.100.10", 5010))
    caller_b = TestClient(client.app, client=("198.51.100.11", 5011))
    try:
        assert post_checkout(caller_a).status_code == 200
        assert post_checkout(caller_a).status_code == 429
        assert post_checkout(caller_b).status_code == 200
    finally:
        caller_a.close()
        caller_b.close()


def test_storefront_checkout_ignores_spoofable_forwarding_identity(client):
    client.app.state.checkout_limiter = PartitionedRequestLimiter(
        label="storefront checkout",
        global_max_concurrent=0,
        global_max_per_minute=0,
        subject_max_concurrent=0,
        subject_max_per_minute=1,
    )
    headers_a = {
        "X-Forwarded-For": "198.51.100.40",
        "X-Workshop-Client-ID": "participant-a",
    }
    headers_b = {
        "X-Forwarded-For": "198.51.100.41",
        "X-Workshop-Client-ID": "participant-b",
    }
    assert post_checkout(client, headers=headers_a).status_code == 200
    assert post_checkout(client, headers=headers_b).status_code == 429


def test_storefront_checkout_trusts_client_identity_from_authenticated_proxy(client):
    client.app.state.settings.api_key = "proxy-secret"
    client.app.state.checkout_limiter = PartitionedRequestLimiter(
        label="storefront checkout",
        global_max_concurrent=0,
        global_max_per_minute=0,
        subject_max_concurrent=0,
        subject_max_per_minute=1,
    )
    proxy = {"X-API-Key": "proxy-secret"}
    participant_a = {**proxy, "X-Workshop-Client-ID": "participant-a"}
    participant_b = {**proxy, "X-Workshop-Client-ID": "participant-b"}

    assert post_checkout(client, headers=participant_a).status_code == 200
    assert post_checkout(client, headers=participant_a).status_code == 429
    assert post_checkout(client, headers=participant_b).status_code == 200


def test_storefront_checkout_does_not_trust_client_identity_with_wrong_proxy_key(client):
    client.app.state.settings.api_key = "proxy-secret"
    client.app.state.checkout_limiter = PartitionedRequestLimiter(
        label="storefront checkout",
        global_max_concurrent=0,
        global_max_per_minute=0,
        subject_max_concurrent=0,
        subject_max_per_minute=1,
    )
    headers_a = {
        "X-API-Key": "wrong-secret",
        "X-Workshop-Client-ID": "participant-a",
    }
    headers_b = {
        "X-API-Key": "wrong-secret",
        "X-Workshop-Client-ID": "participant-b",
    }

    assert post_checkout(client, headers=headers_a).status_code == 200
    assert post_checkout(client, headers=headers_b).status_code == 429


def test_storefront_checkout_rejects_global_aggregate_excess(client):
    client.app.state.settings.api_key = "proxy-secret"
    client.app.state.checkout_limiter = PartitionedRequestLimiter(
        label="storefront checkout",
        global_max_concurrent=0,
        global_max_per_minute=2,
        subject_max_concurrent=0,
        subject_max_per_minute=0,
    )
    for participant in ("participant-a", "participant-b"):
        response = post_checkout(
            client,
            headers={
                "X-API-Key": "proxy-secret",
                "X-Workshop-Client-ID": participant,
            },
        )
        assert response.status_code == 200

    refused = post_checkout(
        client,
        headers={
            "X-API-Key": "proxy-secret",
            "X-Workshop-Client-ID": "participant-c",
        },
    )
    assert refused.status_code == 429
    assert "overall" in refused.json()["detail"]


def test_storefront_reads_have_a_separate_admission_bound(client):
    client.app.state.storefront_read_limiter = PartitionedRequestLimiter(
        label="storefront read",
        global_max_concurrent=0,
        global_max_per_minute=1,
        subject_max_concurrent=0,
        subject_max_per_minute=0,
    )
    assert client.get("/storefront/orders/AE-000001/tracker").status_code == 200
    refused = client.get("/storefront/orders/latest")
    assert refused.status_code == 429
    assert "storefront read" in refused.json()["detail"]


def test_storefront_reads_isolate_direct_callers_by_socket_peer(client):
    client.app.state.storefront_read_limiter = PartitionedRequestLimiter(
        label="storefront read",
        global_max_concurrent=0,
        global_max_per_minute=0,
        subject_max_concurrent=0,
        subject_max_per_minute=1,
    )
    caller_a = TestClient(client.app, client=("198.51.100.20", 5020))
    caller_b = TestClient(client.app, client=("198.51.100.21", 5021))
    try:
        assert caller_a.get("/storefront/orders/latest").status_code == 200
        exhausted = caller_a.get("/storefront/orders/AE-000001/tracker")
        assert exhausted.status_code == 429
        assert "for this caller" in exhausted.json()["detail"]
        assert caller_b.get("/storefront/orders/latest").status_code == 200
    finally:
        caller_a.close()
        caller_b.close()


def test_request_bodies_above_the_cap_are_refused_before_parsing(client):
    oversized = {"items": [{"dish_id": "x" * (70 * 1024), "quantity": 1}]}
    declared = client.post("/storefront/checkout", json=oversized)
    assert declared.status_code == 413
    assert "exceeds" in declared.json()["detail"]

    def chunks():
        yield b'{"items": [{"dish_id": "'
        for _ in range(70):
            yield b"x" * 1024
        yield b'", "quantity": 1}]}'

    streamed = client.post(
        "/storefront/checkout",
        content=chunks(),
        headers={"content-type": "application/json"},
    )
    assert streamed.status_code == 413
    assert "exceeds" in streamed.json()["detail"]


def test_open_storefront_payloads_redact_database_errors(client):
    tracker = client.get("/storefront/orders/AE-000001/tracker")

    assert tracker.status_code == 200
    assert "secret-writer" not in tracker.text
    assert tracker.json()["writer_error"] == "Writer comparison is temporarily unavailable."


def test_a_checkout_result_redacts_a_nested_database_error():
    """`/storefront/journey` was the only route that ever returned a `CheckoutResult` with a
    stage error, so the redaction on `CheckoutStage` and `CheckoutResult` themselves, still live
    on `/storefront/checkout`, needs its own model-level test now that route is gone."""
    stage = CheckoutStage(
        name="write-order",
        exposes="checkout",
        ms=4.7,
        failed=True,
        error="relation private.orders does not exist",
    )
    assert stage.error == "Database operation failed. Check backend logs."

    result = CheckoutResult(
        succeeded=False,
        database_ms=4.7,
        transport="fake",
        stages=[stage],
        sequence=1,
        error="postgresql://secret-host/private-db",
    )
    assert result.error == "Database operation failed. Check backend logs."


def test_storefront_unavailability_is_not_fabricated_as_success(client):
    client.app.state.storefront_service.unavailable = True
    checkout = post_checkout(client)
    tracker = client.get("/storefront/orders/AE-000001/tracker")
    assert checkout.status_code == 503
    assert tracker.status_code == 503
    assert checkout.json()["detail"] == (
        "Order confirmation is unavailable. Retry with the same bag."
    )
    assert tracker.json()["detail"] == "Order tracking is temporarily unavailable."
    assert "database unavailable" not in checkout.text
    assert "database unavailable" not in tracker.text


@pytest.mark.parametrize(
    "path",
    [
        "/scenarios",
        "/evals",
        "/agent/chat?prompt=hello",
        "/actions/terminate-backend/42/preview",
        "/legacy-console",
    ],
)
def test_retired_http_surfaces_are_absent(client, path):
    assert client.get(path).status_code == 404


def test_scripted_replay_routes_are_disabled_for_participants(client):
    assert client.get("/agenteats/scenarios").status_code == 404
    assert client.post("/agenteats/runs").status_code == 404


def test_live_activity_endpoint_returns_observed_values_without_replay_fallback(client):
    class LiveEvidence:
        @staticmethod
        def read_activity_required():
            return SimpleNamespace(
                provenance="live",
                evidence=LiveActivityEvidence(
                    total_sessions=7,
                    idle_in_transaction=2,
                    top_wait_event="ClientRead",
                ),
            )

        @staticmethod
        def diagnostics():
            return {
                "mode": "live",
                "achieved": "live",
                "source": "aurora-postgresql-guarded-read",
                "budget": {},
            }

    client.app.state.agenteats_evidence = LiveEvidence()
    response = client.get("/agenteats/evidence/activity")
    assert response.status_code == 200
    assert response.json()["observed"] == {
        "total_sessions": 7,
        "idle_in_transaction": 2,
        "top_wait_event": "ClientRead",
    }
    assert response.json()["provenance"] == "live"


def test_api_key_query_parameter_is_not_accepted(client):
    client.app.state.settings.api_key = "secret"
    assert client.get("/skills", params={"api_key": "secret"}).status_code == 401


@pytest.mark.parametrize("presented", [b"\xe9", "clave-ñ".encode(), "🔑".encode()])
def test_non_ascii_api_key_header_returns_401(client, presented):
    client.app.state.settings.api_key = "secret"
    messages = asyncio.run(_raw_get(client.app, "/skills", [(b"x-api-key", presented)]))
    response = next(message for message in messages if message["type"] == "http.response.start")
    assert response["status"] == 401


def test_star_origin_is_rejected(monkeypatch):
    monkeypatch.setenv("DASHBOARD_ORIGINS", "*")
    with pytest.raises(RuntimeError):
        create_app()


def test_external_backend_refuses_to_launch_without_an_api_key(monkeypatch):
    monkeypatch.setenv(
        "WORKSHOP_HOST",
        "0.0.0.0",  # noqa: S104 - the unsafe external bind is the subject of the test
    )
    monkeypatch.delenv("WORKSHOP_API_KEY", raising=False)
    called = False

    def fake_run(*args, **kwargs):
        nonlocal called
        called = True

    monkeypatch.setattr("uvicorn.run", fake_run)
    with pytest.raises(RuntimeError, match="WORKSHOP_API_KEY"):
        main()
    assert called is False


def test_direct_app_startup_ignores_forged_local_environment(monkeypatch):
    monkeypatch.setenv("WORKSHOP_HOST", "127.0.0.1")
    monkeypatch.setenv("WORKSHOP_LOCAL_AUTH_BYPASS", "1")
    monkeypatch.delenv("WORKSHOP_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="WORKSHOP_API_KEY"):
        with TestClient(create_app()):
            pass


def test_console_entrypoint_declares_safe_local_runtime(monkeypatch):
    monkeypatch.delenv("WORKSHOP_HOST", raising=False)
    monkeypatch.delenv("WORKSHOP_LOCAL_AUTH_BYPASS", raising=False)
    monkeypatch.delenv("WORKSHOP_API_KEY", raising=False)
    monkeypatch.delenv("WORKSHOP_RELOAD", raising=False)
    invocation = {"args": (), "kwargs": {}}

    def fake_run(*args, **kwargs):
        invocation["args"] = args
        invocation["kwargs"] = kwargs

    monkeypatch.setattr("uvicorn.run", fake_run)
    main()

    runtime_app = invocation["args"][0]
    assert runtime_app.state.local_bind_host == "127.0.0.1"
    assert invocation["kwargs"]["host"] == "127.0.0.1"
    assert "WORKSHOP_LOCAL_AUTH_BYPASS" not in os.environ


def test_keyless_console_entrypoint_refuses_reload(monkeypatch):
    monkeypatch.delenv("WORKSHOP_HOST", raising=False)
    monkeypatch.delenv("WORKSHOP_API_KEY", raising=False)
    monkeypatch.setenv("WORKSHOP_RELOAD", "1")
    called = False

    def fake_run(*args, **kwargs):
        nonlocal called
        called = True

    monkeypatch.setattr("uvicorn.run", fake_run)
    with pytest.raises(RuntimeError, match="WORKSHOP_RELOAD requires WORKSHOP_API_KEY"):
        main()
    assert called is False


def test_lifespan_refuses_required_auth_without_an_api_key(monkeypatch):
    monkeypatch.setenv("WORKSHOP_AUTH_REQUIRED", "1")
    monkeypatch.delenv("WORKSHOP_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="WORKSHOP_API_KEY"):
        with TestClient(create_app()):
            pass
