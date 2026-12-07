"""Public readiness responses do not disclose dependency exception text."""

from __future__ import annotations

import threading
import time

from workshop_backend.config import Settings
from workshop_backend.health import HealthService


def test_database_readiness_requires_participant_storefront_tables(monkeypatch):
    from aurora_pg_guardrails import server

    class Executor:
        def run(self, _sql):
            return [{"table_name": "storefront_order_items"}]

    monkeypatch.setattr(server, "_build_inner_executor", lambda: Executor())
    result = HealthService(Settings())._check_database()

    assert result == {
        "status": "error",
        "detail": (
            "Database is reachable, but participant storefront schema is incomplete. "
            "Run `python -m aurora_pg_scenarios.agenteats upgrade-schema`."
        ),
    }


def test_database_readiness_accepts_complete_participant_storefront_schema(monkeypatch):
    from aurora_pg_guardrails import server

    class Executor:
        def run(self, _sql):
            if "information_schema.columns" in _sql:
                return [
                    {"column_name": name}
                    for name in ("request_id", "request_fingerprint", "checkout_response")
                ]
            return [
                {"table_name": "storefront_orders"},
                {"table_name": "storefront_order_items"},
                {"table_name": "storefront_order_status"},
            ]

    monkeypatch.setattr(server, "_build_inner_executor", lambda: Executor())
    result = HealthService(Settings())._check_database()

    assert result == {
        "status": "ok",
        "detail": "Database round-trip and participant storefront schema checks succeeded.",
    }


def test_database_failure_is_sanitized(monkeypatch):
    from aurora_pg_guardrails import server

    def fail():
        raise RuntimeError("postgresql://secret-host/private-db")

    monkeypatch.setattr(server, "_build_inner_executor", fail)
    result = HealthService(Settings())._check_database()

    assert result == {
        "status": "error",
        "detail": "Database round-trip failed. Check backend logs.",
    }
    assert "secret-host" not in result["detail"]


def test_database_readiness_refuses_an_old_checkout_schema(monkeypatch):
    from aurora_pg_guardrails import server

    class Executor:
        def run(self, sql):
            if "information_schema.columns" in sql:
                return [{"column_name": "request_id"}]
            return [
                {"table_name": name}
                for name in (
                    "storefront_orders",
                    "storefront_order_items",
                    "storefront_order_status",
                )
            ]

    monkeypatch.setattr(server, "_build_inner_executor", lambda: Executor())
    result = HealthService(Settings())._check_database()
    assert result["status"] == "error"
    assert "upgrade-schema" in result["detail"]


def test_bedrock_failure_is_sanitized(monkeypatch):
    import boto3

    def fail(*_args, **_kwargs):
        raise RuntimeError("credential scope and private endpoint details")

    class Session:
        def client(self, *_args, **_kwargs):
            return fail()

    monkeypatch.setattr(boto3, "Session", Session)
    result = HealthService(Settings())._check_bedrock_model("agent", "model-id")

    assert result == {
        "status": "error",
        "detail": "agent model readiness check failed. Check backend logs.",
        "model_id": "model-id",
    }
    assert "credential scope" not in result["detail"]


def test_concurrent_cold_cache_requests_share_one_dependency_check():
    service = HealthService(Settings())
    calls = 0
    started = threading.Event()
    release = threading.Event()

    def check():
        nonlocal calls
        calls += 1
        started.set()
        release.wait(timeout=2)
        return {"status": "ok"}

    results: list[dict] = []
    threads = [
        threading.Thread(target=lambda: results.append(service._cached("database", check)))
        for _ in range(4)
    ]
    for thread in threads:
        thread.start()
    assert started.wait(timeout=1)
    time.sleep(0.02)
    release.set()
    for thread in threads:
        thread.join(timeout=1)

    assert calls == 1
    assert results == [{"status": "ok"}] * 4
