"""The diagnostics Lambda runs the vendored agent's tools behind the tool-boundary guards.

Only the AWS boundary is faked: every boto3 client is real and wrapped in a botocore
Stubber, so a call the handler should never make fails the test with an unexpected-call
error, and every expected call must arrive with exactly the parameters stubbed.
"""

import importlib.util
import json
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import boto3
import botocore.session
import cedarpy
import pytest
from botocore.stub import Stubber
from botocore.validate import ParamValidator

ROOT = Path(__file__).resolve().parents[3]
DIAGNOSTICS = ROOT / "agents/agentcore-diagnostics"
for path in (
    DIAGNOSTICS,
    ROOT / "agents/agenteats-dba-agent/src/environment",
    ROOT / "mcp-server",
    ROOT / "workshop/live",
):
    sys.path.insert(0, str(path))
SPEC = importlib.util.spec_from_file_location("diagnostics_handler", DIAGNOSTICS / "handler.py")
handler = importlib.util.module_from_spec(SPEC)
# dataclasses resolves annotations through sys.modules, so register before executing.
sys.modules[SPEC.name] = handler
SPEC.loader.exec_module(handler)
import diagnostics_policies as policies  # noqa: E402
import proxy_tools  # noqa: E402

PREFIX = "AgentEatsDiagnostics___"
REGION = "us-east-1"
CLUSTER_ARN = "arn:aws:rds:us-east-1:123456789012:cluster:event-cluster"
SECRET_ARN = "arn:aws:secretsmanager:us-east-1:123456789012:secret:reader"
UPSTREAM_TOOLS = (
    "list_databases",
    "execute_read_only_db_query",
    "execute_read_only_cwli_query",
    "extract_cw_metric",
    "extract_pi_metric",
    "extract_sql_stats",
    "extract_db_load_with_dimensions",
)
FIRST_PARTY_TOOLS = ("describe_db_proxy", "extract_proxy_metric", "describe_target")


class StubbedSession:
    """A boto3 session stand-in whose clients are real, Stubber-wrapped and shared."""

    def __init__(self):
        self.clients = {
            name: boto3.client(
                name,
                region_name=REGION,
                aws_access_key_id="testing",
                aws_secret_access_key="testing",
            )
            for name in ("rds", "pi", "cloudwatch", "logs", "rds-data")
        }
        self.stubbers = {name: Stubber(client) for name, client in self.clients.items()}
        for stubber in self.stubbers.values():
            stubber.activate()

    def client(self, name, region_name=None, config=None):
        assert region_name in (None, REGION)
        return self.clients[name]

    def verify(self):
        for stubber in self.stubbers.values():
            stubber.assert_no_pending_responses()


@pytest.fixture
def event_env(monkeypatch):
    monkeypatch.setenv("APG_REGION", REGION)
    monkeypatch.setenv("APG_DB_INSTANCE_ID", "event-writer")
    monkeypatch.setenv("APG_SECRET_ARN", SECRET_ARN)
    monkeypatch.setenv("APG_DATABASES", "workshop")
    monkeypatch.setenv("APG_PRINT_QUERIES", "0")
    monkeypatch.setenv("AGENTEATS_DATABASE_IDENTIFIERS", "event-writer,event-reader,event-cluster")
    monkeypatch.setenv("AGENTEATS_PROXY_NAME", "event-proxy")


@pytest.fixture
def session(event_env):
    return StubbedSession()


@pytest.fixture
def scope(session):
    return handler.build_scope(session)


def instance(name="event-writer"):
    return {
        "DBInstanceIdentifier": name,
        "DbiResourceId": f"db-{name.upper()}",
        "DBClusterIdentifier": "event-cluster",
        "Engine": "aurora-postgresql",
        "EngineVersion": "18.4",
    }


def cluster():
    return {
        "DBClusterIdentifier": "event-cluster",
        "DBClusterArn": CLUSTER_ARN,
        "DbClusterResourceId": "cluster-EVENT",
        "Engine": "aurora-postgresql",
        "EngineVersion": "18.4",
    }


def expect_resolution(session, name="event-writer"):
    rds = session.stubbers["rds"]
    rds.add_response(
        "describe_db_instances", {"DBInstances": [instance(name)]}, {"DBInstanceIdentifier": name}
    )
    rds.add_response(
        "describe_db_clusters",
        {"DBClusters": [cluster()]},
        {"DBClusterIdentifier": "event-cluster"},
    )


def expect_read_only_query(session, sql, records, columns=("pid",)):
    data = session.stubbers["rds-data"]
    target = {"resourceArn": CLUSTER_ARN, "secretArn": SECRET_ARN}
    data.add_response(
        "begin_transaction", {"transactionId": "tx-1"}, {**target, "database": "workshop"}
    )
    data.add_response(
        "execute_statement",
        {},
        {
            **target,
            "database": "workshop",
            "transactionId": "tx-1",
            "sql": "SET TRANSACTION READ ONLY",
        },
    )
    data.add_response(
        "execute_statement",
        {"columnMetadata": [{"name": name} for name in columns], "records": records},
        {
            **target,
            "database": "workshop",
            "transactionId": "tx-1",
            "sql": sql,
            "includeResultMetadata": True,
            "continueAfterTimeout": False,
        },
    )
    data.add_response(
        "commit_transaction",
        {"transactionStatus": "Transaction Committed"},
        {**target, "transactionId": "tx-1"},
    )


def call(scope, tool, **arguments):
    return handler.dispatch(scope, f"{PREFIX}{tool}", arguments)


SQL = "SELECT pid FROM pg_stat_activity"


def test_dispatch_strips_the_prefix_and_runs_the_upstream_tool(scope, session):
    expect_resolution(session)
    expect_read_only_query(session, SQL, [[{"longValue": 4127}]])

    payload = call(scope, "execute_read_only_db_query", sql=SQL, database="workshop")

    assert payload == {"result": [{"pid": 4127}]}
    session.verify()


def test_the_reader_and_cluster_names_are_in_scope(scope, session):
    expect_resolution(session, "event-reader")
    expect_read_only_query(session, SQL, [])

    payload = call(
        scope,
        "execute_read_only_db_query",
        sql=SQL,
        database="workshop",
        database_identifier="event-reader",
        region=REGION,
    )

    assert payload == {"result": []}
    session.verify()


