"""The agent feed's route: the participant's running comparison, its arm and its live calls.

The spans come from a fake Logs Insights client injected where the route builds its sources
(``spans_client``); no test reaches AWS, and the route's sources have no database connection.
"""

from __future__ import annotations

import hashlib
import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_workspace_files import CLIENT, build, get
from workshop_backend import workspace_mechanism as mechanism

FIXTURE = Path(__file__).with_name("tool-result-lines.json")
OWNER = "client:" + hashlib.sha256(CLIENT.encode()).hexdigest()
JOB = "5f3c2a1b-0000-4000-8000-00000000000a"
SESSION = "0f8a3c1e-0000-4000-8000-000000000001"
OTHER_SESSION = "0f8a3c1e-0000-4000-8000-000000000003"
STARTED = datetime.now(UTC) - timedelta(minutes=2)


def span(
    tool,
    ended,
    *,
    result=None,
    span_id=None,
    parent=None,
    code=None,
    arguments=None,
    session=SESSION,
):
    nanos = int(ended.timestamp() * 1e9)
    attributes = {
        "session.id": session,
        "gen_ai.operation.name": "execute_tool",
        "gen_ai.tool.name": tool,
        "gen_ai.tool.call.arguments": json.dumps(arguments or {}),
    }
    if result is not None:
        attributes["gen_ai.tool.call.result"] = result
    record = {
        "traceId": "a" * 32,
        "name": f"execute_tool {tool}",
        "endTimeUnixNano": str(nanos),
        "attributes": attributes,
    }
    if span_id:
        record["spanId"] = span_id
    if parent:
        record["parentSpanId"] = parent
    if code:
        record["status"] = {"code": code}
    return record


def row(record, received):
    stamp = received.strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
    return [
        {"field": "@timestamp", "value": stamp},
        {"field": "@ingestionTime", "value": stamp},
        {"field": "@message", "value": json.dumps(record)},
    ]


class FakeLogs:
    def __init__(self, results=(), error=None, by_session=None):
        self.results, self.error = list(results), error
        #: Results per Runtime session, for a feed that reads both arms of a pair.
        self.by_session = by_session
        self.queries = []

    def start_query(self, **kwargs):
        if self.error:
            raise self.error
        self.queries.append(kwargs)
        return {"queryId": f"q-{len(self.queries)}"}

    def get_query_results(self, queryId):
        if self.by_session is not None:
            query = self.queries[int(queryId.split("-")[1]) - 1]["queryString"]
            found = [rows for session, rows in self.by_session.items() if session in query]
            return {"status": "Complete", "results": found[0] if found else []}
        return {"status": "Complete", "results": self.results}

    def stop_query(self, queryId):
        return {"success": True}


class AccessDenied(Exception):
    response = {"Error": {"Code": "AccessDeniedException", "Message": "not allowed"}}


def investigating(arm="skill", pair=1, session=SESSION):
    return {
        "id": f"pair-{pair}-{arm}",
        "pair": pair,
        "arm": arm,
        "status": "ERROR",
        "session_id": session,
        "answer": "",
        "invocation": {"session_id": session, "started_at": STARTED.isoformat()},
    }


def answered(arm="baseline"):
    return {
        "id": f"pair-1-{arm}",
        "pair": 1,
        "arm": arm,
        "status": "COMPLETED",
        "session_id": "0f8a3c1e-0000-4000-8000-000000000002",
        "answer": "An answer the feed never sends.",
        "invocation": {
            "session_id": "0f8a3c1e-0000-4000-8000-000000000002",
            "started_at": STARTED.isoformat(),
            "observations": [{"tool": "describe_db_proxy", "output": "secret rows"}],
        },
    }


def job(rows, *, owner=OWNER, status="RUNNING", scenario="midweek", job_id=JOB):
    return {
        "id": job_id,
        "owner": owner,
        "status": status,
        "phase": "Pair 1: the agent is investigating with your skill.",
        "report": {
            "scenario": scenario,
            "live": {"started_at": STARTED.isoformat()},
            "rows": rows,
        },
    }


