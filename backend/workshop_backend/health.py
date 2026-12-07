"""Cached dependency checks for the workshop backend.

The lightweight ``/ping`` endpoint should be truthful enough for the dashboard
without becoming fragile: dependency failures are returned as structured status,
not raised as HTTP errors. Checks are cached briefly so loading the dashboard
does not hammer Bedrock or the database.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from workshop_backend.agent_service import agent_available
from workshop_backend.config import Settings

logger = logging.getLogger("workshop_backend.health")


@dataclass
class _Cached:
    expires_at: float
    value: dict[str, Any]


class HealthService:
    """Run and cache dependency checks for dashboard readiness."""

    def __init__(self, settings: Settings, ttl_seconds: int = 60):
        self.settings = settings
        self.ttl_seconds = ttl_seconds
        self._cache: dict[str, _Cached] = {}
        self._cache_lock = threading.Lock()

    def snapshot(self) -> dict[str, Any]:
        checks = {
            "database": self._cached("database", self._check_database),
            "agent_model": self._cached("agent_model", self._check_agent_model),
            "judge_model": self._cached("judge_model", self._check_judge_model),
        }
        agent_ready = (
            checks["agent_model"]["status"] == "ok" and checks["database"]["status"] == "ok"
        )
        return {
            "checks": checks,
            "agent_ready": agent_ready,
            "database_ready": checks["database"]["status"] == "ok",
        }

    def _cached(self, key: str, fn: Callable[[], dict[str, Any]]) -> dict[str, Any]:
        # One cold readiness poll performs each dependency check. Without this
        # single-flight boundary, concurrent open `/ping` requests all miss the
        # cache and fan out to Aurora and Bedrock together.
        with self._cache_lock:
            now = time.monotonic()
            hit = self._cache.get(key)
            if hit and hit.expires_at > now:
                return hit.value
            value = fn()
            self._cache[key] = _Cached(expires_at=now + self.ttl_seconds, value=value)
            return value

    def _check_database(self) -> dict[str, Any]:
        try:
            from aurora_pg_guardrails.server import _build_inner_executor

            executor = _build_inner_executor()
            rows = executor.run(
                """SELECT table_name
                     FROM information_schema.tables
                    WHERE table_schema = 'agenteats'
                      AND table_name IN ('storefront_orders', 'storefront_order_items',
                                         'storefront_order_status')"""
            )
            present = {str(row.get("table_name", "")) for row in rows}
            required = {"storefront_orders", "storefront_order_items", "storefront_order_status"}
            if not required.issubset(present):
                return {
                    "status": "error",
                    "detail": (
                        "Database is reachable, but participant storefront schema is incomplete. "
                        "Run `python -m aurora_pg_scenarios.agenteats upgrade-schema`."
                    ),
                }
            columns = executor.run(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema = 'agenteats' AND table_name = 'storefront_orders'"
            )
            if not {"request_id", "request_fingerprint", "checkout_response"}.issubset(
                {str(row.get("column_name", "")) for row in columns}
            ):
                return {
                    "status": "error",
                    "detail": (
                        "Checkout retry schema is incomplete. Run "
                        "`python -m aurora_pg_scenarios.agenteats upgrade-schema`."
                    ),
                }
            return {
                "status": "ok",
                "detail": (
                    "Database round-trip and participant storefront schema checks succeeded."
                ),
            }
        except Exception as exc:
            logger.warning("database readiness check failed: %s", type(exc).__name__)
            return {
                "status": "error",
                "detail": "Database round-trip failed. Check backend logs.",
            }

    def _check_agent_model(self) -> dict[str, Any]:
        if not agent_available():
            return {
                "status": "unavailable",
                "detail": "Install the backend 'agent' extra to enable the Strands specialist.",
            }
        return self._check_bedrock_model("agent", self.settings.bedrock_model_id)

    def _check_judge_model(self) -> dict[str, Any]:
        try:
            from aurora_pg_evals.agentcore import judge_model

            model_id = judge_model()
        except Exception:
            model_id = os.environ.get("JUDGE_MODEL_ID", "global.anthropic.claude-sonnet-5")
        return self._check_bedrock_model("managed Answer Quality", model_id)

    def _check_bedrock_model(self, role: str, model_id: str) -> dict[str, Any]:
        try:
            import boto3
            from botocore.config import Config

            # A readiness check must recover after a developer renews local credentials.
            client = boto3.Session().client(
                "bedrock-runtime",
                region_name=self.settings.aws_region,
                config=Config(
                    connect_timeout=2,
                    read_timeout=8,
                    retries={"max_attempts": 1},
                ),
            )
            client.converse(
                modelId=model_id,
                messages=[{"role": "user", "content": [{"text": "ping"}]}],
                inferenceConfig={"maxTokens": 1},
            )
            return {
                "status": "ok",
                "detail": f"{role} model reachable: {model_id}",
                "model_id": model_id,
            }
        except Exception as exc:
            logger.warning("%s model readiness check failed: %s", role, type(exc).__name__)
            return {
                "status": "error",
                "detail": f"{role} model readiness check failed. Check backend logs.",
                "model_id": model_id,
            }
