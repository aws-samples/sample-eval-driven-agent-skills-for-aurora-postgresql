"""Deterministic AgentEats incidents for Aurora PostgreSQL operations."""

from aurora_pg_scenarios.base import (
    RecordingRunner,
    StatementRunner,
)

__all__ = [
    "DataApiRunner",
    # Real runners (lazy; require their optional driver/SDK)
    "PsycopgRunner",
    "RecordingRunner",
    "StatementRunner",
]


def __getattr__(name):
    """Lazily expose the real runners without importing their driver/SDK.

    ``PsycopgRunner`` (psycopg) and ``DataApiRunner`` (boto3) live behind
    optional dependencies, so importing the package stays dependency-free until
    one is actually requested.
    """
    if name == "PsycopgRunner":
        from aurora_pg_scenarios.psycopg_runner import PsycopgRunner

        return PsycopgRunner
    if name == "DataApiRunner":
        from aurora_pg_scenarios.data_api_runner import DataApiRunner

        return DataApiRunner
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