@pytest.fixture
def client(monkeypatch, tmp_path):
    app = build(monkeypatch, tmp_path)
    mechanism.feed_cache.cache_clear()
    with TestClient(app) as opened:
        app.state.live_comparisons.participant = tmp_path / "participant"
        yield opened
    mechanism.feed_cache.cache_clear()


def serve(client, monkeypatch, jobs, logs):
    client.app.state.live_comparisons.jobs = {item["id"]: item for item in jobs}
    monkeypatch.setattr(mechanism, "spans_client", lambda: logs)


@pytest.mark.parametrize(
    "overrides", [{"api_key": None}, {"access": "invalid"}, {"client_id": "local:anonymous"}]
)
def test_the_feed_needs_the_verified_participant(client, overrides):
    assert get(client, "agent-calls", "midweek", **overrides).status_code in {401, 403}


def test_an_unknown_lab_is_not_found(client):
    assert get(client, "agent-calls", "saturday").status_code == 404


def test_without_a_running_comparison_nothing_is_investigating(client, monkeypatch):
    logs = FakeLogs()
    serve(client, monkeypatch, [job([answered()], status="COMPLETE")], logs)
    view = get(client, "agent-calls", "midweek").json()
    assert view["schema_version"] == "agent-calls-v2"
    assert (view["lab"], view["comparison_id"], view["investigating"]) == ("midweek", None, [])
    assert logs.queries == []


def test_the_investigating_arm_comes_with_its_live_calls_newest_first(client, monkeypatch):
    ended = STARTED + timedelta(seconds=90)
    logs = FakeLogs(
        [
            row(
                span(
                    "execute_read_only_db_query",
                    ended,
                    arguments={"sql": "SELECT pid, state FROM pg_stat_activity"},
                    result=json.dumps({"result": [{"pid": 1, "state": "active"}]}),
                    span_id="1" * 16,
                ),
                ended + timedelta(seconds=2.5),
            ),
            row(
                span(
                    "AgentEatsDiagnostics___describe_db_proxy",
                    ended - timedelta(seconds=10),
                    result=json.dumps({"error": "The proxy is outside this event's scope."}),
                    span_id="2" * 16,
                ),
                ended - timedelta(seconds=8),
            ),
        ]
    )
    serve(client, monkeypatch, [job([answered(), investigating()])], logs)
    view = get(client, "agent-calls", "midweek").json()
    assert view["comparison_id"] == JOB
    (query,) = logs.queries
    assert query["logGroupName"] == "aws/spans" and SESSION in query["queryString"]
    assert "limit 400" in query["queryString"] and query["limit"] == 400
    arm = view["investigating"][0]
    assert (arm["row"], arm["arm"], arm["pair"], arm["unavailable"]) == (
        "pair-1-skill",
        "skill",
        1,
        None,
    )
    first, second = arm["calls"]
    assert first == {
        "tool": "execute_read_only_db_query",
        "arguments": "SELECT pid, state FROM pg_stat_activity",
        "result": "1 row: pid, state",
        "status": "success",
        "ended_at": ended.isoformat(),
        "elapsed_s": 90.0,
        "lag_s": 2.5,
    }
    assert (second["tool"], second["status"], second["result"]) == (
        "describe_db_proxy",
        "error",
        "The proxy is outside this event's scope.",
    )
    assert "answer" not in json.dumps(view)
    assert "secret rows" not in json.dumps(view)


class LimitedLogs(FakeLogs):
    """Answers as Logs Insights does: only the newest ``limit`` spans of the query."""

    def get_query_results(self, queryId):
        return {"status": "Complete", "results": self.results[: self.queries[-1]["limit"]]}


def nested_calls(count):
    """``count`` calls, newest first, each three tool spans: Strands' span and two inside it."""
    rows = []
    for index in reversed(range(count)):
        ended = STARTED + timedelta(seconds=index + 1)
        outer, inner = f"{index:08x}{1:08x}", f"{index:08x}{2:08x}"
        sql = {"sql": f"SELECT {index}"}
        for record in (
            span("execute_read_only_db_query", ended, span_id=outer, arguments=sql),
            span("execute_read_only_db_query", ended, span_id=inner, parent=outer, arguments=sql),
            span(
                "execute_read_only_db_query",
                ended,
                span_id=f"{index:08x}{3:08x}",
                parent=inner,
                arguments=sql,
            ),
        ):
            rows.append(row(record, ended))
    return rows


