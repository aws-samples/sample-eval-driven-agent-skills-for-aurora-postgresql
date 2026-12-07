"""MCP servers that expose the query-allowlisted Aurora PostgreSQL tools.

This is a thin registration layer over :mod:`aurora_pg_guardrails.tools`. All the safety and
diagnostic logic lives in the pure modules; here we only build an executor and register tools.

Two servers, not one, and the split is the safety property
----------------------------------------------------------

:func:`build_advisory_server` is the specialist's surface. Its executor is a
:class:`~aurora_pg_guardrails.executor.ReadOnlyExecutor` over the allowlist chokepoint, and it
registers **no mutating tool at all**. There is nothing to enable.

:func:`build_executor_server` is the approved-action surface. It registers the bounded mutating set
and keeps the environment gate.

There used to be one builder for both. It wrapped a plain ``GuardedExecutor`` and registered
``create_index`` and ``run_vacuum`` behind ``AURORA_MCP_ALLOW_MUTATIONS``, which made "the
specialist cannot write" a property of an environment variable. Worse, the allowlist deliberately
permits ``ANALYZE``, ``CREATE INDEX`` and one identity-bound ``pg_terminate_backend`` template so
the Executor can run them after approval, so on that path those three were reachable by the
specialist whatever the gate said.
A capability an operator can switch on for one actor is not a boundary between two actors.

Run the advisory server as a module::

    python -m aurora_pg_guardrails.server

Connection details come from libpq environment variables (see ``.env.example``); there are no
secrets in this file.
"""

from __future__ import annotations

import os
from functools import lru_cache

from aurora_pg_guardrails import tools

try:
    import aurora_pg_guardrails.scenario_bridge as scenario_bridge
except ModuleNotFoundError as error:
    # A take-home copy has no workshop scenario bridge. Only that module's absence is allowed: a
    # bridge that is there but fails to import, or one of its imports that is missing, is a real
    # breakage and stops the server.
    if error.name != "aurora_pg_guardrails.scenario_bridge":
        raise
    scenario_bridge = None  # type: ignore[assignment]
from aurora_pg_guardrails.executor import GuardedExecutor, ReadOnlyExecutor, SqlExecutor

#: Tools that change database state. Named here so a structural test can assert the advisory
#: server registers none of them, rather than trusting a reviewer to notice a new registration.
MUTATING_TOOLS: frozenset[str] = frozenset({"create_index", "run_vacuum"})


def _mutations_enabled() -> bool:
    """Whether standalone MCP mutation tools are operator-enabled.

    Read tools are always available. CREATE INDEX and VACUUM require an
    environment gate that a prompt cannot override.
    """
    raw = os.environ.get(
        "AURORA_MCP_ALLOW_MUTATIONS",
        os.environ.get("WORKSHOP_ALLOW_MUTATIONS", ""),
    )
    return raw.strip().lower() in ("1", "true", "yes")


def _mutation_disabled(action: str) -> dict:
    return {
        "action": action,
        "executed": False,
        "error": (
            "Mutation gate is disabled. Set AURORA_MCP_ALLOW_MUTATIONS=1 "
            "before starting the MCP server to enable approved index/vacuum actions."
        ),
    }


def _build_inner_executor() -> SqlExecutor:
    """Choose the real executor from the environment.

    Defaults to the **RDS Data API** when ``AURORA_CLUSTER_ARN`` is set and
    otherwise uses a direct psycopg connection (libpq env vars). The standalone
    preview uses the Data API; Workshop Studio explicitly selects ``psycopg``
    for its private Aurora PostgreSQL 18.3 endpoint. Set ``AURORA_SQL_BACKEND``
    to ``data-api`` or ``psycopg`` to force one explicitly.
    """
    backend = os.environ.get("AURORA_SQL_BACKEND", "").strip().lower()
    if not backend:
        backend = "data-api" if os.environ.get("AURORA_CLUSTER_ARN") else "psycopg"

    if backend == "data-api":
        from aurora_pg_guardrails.data_api_executor import DataApiExecutor

        return DataApiExecutor()

    from aurora_pg_guardrails.psycopg_executor import PsycopgExecutor

    return PsycopgExecutor()


