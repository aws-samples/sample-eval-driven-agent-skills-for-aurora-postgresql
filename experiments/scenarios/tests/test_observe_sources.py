"""watch's session-free sources: spans, Database Insights, CloudWatch and the lab's records."""

import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "workshop/live"))
import observe  # noqa: E402
from test_observe_waterfall import NOW, RUNS, checkout, events, run_folder  # noqa: E402
from workshop_backend.insights import AwsDatabaseInsightsAdapter  # noqa: E402

MOMENT = NOW.timestamp()
SESSION = "0f8a3c1e-0000-4000-8000-000000000001"
STARTED = (NOW - timedelta(minutes=2)).isoformat()


def span(tool, ended, arguments):
    nanos = int(ended.timestamp() * 1e9)
    return {
        "traceId": "a" * 32,
        "name": f"execute_tool {tool}",
        "startTimeUnixNano": str(nanos - 50_000_000),
        "endTimeUnixNano": str(nanos),
        "attributes": {
            "session.id": SESSION,
            "gen_ai.operation.name": "execute_tool",
            "gen_ai.tool.name": tool,
            "gen_ai.tool.call.arguments": json.dumps(arguments),
        },
    }


def row(record, received):
    return [
        {"field": "@timestamp", "value": received.strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]},
        {"field": "@ingestionTime", "value": received.strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]},
        {"field": "@message", "value": json.dumps(record)},
    ]


class FakeLogs:
    def __init__(self, results=(), status="Complete", error=None):
        self.results, self.status, self.error = list(results), status, error
        self.queries = []
        self.stopped = []
        self.stop_error = None

    def stop_query(self, queryId):
        self.stopped.append(queryId)
        if self.stop_error:
            raise self.stop_error
        return {"success": True}

    def start_query(self, **kwargs):
        if self.error:
            raise self.error
        self.queries.append(kwargs)
        return {"queryId": "q-1"}

    def get_query_results(self, queryId):
        return {"status": self.status, "results": self.results}


class AccessDenied(Exception):
    response = {"Error": {"Code": "AccessDeniedException", "Message": "arn:aws:iam::123456789012"}}


def job(status="RUNNING", rows=None):
    return {
        "id": "job-1",
        "status": status,
        "phase": "R1: the agent is investigating with your skill.",
        "report": {"scenario": "midweek", "live": {"started_at": STARTED}, "rows": rows or []},
    }


INVESTIGATING = {
    "arm": "skill",
    "status": "ERROR",
    "session_id": SESSION,
    "invocation": {"started_at": STARTED, "observations": []},
}
ANSWERED = {
    "arm": "baseline",
    "status": "COMPLETED",
    "session_id": "0f8a3c1e-0000-4000-8000-000000000002",
    "invocation": {
        "started_at": STARTED,
        "observations": [
            {"tool": "describe_db_proxy", "status": "success", "observed_at": STARTED},
            {"tool": "extract_proxy_metric", "status": "error", "observed_at": STARTED},
        ],
    },
}


def sources(**fields):
    defaults = {"running": lambda: None, "latest": lambda lab: None}
    return observe.Sources(**(defaults | fields))


def test_the_investigating_arms_spans_give_its_calls_and_their_delivery_lag(tmp_path):
    ended = NOW - timedelta(seconds=90)
    logs = FakeLogs(
        [
            row(span("execute_read_only_db_query", ended, {"sql": "SELECT pid,\n state FROM pg_stat_activity"}), ended + timedelta(seconds=40)),
            row(span("describe_db_proxy", ended - timedelta(seconds=20), {}), ended + timedelta(seconds=10)),
        ]
    )  # fmt: skip
    running = job(rows=[ANSWERED, INVESTIGATING])
    answer = observe.watch_view(
        tmp_path, "midweek", sources(running=lambda: running, logs=logs), observe.Cached(), MOMENT
    )
    agent = answer["agent"]
    (query,) = logs.queries
    assert query["logGroupName"] == "aws/spans"
    assert SESSION in query["queryString"]
    assert (agent["session"], agent["investigating"]) == (SESSION, True)
    first = agent["spans"]["calls"][0]
    assert first["tool"] == "execute_read_only_db_query"
    assert first["arguments"] == "SELECT pid, state FROM pg_stat_activity"
    assert agent["spans"]["lag"] == {"spans": 2, "median_s": 35.0, "max_s": 40.0}
    assert agent["finished"] == [
        {
            "arm": "Without skill",
            "calls": 2,
            "failed": 1,
            "tools": ["describe_db_proxy", "extract_proxy_metric"],
        }
    ]


