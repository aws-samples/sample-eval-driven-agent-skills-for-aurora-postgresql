"""The Runtime adapter's before-tool hook refuses a bad ``sql`` argument as one refused call.

A refusal spends the refusal allowance and tells the model what to fix. An exception in the hook
ends the whole investigation as an error, so no argument the model can write may raise there.
"""

import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[3]
SPEC = importlib.util.spec_from_file_location(
    "runtime_adapter_sql_boundary", ROOT / "agents/agentcore-runtime/app.py"
)
assert SPEC is not None and SPEC.loader is not None
adapter = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = adapter
SPEC.loader.exec_module(adapter)


def guard():
    config = SimpleNamespace(region="us-east-1", databases=("workshop",))
    target = SimpleNamespace(
        instance_name="writer",
        instance_resource_id="db-test",
        cluster_name="cluster",
        cluster_resource_id="cluster-test",
    )
    return adapter.Observations(config, target)


def before_tool(**arguments):
    observations = guard()
    event = SimpleNamespace(
        tool_use={"name": "execute_read_only_db_query", "input": arguments}, cancel_tool=False
    )
    observations.before_tool(event)
    return observations, event


@pytest.mark.parametrize(
    "sql",
    [42, 4.2, True, ["SELECT 1"], {"query": "SELECT 1"}, None],
    ids=["int", "float", "bool", "list", "dict", "null"],
)
def test_a_sql_argument_that_is_not_text_is_one_refused_call(sql):
    observations, event = before_tool(sql=sql, database="workshop")
    assert event.cancel_tool, "the call was not refused"
    assert observations.refused == 1
    assert observations.calls == 0, "a refused call must not spend the diagnostic budget"


def test_a_read_still_runs():
    observations, event = before_tool(sql="SELECT pid FROM pg_stat_activity", database="workshop")
    assert event.cancel_tool is False
    assert observations.calls == 1


@pytest.mark.parametrize(
    "sql",
    [
        "EXPLAIN ANALYZE SELECT pid FROM pg_stat_activity",
        "EXPLAIN (ANALYZE, BUFFERS) SELECT pid FROM pg_stat_activity",
        "EXPLAIN(ANALYZE) SELECT pid FROM pg_stat_activity",
    ],
)
def test_explain_analyze_is_one_refusal_not_one_of_the_thirty_calls(sql):
    observations, event = before_tool(sql=sql, database="workshop")
    assert event.cancel_tool == (
        "Read-only diagnostic boundary: EXPLAIN ANALYZE is not allowed: ANALYZE executes "
        "the statement. Only plan-only EXPLAIN is permitted."
    )
    assert observations.refused == 1
    assert observations.calls == 0


def test_a_plan_only_explain_runs():
    observations, event = before_tool(
        sql="EXPLAIN SELECT pid FROM pg_stat_activity", database="workshop"
    )
    assert event.cancel_tool is False
    assert observations.calls == 1