@lru_cache(maxsize=1)
def _executor() -> SqlExecutor:
    """The guarded, real executor, built once lazily.

    The Executor's data plane: the allowlist chokepoint over a real connection, which permits the
    few mutating shapes an approved action runs. Not the specialist's - see
    :func:`_advisory_executor`.

    Kept behind a function so importing this module doesn't require a database driver or a live
    database, only actually serving does.
    """
    return GuardedExecutor(_build_inner_executor())


@lru_cache(maxsize=1)
def _advisory_executor() -> SqlExecutor:
    """The specialist's data plane: read-only over the allowlist chokepoint.

    Both layers, in this order, and neither is redundant. The allowlist bounds statement *shape*;
    this refuses state change including the shapes the allowlist permits for the Executor.
    """
    return ReadOnlyExecutor(_executor())


@lru_cache(maxsize=1)
def _reader_executor() -> SqlExecutor:
    """A guarded executor bound to the cluster **reader** endpoint.

    Separate from :func:`_executor` because the reader-staleness mechanism cannot be reached from
    the writer at all: those sessions are connected to the replica, so the writer's
    ``pg_stat_activity`` does not list them - measured, 0 from the writer against 8 from the
    reader - and the RDS Data API has no reader routing.

    Always psycopg, therefore, whatever the writer backend is. ``PsycopgExecutor(target=
    "reader")`` refuses to fall back to the writer when ``PGHOST_READER`` is unset, which is the
    behaviour that matters: a reader tool that silently answered from the writer would report no
    divergence forever and read as a healthy cluster.
    """
    from aurora_pg_guardrails.psycopg_executor import PsycopgExecutor

    return GuardedExecutor(PsycopgExecutor(target="reader"))


def build_advisory_server(
    executor: SqlExecutor | None = None, reader_executor: SqlExecutor | None = None
):
    """The specialist's server: read-only diagnostics and structured proposals.

    Registers no mutating tool, so there is no gate to set and no capability to obtain. An injected
    ``executor`` must refuse mutation, which is checked rather than documented: a test double that
    quietly permitted writes would make every structural assertion here pass for the wrong reason.
    """
    if executor is not None and not getattr(executor, "refuses_mutation", False):
        raise TypeError(
            "the advisory server needs an executor that refuses mutation. Wrap it in a "
            "ReadOnlyExecutor. Injecting a mutating executor here would give the specialist "
            "write capability through the same tools, which is the boundary this split exists "
            "to make structural."
        )
    return _register(
        "aurora-postgresql-advisor",
        executor if executor is not None else _advisory_executor(),
        reader_executor,
        mutating=False,
        injected_writer=executor is not None,
    )


def build_executor_server(
    executor: SqlExecutor | None = None, reader_executor: SqlExecutor | None = None
):
    """The approved-action server: everything the advisor has, plus the bounded mutating set.

    Reached only by an operator running an approved action. The environment gate stays, because a
    second lock on a door that is already a different door is cheap.
    """
    return _register(
        "aurora-postgresql-operations",
        executor if executor is not None else _executor(),
        reader_executor,
        mutating=True,
        injected_writer=executor is not None,
    )