@pytest.mark.parametrize(
    "name",
    [
        "execute_read_only_db_query",
        "AgentEatsExecutor___request_checkpoint",
        "OtherTarget___execute_read_only_db_query",
        f"{PREFIX}not_a_tool",
    ],
)
def test_a_name_outside_the_diagnostics_target_is_refused_without_aws_calls(scope, session, name):
    payload = handler.dispatch(scope, name, {"sql": SQL, "database": "workshop"})

    assert set(payload) == {"error"}
    assert "not a diagnostics tool" in payload["error"]
    session.verify()


def test_a_statement_with_a_function_from_the_event_walk_passes_the_boundary(scope, session):
    """``regexp_replace`` and ``clock_timestamp`` were refused on the 23 November event walk."""
    sql = "SELECT left(regexp_replace(query, '\\s+', ' ', 'g'), 80) AS pid FROM pg_stat_activity"
    expect_resolution(session)
    expect_read_only_query(session, sql, [[{"stringValue": "select 1"}]])

    payload = call(scope, "execute_read_only_db_query", sql=sql, database="workshop")

    assert payload == {"result": [{"pid": "select 1"}]}
    session.verify()


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT pg_terminate_backend(4127)",
        "SELECT pg_cancel_backend(pg_backend_pid())",
        "SELECT set_config('default_transaction_read_only', 'off', false)",
        "WITH gone AS (DELETE FROM orders RETURNING *) SELECT * FROM gone",
        "SELECT pg_advisory_lock(42)",
        "/* diagnostic */ VACUUM orders",
        "-- diagnostic\nANALYZE orders",
        "/* diagnostic */ SET statement_timeout = 1000",
        "/* diagnostic */ CREATE INDEX x ON orders (id)",
        # A call written as a field, a call hung on a function in FROM, EXPLAIN against its
        # parenthesis, and a batch behind a backslash: none has the text the other rules look for.
        "SELECT (42).pg_advisory_lock",
        "SELECT s.pg_advisory_lock FROM generate_series(1, 1) AS s",
        "EXPLAIN(ANALYZE) SELECT txid_current()",
        "SELECT(txid_current()) vacuum",
        "SELECT 'a\\'; SELECT 2; SELECT 'b'",
    ],
)
def test_side_effecting_sql_is_refused_before_any_aws_call(scope, session, sql):
    payload = call(scope, "execute_read_only_db_query", sql=sql, database="workshop")

    assert payload["error"].startswith("Read-only diagnostic boundary: ")
    session.verify()


@pytest.mark.parametrize(
    "sql",
    [
        "EXPLAIN ANALYZE SELECT pid FROM pg_stat_activity",
        "EXPLAIN (ANALYZE, BUFFERS) SELECT pid FROM pg_stat_activity",
        "EXPLAIN(ANALYZE) SELECT pid FROM pg_stat_activity",
    ],
)
def test_explain_analyze_is_refused_at_the_boundary_with_the_tools_reason(scope, session, sql):
    payload = call(scope, "execute_read_only_db_query", sql=sql, database="workshop")

    assert payload == {
        "error": "Read-only diagnostic boundary: EXPLAIN ANALYZE is not allowed: ANALYZE "
        "executes the statement. Only plan-only EXPLAIN is permitted."
    }
    session.verify()


@pytest.mark.parametrize(
    ("argument", "value", "message"),
    [
        ("region", "us-west-2", "restricted to the workshop region"),
        ("database_identifier", "another-cluster", "restricted to the workshop cluster"),
        ("database_identifier", "db-EVENT-WRITER", "restricted to the workshop cluster"),
    ],
)
def test_target_pinning_refuses_other_regions_and_databases(
    scope, session, argument, value, message
):
    payload = call(
        scope, "execute_read_only_db_query", sql=SQL, database="workshop", **{argument: value}
    )

    assert message in payload["error"]
    session.verify()


def test_an_argument_outside_the_tool_schema_is_refused(scope, session):
    payload = call(scope, "execute_read_only_db_query", sql=SQL, database="workshop", secret="x")

    assert "Unknown argument" in payload["error"] and "secret" in payload["error"]
    session.verify()


def test_null_optional_arguments_take_the_tool_defaults(scope, session):
    expect_resolution(session)
    expect_read_only_query(session, SQL, [])

    payload = call(scope, "execute_read_only_db_query", sql=SQL, database="workshop", region=None)

    assert payload == {"result": []}
    session.verify()


def test_a_result_above_100_kb_returns_the_leading_rows_that_fit(scope, session):
    expect_resolution(session)
    wide = [[{"stringValue": f"{index:03d}" + "x" * 997}] for index in range(120)]
    expect_read_only_query(session, SQL, wide)

    payload = call(scope, "execute_read_only_db_query", sql=SQL, database="workshop")

    assert payload["truncated"] is True
    assert payload["total_rows"] == 120
    assert payload["rows_returned"] == len(payload["result"]) < 120
    assert [row["pid"][:3] for row in payload["result"]] == [
        f"{index:03d}" for index in range(payload["rows_returned"])
    ]
    assert "Narrow the query, the columns or the time window." in payload["note"]
    assert len(json.dumps(payload).encode()) <= handler.TRUNCATED_RESULT_BYTES
    one_more = {**payload, "result": payload["result"] + [wide_row(payload["rows_returned"])]}
    assert len(json.dumps(one_more).encode()) > handler.TRUNCATED_RESULT_BYTES
    session.verify()


def wide_row(index):
    return {"pid": f"{index:03d}" + "x" * 997}