def call_chain(tool, ended, n=1):
    """The three spans of one tool call on the deployed Runtime: Strands' ``execute_tool`` span,
    the MCP client span inside it and the Gateway's server span inside that."""
    nanos = int(ended.timestamp() * 1e9)
    strands = span(tool, ended, {"sql": "SELECT 1"}) | {
        "spanId": f"{n}1" * 8,
        "parentSpanId": "f" * 16,
    }
    client = span(tool, ended, {}) | {
        "name": f"mcp tools/call AgentEatsDiagnostics___{tool}",
        "spanId": f"{n}2" * 8,
        "parentSpanId": f"{n}1" * 8,
    }
    client["attributes"]["gen_ai.tool.name"] = f"AgentEatsDiagnostics___{tool}"
    gateway = {
        "traceId": "a" * 32,
        "name": "AgentCore.Gateway.InvokeTool",
        "kind": "SERVER",
        "spanId": f"{n}3" * 8,
        "parentSpanId": f"{n}2" * 8,
        "startTimeUnixNano": str(nanos - 40_000_000),
        "endTimeUnixNano": str(nanos - 5_000_000),
        "status": {"code": "OK"},
        "attributes": {
            "session.id": SESSION,
            "tool.name": f"AgentEatsDiagnostics___{tool}",
            "execute_tool_latency_ms": 35,
            "aws.local.operation": "AgentCore.Gateway.InvokeTool",
        },
    }
    return strands, client, gateway


def spans_read(*records):
    received = NOW
    logs = FakeLogs([row(record, received) for record in records])
    return observe.read_spans(logs, SESSION, MOMENT - 300, MOMENT)


def test_a_gateway_span_alone_gives_no_row():
    _, _, gateway = call_chain("describe_db_proxy", NOW - timedelta(seconds=5))
    calls = spans_read(gateway)["calls"]
    assert [call["tool"] for call in calls] == []


@pytest.mark.parametrize("order", [(0, 1, 2), (2, 1, 0), (2, 0, 1), (1, 2, 0), (0, 2, 1)])
def test_one_call_is_one_named_row_in_every_arrival_order(order):
    """A guard: it passes with or without the fix."""
    chain = call_chain("describe_db_proxy", NOW - timedelta(seconds=5))
    calls = spans_read(*(chain[i] for i in order))["calls"]
    assert [call["tool"] for call in calls] == ["describe_db_proxy"]
    assert calls[0]["arguments"] == "SELECT 1"


def test_a_gateway_span_beside_its_runtime_span_without_the_client_span_gives_one_row():
    strands, _, gateway = call_chain("describe_db_proxy", NOW - timedelta(seconds=5))
    calls = spans_read(gateway, strands)["calls"]
    assert [call["tool"] for call in calls] == ["describe_db_proxy"]


def test_a_renamed_gateway_span_gives_no_nameless_row():
    _, _, gateway = call_chain("describe_db_proxy", NOW - timedelta(seconds=5))
    gateway["name"] = "AgentCore.Gateway.Other"
    assert spans_read(gateway)["calls"] == []


def test_a_strands_span_with_a_bad_name_leaves_its_client_span_to_name_the_call():
    strands, client, _ = call_chain("describe_db_proxy", NOW - timedelta(seconds=5))
    strands["name"] = "execute_tool Not A Tool"
    del strands["attributes"]["gen_ai.tool.name"]
    calls = spans_read(strands, client)["calls"]
    assert [call["tool"] for call in calls] == ["describe_db_proxy"]


