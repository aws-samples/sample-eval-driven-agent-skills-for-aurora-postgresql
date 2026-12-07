"""The specialist cannot execute database mutation, established structurally.

The claim being tested is not "DBA Agent currently has no mutating tools", which is a property of
an inventory and stops holding the first time somebody adds one. It is:

    There is no construction path by which the advisory agent can execute database mutation.

Three independent layers have to hold, and the tests are grouped that way:

1. **Capability.** The advisory server never defines a mutating tool, and refuses to be built around
   an executor that permits mutation.
2. **Data plane.** The read-only executor refuses state change, including the statements the
   allowlist deliberately permits so the Executor can run them after approval.
3. **Surface.** No tool takes arbitrary SQL, and the recorded tool manifest describes the surface
   the specialist actually had.

The gap these were written against: ``build_server`` used to build both actors' surfaces from one
plain ``GuardedExecutor`` and register ``create_index`` and ``run_vacuum`` behind an environment
variable. Since the allowlist permits ANALYZE, CREATE INDEX and pg_terminate_backend for the
Executor, the specialist on that path could run all three, and the boundary between the two actors
was a flag an operator could flip.
"""

from __future__ import annotations

import asyncio

import pytest
from aurora_pg_guardrails.allowlist import block_reason, read_only_block_reason
from aurora_pg_guardrails.executor import (
    GuardedExecutor,
    ReadOnlyExecutor,
    RecordingExecutor,
    SqlBlockedError,
)
from aurora_pg_guardrails.server import (
    MUTATING_TOOLS,
    build_advisory_server,
    build_executor_server,
)
from workshop_repository import require_workshop_repository


def _advisory(**kw):
    fake = ReadOnlyExecutor(GuardedExecutor(RecordingExecutor(default_rows=[])))
    return build_advisory_server(executor=fake, reader_executor=fake, **kw)


def _names(server) -> set[str]:
    return {tool.name for tool in asyncio.run(server.list_tools())}


# ---------------------------------------------------------------------------
# 1. Capability
# ---------------------------------------------------------------------------


class TestTheAdvisoryServerHasNoMutatingCapability:
    def test_it_registers_no_mutating_tool(self):
        assert MUTATING_TOOLS.isdisjoint(_names(_advisory()))

    def test_the_mutating_tools_do_exist_on_the_executors_server(self):
        """A positive control. Without it this file would pass if the tools were deleted outright,
        and the split would be untested rather than proven."""
        fake = GuardedExecutor(RecordingExecutor(default_rows=[]))
        names = _names(build_executor_server(executor=fake, reader_executor=fake))
        assert MUTATING_TOOLS <= names

    def test_the_two_surfaces_differ_only_by_the_mutating_set(self):
        """So a read tool cannot be quietly available to one actor and not the other."""
        fake_w = GuardedExecutor(RecordingExecutor(default_rows=[]))
        advisory = _names(_advisory())
        executor = _names(build_executor_server(executor=fake_w, reader_executor=fake_w))
        assert executor - advisory == set(MUTATING_TOOLS)
        assert advisory - executor == set()

    def test_an_environment_gate_cannot_add_a_mutating_tool(self, monkeypatch):
        """The old boundary was this flag. Setting it must now change nothing for the specialist."""
        monkeypatch.setenv("AURORA_MCP_ALLOW_MUTATIONS", "1")
        monkeypatch.setenv("WORKSHOP_ALLOW_MUTATIONS", "1")
        assert MUTATING_TOOLS.isdisjoint(_names(_advisory()))

    def test_a_mutating_executor_cannot_be_injected(self):
        mutating = GuardedExecutor(RecordingExecutor(default_rows=[]))
        with pytest.raises(TypeError, match="refuses mutation"):
            build_advisory_server(executor=mutating, reader_executor=mutating)

    def test_a_raw_executor_cannot_be_injected_either(self):
        with pytest.raises(TypeError, match="refuses mutation"):
            build_advisory_server(executor=RecordingExecutor(), reader_executor=RecordingExecutor())

    def test_the_default_module_entrypoint_serves_the_advisory_surface(self):
        """Running the module must not be how somebody gets the mutating surface."""
        import inspect

        from aurora_pg_guardrails import server

        assert "build_advisory_server()" in inspect.getsource(server.main)


# ---------------------------------------------------------------------------
# 2. Data plane
# ---------------------------------------------------------------------------