def test_a_logs_insights_result_above_100_kb_is_cut_to_the_rows_that_fit(scope):
    spec = scope.tools["execute_read_only_cwli_query"].tool_spec
    records = [[{"field": "@message", "value": "y" * 1000}] for _ in range(150)]

    class Logs:
        tool_spec = spec

        def __call__(self, **arguments):
            return records

    wide = handler.Scope(
        scope.region,
        scope.database_identifiers,
        scope.proxy_name,
        {**scope.tools, "execute_read_only_cwli_query": Logs()},
    )
    payload = call(wide, "execute_read_only_cwli_query", query_string="fields @message")

    assert payload["truncated"] is True
    assert payload["total_rows"] == 150
    assert payload["rows_returned"] == len(payload["result"]) < 150
    assert payload["result"] == records[: payload["rows_returned"]]
    assert "Narrow the query" in payload["note"]
    assert len(json.dumps(payload).encode()) <= handler.TRUNCATED_RESULT_BYTES


def test_the_truncation_note_counts_toward_the_cut_size():
    def size(rows):
        return len(json.dumps({"result": rows}).encode())

    rows = [{"p": "x" * 2000} for _ in range(10)]
    rows[-1]["p"] = "x" * (2000 - (size(rows) - (handler.TRUNCATED_RESULT_BYTES - 20)))
    assert size(rows) == handler.TRUNCATED_RESULT_BYTES - 20
    rows.extend({"p": "x" * 2000} for _ in range(60))
    assert size(rows) > handler.RESULT_LIMIT_BYTES

    payload = handler.bounded(rows, truncatable=True)

    assert payload["rows_returned"] == 9
    assert len(json.dumps(payload).encode()) <= handler.TRUNCATED_RESULT_BYTES


def runtime_view(payload):
    """The text the Runtime's observation hook counts: the Gateway's text block of the payload."""
    from workshop_backend.observation_format import tool_output

    block = {"text": json.dumps(payload, ensure_ascii=False)}
    return tool_output({"status": "success", "content": [block]})


@pytest.mark.parametrize("pad", ["x", "é", "日"])
def test_a_cut_result_is_small_in_the_runtimes_view_and_three_fit_its_total(pad):
    rows = [{"p": pad * 700} for _ in range(400)]
    payload = handler.bounded(rows, truncatable=True)

    assert payload["truncated"] is True
    seen = runtime_view(payload)
    assert len(seen) <= handler.TRUNCATED_RESULT_BYTES
    assert len(json.dumps(payload).encode()) <= handler.TRUNCATED_RESULT_BYTES
    # app.py ends an investigation at 100000 characters for one output or 250000 for all.
    assert len(seen) * 3 < 250_000
    assert len(seen) * 12 <= 250_000


def test_an_oversize_result_of_another_tool_is_still_refused():
    payload = handler.bounded([{"x": "z" * 1000}] * 120)

    assert set(payload) == {"error"}
    assert "100000-byte limit" in payload["error"]


def test_a_result_just_under_the_cap_is_returned_whole(scope, session):
    expect_resolution(session)
    rows = [[{"stringValue": "x" * 1000}] for _ in range(95)]
    expect_read_only_query(session, SQL, rows)

    payload = call(scope, "execute_read_only_db_query", sql=SQL, database="workshop")

    assert len(payload["result"]) == 95
    assert set(payload) == {"result"}
    assert len(json.dumps(payload).encode()) <= handler.RESULT_LIMIT_BYTES


def test_an_upstream_refusal_is_returned_as_an_error_payload(scope, session):
    expect_resolution(session)

    payload = call(scope, "execute_read_only_db_query", sql=SQL, database="postgres")

    assert "is not in scope" in payload["error"]
    session.verify()


@pytest.mark.parametrize(
    ("raised", "next_step"),
    [
        (
            "DatabaseErrorException: An error occurred (DatabaseErrorException) when calling the "
            "ExecuteStatement operation: ERROR: permission denied for table user_sessions; "
            "SQLState: 42501",
            "This login reads PostgreSQL statistics only",
        ),
        (
            "UnsupportedResultException: An error occurred (UnsupportedResultException) when "
            "calling the ExecuteStatement operation: The result contains the unsupported data "
            "type INTERVAL.",
            "EXTRACT(EPOCH FROM now() - xact_start)",
        ),
    ],
)
def test_a_database_error_the_agent_can_recover_from_names_its_next_step(scope, raised, next_step):
    upstream_tool = scope.tools["execute_read_only_db_query"]

    class Failing:
        tool_spec = upstream_tool.tool_spec

        def __call__(self, **arguments):
            name, _, message = raised.partition(": ")
            raise type(name, (Exception,), {})(message)

    failing = handler.Scope(
        scope.region,
        scope.database_identifiers,
        scope.proxy_name,
        {**scope.tools, "execute_read_only_db_query": Failing()},
    )
    payload = call(failing, "execute_read_only_db_query", sql=SQL, database="postgres")
    assert payload["error"].startswith(raised)
    assert next_step in payload["error"]


UNSUPPORTED = (
    "The result contains the unsupported data type INTERVAL. Cast that column to text or a number"
)


def expect_unsupported_result(session, sql):
    data = session.stubbers["rds-data"]
    target = {"resourceArn": CLUSTER_ARN, "secretArn": SECRET_ARN}
    data.add_response(
        "begin_transaction", {"transactionId": "tx-1"}, {**target, "database": "workshop"}
    )
    data.add_response(
        "execute_statement",
        {},
        {
            **target,
            "database": "workshop",
            "transactionId": "tx-1",
            "sql": "SET TRANSACTION READ ONLY",
        },
    )
    data.add_client_error(
        "execute_statement",
        service_error_code="UnsupportedResultException",
        service_message=UNSUPPORTED,
        expected_params={
            **target,
            "database": "workshop",
            "transactionId": "tx-1",
            "sql": sql,
            "includeResultMetadata": True,
            "continueAfterTimeout": False,
        },
    )
    data.add_response(
        "rollback_transaction",
        {"transactionStatus": "Rollback Complete"},
        {**target, "transactionId": "tx-1"},
    )


def wrapped(sql):
    return f"SELECT to_jsonb(q.*)::text FROM (\n{sql}\n) AS q"


def jsonb_rows(*rows):
    return [[{"stringValue": json.dumps(row)}] for row in rows]


AGE = "SELECT now() - xact_start AS age FROM pg_stat_activity"