def test_the_feed_counts_every_call_not_the_newest_hundred_spans(client, monkeypatch):
    for count in (40, 42):
        mechanism.feed_cache.cache_clear()
        logs = LimitedLogs(nested_calls(count))
        serve(client, monkeypatch, [job([investigating()])], logs)
        calls = get(client, "agent-calls", "midweek").json()["investigating"][0]["calls"]
        assert len(calls) == count, f"{count} calls of three spans each"
        assert calls[-1]["arguments"] == "SELECT 0", "the oldest call keeps its SQL"


def test_a_span_nested_in_another_tool_span_is_one_call(client, monkeypatch):
    ended = datetime.now(UTC) - timedelta(seconds=30)
    outer = span("list_databases", ended, result=json.dumps({"result": []}), span_id="a" * 16)
    inner = span(
        "list_databases",
        ended - timedelta(seconds=0.1),
        result=json.dumps({"result": []}),
        span_id="b" * 16,
        parent="a" * 16,
    )
    logs = FakeLogs([row(outer, ended), row(inner, ended)])
    serve(client, monkeypatch, [job([investigating("baseline")])], logs)
    calls = get(client, "agent-calls", "midweek").json()["investigating"][0]["calls"]
    assert [call["tool"] for call in calls] == ["list_databases"]


def test_a_call_takes_its_sql_and_result_from_the_mcp_span_nested_in_it(client, monkeypatch):
    """The deployed Runtime's shape: Strands' span records neither the arguments nor the
    result; the MCP client span inside it records both, the result as the CallToolResult repr."""
    ended = datetime.now(UTC) - timedelta(seconds=30)
    stamp = int(ended.timestamp() * 1e9)
    outer = {
        "traceId": "a" * 32,
        "spanId": "a" * 16,
        "name": "execute_tool execute_read_only_db_query",
        "endTimeUnixNano": str(stamp),
        "attributes": {
            "session.id": SESSION,
            "gen_ai.operation.name": "execute_tool",
            "gen_ai.tool.name": "execute_read_only_db_query",
        },
    }
    text = json.dumps({"result": [{"datname": "workshop", "state": "idle"}]})
    inner = {
        "traceId": "a" * 32,
        "spanId": "b" * 16,
        "parentSpanId": "a" * 16,
        "name": "mcp tools/call AgentEatsDiagnostics___execute_read_only_db_query",
        "endTimeUnixNano": str(stamp - 1_000_000),
        "attributes": {
            "session.id": SESSION,
            "gen_ai.operation.name": "execute_tool",
            "gen_ai.tool.name": "AgentEatsDiagnostics___execute_read_only_db_query",
            "gen_ai.tool.call.arguments": json.dumps(
                {"database": "workshop", "sql": "select datname, state from pg_stat_activity"}
            ),
            "gen_ai.tool.call.result": (
                f"meta=None content=[TextContent(type='text', text={text!r}, annotations=None,"
                " meta=None)] structuredContent=None isError=False"
            ),
        },
    }
    logs = FakeLogs([row(outer, ended), row(inner, ended)])
    serve(client, monkeypatch, [job([investigating("baseline")])], logs)
    calls = get(client, "agent-calls", "midweek").json()["investigating"][0]["calls"]
    assert len(calls) == 1
    assert calls[0]["tool"] == "execute_read_only_db_query"
    assert calls[0]["arguments"] == "select datname, state from pg_stat_activity"
    assert calls[0]["result"] == "1 row: datname, state"
    assert calls[0]["status"] == "success"