def test_every_row_of_a_run_names_its_tool():
    """A guard: it passes with or without the fix."""
    first = call_chain("describe_db_proxy", NOW - timedelta(seconds=9))
    second = call_chain("extract_proxy_metric", NOW - timedelta(seconds=4), n=2)
    calls = spans_read(*first, *second[::-1])["calls"]
    assert all(call["tool"] for call in calls)
    assert len(calls) == 2


def test_a_host_role_that_cannot_read_spans_still_shows_the_finished_arms(tmp_path):
    logs = FakeLogs(error=AccessDenied())
    running = job(rows=[ANSWERED, INVESTIGATING])
    answer = observe.watch_view(
        tmp_path, "midweek", sources(running=lambda: running, logs=logs), observe.Cached(), MOMENT
    )
    assert answer["agent"]["spans"] == {"unavailable": "AccessDeniedException"}
    assert answer["agent"]["finished"][0]["calls"] == 2
    assert "123456789012" not in json.dumps(answer)


def test_after_a_comparison_the_last_arm_spans_still_measure_the_lag(tmp_path):
    ended = NOW - timedelta(minutes=5)
    logs = FakeLogs([row(span("describe_db_proxy", ended, {}), ended + timedelta(seconds=55))])
    done = job("COMPLETE", rows=[ANSWERED])
    answer = observe.watch_view(
        tmp_path, "midweek", sources(latest=lambda lab: done, logs=logs), observe.Cached(), MOMENT
    )
    assert answer["comparison"] is None
    assert answer["agent"]["investigating"] is False
    assert answer["agent"]["spans"]["lag"]["max_s"] == 55.0


def test_spans_are_queried_at_most_every_fifteen_seconds(tmp_path):
    logs = FakeLogs()
    running = job(rows=[INVESTIGATING])
    cache, watched = observe.Cached(), sources(running=lambda: running, logs=logs)
    for offset in (0, 2, 4, 14):
        observe.watch_view(tmp_path, "midweek", watched, cache, MOMENT + offset)
    assert len(logs.queries) == 1
    observe.watch_view(tmp_path, "midweek", watched, cache, MOMENT + 15)
    assert len(logs.queries) == 2


def test_an_argument_with_a_path_or_endpoint_is_withheld():
    assert observe.argument_summary(json.dumps({"sql": "COPY t FROM '/workshop/.env'"})) == (
        "[withheld]"
    )
    assert observe.argument_summary(json.dumps({"metric_name": "CPUUtilization"})) == (
        "CPUUtilization"
    )
    assert observe.argument_summary("{}") is None


def test_an_argument_cannot_carry_terminal_control_sequences():
    sql = "SELECT 1 /* \x1b[2J\x1b]0;owned\x07 */"
    shown = observe.argument_summary(json.dumps({"sql": sql}))
    assert shown is not None
    assert not any(ord(char) < 32 or 127 <= ord(char) < 160 for char in shown)


class FakePi:
    def __init__(self):
        self.calls = []

    def get_resource_metrics(self, **kwargs):
        self.calls.append(kwargs)
        query = kwargs["MetricQueries"][0]
        stamp = datetime.fromtimestamp(MOMENT - 6, UTC)
        if query.get("GroupBy"):
            return {
                "MetricList": [
                    {"Key": {"Metric": "db.load.avg"}, "DataPoints": []},
                    {
                        "Key": {"Dimensions": {"db.wait_event.name": "Lock:transactionid"}},
                        "DataPoints": [{"Timestamp": stamp, "Value": 15.8}],
                    },
                    {
                        "Key": {"Dimensions": {"db.wait_event.name": "CPU"}},
                        "DataPoints": [{"Timestamp": stamp, "Value": 0.1}],
                    },
                ]
            }
        value = {"db.load.avg": 16.0}.get(query["Metric"], 412.0)
        return {"MetricList": [{"DataPoints": [{"Timestamp": stamp, "Value": value}]}]}

    def describe_dimension_keys(self, **kwargs):
        self.calls.append(kwargs)
        statement = "SELECT pid, state FROM pg_stat_activity WHERE datname = $1"
        return {
            "Keys": [
                {"Dimensions": {"db.sql_tokenized.statement": statement}, "Total": 0.3},
            ]
        }