@pytest.mark.parametrize(
    ("sql", "inner"),
    [
        (f"{AGE};  ", AGE),
        (
            "SELECT relkind FROM pg_class -- trailing comment\n;",
            "SELECT relkind FROM pg_class -- trailing comment",
        ),
        (f"{AGE}; -- active transactions", AGE),
        (
            "SELECT 'é 🍔' AS meal, now() - xact_start AS age FROM pg_stat_activity; -- x",
            "SELECT 'é 🍔' AS meal, now() - xact_start AS age FROM pg_stat_activity",
        ),
        (f"WITH a AS ({AGE}) SELECT age FROM a", f"WITH a AS ({AGE}) SELECT age FROM a"),
    ],
)
def test_an_unsupported_type_is_retried_once_with_every_row_read_as_text(
    scope, session, sql, inner
):
    expect_resolution(session)
    expect_unsupported_result(session, sql)
    expect_read_only_query(
        session,
        wrapped(inner),
        jsonb_rows({"age": "00:00:07.5", "kind": "r", "n": 3}, {"age": None, "kind": "c", "n": 4}),
        columns=("to_jsonb",),
    )

    payload = call(scope, "execute_read_only_db_query", sql=sql, database="workshop")

    assert payload["result"] == [
        {"age": "00:00:07.5", "kind": "r", "n": 3},
        {"age": None, "kind": "c", "n": 4},
    ]
    assert "came back as text" in payload["note"]
    assert "error" not in payload
    session.verify()


@pytest.mark.parametrize("sql", ["EXPLAIN SELECT now() - xact_start FROM pg_stat_activity"])
def test_a_statement_that_is_not_a_single_select_is_not_retried(scope, session, sql):
    expect_resolution(session)
    expect_unsupported_result(session, sql)

    payload = call(scope, "execute_read_only_db_query", sql=sql, database="workshop")

    assert payload["error"].startswith("UnsupportedResultException:")
    assert "Cast that column to text" in payload["error"]
    session.verify()


@pytest.mark.parametrize(
    ("sql", "inner"),
    [
        (f"{AGE}; /* active transactions */", AGE),
        (f"{AGE} /* why */ ;\n-- done\n", f"{AGE} /* why */"),
        (f"-- lead\n{AGE};", f"-- lead\n{AGE}"),
    ],
)
def test_text_wrapping_keeps_only_the_statement_and_its_own_comments(sql, inner):
    """A comment after the semicolon is left out; the guard refuses some of these anyway."""
    assert handler.text_wrapped(sql) == wrapped(inner)


def test_text_wrapping_cuts_the_statement_by_characters_not_bytes():
    """libpg_query counts offsets in bytes, so a byte offset would cut a statement holding
    multi-byte text short or run it past its end."""
    inner = "SELECT 'é日本😀' AS name, 'ü' AS other"
    assert handler.text_wrapped(f"{inner}; -- 😀 é\n") == wrapped(inner)
    assert handler.text_wrapped(f"/* é */ {inner} ;") == wrapped(f"/* é */ {inner}")
    assert handler.text_wrapped(f"{inner}; SELECT 'é'") is None


@pytest.mark.parametrize("sql", ["SHOW ALL", "SELECT 1; SELECT 2", "SELEC 1"])
def test_text_wrapping_refuses_anything_but_one_select(sql):
    assert handler.text_wrapped(sql) is None


def test_a_wrapped_query_the_guard_refuses_is_never_run(scope, session, monkeypatch):
    sql = "SELECT now() - xact_start FROM pg_stat_activity"
    refused = "SELECT pg_terminate_backend(pid) FROM pg_stat_activity"
    expect_resolution(session)
    expect_unsupported_result(session, sql)
    # If the refused statement were run, this answer would be returned and consumed.
    expect_read_only_query(session, refused, jsonb_rows({"x": 1}), columns=("to_jsonb",))
    monkeypatch.setattr(handler, "text_wrapped", lambda text: refused)

    payload = call(scope, "execute_read_only_db_query", sql=sql, database="workshop")

    assert "Cast that column to text" in payload["error"]
    with pytest.raises(AssertionError):
        session.verify()


def test_the_text_retry_happens_at_most_once(scope, session):
    sql = "SELECT now() - xact_start AS age FROM pg_stat_activity"
    expect_resolution(session)
    expect_unsupported_result(session, sql)
    expect_unsupported_result(session, wrapped(sql))
    # A third attempt would find this answer and succeed; the one allowed retry must not.
    expect_read_only_query(session, wrapped(sql), jsonb_rows({"age": "1"}), columns=("to_jsonb",))

    payload = call(scope, "execute_read_only_db_query", sql=sql, database="workshop")

    assert payload["error"].startswith("UnsupportedResultException:")
    assert "Cast that column to text" in payload["error"]
    with pytest.raises(AssertionError):
        session.verify()


def test_a_retried_result_above_the_cap_is_cut_with_both_notes(scope, session):
    sql = "SELECT now() - xact_start AS age FROM pg_stat_activity"
    expect_resolution(session)
    expect_unsupported_result(session, sql)
    expect_read_only_query(
        session,
        wrapped(sql),
        jsonb_rows(*({"age": "1", "pad": "p" * 990} for _ in range(150))),
        columns=("to_jsonb",),
    )

    payload = call(scope, "execute_read_only_db_query", sql=sql, database="workshop")

    assert payload["truncated"] is True
    assert payload["total_rows"] == 150
    assert "came back as text" in payload["note"]
    assert len(json.dumps(payload).encode()) <= handler.TRUNCATED_RESULT_BYTES
    session.verify()


def test_an_error_without_a_known_next_step_is_returned_unchanged():
    assert handler.hinted("ValueError: secret-arn is required") == (
        "ValueError: secret-arn is required"
    )


def test_describe_target_returns_the_upstream_resolved_target_fields(scope, session):
    expect_resolution(session)

    payload = call(scope, "describe_target")

    assert payload == {
        "result": {
            "region": REGION,
            "account_id": "123456789012",
            "instance_resource_id": "db-EVENT-WRITER",
            "instance_name": "event-writer",
            "engine": "aurora-postgresql",
            "engine_version": "18.4",
            "cluster_resource_id": "cluster-EVENT",
            "cluster_name": "event-cluster",
            "cluster_arn": CLUSTER_ARN,
            "secret_arn": SECRET_ARN,
            "logical_databases": ["workshop"],
        }
    }
    session.verify()