def test_a_failed_span_reads_as_an_error(client, monkeypatch):
    ended = datetime.now(UTC) - timedelta(seconds=5)
    logs = FakeLogs([row(span("extract_cw_metric", ended, code="ERROR"), ended)])
    serve(client, monkeypatch, [job([investigating()])], logs)
    (call,) = get(client, "agent-calls", "midweek").json()["investigating"][0]["calls"]
    assert (call["status"], call["result"]) == ("error", None)


def test_a_host_that_cannot_read_spans_says_so(client, monkeypatch):
    serve(client, monkeypatch, [job([investigating()])], None)
    arm = get(client, "agent-calls", "midweek").json()["investigating"][0]
    assert (arm["calls"], arm["unavailable"]) == ([], "unavailable on this host")


def test_a_refused_read_names_its_error_and_invents_no_call(client, monkeypatch):
    serve(client, monkeypatch, [job([investigating()])], FakeLogs(error=AccessDenied()))
    arm = get(client, "agent-calls", "midweek").json()["investigating"][0]
    assert (arm["calls"], arm["unavailable"]) == ([], "AccessDeniedException")


def test_spans_are_read_at_most_every_few_seconds(client, monkeypatch):
    logs = FakeLogs()
    serve(client, monkeypatch, [job([investigating()])], logs)
    for _ in range(3):
        assert get(client, "agent-calls", "midweek").status_code == 200
    assert len(logs.queries) == 1


def test_only_the_participants_own_comparison_of_this_lab_is_read(client, monkeypatch):
    logs = FakeLogs()
    serve(
        client,
        monkeypatch,
        [
            job([investigating()], owner="client:someone-else"),
            job(
                [investigating()],
                scenario="friday",
                job_id="5f3c2a1b-0000-4000-8000-00000000000b",
            ),
        ],
        logs,
    )
    view = get(client, "agent-calls", "midweek").json()
    assert (view["comparison_id"], view["investigating"]) == (None, [])
    assert logs.queries == []


def test_an_arm_not_yet_sent_to_the_runtime_has_no_calls_and_no_read(client, monkeypatch):
    logs = FakeLogs()
    pending = investigating() | {"session_id": None}
    pending["invocation"] = {"started_at": STARTED.isoformat()}
    serve(client, monkeypatch, [job([pending])], logs)
    arm = get(client, "agent-calls", "midweek").json()["investigating"][0]
    assert (arm["calls"], arm["unavailable"]) == ([], None)
    assert logs.queries == []


def test_both_arms_of_a_pair_come_with_their_own_live_calls(client, monkeypatch):
    ended = STARTED + timedelta(seconds=30)

    def one(tool, session, span_id):
        return row(span(tool, ended, session=session, span_id=span_id), ended)

    logs = FakeLogs(
        by_session={
            SESSION: [one("describe_db_proxy", SESSION, "1" * 16)],
            OTHER_SESSION: [
                one("get_db_metrics", OTHER_SESSION, "2" * 16),
                one("get_db_metrics", OTHER_SESSION, "3" * 16),
            ],
        }
    )
    rows = [investigating("baseline", session=OTHER_SESSION), investigating("skill")]
    serve(client, monkeypatch, [job(rows)], logs)
    view = get(client, "agent-calls", "midweek").json()
    assert [(item["row"], len(item["calls"])) for item in view["investigating"]] == [
        ("pair-1-baseline", 2),
        ("pair-1-skill", 1),
    ]
    assert len(logs.queries) == 2


def test_an_arm_that_answered_leaves_the_feed_while_the_other_stays(client, monkeypatch):
    rows = [answered("baseline"), investigating("skill")]
    serve(client, monkeypatch, [job(rows)], FakeLogs())
    view = get(client, "agent-calls", "midweek").json()
    assert [item["row"] for item in view["investigating"]] == ["pair-1-skill"]


def test_the_feed_opens_no_database_session(monkeypatch):
    observe = mechanism.observe_module()
    opened = []
    sources = observe.Sources(
        running=lambda: job([investigating()]),
        latest=lambda lab: pytest.fail("the feed reads only the running comparison"),
        connect=lambda: opened.append(True),
        logs=FakeLogs(),
    )
    view = observe.agent_calls_view("midweek", sources, observe.Cached())
    assert view["investigating"][0]["row"] == "pair-1-skill"
    assert opened == []