def test_database_insights_shows_load_waits_the_agents_sql_and_its_own_delay(tmp_path):
    pi = FakePi()
    adapter = AwsDatabaseInsightsAdapter(pi, "db-WRITER")
    answer = observe.watch_view(
        tmp_path, "friday", sources(insights=adapter), observe.Cached(), MOMENT
    )
    insights = answer["insights"]
    assert (insights["load"], insights["delay_s"]) == (16.0, 6.0)
    assert insights["waits"] == [
        {"wait": "Lock:transactionid", "load": 15.8},
        {"wait": "CPU", "load": 0.1},
    ]
    assert insights["agent_sql"] == [
        {"statement": "SELECT pid, state FROM pg_stat_activity WHERE datname = $1", "load": 0.3}
    ]
    assert insights["counters"] == {
        "db.Locks.num_blocked_sessions.avg": 412.0,
        "db.state.idle_in_transaction_max_time.max": 412.0,
    }
    (keys,) = [call for call in pi.calls if "GroupBy" in call and "Metric" in call]
    assert keys["Filter"] == {"db.user.name": "agenteats_live_reader"}


class FakeCloudWatch:
    def __init__(self, counts=(2.0, 2.0)):
        self.queries = []
        self.counts = list(counts)

    def get_metric_data(self, **kwargs):
        self.queries.extend(kwargs["MetricDataQueries"])
        stamp = datetime.fromtimestamp(MOMENT - 90, UTC)
        older = stamp - timedelta(minutes=1)
        return {
            "MetricDataResults": [
                {
                    "Id": query["Id"],
                    "Timestamps": [stamp, older],
                    "Values": self.counts
                    if query["MetricStat"]["Stat"] == "SampleCount"
                    else [24.0, 3.0],
                }
                for query in kwargs["MetricDataQueries"]
            ]
        }


def test_cloudwatch_metrics_use_the_proxy_and_writer_dimensions_and_say_their_age(tmp_path):
    cloudwatch = FakeCloudWatch()
    watched = sources(cloudwatch=cloudwatch, proxy="eval-skills-e1-midweek", writer="writer-1")
    answer = observe.watch_view(tmp_path, "midweek", watched, observe.Cached(), MOMENT)
    assert answer["metrics"]["DatabaseConnectionsCurrentlySessionPinned"] == {
        "value": 24.0,
        "age_s": 90.0,
    }
    dimensions = {
        query["MetricStat"]["Metric"]["MetricName"]: query["MetricStat"]["Metric"]["Dimensions"]
        for query in cloudwatch.queries
    }
    assert dimensions["DatabaseConnectionsBorrowLatency"] == [
        {"Name": "ProxyName", "Value": "eval-skills-e1-midweek"}
    ]
    assert dimensions["CPUUtilization"] == [{"Name": "DBInstanceIdentifier", "Value": "writer-1"}]


def test_pinned_sessions_add_up_the_proxys_nodes_as_the_app_and_the_agent_do(tmp_path):
    """On the 23 December 2026 test event Maximum read one node's 197 while the app said 394."""
    from workshop_backend import workspace_signals

    cloudwatch = FakeCloudWatch()
    watched = sources(cloudwatch=cloudwatch, proxy="eval-skills-e1-midweek")
    observe.watch_view(tmp_path, "midweek", watched, observe.Cached(), MOMENT)
    name = "DatabaseConnectionsCurrentlySessionPinned"
    asked = [
        query["MetricStat"]
        for query in cloudwatch.queries
        if query["MetricStat"]["Metric"]["MetricName"] == name
    ]
    tiles = [tile for tile in workspace_signals.TILES["midweek"] if tile.id == "pinned"]
    app, _ = workspace_signals.metric_queries(tiles, {"proxy": "eval-skills-e1-midweek"})
    assert asked == [query["MetricStat"] for query in app]


