"""Current guarded psycopg paths against a real PostgreSQL 18 server.

This is transport and PostgreSQL grammar coverage, not Aurora compatibility.
Aurora-only storage, metrics, endpoint, and catalog behavior remain outside this
container test.
"""

from __future__ import annotations

import os

import pytest

pytestmark = pytest.mark.skipif(
    os.environ.get("AURORA_LIVE_PG_TESTS") != "1",
    reason="the dedicated PostgreSQL 18 CI job is the only caller that opens a socket",
)

from aurora_pg_guardrails import tools  # noqa: E402
from aurora_pg_guardrails.executor import GuardedExecutor, SqlBlockedError  # noqa: E402
from aurora_pg_guardrails.psycopg_executor import PsycopgExecutor  # noqa: E402
from aurora_pg_scenarios.agenteats.checkout_authority import (  # noqa: E402
    Target,
    termination_statement,
)


@pytest.fixture
def guarded() -> GuardedExecutor:
    return GuardedExecutor(PsycopgExecutor())


def test_server_is_postgresql_18(guarded: GuardedExecutor) -> None:
    version = guarded.run("SELECT version()")[0]["version"]
    if isinstance(version, bytes):
        version = version.decode("ascii")
    assert "PostgreSQL 18" in version


def test_allowlist_still_gates_the_real_driver(guarded: GuardedExecutor) -> None:
    with pytest.raises(SqlBlockedError):
        guarded.run("DROP DATABASE workshop")


@pytest.mark.parametrize(
    ("tool", "assertion"),
    [
        (tools.get_session_census, lambda result: result["summary"]["total_sessions"] >= 1),
        (
            tools.get_vacuum_status,
            lambda result: result["summary"]["wraparound_risk"] in {"LOW", "HIGH"},
        ),
        (
            tools.get_lock_info,
            lambda result: result["total_blocked_sessions"] == len(result["blocking_chains"]),
        ),
        (
            tools.get_replication_slot_status,
            lambda result: result["summary"]["slots"] == len(result["slots"]),
        ),
    ],
)
def test_current_catalog_tools_run_on_postgresql_18(
    guarded: GuardedExecutor, tool, assertion
) -> None:
    assert assertion(tool(guarded))


def test_friday_identity_bound_statement_parses_through_the_real_chokepoint(
    guarded: GuardedExecutor,
) -> None:
    statement = termination_statement(
        target=Target(
            semantic_identity="checkout:release:req-ci",
            release="release",
            pid=2_147_483_647,
            age_ms=10_000.0,
            backend_start="2026-08-28 00:00:00+00",
            xact_start="2026-08-28 00:00:01+00",
            backend_xid="1",
            state_change="2026-08-28 00:00:02+00",
        ),
        role="workshop",
    )
    assert guarded.run(statement) == []