def expect_proxy(session, name="event-proxy"):
    rds = session.stubbers["rds"]
    rds.add_response(
        "describe_db_proxies",
        {
            "DBProxies": [
                {
                    "DBProxyName": name,
                    "Status": "available",
                    "EngineFamily": "POSTGRESQL",
                    "RequireTLS": True,
                    "IdleClientTimeout": 1800,
                    "DebugLogging": False,
                    "Endpoint": "event-proxy.proxy-example.us-east-1.rds.amazonaws.com",
                    "VpcId": "vpc-0123",
                }
            ]
        },
        {"DBProxyName": name},
    )
    rds.add_response(
        "describe_db_proxy_target_groups",
        {
            "TargetGroups": [
                {
                    "TargetGroupName": "default",
                    "IsDefault": True,
                    "Status": "available",
                    "ConnectionPoolConfig": {
                        "MaxConnectionsPercent": 60,
                        "MaxIdleConnectionsPercent": 30,
                        "ConnectionBorrowTimeout": 5,
                        "SessionPinningFilters": [],
                        "InitQuery": "SET statement_timeout = '5s'",
                    },
                }
            ]
        },
        {"DBProxyName": name},
    )
    rds.add_response(
        "describe_db_proxy_targets",
        {
            "Targets": [
                {
                    "Type": "TRACKED_CLUSTER",
                    "RdsResourceId": "event-cluster",
                    "Endpoint": "event-cluster.cluster-example.us-east-1.rds.amazonaws.com",
                    "Role": "READ_WRITE",
                    "TargetHealth": {"State": "AVAILABLE"},
                }
            ]
        },
        {"DBProxyName": name},
    )


def test_describe_db_proxy_reads_only_the_event_proxy_and_omits_endpoints(scope, session):
    expect_proxy(session)

    payload = call(scope, "describe_db_proxy")

    result = payload["result"]
    assert result["proxy"] == {
        "name": "event-proxy",
        "status": "available",
        "engine_family": "POSTGRESQL",
        "require_tls": True,
        "idle_client_timeout": 1800,
        "debug_logging": False,
    }
    assert result["target_groups"][0]["connection_pool"]["InitQuery"] == (
        "SET statement_timeout = '5s'"
    )
    assert result["targets"] == [
        {
            "type": "TRACKED_CLUSTER",
            "rds_resource_id": "event-cluster",
            "role": "READ_WRITE",
            "health": {"State": "AVAILABLE"},
        }
    ]
    assert "rds.amazonaws.com" not in json.dumps(payload)
    session.verify()


def test_describe_db_proxy_accepts_the_event_proxy_by_name(scope, session):
    expect_proxy(session)

    payload = call(scope, "describe_db_proxy", proxy_name="event-proxy", region=REGION)

    assert payload["result"]["proxy"]["name"] == "event-proxy"
    session.verify()


@pytest.mark.parametrize("tool", ["describe_db_proxy", "extract_proxy_metric"])
def test_proxy_tools_refuse_another_proxy_without_aws_calls(scope, session, tool):
    arguments = {"proxy_name": "other-proxy"}
    if tool == "extract_proxy_metric":
        arguments["metric_name"] = "DatabaseConnections"

    payload = call(scope, tool, **arguments)

    # The dispatch guard refuses before the tool runs; the tool's own refusal would read
    # "ValueError: ...".
    assert payload["error"].startswith("This target is restricted to the workshop proxy")
    session.verify()


@pytest.mark.parametrize("tool", ["describe_db_proxy", "extract_proxy_metric"])
def test_the_proxy_tools_pin_the_proxy_and_region_themselves(scope, session, tool):
    arguments = {"metric_name": "DatabaseConnections"} if tool == "extract_proxy_metric" else {}

    with pytest.raises(ValueError, match="restricted to the workshop proxy"):
        scope.tools[tool](proxy_name="other-proxy", **arguments)
    with pytest.raises(ValueError, match="restricted to the workshop region"):
        scope.tools[tool](region="us-west-2", **arguments)
    session.verify()


def test_proxy_tools_refuse_when_the_event_has_no_proxy(event_env, monkeypatch):
    monkeypatch.delenv("AGENTEATS_PROXY_NAME")
    session = StubbedSession()
    scope = handler.build_scope(session)

    payload = call(scope, "describe_db_proxy")

    assert "No RDS Proxy is configured" in payload["error"]
    session.verify()


WRITER = [
    {"Name": "ProxyName", "Value": "event-proxy"},
    {"Name": "TargetGroup", "Value": "default"},
    {"Name": "TargetRole", "Value": "READWRITE"},
]
WINDOW = {
    "StartTime": proxy_tools.upstream._parse_time("2026-11-08T22:45:00Z", field_name="start_time"),
    "EndTime": proxy_tools.upstream._parse_time("2026-11-08T23:05:00Z", field_name="end_time"),
}


def metric_query(query_id, metric, dimensions, stat, period=60):
    return {
        "Id": query_id,
        "MetricStat": {
            "Metric": {"Namespace": "AWS/RDS", "MetricName": metric, "Dimensions": dimensions},
            "Period": period,
            "Stat": stat,
        },
        "ReturnData": True,
    }


def minute(text):
    return proxy_tools.upstream._parse_time(f"2026-11-08T{text}:00Z", field_name="t")


def metric_result(query_id, label, points):
    """A GetMetricData result for ``points`` (minute, value), newest first as CloudWatch sends."""
    newest_first = sorted(points, reverse=True)
    return {
        "Id": query_id,
        "Label": label,
        "StatusCode": "Complete",
        "Timestamps": [minute(stamp) for stamp, _ in newest_first],
        "Values": [value for _, value in newest_first],
    }