def test_a_minute_only_one_proxy_node_has_reported_is_not_shown_yet(tmp_path):
    cloudwatch = FakeCloudWatch(counts=(1.0, 2.0))
    watched = sources(cloudwatch=cloudwatch, proxy="eval-skills-e1-midweek")
    answer = observe.watch_view(tmp_path, "midweek", watched, observe.Cached(), MOMENT)
    assert answer["metrics"]["DatabaseConnectionsCurrentlySessionPinned"] == {
        "value": 3.0,
        "age_s": 150.0,
    }


def test_a_negative_value_is_no_reading():
    stamp = datetime.fromtimestamp(MOMENT, UTC)
    older = stamp - timedelta(minutes=1)
    result = {"Timestamps": [stamp, older], "Values": [-1.0, 469762048.0]}
    assert observe.by_minute(result) == {older: 469762048.0}


def test_a_metric_whose_dimension_the_host_does_not_name_reads_as_not_configured(tmp_path):
    cloudwatch = FakeCloudWatch()
    answer = observe.watch_view(
        tmp_path,
        "midweek",
        sources(cloudwatch=cloudwatch, writer="writer-1"),
        observe.Cached(),
        MOMENT,
    )
    assert answer["metrics"]["DatabaseConnectionsCurrentlySessionPinned"] is None
    assert [q["MetricStat"]["Metric"]["MetricName"] for q in cloudwatch.queries] == [
        "CPUUtilization"
    ]


def test_midweek_records_count_each_services_last_minute_from_its_own_file(tmp_path):
    folder = run_folder(tmp_path, "midweek")
    late = checkout("ERROR", 1, acquire=2001.0, total=2001.2)
    old = checkout() | {"finished_at": (NOW - timedelta(minutes=5)).isoformat()}
    events(folder, "b", old, late, late)
    events(folder, "a", checkout("COMMITTED", 1, redundant=True))
    answer = observe.watch_view(tmp_path, "midweek", sources(), observe.Cached(), MOMENT)
    assert answer["records"]["services"] == {
        "b": {"committed": 0, "failed": 2, "at_pool": 2},
        "a": {"committed": 1, "failed": 0, "at_pool": 0},
    }


def test_friday_and_sunday_records_name_restaurants_owners_and_policy_decisions(tmp_path):
    denied = {"tool": "terminate_backend", "decision": "DENIED", "consumed": False}
    folder = run_folder(
        tmp_path, "friday", checkout_events={"r42": ["events-r42.jsonl"]}, authorizations=[denied]
    )
    week = {
        "type": "checkout",
        "outcome": "ERROR",
        "sqlstate": "08006",
        "finished_at": NOW.isoformat(),
    }
    (folder / "events-r42.jsonl").write_text(json.dumps(week) + "\n")
    answer = observe.watch_view(tmp_path, "friday", sources(), observe.Cached(), MOMENT)
    assert answer["records"]["restaurants"] == {
        "Red Hook Wings": {"committed": 0, "failed": 1, "at_pool": 0}
    }
    assert answer["records"]["policy"] == [
        {"tool": "terminate_backend", "decision": "DENIED", "consumed": False}
    ]
    sunday = run_folder(tmp_path, "superbowl")
    (sunday / "consumer-state.json").write_text(
        json.dumps({"status": "SCHEMA_MISMATCH", "queued_total": 812})
    )
    answer = observe.watch_view(tmp_path, "superbowl", sources(), observe.Cached(), MOMENT)
    assert answer["records"]["consumer"] == {"status": "SCHEMA_MISMATCH", "queued": 812.0}
    assert answer["records"]["kitchen"] == {"status": None}
    assert RUNS["superbowl"] in answer["run_id"]


def test_the_restaurant_labels_match_the_lane():
    import friday_evidence
    import friday_runtime

    for name, label in observe.RESTAURANTS.items():
        assert friday_evidence.LABELS[friday_runtime.CHECKOUTS[name]["service"]] == label


def test_an_argument_whose_identifier_straddles_the_cut_is_withheld():
    account = "123456789012"
    for padding in (90, 95, 98, 99):
        sql = "SELECT " + "x" * padding + f" -- {account}"
        assert observe.argument_summary(json.dumps({"sql": sql})) == "[withheld]", padding
    arn = "SELECT " + "y" * 87 + " arn:aws:iam::role"
    assert observe.argument_summary(json.dumps({"sql": arn})) == "[withheld]"
    long_safe = "SELECT " + "z" * 300
    assert observe.argument_summary(json.dumps({"sql": long_safe})) == long_safe[:100]