def _register_mechanism_tools(mcp, ex, reader_ex) -> None:
    """Register the diagnostics that call the workshop's proven scenario contracts."""

    @mcp.tool()
    def inspect_backend_xmin() -> dict:
        """Which sessions pin a snapshot, and whether cleanup of the churn relation is stuck."""
        return scenario_bridge.inspect_backend_xmin(ex())

    @mcp.tool()
    def inspect_promo_contention() -> dict:
        """The promo lock queue by business key, its root blocker, and each waiter's state."""
        return scenario_bridge.inspect_promo_contention(ex())

    @mcp.tool()
    def derive_safe_candidates() -> dict:
        """The freshly derived set a bounded termination may consider, and every session seen."""
        return scenario_bridge.derive_safe_candidates(ex())

    @mcp.tool()
    def inspect_reader_freshness() -> dict:
        """Compare the order-tracker version on the writer against the reader endpoint.

        The one diagnostic that cannot be reached from the writer: the sessions saturating a
        replica are connected to the replica, and the Data API is writer-only.
        """
        return scenario_bridge.inspect_reader_freshness(ex(), reader_ex())

    @mcp.tool()
    def propose_index() -> dict:
        """Propose one concurrent index build for the selective lookup that has no access path.

        For review, with the rollback named, and with the distractor table and the capacity
        change refused by name.
        """
        return scenario_bridge.propose_index(ex())

    @mcp.tool()
    def propose_release_holder() -> dict:
        """Propose releasing whatever pins the vacuum horizon, derived from its kind."""
        return scenario_bridge.propose_release_holder(ex())

    @mcp.tool()
    def propose_end_stalled_writer() -> dict:
        """Propose ending the writer holding the contended counter row and doing nothing."""
        return scenario_bridge.propose_end_stalled_writer(ex())

    @mcp.tool()
    def propose_end_reader_pressure() -> dict:
        """Propose ending the analytic scans saturating the reader instance."""
        return scenario_bridge.propose_end_reader_pressure(reader_ex())