def test_extract_proxy_metric_pins_the_namespace_proxy_and_writer_target(scope, session):
    name = "DatabaseConnectionsCurrentlySessionPinned"
    session.stubbers["cloudwatch"].add_response(
        "get_metric_data",
        {"MetricDataResults": [metric_result("m1", name, [])]},
        {"MetricDataQueries": [metric_query("m1", name, WRITER, "Maximum")], **WINDOW},
    )

    payload = call(
        scope,
        "extract_proxy_metric",
        metric_name=name,
        stat="Maximum",
        start_time="2026-11-08T22:45:00Z",
        end_time="2026-11-08T23:05:00Z",
    )

    assert payload == {
        "result": [{"id": "m1", "label": name, "status": "Complete", "datapoints": []}]
    }
    session.verify()


def test_a_proxy_count_is_the_writer_targets_sum_over_settled_minutes(scope, session, monkeypatch):
    """The 8 November 2026 event: two nodes held 197 pinned sessions each, 394 in all, which
    Average (the tool's earlier default) read as 197. A minute among the newest four with one of
    its two samples is still arriving and left out; an older one is final as delivered."""
    name = "DatabaseConnectionsCurrentlySessionPinned"
    monkeypatch.setattr(
        proxy_tools, "_now", lambda: minute("23:04") + (minute("23:01") - minute("23:00")) / 2
    )
    values = [
        ("22:50", 197.0),
        ("23:00", 394.0),
        ("23:01", 394.0),
        ("23:02", 394.0),
        ("23:03", 394.0),
        ("23:04", 197.0),
    ]
    counts = [
        ("22:50", 1.0),
        ("23:00", 2.0),
        ("23:01", 2.0),
        ("23:02", 2.0),
        ("23:03", 2.0),
        ("23:04", 1.0),
    ]
    session.stubbers["cloudwatch"].add_response(
        "get_metric_data",
        {
            "MetricDataResults": [
                metric_result("m1", name, values),
                metric_result("c1", name, counts),
            ]
        },
        {
            "MetricDataQueries": [
                metric_query("m1", name, WRITER, "Sum"),
                metric_query("c1", name, WRITER, "SampleCount"),
            ],
            **WINDOW,
        },
    )

    payload = call(
        scope,
        "extract_proxy_metric",
        metric_name=name,
        start_time="2026-11-08T22:45:00Z",
        end_time="2026-11-08T23:05:00Z",
    )

    (series,) = payload["result"]
    assert [(point["timestamp"], point["value"]) for point in series["datapoints"]] == [
        ("2026-11-08T22:50:00+00:00", 197.0),
        ("2026-11-08T23:00:00+00:00", 394.0),
        ("2026-11-08T23:01:00+00:00", 394.0),
        ("2026-11-08T23:02:00+00:00", 394.0),
        ("2026-11-08T23:03:00+00:00", 394.0),
    ]
    session.verify()


def test_a_proxy_latency_is_averaged_over_the_proxy_alone(scope, session):
    name = "DatabaseConnectionsBorrowLatency"
    proxy = [{"Name": "ProxyName", "Value": "event-proxy"}]
    session.stubbers["cloudwatch"].add_response(
        "get_metric_data",
        {"MetricDataResults": [metric_result("m1", name, [("23:00", 293.5)])]},
        {"MetricDataQueries": [metric_query("m1", name, proxy, "Average", 300)], **WINDOW},
    )

    payload = call(
        scope,
        "extract_proxy_metric",
        metric_name=name,
        period=300,
        start_time="2026-11-08T22:45:00Z",
        end_time="2026-11-08T23:05:00Z",
    )

    assert payload["result"][0]["datapoints"] == [
        {"timestamp": "2026-11-08T23:00:00+00:00", "value": 293.5}
    ]
    session.verify()


@pytest.mark.parametrize("name", ["DatabaseConnections", "MaxDatabaseConnectionsAllowed"])
def test_a_current_proxy_count_is_read_per_minute_only(scope, session, name):
    payload = call(scope, "extract_proxy_metric", metric_name=name, period=300)

    assert "only period is 60 seconds" in payload["error"]
    session.verify()


def test_proxy_tiles_and_agent_read_one_series():
    """The Incident Lab's Proxy tiles and the agent's tool ask CloudWatch for the same series
    and leave out the same still-arriving minutes, so the two screens show one number."""
    from workshop_backend import workspace_signals as signals

    tiles = [tile for tile in signals.TILES["midweek"] if tile.dimension == "proxy"]
    assert [tile.metric for tile in tiles] == [
        "DatabaseConnectionsCurrentlySessionPinned",
        "DatabaseConnections",
    ]
    queries, by_id = signals.metric_queries(tiles, {"proxy": "event-proxy"})
    tile_stats = {by_id[q["Id"]].metric: q["MetricStat"] for q in queries if q["Id"] in by_id}
    for tile in tiles:
        statistic = proxy_tools.PROXY_METRICS[tile.metric].statistic
        agent = proxy_tools._metric_query("m1", tile.metric, "event-proxy", statistic, 60)
        assert tile_stats[tile.metric] == agent["MetricStat"]

    now = minute("23:14") + (minute("23:01") - minute("23:00")) / 2
    stamps = [minute(f"23:{index:02d}") for index in range(signals.POINTS)]
    counts = [2.0] * 10 + [1.0, 1.0, 2.0, 1.0, 1.0]
    values = [394.0 if count == 2.0 else 197.0 for count in counts]
    tile_kept = signals.drop_partial_minutes(values, counts)
    agent_kept = proxy_tools.settled(
        {"Timestamps": stamps, "Values": values},
        {"Timestamps": stamps, "Values": counts},
        now,
    )
    assert agent_kept["Values"] == [value for value in tile_kept if value is not None]
    assert agent_kept["Timestamps"] == [
        stamp for stamp, value in zip(stamps, tile_kept, strict=True) if value is not None
    ]