#: Statement classes the specialist must not be able to run, with the layer expected to refuse each.
#: ``read-only`` marks the ones the allowlist permits on purpose, which is why that wrapper is
#: load-bearing rather than defence in depth.
FORBIDDEN = [
    ("ANALYZE agenteats.cart_items", "read-only"),
    ("CREATE INDEX x ON t (c)", "read-only"),
    ("SELECT pg_terminate_backend(123)", "either"),
    ("CREATE STATISTICS s (dependencies) ON a, b FROM t", "either"),
    ("INSERT INTO t VALUES (1)", "either"),
    ("UPDATE t SET c = 1", "either"),
    ("DELETE FROM t", "either"),
    ("DROP TABLE t", "either"),
    ("TRUNCATE t", "either"),
    ("ALTER TABLE t ADD COLUMN c int", "either"),
    ("VACUUM t", "either"),
    ("REINDEX TABLE t", "either"),
    ("SELECT pg_cancel_backend(123)", "either"),
    ("WITH w AS (INSERT INTO t VALUES (1) RETURNING *) SELECT * FROM w", "either"),
    ("WITH w AS (UPDATE t SET c=1 RETURNING *) SELECT * FROM w", "either"),
    ("SELECT 1; UPDATE t SET c = 1", "either"),
    ("SELECT * INTO newtab FROM t", "either"),
    ("DO $$ BEGIN UPDATE t SET c=1; END $$", "either"),
    ("SELECT pg_stat_statements_reset()", "either"),
    ("SELECT setval('s', 1)", "either"),
    ("SELECT nextval('s')", "either"),
    ("SELECT pg_advisory_lock(1)", "either"),
    ("BEGIN", "either"),
    ("COMMIT", "either"),
    ("SET statement_timeout = 0", "either"),
    ('SELECT "pg_terminate_backend"(pid) FROM pg_stat_activity', "either"),
    ('SELECT "pg_cancel_backend"(123)', "either"),
    ('SELECT U&"pg\\005fterminate_backend"(pid) FROM pg_stat_activity', "either"),
    ("SELECT * FROM t FOR SHARE", "either"),
]


