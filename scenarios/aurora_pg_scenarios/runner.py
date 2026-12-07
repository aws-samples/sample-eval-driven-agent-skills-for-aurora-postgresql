"""Select the trusted setup runner for AgentEats operator tooling."""

from __future__ import annotations

import os

from aurora_pg_scenarios.base import StatementRunner


def select_backend() -> str:
    backend = os.environ.get("AURORA_SQL_BACKEND", "").strip().lower()
    if backend:
        return backend
    return "data-api" if os.environ.get("AURORA_CLUSTER_ARN") else "psycopg"


def make_runner() -> StatementRunner:
    backend = select_backend()
    if backend == "data-api":
        from aurora_pg_scenarios.data_api_runner import DataApiRunner

        return DataApiRunner()
    if backend == "psycopg2":
        from aurora_pg_scenarios.agenteats.sessions import use_session_client_factory
        from aurora_pg_scenarios.psycopg2_runner import Psycopg2Runner, Psycopg2SessionClient

        use_session_client_factory(Psycopg2SessionClient)
        return Psycopg2Runner()
    if backend == "psycopg":
        from aurora_pg_scenarios.psycopg_runner import PsycopgRunner

        return PsycopgRunner()
    raise ValueError("AURORA_SQL_BACKEND must be one of 'data-api', 'psycopg', or 'psycopg2'")