def test_the_spans_region_is_the_runtimes_first(monkeypatch):
    runtime = "arn:aws:bedrock-agentcore:us-west-2:123456789012:runtime/agent-1"
    cluster = "arn:aws:rds:us-east-1:123456789012:cluster:dat432"
    monkeypatch.setenv("WORKSHOP_AGENTCORE_RUNTIME_ARN", runtime)
    monkeypatch.setenv("AURORA_CLUSTER_ARN", cluster)
    assert mechanism.spans_region() == "us-west-2"
    monkeypatch.delenv("WORKSHOP_AGENTCORE_RUNTIME_ARN")
    assert mechanism.spans_region() == "us-east-1"
    monkeypatch.delenv("AURORA_CLUSTER_ARN")
    monkeypatch.setenv("AWS_REGION", "eu-west-1")
    assert mechanism.spans_region() == "eu-west-1"
    monkeypatch.setenv("AWS_REGION", "not a region")
    monkeypatch.delenv("AWS_DEFAULT_REGION", raising=False)
    assert mechanism.spans_region() is None


def test_every_result_line_matches_the_shared_cases():
    """The cases the app's resultLine runs too (agent-calls.test.ts)."""
    observe = mechanism.observe_module()
    cases = json.loads(FIXTURE.read_text())["cases"]
    assert len(cases) >= 30
    for case in cases:
        assert observe.result_line(case["output"]) == case["line"], case["about"]
        assert len(case["line"]) <= observe.RESULT_CHARS, case["about"]


PINNED = Path(__file__).with_name("agent-calls-view.json")


def pinned_view():
    """A fixed answer: Midweek's skill run, one call read and one refused, at a fixed time."""
    observe = mechanism.observe_module()
    moment = datetime(2026, 10, 6, 8, 10, tzinfo=UTC)
    started = moment - timedelta(minutes=2)
    ended = started + timedelta(seconds=19.6)
    waiting = row(
        span("describe_db_proxy", ended, session=OTHER_SESSION, span_id="3" * 16),
        ended + timedelta(seconds=1.1),
    )
    rows = [
        row(
            span(
                "execute_read_only_db_query",
                ended,
                arguments={
                    "sql": "SELECT pid, usename, application_name, state FROM pg_stat_activity"
                },
                result=json.dumps({"result": [{"pid": 1, "usename": "a", "state": "active"}]}),
                span_id="1" * 16,
            ),
            ended + timedelta(seconds=2.6),
        ),
        row(
            span(
                "execute_read_only_db_query",
                ended - timedelta(seconds=8.8),
                arguments={"sql": "SELECT has_table_privilege('x', 'SELECT')"},
                result=json.dumps(
                    {"error": "Read-only diagnostic boundary: has_table_privilege is not allowed."}
                ),
                span_id="2" * 16,
            ),
            ended - timedelta(seconds=7.4),
        ),
    ]
    both = [investigating("baseline", session=OTHER_SESSION), investigating("skill")]
    running = job(
        [
            item | {"invocation": {**item["invocation"], "started_at": started.isoformat()}}
            for item in both
        ]
    )
    sources = observe.Sources(
        running=lambda: running,
        latest=lambda lab: None,
        logs=FakeLogs(by_session={SESSION: rows, OTHER_SESSION: [waiting]}),
        clock=moment.timestamp,
    )
    return observe.agent_calls_view("midweek", sources, observe.Cached())


def test_the_pinned_answer_is_what_the_feed_writes():
    """``agent-calls-view.json`` is what the app's parser is tested against (agent-calls.test.ts).
    After a deliberate change, rewrite it with DAT432_WRITE_AGENT_CALLS_FIXTURE=1 and review."""
    view = pinned_view()
    if os.environ.get("DAT432_WRITE_AGENT_CALLS_FIXTURE") == "1":
        PINNED.write_text(json.dumps(view, indent=2) + "\n")
    assert json.loads(PINNED.read_text()) == view
