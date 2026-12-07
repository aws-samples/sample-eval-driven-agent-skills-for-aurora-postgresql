"""Query-allowlisted SQL safety for a read-mostly Aurora PostgreSQL MCP server.

The default-deny allowlist decides whether a SQL statement's parsed *shape* is
one of a small set of known-safe forms. It is pure Python + sqlparse + pgparse, with no
AWS or configuration dependencies, so it can be dropped in as the last line of
defense at any SQL execution chokepoint.
"""

from aurora_pg_guardrails.allowlist import (
    BLOCKED_PATTERNS,
    block_reason,
    is_allowed,
)
from aurora_pg_guardrails.executor import (
    GuardedExecutor,
    ReadOnlyExecutor,
    RecordingExecutor,
    SqlBlockedError,
    SqlExecutor,
    guarded,
    queued_executor,
)

__all__ = [
    "BLOCKED_PATTERNS",
    "GuardedExecutor",
    "ReadOnlyExecutor",
    "RecordingExecutor",
    "SqlBlockedError",
    # Executor seam (the enforced chokepoint)
    "SqlExecutor",
    # Allowlist (the safety authority)
    "block_reason",
    "guarded",
    "is_allowed",
    "queued_executor",
]


def __getattr__(name):
    """Lazily expose the real executors without importing their drivers.

    ``DataApiExecutor`` (boto3) and ``PsycopgExecutor`` (psycopg) live behind
    optional dependencies, so importing the package stays dependency-free until
    one is actually requested.
    """
    if name == "DataApiExecutor":
        from aurora_pg_guardrails.data_api_executor import DataApiExecutor

        return DataApiExecutor
    if name == "PsycopgExecutor":
        from aurora_pg_guardrails.psycopg_executor import PsycopgExecutor

        return PsycopgExecutor
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