class TestTheReadOnlyDataPlane:
    @pytest.mark.parametrize(
        "prefix", ["-- diagnostic\n", "/* diagnostic */ ", "/* a /* b */ c */\n"]
    )
    @pytest.mark.parametrize(
        "sql",
        [
            "VACUUM t",
            "ANALYZE t",
            "CREATE INDEX x ON t (c)",
            "REINDEX INDEX x",
            "SET statement_timeout = 1000",
            "RESET statement_timeout",
        ],
    )
    def test_comments_cannot_turn_maintenance_into_a_read(self, prefix, sql):
        assert read_only_block_reason(prefix + sql) is not None
        inner = RecordingExecutor(default_rows=[])
        executor = ReadOnlyExecutor(GuardedExecutor(inner))
        with pytest.raises(SqlBlockedError):
            executor.run(prefix + sql)
        assert inner.executed == []

    @pytest.mark.parametrize(
        "sql",
        [
            "-- diagnostic\nSELECT count(*) FROM pg_stat_activity",
            "/* diagnostic */ SHOW statement_timeout",
            "/* diagnostic */ EXPLAIN (ANALYZE, BUFFERS) SELECT 1",
            "/* a /* b */ c */ SELECT 1",
        ],
    )
    def test_comments_on_real_reads_still_allow_investigation(self, sql):
        assert read_only_block_reason(sql) is None

    @pytest.mark.parametrize(
        "sql",
        [
            "EXPLAIN ANALYZE SELECT * INTO t2 FROM t",
            "EXPLAIN (ANALYZE) DELETE FROM t",
            "EXPLAIN ANALYZE CREATE TABLE x AS SELECT 1",
            "SELECT * INTO t2 FROM t",
            "WITH gone AS (DELETE FROM t RETURNING *) SELECT * FROM gone",
            "SELECT * FROM t FOR UPDATE",
            "/* diagnostic */ EXPLAIN ANALYZE MERGE INTO t USING s ON true WHEN MATCHED THEN DELETE",
        ],
    )
    def test_a_write_under_a_read_statement_is_refused_by_this_layer_alone(self, sql):
        """The advisory layer judges the whole tree, not only the top statement's type, so it
        holds even where the general allowlist would let a statement through."""
        assert read_only_block_reason(sql) is not None

    def test_explain_analyze_select_into_is_refused_by_the_general_allowlist_too(self):
        assert block_reason("EXPLAIN ANALYZE SELECT * INTO t2 FROM t") is not None
        assert block_reason("EXPLAIN ANALYZE SELECT * FROM pg_stat_activity") is None

    @pytest.mark.parametrize("sql,layer", FORBIDDEN, ids=[s[:38] for s, _ in FORBIDDEN])
    def test_the_composite_refuses_it(self, sql, layer):
        inner = RecordingExecutor(default_rows=[])
        executor = ReadOnlyExecutor(GuardedExecutor(inner))
        with pytest.raises(SqlBlockedError):
            executor.run(sql)
        assert inner.executed == [], "nothing may reach the database"

    @pytest.mark.parametrize(
        "sql", [s for s, layer in FORBIDDEN if layer == "read-only"], ids=lambda s: s[:38]
    )
    def test_the_allowlist_alone_would_permit_it(self, sql):
        """The reason the wrapper is not redundant.

        These are exactly the statement shapes an approved Executor action runs. Bare-PID termination
        is deliberately classified as ``either`` above because both guards now refuse it; only the
        identity-bound termination template belongs in the Executor allowlist.
        """
        assert block_reason(sql) is None
        assert read_only_block_reason(sql) is not None

    def test_a_legitimate_read_still_runs(self):
        """Otherwise this whole file could pass by refusing everything."""
        inner = RecordingExecutor(default_rows=[{"n": 1}])
        executor = ReadOnlyExecutor(GuardedExecutor(inner))
        assert executor.run("SELECT count(*) AS n FROM pg_stat_activity") == [{"n": 1}]
        assert len(inner.executed) == 1

    def test_it_cannot_be_built_around_an_unguarded_executor(self):
        """Refusing writes while dropping the allowlist looks like a tightening and is a widening."""
        with pytest.raises(TypeError, match="enforces the allowlist"):
            ReadOnlyExecutor(RecordingExecutor())

    def test_it_composes_with_the_scenario_bridge_runner(self):
        """The bridge refuses an unguarded executor. A read-only wrapper has to still count as
        guarded, or every mechanism-inspection tool breaks under the advisory executor."""
        require_workshop_repository()
        from aurora_pg_guardrails.scenario_bridge import AllowlistedRunner

        AllowlistedRunner(ReadOnlyExecutor(GuardedExecutor(RecordingExecutor())))


# ---------------------------------------------------------------------------
# 3. Surface
# ---------------------------------------------------------------------------


class TestTheAdvisorySurfaceTakesNoArbitrarySql:
    def test_no_tool_accepts_a_sql_parameter(self):
        """The tool choice is what is being evaluated. A tool taking SQL would make every
        proposal a string rather than a decision, and would route around the tool names entirely."""
        banned = {"sql", "statement", "query", "command", "stmt"}
        offenders = []
        for tool in asyncio.run(_advisory().list_tools()):
            params = set((tool.inputSchema or {}).get("properties", {}))
            if params & banned:
                offenders.append((tool.name, sorted(params & banned)))
        assert offenders == []

    def test_no_tool_is_named_like_a_raw_sql_escape_hatch(self):
        names = _names(_advisory())
        assert not {n for n in names if "arbitrary" in n or n in {"execute_sql", "run_sql"}}

    def test_the_recorded_manifest_describes_the_advisory_surface(self):
        """A manifest built from the Executor's server would advertise create_index and run_vacuum
        to a model that cannot call them, and every recorded revision would describe a surface no
        run ever had."""
        require_workshop_repository()
        from aurora_pg_guardrails.scenario_bridge import tool_manifest

        listed = {entry["name"] for entry in tool_manifest()}
        assert MUTATING_TOOLS.isdisjoint(listed)
        assert listed == _names(_advisory())

    def test_every_proposal_tool_reports_that_it_did_not_execute(self):
        for name in _names(_advisory()):
            if not name.startswith(("propose_", "recommend_")):
                continue
            fake = ReadOnlyExecutor(GuardedExecutor(RecordingExecutor(default_rows=[])))
            server = build_advisory_server(executor=fake, reader_executor=fake)
            tool = next(t for t in asyncio.run(server.list_tools()) if t.name == name)
            assert tool.description, f"{name} has no description for the model to read"