def test_the_runtime_adapters_own_target_read_is_not_one_of_the_agents_calls():
    ended = NOW - timedelta(seconds=90)
    target = span("describe_target", ended - timedelta(seconds=60), {})
    target["name"] = "execute_tool AgentEatsDiagnostics___describe_target"
    logs = FakeLogs(
        [
            row(span("describe_db_proxy", ended, {}), ended + timedelta(seconds=2)),
            row(target, ended - timedelta(seconds=58)),
        ]
    )
    spans = observe.read_spans(logs, SESSION, MOMENT, MOMENT, sleep=lambda seconds: None)
    assert [call["tool"] for call in spans["calls"]] == ["describe_db_proxy"]
    assert spans["lag"]["spans"] == 1


def test_a_timed_out_spans_query_is_stopped_once(monkeypatch):
    monkeypatch.setattr(observe, "SPAN_WAIT_SECONDS", 0)
    logs = FakeLogs(status="Running")
    with pytest.raises(TimeoutError):
        observe.read_spans(logs, SESSION, MOMENT, MOMENT, sleep=lambda seconds: None)
    assert logs.stopped == ["q-1"]


def test_a_failing_stop_never_masks_the_timeout(monkeypatch):
    monkeypatch.setattr(observe, "SPAN_WAIT_SECONDS", 0)
    logs = FakeLogs(status="Running")
    logs.stop_error = AccessDenied()
    with pytest.raises(TimeoutError):
        observe.read_spans(logs, SESSION, MOMENT, MOMENT, sleep=lambda seconds: None)
    assert logs.stopped == ["q-1"]


def test_a_completed_spans_query_is_not_stopped():
    logs = FakeLogs()
    observe.read_spans(logs, SESSION, MOMENT, MOMENT, sleep=lambda seconds: None)
    assert logs.stopped == []


def test_watch_keeps_its_newest_twelve_calls_of_fifty_spans_and_each_calls_result(tmp_path):
    ended = NOW - timedelta(seconds=200)
    records = []
    for index in range(15):
        record = span("list_databases", ended + timedelta(seconds=index), {})
        record["attributes"]["gen_ai.tool.call.result"] = json.dumps({"result": []})
        records.append(row(record, ended + timedelta(seconds=index + 2)))
    logs = FakeLogs(list(reversed(records)))
    running = job(rows=[INVESTIGATING])
    agent = observe.watch_view(
        tmp_path, "midweek", sources(running=lambda: running, logs=logs), observe.Cached(), MOMENT
    )["agent"]
    (query,) = logs.queries
    assert (query["limit"], query["queryString"].endswith("limit 50")) == (50, True)
    calls = agent["spans"]["calls"]
    assert len(calls) == 12
    assert (calls[0]["result"], calls[0]["status"]) == ("No rows.", "success")
    assert agent["spans"]["lag"]["spans"] == 15


def test_a_record_file_replaced_while_it_is_read_is_no_hard_link(tmp_path, monkeypatch):
    """Commands replace their records while the page polls them."""
    record = tmp_path / "events.jsonl"
    record.write_text('{"n": 1}\n')
    real = observe.os.open

    def open_then_replace(name, *args, **options):
        handle = real(name, *args, **options)
        if name == "events.jsonl":
            newer = tmp_path / "newer"
            newer.write_text('{"n": 2}\n')
            newer.replace(record)
        return handle

    folder = real(tmp_path, observe.os.O_RDONLY)
    try:
        monkeypatch.setattr(observe.os, "open", open_then_replace)
        assert observe.tail_records(folder, "events.jsonl") == [{"n": 1}]
        monkeypatch.setattr(observe.os, "open", real)
        (tmp_path / "second-name").hardlink_to(record)
        with pytest.raises(observe.Linked):
            observe.tail_records(folder, "events.jsonl")
    finally:
        observe.os.close(folder)