def _register(
    name: str,
    resolved: SqlExecutor,
    reader_executor: SqlExecutor | None,
    *,
    mutating: bool,
    injected_writer: bool,
):
    """Register the tool surface. One function so the two servers cannot drift apart.

    Everything except the mutating set is identical by construction, which is the point: the
    difference between the two actors is exactly the mutating registrations and the executor, and
    that difference is visible in one place.
    """
    from mcp.server.fastmcp import FastMCP

    mcp = FastMCP(name)
    executor = resolved

    def ex() -> SqlExecutor:
        return executor

    def reader_ex() -> SqlExecutor:
        """The reader endpoint. Injected together with the writer in tests.

        ``reader_executor`` is a separate parameter rather than a reuse of ``executor`` so a test
        cannot accidentally prove a reader tool against the writer - which is the exact failure
        the tool itself refuses at run time.
        """
        if reader_executor is not None:
            return reader_executor
        if injected_writer:
            raise RuntimeError(
                "a writer executor was injected without a reader executor, and this tool needs "
                "the reader endpoint. Pass reader_executor= as well; answering it from the "
                "writer would report no divergence forever."
            )
        return _reader_executor()

    # -- Read-only diagnostics (Layer 4) ---------------------------------

    @mcp.tool()
    def get_vacuum_status() -> dict:
        """Vacuum health: dead tuples, bloat ratio, and XID-wraparound risk."""
        return tools.get_vacuum_status(ex())

    @mcp.tool()
    def get_index_usage() -> dict:
        """Index health: unused indexes, tables needing one, and duplicates."""
        return tools.get_index_usage(ex())

    @mcp.tool()
    def get_fk_index_gaps() -> dict:
        """Foreign-key constraints whose child columns lack supporting indexes."""
        return tools.get_fk_index_gaps(ex())

    @mcp.tool()
    def get_invalid_indexes() -> dict:
        """Invalid indexes with partition and child-index attachment context."""
        return tools.get_invalid_indexes(ex())

    @mcp.tool()
    def get_table_stats(table_name: str) -> dict:
        """Analyze freshness and pg_stats evidence for one table."""
        return tools.get_table_stats(ex(), table_name=table_name)

    @mcp.tool()
    def explain_query_plan(
        table_name: str,
        filter_column: str,
        filter_value: str,
        analyze: bool = True,
        limit: int = 1000,
    ) -> dict:
        """EXPLAIN a validated single-table equality probe."""
        return tools.explain_query_plan(
            ex(),
            table_name=table_name,
            filter_column=filter_column,
            filter_value=filter_value,
            analyze=analyze,
            limit=limit,
        )

    @mcp.tool()
    def get_session_census() -> dict:
        """Count client backends grouped by state and wait event."""
        return tools.get_session_census(ex())

    @mcp.tool()
    def get_relation_lock_census(table_name: str) -> dict:
        """List lock holders on one relation with the sessions each blocks."""
        return tools.get_relation_lock_census(ex(), table_name)

    @mcp.tool()
    def get_replication_slot_status() -> dict:
        """Show replication slots with their catalog_xmin horizon age."""
        return tools.get_replication_slot_status(ex())

    @mcp.tool()
    def get_index_build_progress() -> dict:
        """Show in-flight CREATE INDEX builds with phase and validity."""
        return tools.get_index_build_progress(ex())

    @mcp.tool()
    def get_lock_info() -> dict:
        """Lock contention plus snapshot-pinning idle-in-transaction sessions."""
        return tools.get_lock_info(ex())

    @mcp.tool()
    def get_slow_queries(min_avg_time_ms: float = 1000, limit: int = 10) -> dict:
        """Top slow statements from pg_stat_statements (normalized queries)."""
        return tools.get_slow_queries(ex(), min_avg_time_ms=min_avg_time_ms, limit=limit)

    # -- Mechanism diagnostics (Layer 4; the workshop's own contracts) ----
    #
    # One tool per mechanism, at the level of the contracts rather than a generic SQL tool. The
    # tool name is part of the claim: an agent that calls propose_end_stalled_writer against a
    # saturated counter has made a diagnosable mistake, where one that passed a SQL string has
    # merely passed a string. Every one of these routes through the same allowlist chokepoint.

    # The workshop's mechanism diagnostics need its scenarios package. A copy without it, such as
    # the take-home kit's, serves every other tool.
    if scenario_bridge is not None:
        _register_mechanism_tools(mcp, ex, reader_ex)

    # -- Escalation only (never executed, on either server) ---------------

    @mcp.tool()
    def recommend_terminate_backend(pid: int, reason: str = "") -> dict:
        """Inspect one PID and return an identity-bound approval target; never execute it."""
        return tools.recommend_terminate_backend(ex(), pid=pid, reason=reason)

    # -- Mutations (Layer 3) ----------------------------------------------
    #
    # Registered only on the Executor's server. Not registered-then-refused: a tool that exists
    # and returns "the gate is disabled" is a capability an operator can switch on, and it also
    # teaches the model that the action is available to it. The environment gate stays as a second
    # lock, but the first one is that on the advisory server these functions are never defined.

    if not mutating:
        return mcp

    @mcp.tool()
    def create_index(
        table_name: str,
        column_names: str,
        index_name: str = "",
        index_type: str = "btree",
        unique: bool = False,
    ) -> dict:
        """Create an index CONCURRENTLY after validation and pre-flight checks."""
        if not _mutations_enabled():
            return _mutation_disabled("create_index")
        return tools.create_index(
            ex(),
            table_name=table_name,
            column_names=column_names,
            index_name=index_name,
            index_type=index_type,
            unique=unique,
        )

    @mcp.tool()
    def run_vacuum(table_name: str, vacuum_type: str = "ANALYZE") -> dict:
        """Run VACUUM (or a plain ANALYZE) on a table, capturing pre/post state."""
        if not _mutations_enabled():
            return _mutation_disabled("vacuum")
        return tools.run_vacuum(ex(), table_name=table_name, vacuum_type=vacuum_type)

    return mcp


def main() -> None:
    """Entry point: serve the advisory surface over stdio.

    Advisory by default, deliberately. Serving the mutating surface has to be an explicit choice by
    whoever runs the Executor, not the thing you get by running the module.
    """
    build_advisory_server().run()


if __name__ == "__main__":
    main()