def test_the_midweek_metric_readers_ask_for_the_agents_series():
    """``observe-midweek-proxy.py``, psql's ``:pins`` and the CloudWatch console link ask for the
    series Live signals and the agent read, so a participant compares one number."""
    from workshop_backend import workspace_signals as signals

    spec = importlib.util.spec_from_file_location(
        "observe_midweek_proxy", ROOT / "scripts/observe-midweek-proxy.py"
    )
    reader = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(reader)
    assert reader.WRITER_TARGET == proxy_tools.WRITER_TARGET
    assert reader.PERIOD == 60
    assert (reader.DEFAULT_MINUTES, reader.ARRIVING_MINUTES) == (
        signals.POINTS,
        signals.ARRIVING_MINUTES,
    )
    for metric in reader.METRICS:
        assert metric.statistic == proxy_tools.PROXY_METRICS[metric.name].statistic, metric.name
        assert reader.dimensions(metric, "event-proxy") == proxy_tools.proxy_dimensions(
            metric.name, "event-proxy"
        ), metric.name

    # The command :pins prints: its ELSE branch's literals joined as psql would, the variables
    # filled in. The window starts on the minute, POINTS - 1 minutes before the current one.
    psqlrc = (ROOT / "labs/01-midweek-munch/psqlrc").read_text().splitlines()
    pins = next(line for line in psqlrc if line.startswith("\\set pins '"))
    query = pins[len("\\set pins '") : -1].replace("''", "'")
    branch = query.split(" ELSE ", 1)[1].split(" END ", 1)[0]
    filled = {":'proxy_name'": "event-proxy", ":'aws_region'": "us-east-1"}
    command = "".join(filled.get(token, token[1:-1]) for token in branch.split(" || "))
    name = "DatabaseConnectionsCurrentlySessionPinned"
    dimensions = " ".join(
        f"Name={item['Name']},Value={item['Value']}"
        for item in proxy_tools.proxy_dimensions(name, "event-proxy")
    )
    assert command == (
        f"aws cloudwatch get-metric-statistics --namespace AWS/RDS --metric-name {name} "
        f"--dimensions {dimensions} --statistics {proxy_tools.PROXY_METRICS[name].statistic} "
        f"--period 60 --region us-east-1 "
        f"--start-time $(date -u -d -{signals.POINTS - 1}min +%FT%H:%M:00Z) "
        "--end-time $(date -u +%FT%TZ)"
    )

    # The console chart graphs both Proxy series of its pin ratio for the same target.
    links = (ROOT / "agenteats-app/src/lib/workshop/console-links.ts").read_text()
    block = links.split("const PROXY_WRITER_TARGET = [", 1)[1].split("] as const;", 1)[0]
    pairs = re.findall(r'\["(\w+)", "(\w+)"\]', block)
    assert pairs == [(item["Name"], item["Value"]) for item in proxy_tools.WRITER_TARGET]
    for series in ("DatabaseConnectionsCurrentlySessionPinned", "DatabaseConnections"):
        assert proxy_tools.PROXY_METRICS[series].writer_target, series
        assert f'rds("{series}", proxy,' in links, series


def test_extract_proxy_metric_refuses_a_metric_outside_the_allowlist(scope, session):
    payload = call(scope, "extract_proxy_metric", metric_name="CPUUtilization")

    assert "not an allowlisted RDS Proxy metric" in payload["error"]
    session.verify()


def test_the_proxy_metric_allowlist_is_the_contract():
    assert set(proxy_tools.PROXY_METRICS) == set(
        {
            "DatabaseConnectionsCurrentlySessionPinned",
            "DatabaseConnections",
            "DatabaseConnectionsCurrentlyBorrowed",
            "DatabaseConnectionsCurrentlyInTransaction",
            "DatabaseConnectionRequests",
            "DatabaseConnectionsBorrowLatency",
            "ClientConnections",
            "ClientConnectionsReceived",
            "MaxDatabaseConnectionsAllowed",
            "QueryDatabaseResponseLatency",
            "AvailabilityPercentage",
        }
    )


def gateway_context(name):
    return SimpleNamespace(
        client_context=SimpleNamespace(custom={"bedrockAgentCoreToolName": name})
    )


def test_lambda_handler_reads_the_tool_name_from_the_gateway_context(scope, session, monkeypatch):
    monkeypatch.setattr(handler, "scope", lambda: scope)
    expect_resolution(session)
    expect_read_only_query(session, SQL, [])

    payload = handler.lambda_handler(
        {"sql": SQL, "database": "workshop"},
        gateway_context(f"{PREFIX}execute_read_only_db_query"),
    )

    assert payload == {"result": []}
    session.verify()


def test_lambda_handler_turns_any_failure_into_an_error_payload(monkeypatch):
    def unavailable():
        raise ValueError("secret-arn is required")

    monkeypatch.setattr(handler, "scope", unavailable)

    payload = handler.lambda_handler({}, gateway_context(f"{PREFIX}describe_target"))

    assert payload == {"error": "ValueError: secret-arn is required"}


def test_lambda_handler_refuses_a_context_without_a_tool_name(scope, monkeypatch):
    monkeypatch.setattr(handler, "scope", lambda: scope)

    payload = handler.lambda_handler({}, SimpleNamespace(client_context=None))

    assert payload["error"].startswith("AttributeError")


def test_the_catalog_lists_every_tool_by_its_unprefixed_name():
    names = [definition["name"] for definition in handler.tool_catalog()]

    assert names == sorted(UPSTREAM_TOOLS + FIRST_PARTY_TOOLS)


def test_the_catalog_is_built_without_looking_for_credentials(monkeypatch):
    def refuse(*_args, **_kwargs):
        raise AssertionError("building the catalog looked for AWS credentials")

    monkeypatch.setattr(botocore.session.Session, "get_credentials", refuse)

    names = [definition["name"] for definition in handler.tool_catalog()]

    assert names == sorted(UPSTREAM_TOOLS + FIRST_PARTY_TOOLS)


def test_the_catalog_is_a_valid_gateway_lambda_target_schema():
    shape = boto3.client(
        "bedrock-agentcore-control",
        region_name=REGION,
        aws_access_key_id="testing",
        aws_secret_access_key="testing",
    ).meta.service_model.shape_for("McpLambdaTargetConfiguration")
    configuration = {
        "lambdaArn": "arn:aws:lambda:us-east-1:123456789012:function:diagnostics",
        "toolSchema": {"inlinePayload": handler.tool_catalog()},
    }

    report = ParamValidator().validate(configuration, shape)

    assert not report.has_errors(), report.generate_report()


def test_the_catalog_keeps_the_upstream_names_descriptions_and_required_fields():
    upstream = {
        tool.tool_name: tool.tool_spec
        for tool in handler.upstream.build_tools(
            handler.upstream.TargetResolver(
                None,
                default_region=REGION,
                secret_arn="",
                default_database_id=None,
                logical_databases=(),
                account_id=None,
            )
        )
    }
    catalog = {definition["name"]: definition for definition in handler.tool_catalog()}
    for name, spec in upstream.items():
        schema = spec["inputSchema"]["json"]
        definition = catalog[name]
        assert definition["description"] == spec["description"]
        assert set(definition["inputSchema"]["properties"]) == set(schema["properties"])
        assert definition["inputSchema"].get("required", []) == schema.get("required", [])
        for prop in definition["inputSchema"]["properties"].values():
            assert "default" not in prop


def test_the_catalog_refuses_a_schema_the_gateway_cannot_express():
    with pytest.raises(ValueError, match="anyOf"):
        handler.gateway_schema(
            {"type": "object", "properties": {"x": {"anyOf": [{"type": "string"}]}}},
            "tool",
        )


def test_the_policy_source_names_every_catalog_tool_and_pins_only_optional_fields():
    catalog = {definition["name"]: definition for definition in handler.tool_catalog()}

    assert handler.TARGET_NAME == policies.TARGET_NAME
    assert set(policies.TOOL_PINS) == set(catalog)
    for name, pins in policies.TOOL_PINS.items():
        schema = catalog[name]["inputSchema"]
        assert set(pins) <= set(schema.get("properties", {})), name
        assert not set(pins) & set(schema.get("required", [])), name
        assert set(pins) == set(schema.get("properties", {})) & set(handler.PINNED_ARGUMENTS)


@pytest.mark.parametrize(
    ("variable", "value", "message"),
    [
        ("APG_DATABASES", None, "APG_DATABASES"),
        ("APG_DATABASES", " , ", "APG_DATABASES"),
        ("APG_DB_INSTANCE_ID", None, "APG_DB_INSTANCE_ID"),
        ("AGENTEATS_DATABASE_IDENTIFIERS", None, "AGENTEATS_DATABASE_IDENTIFIERS"),
        ("AGENTEATS_DATABASE_IDENTIFIERS", " ,, ", "AGENTEATS_DATABASE_IDENTIFIERS"),
        ("AGENTEATS_DATABASE_IDENTIFIERS", 'event-writer,x" || true', "identifier"),
        ("AGENTEATS_DATABASE_IDENTIFIERS", "event-writer,db-EVENT/1", "identifier"),
    ],
)
def test_the_scope_fails_closed_without_its_pins(event_env, monkeypatch, variable, value, message):
    if value is None:
        monkeypatch.delenv(variable)
    else:
        monkeypatch.setenv(variable, value)

    with pytest.raises(ValueError, match=message):
        handler.build_scope(StubbedSession())


@pytest.mark.parametrize(
    ("argument", "value"),
    [("region", ""), ("database_identifier", ""), ("proxy_name", "")],
)
def test_an_empty_pinned_argument_is_refused_like_cedar_refuses_it(scope, session, argument, value):
    tool = "describe_db_proxy" if argument == "proxy_name" else "execute_read_only_db_query"
    arguments = {} if tool == "describe_db_proxy" else {"sql": SQL, "database": "workshop"}

    payload = call(scope, tool, **{**arguments, argument: value})

    assert payload["error"].startswith("This target is restricted to the workshop")
    session.verify()


def test_the_lambda_and_cedar_admit_exactly_the_same_identifiers(event_env, monkeypatch):
    """One identifier list, two consumers: the Lambda's variable and the Cedar statements."""
    configured = ",".join(policies.EXAMPLE.database_identifiers)
    monkeypatch.setenv("AGENTEATS_DATABASE_IDENTIFIERS", configured)
    scope = handler.build_scope(StubbedSession())
    statements = policies.render_statements(
        policies.EXAMPLE.gateway_arn,
        policies.EXAMPLE.agent_role_arn,
        region=REGION,
        database_identifiers=tuple(configured.split(",")),
        proxy_name="event-proxy",
    )
    assert scope.database_identifiers == frozenset(policies.EXAMPLE.database_identifiers)
    candidates = [
        *policies.EXAMPLE.database_identifiers,
        "",
        "db-EVENTWRITER",
        "cluster-EVENT",
        "another-cluster",
        policies.EXAMPLE.database_identifiers[0].upper(),
    ]
    for candidate in candidates:
        arguments = {"database_identifier": candidate}
        lambda_admits = handler.refusal(scope, "list_databases", arguments) is None
        cedar = cedarpy.is_authorized(
            {
                "principal": f'AgentCore::IamEntity::"{policies.EXAMPLE.agent_role_arn}"',
                "action": 'AgentCore::Action::"AgentEatsDiagnostics___list_databases"',
                "resource": f'AgentCore::Gateway::"{policies.EXAMPLE.gateway_arn}"',
                "context": {"input": arguments},
            },
            statements["list_databases"],
            json.dumps(
                [
                    {
                        "uid": {
                            "type": "AgentCore::IamEntity",
                            "id": policies.EXAMPLE.agent_role_arn,
                        },
                        "attrs": {"id": policies.EXAMPLE.agent_role_arn},
                        "parents": [],
                    }
                ]
            ),
        )
        assert lambda_admits == cedar.allowed, candidate


def test_the_lambda_validates_identifiers_with_the_policy_pattern():
    assert handler.IDENTIFIER.pattern == policies.RDS_NAME.pattern


def test_the_catalog_declares_the_identifier_dimensions_the_upstream_tool_scopes_by():
    """A Gateway that drops undeclared keys must not silently fall back to the writer."""
    catalog = {definition["name"]: definition for definition in handler.tool_catalog()}
    dimensions = catalog["extract_cw_metric"]["inputSchema"]["properties"]["dimensions"]

    assert dimensions["type"] == "object"
    assert set(dimensions["properties"]) == {"DBInstanceIdentifier", "DBClusterIdentifier"}
    assert {node["type"] for node in dimensions["properties"].values()} == {"string"}
    assert "required" not in dimensions
