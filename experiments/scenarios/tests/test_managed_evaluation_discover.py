"""Discovery describes exported records without repeating their content."""

from __future__ import annotations

import copy
import functools
import io
import json
import os
import stat
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "experiments/managed-evaluation"))
import discover  # noqa: E402

MARKERS = {
    "answer": "Checkout fails because pinned sessions",
    "skill": "Remove the redundant session setting from persisted configuration",
    "system_prompt": "Default database (used when the question names none)",
    "user_prompt": "Checkout is timing out in Midweek Munch.",
}
GROUP = "/aws/bedrock-agentcore/runtimes/agenteats_mee-x-DEFAULT"
#: The Runtime's 32-hex OpenTelemetry trace ID, the only form the backend records.
TRACE = "68d00000" + "a" * 24


def span(name, attributes=None, events=None):
    return {"name": name, "attributes": attributes or {}, "events": events or []}


def traced(value, trace=TRACE):
    """``value`` as ``aws/spans`` stores a span: with the trace ID as top-level ``traceId``."""
    return {**value, "traceId": trace}


def record(group, value):
    message = value if isinstance(value, str) else json.dumps(value)
    return {"@log": f"123456789012:{group}", "@message": message}


def completion_span(session="s-1"):
    completion = {
        "session_id": session,
        "status": "COMPLETED",
        "answer": {"segment_sha256": ["a", "b"], "sha256": "c"},
        "observations": {"items": [{"index": 0}], "sha256": "d"},
    }
    return span(
        "agenteats.completion", {discover.completion_record.ATTRIBUTE: json.dumps(completion)}
    )


def test_summary_counts_shapes_and_marker_locations_without_content():
    chat = span("chat", {"gen_ai.operation.name": "chat", "session.id": "s-1"})
    chat["resource"] = {"attributes": {"service.name": "agenteats_mee.DEFAULT"}}
    records = [
        record("aws/spans", chat),
        record(GROUP, {"body": {"output": MARKERS["answer"] + " and more."}, "traceId": "t"}),
        record(GROUP, completion_span()),
        record("aws/spans", "not json"),
    ]
    summary = discover.summarize(records, MARKERS, "s-1", GROUP)
    assert summary["records_by_group"] == {"spans": 2, "runtime": 2}
    assert summary["markers"]["answer"] == {"runtime": 1}
    assert summary["markers"]["skill"] == {}
    assert summary["completion_records"] == [
        {"session_matches": True, "status": "COMPLETED", "segments": 2, "observations": 1}
    ]
    assert summary["unparsed_records"] == 1
    assert summary["span_names"] == {"chat": 1, "agenteats.completion": 1}
    assert "agenteats_mee" not in json.dumps(summary["records_by_group"])
    assert summary["service_name_count"] == 1
    assert summary["service_name_matches_experiment"] is True
    assert "service_names" not in summary
    assert summary["records_with_session_attribute"] == 1
    assert summary["within_evaluator_limit"] is True
    text = json.dumps(summary)
    assert MARKERS["answer"] not in text and "123456789012" not in text


def test_secrets_are_counted_never_echoed():
    key = "AKIA" + "ABCDEFGHIJKLMNOP"
    token = "eyJ" + "a" * 20 + "." + "b" * 20 + "." + "c" * 20
    records = [record("aws/spans", {"note": f"{key} {token} password=hunter2"})]
    summary = discover.summarize(records, MARKERS, "s-1")
    assert summary["secrets"]["aws_access_key_id"] == 1
    assert summary["secrets"]["jwt"] == 1
    assert summary["secrets"]["password_assignment"] == 1
    assert key not in json.dumps(summary) and "hunter2" not in json.dumps(summary)


def test_markers_take_short_distinctive_prefixes():
    skill = (
        "---\nname: midweek\n---\n# Title\n\n"
        "Remove the redundant session setting from persisted configuration first.\n"
    )
    prompt = "Checkout is timing out in Midweek Munch. Investigate."
    found = discover.markers("First line of the answer.\nSecond line.", skill, prompt)
    assert found["answer"] == "First line of the answer."
    assert found["skill"].startswith("Remove the redundant session setting")
    assert found["user_prompt"] == prompt[:60]
    assert found["system_prompt"] == discover.SYSTEM_PROMPT_MARKER


def test_markers_survive_empty_sources_and_rules_in_the_skill_body():
    found = discover.markers("", "no front matter\n---\n", "")
    assert found["answer"] == "" and found["skill"] == ""
    skill = "---\nname: x\n---\nA body line that is long enough to be a marker.\n---\nTail\n"
    assert discover.markers("ok", skill, "p")["skill"].startswith("A body line")
    assert discover.markers("ok", skill, "p")["answer"] == "ok"


def test_markers_match_json_escaped_text():
    answer = 'Line with "quotes" and\nnewline'
    escaped = {"answer": answer, "skill": "", "system_prompt": "", "user_prompt": ""}
    records = [record(GROUP, {"body": {"output": answer}})]
    assert discover.summarize(records, escaped, "s", GROUP)["markers"]["answer"] == {"runtime": 1}


def test_hostile_input_never_raises_and_names_lose_account_ids():
    deep = "[" * 100000
    arn = "arn:aws:iam::123456789012:role/x"
    records = [
        {"@log": "bad", "@message": deep},
        {"@message": "9" * 5000},
        {"@log": "123456789012:g"},
        {"@message": None},
        record("g", span(f"call {arn} 123456789012", {"k 123456789012": 1})),
        record("g", span("c", {discover.completion_record.ATTRIBUTE: "{broken"})),
        record("g", span("c", {discover.completion_record.ATTRIBUTE: json.dumps({"answer": 1})})),
        record("g", {"body": {"role": ["user"], "name": {"x": 1}}, "name": ["gen_ai.choice"]}),
    ]
    summary = discover.summarize(records, MARKERS, "s-1")
    text = json.dumps(summary)
    assert "123456789012" not in text and "arn:aws" not in text
    assert summary["span_names"] == {discover.OTHER: 1, "c": 2}
    assert summary["unparsed_records"] >= 3
    bad = {"session_matches": False, "status": None, "segments": None, "observations": None}
    assert summary["completion_records"] == [bad, bad]


def test_completion_for_another_session_does_not_match():
    summary = discover.summarize([record(GROUP, completion_span("other"))], MARKERS, "s-1")
    assert summary["completion_records"][0]["session_matches"] is False


def test_oversize_total_is_flagged():
    big = record("g", "x" * (discover.LIMIT_BYTES + 1))
    summary = discover.summarize([big], MARKERS, "s")
    assert summary["within_evaluator_limit"] is False


class FakeLogs:
    def __init__(self, statuses, rows):
        self.statuses, self.rows, self.started = list(statuses), rows, None

    def start_query(self, **kwargs):
        self.started = kwargs
        return {"queryId": "q"}

    def get_query_results(self, queryId):
        status = self.statuses.pop(0)
        return {"status": status, "results": self.rows}


def test_query_returns_rows_without_pointer_and_refuses_unsafe_ids(monkeypatch):
    monkeypatch.setattr(discover.time, "sleep", lambda _: None)
    rows = [[{"field": "@message", "value": "m"}, {"field": "@ptr", "value": "p"}]]
    logs = FakeLogs(["Running", "Complete"], rows)
    start = datetime(2026, 1, 1, tzinfo=UTC)
    got = discover.query(logs, ["g"], "t" * 32, "s" * 16, start)
    assert got.rows == [{"@message": "m"}] and got.truncated == []
    assert logs.started["limit"] == discover.QUERY_LIMIT
    with pytest.raises(ValueError):
        discover.query(logs, ["g"], 't" or "1', "s" * 16, start)
    with pytest.raises(RuntimeError, match="Failed"):
        discover.query(FakeLogs(["Failed"], []), ["g"], "t" * 32, "s" * 16, start)


class WindowLogs:
    """Rows are (timestamp, id); a query returns those in its window, up to its limit."""

    def __init__(self, stamps):
        self.stamps, self.windows, self.stopped = stamps, [], []
        self.pending = {}

    def start_query(self, startTime, endTime, limit, **_):
        self.windows.append((startTime, endTime))
        key = f"q{len(self.windows)}"
        hits = [(i, ts) for i, ts in enumerate(self.stamps) if startTime <= ts <= endTime]
        self.pending[key] = hits[:limit]
        return {"queryId": key}

    def get_query_results(self, queryId):
        rows = [
            [
                {"field": "@message", "value": f"m{i}"},
                {"field": "@ptr", "value": f"p{i}"},
            ]
            for i, _ in self.pending[queryId]
        ]
        return {"status": "Complete", "results": rows}

    def stop_query(self, queryId):
        self.stopped.append(queryId)


def test_query_splits_the_window_when_the_row_limit_is_hit(monkeypatch):
    monkeypatch.setattr(discover.time, "sleep", lambda _: None)
    monkeypatch.setattr(discover, "QUERY_LIMIT", 4)
    logs = WindowLogs([1_000_000 + n for n in range(10)])
    start = datetime.fromtimestamp(1_000_000, UTC)
    got = discover.query(logs, ["g"], "t" * 32, "s" * 16, start, start + timedelta(seconds=15))
    assert sorted(r["@message"] for r in got.rows) == sorted(f"m{i}" for i in range(10))
    assert got.truncated == [] and len(logs.windows) > 1


def test_query_keeps_rows_and_reports_windows_at_max_depth(monkeypatch):
    monkeypatch.setattr(discover.time, "sleep", lambda _: None)
    monkeypatch.setattr(discover, "QUERY_LIMIT", 4)
    monkeypatch.setattr(discover, "MAX_SPLIT_DEPTH", 2)
    logs = WindowLogs([1_000_000] * 10)
    start = datetime.fromtimestamp(1_000_000, UTC)
    got = discover.query(logs, ["g"], "t" * 32, "s" * 16, start, start + timedelta(seconds=15))
    assert len(got.rows) == 4 and len(got.truncated) == 1
    assert got.truncated[0][0] <= 1_000_000 <= got.truncated[0][1]


def test_query_stops_the_query_at_the_deadline(monkeypatch):
    monkeypatch.setattr(discover.time, "sleep", lambda _: None)
    monkeypatch.setattr(discover, "QUERY_WAIT_SECONDS", -1)
    logs = WindowLogs([])
    logs.get_query_results = lambda queryId: {"status": "Running", "results": []}
    with pytest.raises(RuntimeError, match="stopped"):
        discover.query(logs, ["g"], "t" * 32, "s" * 16, datetime.now(UTC))
    assert logs.stopped == ["q1"]


class FakeS3:
    def __init__(self, objects, page=1):
        self.objects, self.page, self.puts = objects, page, []

    def put_object(self, **kwargs):
        self.puts.append(kwargs)

    def list_objects_v2(self, Bucket, Prefix, ContinuationToken=None):
        keys = sorted(self.objects)
        start = int(ContinuationToken or 0)
        chunk = keys[start : start + self.page]
        more = start + self.page < len(keys)
        return {
            "Contents": [{"Key": k} for k in chunk],
            "IsTruncated": more,
            "NextContinuationToken": str(start + self.page) if more else None,
        }

    def get_object(self, Bucket, Key):
        return {"Body": io.BytesIO(self.objects[Key])}


SESSION = "0b1c2d3e-4f50-4162-8374-95a6b7c8d9e0"


def echo_event(session=SESSION, extra=""):
    spans = [
        {"name": "chat", "attributes": {"session.id": session}},
        {"name": "x", "attributes": {"note": MARKERS["answer"] + extra}},
    ]
    return json.dumps({"evaluationLevel": "SESSION", "evaluationInput": {"sessionSpans": spans}})


def test_echoes_summarize_every_page_and_skip_other_sessions():
    objects = {
        "echo/a/1.json": echo_event().encode(),
        "echo/a/2.json": echo_event("other").encode(),
        "echo/a/3.json": b"not json s-1",
        "echo/a/4.json": echo_event().encode(),
    }
    archive = {"ArchiveBucket": "b"}
    found = discover.echoes(FakeS3(objects, page=1), archive, {SESSION: MARKERS})
    assert len(found) == 2
    first = found[0]
    assert first["evaluation_level"] == "SESSION"
    assert first["session_id"] == SESSION
    assert first["event_keys"] == ["evaluationInput", "evaluationLevel"]
    assert first["summary"]["records_with_session_attribute"] == 1
    assert first["summary"]["markers"]["answer"] == {"other": 1}
    assert MARKERS["answer"] not in json.dumps(found)


class FakeAgentCore:
    def __init__(self, response=None, error=None):
        self.response, self.error, self.calls = response, error, []

    def evaluate(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return self.response


class FakeSession:
    def __init__(self, client):
        self.fake = client

    def client(self, name):
        assert name == "bedrock-agentcore"
        return self.fake


def test_on_demand_sends_parsed_records_and_drops_the_explanation():
    response = {
        "evaluationResults": [
            {"label": "RECEIVED", "value": 2.0, "explanation": "stored as echo/secret-key"}
        ]
    }
    agent = FakeAgentCore(response)
    records = [record("g", span("a")), record("g", "not json"), record("g", span("b"))]
    result = discover.on_demand(FakeSession(agent), "ev-1", records)
    assert result == {
        "label": "RECEIVED",
        "value": 2.0,
        "errorCode": None,
        "spans_sent": 2,
    }
    assert agent.calls[0]["evaluatorId"] == "ev-1"
    assert [s["name"] for s in agent.calls[0]["evaluationInput"]["sessionSpans"]] == ["a", "b"]


def test_on_demand_reports_errors_and_oversize_without_content():
    error = discover.ClientError({"Error": {"Code": "ValidationException"}}, "Evaluate")
    result = discover.on_demand(
        FakeSession(FakeAgentCore(error=error)), "e", [record("g", span("a"))]
    )
    assert result == {"spans_sent": 1, "error": "ValidationException"}
    throttled = discover.ClientError({"Error": {"Code": "ThrottlingException"}}, "Evaluate")
    kept = discover.on_demand(
        FakeSession(FakeAgentCore(error=throttled)), "e", [record("g", span("a"))]
    )
    assert kept["error"] == "ThrottlingException"
    empty = discover.on_demand(FakeSession(FakeAgentCore({"evaluationResults": []})), "e", [])
    assert empty["spans_sent"] == 0 and empty["label"] is None
    big = [record("g", span("a", {"k": "x" * (discover.LIMIT_BYTES + 1)}))]
    skipped = discover.on_demand(FakeSession(FakeAgentCore()), "e", big)
    assert skipped["spans_sent"] == 0 and "limit" in skipped["skipped"]


def test_keep_private_writes_owner_only_file_and_encrypted_archive(monkeypatch, tmp_path):
    monkeypatch.setattr(discover, "STATE", tmp_path)
    s3 = FakeS3({})
    archive = {"ArchiveBucket": "bucket", "ArchiveKeyArn": "key-arn"}
    discover.keep_private(s3, archive, "req-12345", "skill", [{"@message": "m"}])
    path = tmp_path / "phase0/discovery/req-12345/skill.jsonl"
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    assert json.loads(path.read_text()) == {"@message": "m"}
    put = s3.puts[0]
    assert put["Key"] == "phase0/discovery/req-12345/skill.jsonl"
    assert put["ServerSideEncryption"] == "aws:kms" and put["SSEKMSKeyId"] == "key-arn"


PROMPTS_PROBE = (
    "import sys; sys.path.insert(0, sys.argv[1]); import discover; "
    "discover.user_prompts(); print('strands' in sys.modules)"
)


def test_user_prompts_are_read_without_importing_the_adapter():
    prompts = discover.user_prompts()
    assert set(prompts) == {"midweek", "friday", "superbowl"}
    # A fresh interpreter, because other test modules import Strands into this process.
    done = subprocess.run(  # noqa: S603 - this interpreter, a fixed probe, no shell
        [sys.executable, "-c", PROMPTS_PROBE, str(ROOT / "experiments/managed-evaluation")],
        capture_output=True,
        text=True,
        check=True,
    )
    assert done.stdout.strip() == "False"


def test_on_demand_records_only_the_error_code_never_the_message():
    response = {
        "evaluationResults": [
            {
                "errorCode": "BadRequest",
                "errorMessage": "explains echo/secret-key " + "AKIA" + "ABCDEFGHIJKLMNOP",
            }
        ]
    }
    result = discover.on_demand(FakeSession(FakeAgentCore(response)), "e", [record("g", span("a"))])
    assert result["errorCode"] == "BadRequest" and "errorMessage" not in result
    assert "secret" not in json.dumps(result)


def test_group_names_and_free_text_names_never_reach_the_summary():
    group = "/aws/bedrock-agentcore/runtimes/agenteats_mee-AbCdEf1234-DEFAULT"
    key = "AKIA" + "ABCDEFGHIJKLMNOP"
    answer = MARKERS["answer"]
    line = {
        "name": f"{answer} {key}",
        "attributes": {f"{answer} key": 1, key: 2, "ok.key": 3},
        "events": [{"name": f"event {answer}"}],
        "resource": {"attributes": {"service.name": f"svc {answer}"}},
    }
    records = [record(group, line), record("aws/spans", span("good.name"))]
    summary = discover.summarize(records, MARKERS, "s-1", group)
    text = json.dumps(summary)
    for leaked in (answer, key, "AbCdEf1234", "agenteats_mee", "Checkout"):
        assert leaked not in text
    assert summary["records_by_group"] == {"runtime": 1, "spans": 1}
    assert summary["span_names"] == {discover.OTHER: 1, "good.name": 1}
    assert summary["attribute_keys"] == {discover.OTHER: 2, "ok.*": 1}
    assert summary["secrets_in_names"]["aws_access_key_id"] == 1
    other = discover.summarize([record("/other/group", span("x"))], MARKERS, "s", group)
    assert other["records_by_group"] == {"other": 1}


def test_markers_are_found_in_double_escaped_json_bodies():
    answer = 'He said "stop" at the café \u2014 / done'
    markers = {"answer": answer, "skill": "", "system_prompt": "", "user_prompt": ""}
    inner = json.dumps({"output": answer})
    outer = json.dumps({"output": inner})
    body = {"body": {"message": outer, "other": "[1,"}, "traceId": "t"}
    summary = discover.summarize([record(GROUP, body)], markers, "s", GROUP)
    assert summary["markers"]["answer"] == {"runtime": 1}
    assert answer not in json.dumps(summary)
    none = {"answer": "never present here", "skill": "", "system_prompt": "", "user_prompt": ""}
    assert discover.summarize([record(GROUP, body)], none, "s", GROUP)["markers"]["answer"] == {}


def test_more_secret_shapes_are_counted_once_each():
    token = "FwoGZXIvYXdz" + "A" * 40
    text = f"Authorization: Bearer abcdefgh12345678 aws_session_token={token}"
    summary = discover.summarize([record(GROUP, {"note": text})], MARKERS, "s")
    secrets = summary["secrets"]
    assert secrets["bearer_token"] == 1 and secrets["authorization_header"] == 1
    assert secrets["session_token_assignment"] == 1 and secrets["aws_session_token"] == 1
    assert token not in json.dumps(summary)


def test_secrets_in_nested_json_are_not_counted_twice():
    key = "AKIA" + "ABCDEFGHIJKLMNOP"
    nested = json.dumps({"note": json.dumps({"k": key})})
    summary = discover.summarize([record(GROUP, {"body": nested})], MARKERS, "s")
    assert summary["secrets"]["aws_access_key_id"] == 1


def test_session_attribute_must_equal_the_session_exactly():
    longer = span("chat", {"session.id": "s-10"})
    summary = discover.summarize([record(GROUP, longer)], MARKERS, "s-1")
    assert summary["records_with_session_attribute"] == 0


def test_keep_private_tightens_an_existing_wider_file(monkeypatch, tmp_path):
    monkeypatch.setattr(discover, "STATE", tmp_path)
    path = tmp_path / "phase0/discovery/req-12345/skill.jsonl"
    path.parent.mkdir(parents=True)
    path.write_text("old")
    path.chmod(0o644)
    archive = {"ArchiveBucket": "bucket", "ArchiveKeyArn": "key-arn"}
    discover.keep_private(FakeS3({}), archive, "req-12345", "skill", [{"@message": "m"}])
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    assert "old" not in path.read_text()


def test_rows_seen_in_two_slices_are_kept_once():
    rows = [
        {"@message": "a", "@ptr": "1"},
        {"@message": "a", "@ptr": "1"},
        {"@message": "b"},
        {"@message": "b"},
        {"@message": "c", "@ptr": "2"},
    ]
    assert discover._unique(rows) == [{"@message": "a"}, {"@message": "b"}, {"@message": "c"}]


SUFFIX = "AbCdEf1234"
RUNTIME_ID = f"agenteats_mee-{SUFFIX}"
ACCOUNT = "123456789012"
RUNTIME_GROUP = f"/aws/bedrock-agentcore/runtimes/{RUNTIME_ID}-DEFAULT"
OUTPUTS = {"RuntimeId": RUNTIME_ID, "RuntimeLogGroup": RUNTIME_GROUP}


def scrub():
    return discover.Scrub.for_runtime(OUTPUTS, ACCOUNT)


def test_scrub_holds_the_runtime_id_its_suffix_and_the_account():
    assert scrub().identifiers == (RUNTIME_ID.lower(), SUFFIX.lower(), ACCOUNT)


def consistent(runtime_id):
    group = f"/aws/bedrock-agentcore/runtimes/{runtime_id}-DEFAULT"
    return {"RuntimeId": runtime_id, "RuntimeLogGroup": group}


@pytest.mark.parametrize(
    "outputs",
    [
        {},
        {"RuntimeLogGroup": RUNTIME_GROUP},
        {**OUTPUTS, **consistent("agenteats_mee-short")},
        {**OUTPUTS, **consistent("other-AbCdEf1234")},
        {**OUTPUTS, **consistent(RUNTIME_ID + "x")},
        {**OUTPUTS, "RuntimeId": 7},
        {**OUTPUTS, "RuntimeLogGroup": ""},
        {**OUTPUTS, "RuntimeLogGroup": None},
        {**OUTPUTS, "RuntimeLogGroup": RUNTIME_GROUP + "/x"},
        {**OUTPUTS, "RuntimeLogGroup": RUNTIME_GROUP.replace(SUFFIX, "ZzZzZzZz99")},
    ],
)
def test_malformed_outputs_are_refused(outputs):
    with pytest.raises(ValueError, match=r"runtime-outputs\.json"):
        discover.Scrub.for_runtime(outputs, ACCOUNT)


def test_main_refuses_malformed_outputs_before_any_query(monkeypatch, tmp_path):
    state = tmp_path
    (state / "comparisons").mkdir()
    (state / "comparisons" / "req-00001.json").write_text(
        json.dumps({"report": {"scenario": "midweek", "exported_at": "2026-01-01T00:00:00+00:00"}})
    )
    (state / "runtime-outputs.json").write_text(
        json.dumps({"RuntimeId": RUNTIME_ID, "RuntimeLogGroup": ""})
    )
    sts = type("Sts", (), {"get_caller_identity": lambda self: {"Account": ACCOUNT}})()
    calls = []

    class Session:
        region_name = "us-east-1"

        def client(self, name):
            calls.append(name)
            return sts

    monkeypatch.setattr(discover, "STATE", state)
    monkeypatch.setattr(discover.boto3, "Session", Session)
    monkeypatch.setattr(discover.guards, "require_region", lambda _: None)
    monkeypatch.setattr(discover.guards, "require_account", lambda *_: None)
    monkeypatch.setattr(sys, "argv", ["discover.py", "req-00001"])
    with pytest.raises(ValueError, match="RuntimeLogGroup"):
        discover.main()
    assert calls == ["sts"]


def test_known_identifiers_never_reach_the_summary():
    arn = "ARN:AWS:iam::" + ACCOUNT + ":role/x"
    hostile = [
        f"acct_{ACCOUNT}",
        f"a{ACCOUNT}",
        f"/runtimes/{RUNTIME_ID}/invocations",
        f"x.{RUNTIME_ID.upper()}.y",
        f"invoke/{SUFFIX}",
        f"invoke/{SUFFIX.lower()}",
        arn,
    ]
    records = []
    for name in hostile:
        line = span(name, {name: 1}, [{"name": name}])
        line["resource"] = {"attributes": {"service.name": name}}
        records.append(record("aws/spans", line))
    summary = discover.summarize(records, MARKERS, "s-1", RUNTIME_GROUP, scrub())
    text = json.dumps(summary).lower()
    for leaked in (ACCOUNT, RUNTIME_ID.lower(), SUFFIX.lower(), "arn:aws", "invocations"):
        assert leaked not in text
    assert summary["span_names"] == {discover.OTHER: len(hostile)}
    assert summary["attribute_keys"] == {discover.OTHER: len(hostile)}
    assert summary["event_names"] == {discover.OTHER: len(hostile)}


def test_the_scrub_alone_rejects_namespaced_keys_and_events_with_identifiers():
    names = [
        f"aws.acct_{ACCOUNT}",
        f"agenteats.{SUFFIX.lower()}",
        f"agenteats.{RUNTIME_ID.lower()}",
    ]
    assert all(
        discover.NAMESPACED.fullmatch(n) and n.startswith(discover.KNOWN_PREFIXES)
        for n in names[:2]
    )
    line = span("c", {n: 1 for n in names}, [{"name": n} for n in names])
    records = [record("aws/spans", line)]
    clean = discover.summarize(records, MARKERS, "s", None, scrub())
    assert clean["attribute_keys"] == {discover.OTHER: 3}
    assert clean["event_names"] == {discover.OTHER: 3}
    unscrubbed = discover.summarize(records, MARKERS, "s", None)
    assert unscrubbed["attribute_keys"].get(f"agenteats.{SUFFIX.lower()}") == 1


def test_the_runtime_name_alone_is_not_secret():
    line = span("agenteats_mee.work", {"agenteats_mee.k": 1})
    line["resource"] = {"attributes": {"service.name": "agenteats_mee.DEFAULT"}}
    summary = discover.summarize([record("aws/spans", line)], MARKERS, "s", None, scrub())
    assert summary["span_names"] == {"agenteats_mee.work": 1}
    assert summary["service_name_matches_experiment"] is True


def test_account_pattern_ignores_longer_digit_runs_and_matches_arns_in_any_case():
    assert discover.SENSITIVE.search("a" + ACCOUNT)
    assert not discover.SENSITIVE.search("1" + ACCOUNT)
    assert discover.SENSITIVE.search("ARN:aws:s3:::bucket")


def test_service_names_are_reported_as_a_boolean_and_a_count_only():
    def service(name):
        line = span("c")
        line["resource"] = {"attributes": {"service.name": name}}
        return record("aws/spans", line)

    ok = discover.summarize([service("agenteats_mee.DEFAULT")] * 2, MARKERS, "s", None, scrub())
    assert ok["service_name_matches_experiment"] is True and ok["service_name_count"] == 1
    two = [service("agenteats_mee.DEFAULT"), service("other.svc")]
    mixed = discover.summarize(two, MARKERS, "s", None, scrub())
    assert mixed["service_name_matches_experiment"] is False and mixed["service_name_count"] == 2
    none = discover.summarize([record("aws/spans", span("c"))], MARKERS, "s", None, scrub())
    assert none["service_name_matches_experiment"] is False and none["service_name_count"] == 0
    assert "other.svc" not in json.dumps(mixed)


def test_attribute_keys_and_events_follow_the_two_tier_policy():
    attributes = {
        "gen_ai.operation.name": 1,
        "session.id": 1,
        "acme.custom.thing": 1,
        "acme.other": 1,
        "Yes": 1,
        "SELECT": 1,
        "ok": 1,
        "Has.Upper": 1,
    }
    line = span("c", attributes, [{"name": "exception.message"}, {"name": "acme.event"}])
    line["events"].append({"name": "SELECT"})
    summary = discover.summarize([record("aws/spans", line)], MARKERS, "s-1", None, scrub())
    assert summary["attribute_keys"] == {
        "gen_ai.operation.name": 1,
        "session.id": 1,
        "acme.*": 2,
        discover.OTHER: 4,
    }
    assert summary["event_names"] == {"exception.message": 1, "acme.*": 1, discover.OTHER: 1}


def test_span_names_keep_the_safe_gate_and_cap_distinct_names(monkeypatch):
    monkeypatch.setattr(discover, "MAX_SPAN_NAMES", 3)
    names = ["a", "a", "a", "b", "b", "c", "d", "e", "free text"]
    records = [record("aws/spans", span(n)) for n in names]
    summary = discover.summarize(records, MARKERS, "s")
    assert summary["span_names"] == {"a": 3, "b": 2, "c": 1, discover.OTHER: 3}


def test_on_demand_result_is_gated_by_shape_and_identifiers():
    def result(**fields):
        agent = FakeAgentCore({"evaluationResults": [fields]})
        return discover.on_demand(FakeSession(agent), "e", [], scrub())

    ok = result(label="RECEIVED", value=2.5)
    assert ok["label"] == "RECEIVED" and ok["value"] == 2.5
    assert result(label="Yes please", value="text")["label"] == discover.OTHER
    assert result(label="X" * 33)["label"] == discover.OTHER
    assert result(label="X", value="text")["value"] is None
    assert result(label="X", value=True)["value"] is None
    assert result(label="X", errorCode=f"E_{ACCOUNT}")["errorCode"] == discover.OTHER


def test_aws_error_codes_are_reported_but_identifiers_are_not():
    def code_of(code):
        agent = FakeAgentCore({"evaluationResults": [{"label": "X", "errorCode": code}]})
        return discover.on_demand(FakeSession(agent), "e", [], scrub())["errorCode"]

    for code in ("ValidationException", "AccessDeniedException", "ThrottlingException"):
        assert code_of(code) == code
    for bad in (f"Err{ACCOUNT}", "Validation Exception", f"Err{SUFFIX}", "X" * 65, "BAD_REQUEST"):
        assert code_of(bad) == discover.OTHER


def test_error_code_holding_a_letters_only_runtime_suffix_is_withheld():
    letters = "QrStUvWxYz"
    scrubber = discover.Scrub.for_runtime(consistent(f"agenteats_mee-{letters}"), ACCOUNT)
    agent = FakeAgentCore({"evaluationResults": [{"label": "X", "errorCode": f"Err{letters}"}]})
    result = discover.on_demand(FakeSession(agent), "e", [], scrubber)
    assert result["errorCode"] == discover.OTHER


def test_client_error_codes_are_reported_but_identifiers_are_not():
    def code_of(code):
        error = discover.ClientError({"Error": {"Code": code}}, "Evaluate")
        agent = FakeAgentCore(error=error)
        return discover.on_demand(FakeSession(agent), "e", [], scrub())["error"]

    assert code_of("ValidationException") == "ValidationException"
    assert code_of(f"Err{ACCOUNT}") == discover.OTHER


def test_row_status_is_limited_to_the_backends_values():
    assert discover._status("COMPLETED") == "COMPLETED"
    assert discover._status("NOT_RUN") == "NOT_RUN"
    assert discover._status("INTERRUPTED") == "INTERRUPTED"
    assert discover._status("RUNNING") == discover.OTHER
    assert discover._status(f"ERROR {ACCOUNT}") == discover.OTHER
    assert discover._status(None) == discover.OTHER


def test_echo_session_ids_and_levels_are_gated():
    odd = f"not-a-uuid-{ACCOUNT}"
    event = json.dumps({"evaluationLevel": f"SESSION {ACCOUNT}", "x": odd})
    found = discover.echoes(
        FakeS3({"echo/a.json": event.encode()}), {"ArchiveBucket": "b"}, {odd: MARKERS}
    )
    assert found[0]["session_id"] == discover.OTHER
    assert found[0]["evaluation_level"] == discover.OTHER
    plain = json.dumps({"evaluationLevel": "EVIL_LEVEL", "x": SESSION})
    found = discover.echoes(
        FakeS3({"echo/a.json": plain.encode()}), {"ArchiveBucket": "b"}, {SESSION: MARKERS}
    )
    assert found[0]["evaluation_level"] == discover.OTHER
    assert ACCOUNT not in json.dumps(found)


def test_completion_status_and_arm_keys_are_gated():
    for status, expected in (
        ("COMPLETED", "COMPLETED"),
        ("ERROR", "ERROR"),
        ("RUNNING", discover.OTHER),
        (f"E {ACCOUNT}", discover.OTHER),
    ):
        span_ = completion_span()
        value = json.loads(span_["attributes"][discover.completion_record.ATTRIBUTE])
        value["status"] = status
        span_["attributes"][discover.completion_record.ATTRIBUTE] = json.dumps(value)
        summary = discover.summarize([record(GROUP, span_)], MARKERS, "s-1")
        assert summary["completion_records"][0]["status"] == expected
    assert discover._enum("baseline", discover.ARMS) == "baseline"
    assert discover._enum(f"arm {ACCOUNT}", discover.ARMS) == discover.OTHER


def test_echo_summaries_use_the_scrub():
    event = json.dumps(
        {
            "evaluationLevel": f"L_{ACCOUNT}",
            "evaluationInput": {
                "sessionSpans": [{"name": RUNTIME_ID, "attributes": {"session.id": "s-1"}}]
            },
            "key_" + RUNTIME_ID: 1,
        }
    )
    found = discover.echoes(
        FakeS3({"echo/a.json": event.encode()}), {"ArchiveBucket": "b"}, {"s-1": MARKERS}, scrub()
    )
    text = json.dumps(found)
    assert ACCOUNT not in text and RUNTIME_ID not in text


def test_halves_share_the_middle_so_a_boundary_row_is_not_lost(monkeypatch):
    monkeypatch.setattr(discover.time, "sleep", lambda _: None)
    monkeypatch.setattr(discover, "QUERY_LIMIT", 4)
    logs = WindowLogs([1_000_000 + n for n in (0, 0, 0, 5, 5, 5, 10)] + [1_000_007])
    start = datetime.fromtimestamp(1_000_000, UTC)
    got = discover.query(logs, ["g"], "t" * 32, "s" * 16, start, start + timedelta(seconds=10))
    assert len(got.rows) == 8 and got.truncated == []
    middles = {w for w in logs.windows if w[0] == 1_000_005 or w[1] == 1_000_005}
    assert any(w[1] == 1_000_005 for w in middles) and any(w[0] == 1_000_005 for w in middles)


def test_query_budget_keeps_rows_and_lists_the_remaining_windows(monkeypatch):
    monkeypatch.setattr(discover.time, "sleep", lambda _: None)
    monkeypatch.setattr(discover, "QUERY_LIMIT", 4)
    monkeypatch.setattr(discover, "QUERY_BUDGET", 3)
    logs = WindowLogs([1_000_000 + n for n in range(16)])
    start = datetime.fromtimestamp(1_000_000, UTC)
    got = discover.query(logs, ["g"], "t" * 32, "s" * 16, start, start + timedelta(seconds=15))
    assert len(logs.windows) == 3
    assert got.truncated and got.rows
    assert len(got.rows) < 16


def test_time_budget_stops_further_queries(monkeypatch):
    monkeypatch.setattr(discover.time, "sleep", lambda _: None)
    monkeypatch.setattr(discover, "TIME_BUDGET_SECONDS", -1)
    logs = WindowLogs([1_000_000])
    start = datetime.fromtimestamp(1_000_000, UTC)
    got = discover.query(logs, ["g"], "t" * 32, "s" * 16, start, start + timedelta(seconds=5))
    assert logs.windows == [] and got.rows == [] and len(got.truncated) == 1


def test_ptr_missing_is_flagged_when_a_real_row_has_no_pointer(monkeypatch):
    monkeypatch.setattr(discover.time, "sleep", lambda _: None)
    start = datetime(2026, 1, 1, tzinfo=UTC)
    with_ptr = [[{"field": "@message", "value": "m"}, {"field": "@ptr", "value": "p"}]]
    assert (
        discover.query(
            FakeLogs(["Complete"], with_ptr), ["g"], "t" * 32, "s" * 16, start
        ).ptr_missing
        is False
    )
    without = [[{"field": "@message", "value": "m"}], [{"field": "@message", "value": "m"}]]
    got = discover.query(FakeLogs(["Complete"], without), ["g"], "t" * 32, "s" * 16, start)
    assert got.ptr_missing is True and got.rows == [{"@message": "m"}]


def test_the_system_prompt_marker_is_in_the_agents_prompt():
    source = ROOT / "agents/agenteats-dba-agent/src/environment/apg_investigation_agent.py"
    assert discover.SYSTEM_PROMPT_MARKER in source.read_text()


def summary_of(value, group=GROUP, runtime=GROUP):
    return discover.summarize([record(group, value)], MARKERS, "s-1", runtime)


def test_secret_keys_are_counted_by_category_in_flat_json():
    secret = "wJalrXUtnFEMI" + "K7MDENGbPxRfiCYEXAMPLEKEY"
    summary = summary_of({"password": "hunter2", "aws_secret_access_key": secret, "ok": "x"})
    assert summary["secret_keys"] == {"password": 1, "secret_access_key": 1}
    text = json.dumps(summary)
    assert "hunter2" not in text and secret not in text


def test_secret_keys_are_found_with_spaces_around_the_colon_by_key_and_by_pattern():
    message = '{"Password" : "hunter2", "aws_secret_access_key"  :  "abc"}'
    summary = discover.summarize([record(GROUP, message)], MARKERS, "s-1", GROUP)
    assert summary["secret_keys"] == {"password": 1, "secret_access_key": 1}
    assert summary["secrets"]["password_assignment"] == 1
    assert summary["secrets"]["aws_secret_key_assignment"] == 1
    plain = "config: password : hunter2"
    unparsed = discover.summarize([record(GROUP, plain)], MARKERS, "s-1", GROUP)
    assert unparsed["secrets"]["password_assignment"] == 1


def test_secret_keys_are_found_in_nested_objects_and_separators_are_normalized():
    value = {"config": {"db": {"Passwd": "x"}, "auth": [{"API-Key": "k"}, {"Client Secret": "c"}]}}
    summary = summary_of(value)
    assert summary["secret_keys"] == {"password": 1, "api_key": 1, "client_secret": 1}


def test_secret_keys_are_found_in_stringified_json_one_and_two_levels_down():
    one = {"body": json.dumps({"session_token": "t" * 30})}
    assert summary_of(one)["secret_keys"] == {"session_token": 1}
    inner = json.dumps({"headers": {"refresh_token": "r" * 20, "id_token": "i" * 20}})
    two = {"body": json.dumps({"payload": inner})}
    assert summary_of(two)["secret_keys"] == {"refresh_token": 1, "id_token": 1}
    assert "r" * 20 not in json.dumps(summary_of(two))


def test_authorization_header_objects_count_under_authorization():
    bearer = "Bearer " + "abcdefgh12345678"
    value = {"request": {"headers": {"Authorization": bearer, "Accept": "*/*"}}}
    summary = summary_of(value)
    assert summary["secret_keys"] == {"authorization": 1}
    assert summary["secrets"]["bearer_token"] == 1
    assert "abcdefgh" not in json.dumps(summary)


def test_usage_token_counts_and_empty_values_are_not_secret_keys():
    benign = {
        "token_count": 5,
        "tokens": {"input": 3},
        "usage": {"input_tokens": 10, "outputTokens": 2, "total_tokens": 12},
        "password": "",
        "secret": {},
        "api_key": None,
        "token": False,
        "credentials": [],
    }
    assert summary_of(benign)["secret_keys"] == {}


def test_secret_key_values_count_when_they_are_numbers_or_objects():
    value = {"token": 123456, "credentials": {"user": "u"}, "private_key": "k" * 40}
    summary = summary_of(value)
    assert summary["secret_keys"] == {"token": 1, "credentials": 1, "private_key": 1}


def test_secret_keys_match_the_last_dotted_segment_only():
    value = {"http.request.header.authorization": "x", "gen_ai.usage.input_tokens": 4}
    assert summary_of(value)["secret_keys"] == {"authorization": 1}


def test_secret_key_scan_covers_each_decoded_object_once():
    value = {"a": {"password": "x"}, "b": json.dumps({"password": "y"})}
    assert summary_of(value)["secret_keys"] == {"password": 2}


CONTINUATION = "Next, recycle the pooled connections and verify after a restart."


def test_message_attributes_in_a_shared_group_are_content_without_any_marker():
    chat = span(
        "chat", {"gen_ai.output.messages": [{"role": "assistant", "content": CONTINUATION}]}
    )
    summary = summary_of(chat, "aws/spans")
    assert summary["markers"]["answer"] == {}
    assert summary["content_fields_by_group"] == {"spans": {"gen_ai.output.messages": 1}}
    assert summary["content_in_shared_groups"] == {"gen_ai.output.messages": 1}
    assert CONTINUATION not in json.dumps(summary)


def test_role_tagged_bodies_in_a_shared_group_are_content():
    body = {"body": json.dumps({"role": "assistant", "content": CONTINUATION}), "traceId": "t"}
    summary = summary_of(body, "/some/other/group")
    assert summary["content_fields_by_group"] == {
        "other": {"body.role:assistant": 1, "body.content": 1}
    }
    assert summary["content_in_shared_groups"] == {"body.role:assistant": 1, "body.content": 1}


def test_message_events_and_system_instructions_are_content():
    line = span(
        "chat",
        {"gen_ai.system_instructions": "x", "gen_ai.prompt": "p", "gen_ai.completion": "c"},
        [{"name": "gen_ai.user.message", "attributes": {}}, {"name": "gen_ai.choice"}],
    )
    summary = summary_of(line, "aws/spans")
    assert summary["content_in_shared_groups"] == {
        "gen_ai.system_instructions": 1,
        "gen_ai.prompt": 1,
        "gen_ai.completion": 1,
        "event:gen_ai.user.message": 1,
        "event:gen_ai.choice": 1,
    }
    logged = {"attributes": {"event.name": "gen_ai.assistant.message"}, "body": {"x": 1}}
    assert summary_of(logged, "aws/spans")["content_in_shared_groups"] == {
        "event:gen_ai.assistant.message": 1
    }


def test_content_in_the_runtime_group_is_reported_but_not_shared():
    body = {"body": {"messages": [{"role": "user", "content": "q"}]}, "traceId": "t"}
    summary = summary_of(body)
    assert summary["content_fields_by_group"] == {
        "runtime": {"body.messages": 1, "body.role:user": 1, "body.content": 1}
    }
    assert summary["content_in_shared_groups"] == {}


def test_empty_message_fields_and_status_messages_are_not_content():
    line = span("chat", {"gen_ai.input.messages": [], "gen_ai.prompt": ""})
    line["status"] = {"code": "ERROR", "message": "ReadTimeout after 720 seconds"}
    line["body"] = {"content": "", "messages": [], "message": None, "role": "other"}
    summary = summary_of(line, "aws/spans")
    assert summary["content_in_shared_groups"] == {}
    assert summary["content_fields_by_group"] == {}


def test_tool_io_in_shared_groups_is_reported_separately_from_content():
    sql = "SELECT * FROM pg_stat_activity"
    tool = span(
        "execute_tool",
        {"gen_ai.tool.call.arguments": json.dumps({"sql": sql}), "gen_ai.tool.call.result": "rows"},
        [{"name": "gen_ai.tool.message"}],
    )
    body = {"body": {"role": "tool", "content": "rows"}}
    records = [record("aws/spans", tool), record("aws/spans", body), record(GROUP, tool)]
    summary = discover.summarize(records, MARKERS, "s-1", GROUP)
    assert summary["tool_io_in_shared_groups"] == {
        "gen_ai.tool.call.arguments": 1,
        "gen_ai.tool.call.result": 1,
        "event:gen_ai.tool.message": 1,
        "body.role:tool": 1,
        "body.content": 1,
    }
    assert summary["tool_io_by_group"]["runtime"] == {
        "gen_ai.tool.call.arguments": 1,
        "gen_ai.tool.call.result": 1,
        "event:gen_ai.tool.message": 1,
    }
    assert summary["content_in_shared_groups"] == {}
    assert sql not in json.dumps(summary)


def test_a_role_tool_body_is_tool_io_until_a_message_role_reopens_content():
    result = [{"type": "text", "content": "rows"}, {"role": "assistant", "message": "x"}]
    body = {"body": json.dumps({"role": "tool", "content": result})}
    summary = summary_of(body, "aws/spans")
    assert summary["tool_io_in_shared_groups"] == {"body.role:tool": 1, "body.content": 2}
    assert summary["content_in_shared_groups"] == {"body.role:assistant": 1, "body.message": 1}
    user = summary_of({"body": {"role": "user", "content": "q"}}, "aws/spans")
    assert user["content_in_shared_groups"] == {"body.role:user": 1, "body.content": 1}


def test_messages_and_message_events_inside_a_role_tool_body_are_content():
    wrapped = [
        {"role": role, "content": f"{role} text"} for role in ("system", "user", "assistant")
    ]
    event = {"event.name": "gen_ai.assistant.message", "content": "answer"}
    parts = [*wrapped, event, {"type": "text", "content": "rows"}]
    summary = summary_of({"body": json.dumps({"role": "tool", "content": parts})}, "aws/spans")
    assert summary["content_in_shared_groups"] == {
        "body.role:system": 1,
        "body.role:user": 1,
        "body.role:assistant": 1,
        "event:gen_ai.assistant.message": 1,
        "body.content": 4,
    }
    assert summary["tool_io_in_shared_groups"] == {"body.role:tool": 1, "body.content": 2}


OUTPUT = [{"role": "assistant", "content": CONTINUATION}]


@pytest.mark.parametrize(
    "value",
    [
        pytest.param(
            {"name": "gen_ai.tool.message", "attributes": {"gen_ai.output.messages": OUTPUT}},
            id="a-span",
        ),
        pytest.param(
            span("chat", {"x": {"name": "gen_ai.tool.message", "gen_ai.output.messages": OUTPUT}}),
            id="a-dict-inside-attributes",
        ),
        pytest.param(
            span(
                "chat",
                events=[
                    {
                        "name": "gen_ai.tool.message",
                        "attributes": {"gen_ai.output.messages": OUTPUT},
                    }
                ],
            ),
            id="an-entry-of-the-events-list",
        ),
    ],
)
def test_a_tool_message_name_never_hides_message_attributes(value):
    summary = summary_of(value, "aws/spans")
    assert summary["content_in_shared_groups"] == {"gen_ai.output.messages": 1}


@pytest.mark.parametrize(
    "value",
    [
        pytest.param(span("chat", {"role": "tool", "gen_ai.output.messages": OUTPUT}), id="flat"),
        pytest.param(
            span("chat", {"x": {"role": "tool", "gen_ai.output.messages": OUTPUT}}), id="nested"
        ),
    ],
)
def test_a_role_tool_outside_a_body_never_hides_message_attributes(value):
    summary = summary_of(value, "aws/spans")
    assert summary["content_in_shared_groups"] == {"gen_ai.output.messages": 1}
    assert summary["tool_io_in_shared_groups"] == {}


@pytest.mark.parametrize(
    "value",
    [
        pytest.param({"role": "tool", "body": {"content": CONTINUATION}}, id="role-above-the-body"),
        pytest.param(
            {"name": "gen_ai.tool.message", "body": {"content": CONTINUATION}},
            id="tool-message-name-on-the-record",
        ),
        pytest.param(
            {"body": {"name": "gen_ai.tool.message", "content": CONTINUATION}},
            id="tool-message-name-in-the-body",
        ),
    ],
)
def test_a_tool_scope_opens_only_where_it_belongs(value):
    summary = summary_of(value, "aws/spans")
    assert summary["content_in_shared_groups"] == {"body.content": 1}


def test_a_tool_record_holds_only_its_own_message_fields_as_tool_io():
    attributes = {
        "gen_ai.operation.name": "execute_tool",
        "gen_ai.prompt": "p",
        "gen_ai.completion": "c",
        "gen_ai.system_instructions": "s",
        "gen_ai.output.messages": OUTPUT,
    }
    events = [{"name": "gen_ai.user.message"}, {"name": "gen_ai.choice"}]
    summary = summary_of(span("execute_tool lookup", attributes, events), "aws/spans")
    assert summary["content_in_shared_groups"] == {
        "gen_ai.prompt": 1,
        "gen_ai.completion": 1,
        "gen_ai.system_instructions": 1,
        "event:gen_ai.user.message": 1,
    }
    assert summary["tool_io_in_shared_groups"] == {
        "gen_ai.output.messages": 1,
        "event:gen_ai.choice": 1,
    }


def full_coverage():
    return {"session": True, "trace": True, "queried_by": "trace+session"}


def exported(**overrides):
    found = {"answer": {"runtime": 1}, "skill": {}, "system_prompt": {}, "user_prompt": {}}
    base = {
        "records_by_group": {"runtime": 3, "spans": 2},
        "unparsed_by_group": {},
        "truncated": False,
        "ptr_missing": False,
        "content_in_shared_groups": {},
        "tool_io_in_shared_groups": {"gen_ai.tool.call.arguments": 2},
        "markers": found,
        "markers_outside_tool_io": found,
        "spans_records_with_trace": 2,
        "depth_bounded_by_group": {},
    }
    return {**base, **overrides}


RUNTIME_ROW = record(RUNTIME_GROUP, span("chat", {"session.id": "s-1"}))
SPANS_ROW = record("aws/spans", traced(span("invoke_agent", {"session.id": "s-1"})))


def arm_summary(records, trace=TRACE):
    """One arm's exported summary, as ``main`` builds it, with complete retrieval."""
    summary = discover.summarize(records, MARKERS, "s-1", RUNTIME_GROUP, trace_id=trace)
    return {**summary, "truncated": False, "ptr_missing": False}


@pytest.mark.parametrize(
    ("records", "status"),
    [
        pytest.param([RUNTIME_ROW], "COMPLETED", id="completed-with-no-spans-records"),
        pytest.param([RUNTIME_ROW], "ERROR", id="queried-by-trace-with-no-spans-records"),
        pytest.param([], "ERROR", id="no-records-so-no-spans-record-of-the-trace"),
        pytest.param([], "INTERRUPTED", id="interrupted-without-a-spans-record-of-the-trace"),
        pytest.param(
            [RUNTIME_ROW, SPANS_ROW, record("aws/spans", "{not json " + CONTINUATION)],
            "COMPLETED",
            id="unparsed-spans-record",
        ),
        pytest.param(
            [RUNTIME_ROW, SPANS_ROW, record("/some/other/group", "not json")],
            "COMPLETED",
            id="unparsed-other-record",
        ),
    ],
)
def test_isolated_needs_positive_evidence_from_the_shared_group(records, status):
    summary = arm_summary(records)
    assert summary["content_in_shared_groups"] == {}
    assert discover.isolation(summary, full_coverage(), status) == "unverified"


@pytest.mark.parametrize("status", ["COMPLETED", "ERROR"])
def test_parsed_runtime_and_spans_records_are_isolated(status):
    summary = arm_summary([RUNTIME_ROW, SPANS_ROW, record(RUNTIME_GROUP, "plain runtime line")])
    assert summary["unparsed_by_group"] == {"runtime": 1}
    assert discover.isolation(summary, full_coverage(), status) == "isolated"


def test_unparsed_records_are_counted_by_group():
    records = [record("aws/spans", "x"), record("aws/spans", "[1]"), record(RUNTIME_GROUP, "y")]
    summary = arm_summary([*records, SPANS_ROW])
    assert summary["unparsed_by_group"] == {"spans": 2, "runtime": 1}
    assert summary["unparsed_records"] == 3


def test_isolation_is_isolated_only_with_full_coverage_and_no_shared_content():
    assert discover.isolation(exported(), full_coverage(), "COMPLETED") == "isolated"
    violation = exported(content_in_shared_groups={"gen_ai.output.messages": 1})
    assert discover.isolation(violation, full_coverage(), "COMPLETED") == "violation"
    marker = exported(markers={"answer": {}, "skill": {"spans": 1}, "system_prompt": {}})
    assert discover.isolation(marker, full_coverage(), "COMPLETED") == "violation"
    no_markers = exported(markers={"answer": {}, "skill": {}, "system_prompt": {}})
    assert discover.isolation(no_markers, full_coverage(), "COMPLETED") == "isolated"


#: ``aws/spans`` records that match the query by the session ID, or not at all, and do not
#: carry the arm's trace as their top-level ``traceId``.
UNTRACED = {
    "foreign-trace": traced(span("invoke_agent", {"session.id": "s-1"}), "0" * 31 + "1"),
    "session-only-in-a-url": span("GET", {"url.full": "https://example.test/sessions/s-1/x"}),
    "empty-record": {},
    "empty-body": {"body": ""},
    "trace-below-the-top-level": span("invoke_agent", {"traceId": TRACE}),
    "trace-in-x-ray-form": traced(span("invoke_agent"), "1-68d00000-" + "a" * 24),
}


@pytest.mark.parametrize("value", list(UNTRACED.values()), ids=list(UNTRACED))
def test_isolated_needs_a_spans_record_that_carries_the_arms_trace(value):
    summary = arm_summary([RUNTIME_ROW, record("aws/spans", value)])
    assert summary["content_in_shared_groups"] == {}
    assert summary["spans_records_with_trace"] == 0
    assert discover.isolation(summary, full_coverage(), "COMPLETED") == "unverified"


def test_only_parsed_spans_records_count_toward_the_trace():
    elsewhere = [
        record(RUNTIME_GROUP, traced(span("chat"))),
        record("/some/other/group", traced(span("x"))),
        record("aws/spans", json.dumps(traced(span("x")))[:-1]),
    ]
    summary = arm_summary([*elsewhere, SPANS_ROW, SPANS_ROW])
    assert summary["spans_records_with_trace"] == 2
    assert arm_summary([SPANS_ROW], trace=None)["spans_records_with_trace"] == 0
    untraced = record("aws/spans", {**span("x"), "traceId": None})
    assert arm_summary([untraced], trace=None)["spans_records_with_trace"] == 0


@pytest.mark.parametrize("status", ["NOT_RUN", discover.OTHER, "RUNNING"])
def test_an_arm_with_a_status_outside_the_judged_ones_is_unverified(status):
    assert discover.isolation(exported(), full_coverage(), status) == "unverified"


@pytest.mark.parametrize("status", ["COMPLETED", "ERROR", "INTERRUPTED"])
def test_each_judged_status_can_be_isolated(status):
    assert discover.isolation(exported(), full_coverage(), status) == "isolated"


def nest(value, levels):
    for _ in range(levels):
        value = {"x": value}
    return value


def stringify(value, levels):
    for _ in range(levels):
        value = {"x": json.dumps(value)}
    return value


CHAT_ATTRIBUTES = {"gen_ai.output.messages": OUTPUT}
DEEP = {
    "past-the-walk-depth": nest(CHAT_ATTRIBUTES, 10),
    "past-the-json-depth": stringify(CHAT_ATTRIBUTES, 5),
}


@pytest.mark.parametrize("deep", list(DEEP.values()), ids=list(DEEP))
def test_a_shared_record_cut_by_a_depth_bound_is_unverified(deep):
    value = traced(span("invoke_agent", {"session.id": "s-1", "deep": deep}))
    summary = arm_summary([RUNTIME_ROW, SPANS_ROW, record("aws/spans", value)])
    assert summary["content_in_shared_groups"] == {}
    assert summary["depth_bounded_by_group"] == {"spans": 1}
    assert discover.isolation(summary, full_coverage(), "COMPLETED") == "unverified"
    shallow = traced(span("invoke_agent", {"deep": nest({"note": "x"}, 5)}))
    assert arm_summary([record("aws/spans", shallow)])["depth_bounded_by_group"] == {}


def test_a_runtime_record_cut_by_a_depth_bound_does_not_decide():
    deep = record(RUNTIME_GROUP, span("chat", {"deep": nest(CHAT_ATTRIBUTES, 10)}))
    summary = arm_summary([RUNTIME_ROW, SPANS_ROW, deep])
    assert summary["depth_bounded_by_group"] == {"runtime": 1}
    assert discover.isolation(summary, full_coverage(), "COMPLETED") == "isolated"


@pytest.mark.parametrize(
    ("arm", "coverage", "status"),
    [
        (exported(truncated=True), full_coverage(), "COMPLETED"),
        (exported(spans_records_with_trace=0), full_coverage(), "COMPLETED"),
        (exported(depth_bounded_by_group={"other": 1}), full_coverage(), "ERROR"),
        (exported(ptr_missing=True), full_coverage(), "COMPLETED"),
        (exported(), {"session": True, "trace": False, "queried_by": "session"}, "COMPLETED"),
        (None, {"session": False, "trace": False, "queried_by": "none"}, "ERROR"),
        (exported(records_by_group={"spans": 2}), full_coverage(), "COMPLETED"),
    ],
)
def test_incomplete_coverage_is_unverified(arm, coverage, status):
    assert discover.isolation(arm, coverage, status) == "unverified"


def test_an_arm_that_did_not_complete_may_have_no_runtime_records():
    arm = exported(records_by_group={"spans": 2})
    assert discover.isolation(arm, full_coverage(), "ERROR") == "isolated"


def test_a_violation_wins_over_unverified_coverage():
    arm = exported(truncated=True, content_in_shared_groups={"body.content": 1})
    assert discover.isolation(arm, full_coverage(), "COMPLETED") == "violation"
    assert (
        discover.overall_isolation(
            {"baseline": {"isolation": "unverified"}, "skill": {"isolation": "violation"}}
        )
        == "violation"
    )
    assert (
        discover.overall_isolation(
            {"baseline": {"isolation": "isolated"}, "skill": {"isolation": "unverified"}}
        )
        == "unverified"
    )
    assert (
        discover.overall_isolation(
            {"baseline": {"isolation": "isolated"}, "skill": {"isolation": "isolated"}}
        )
        == "isolated"
    )
    assert discover.overall_isolation({}) == "unverified"


def test_query_by_session_alone_when_the_trace_is_missing(monkeypatch):
    monkeypatch.setattr(discover.time, "sleep", lambda _: None)
    rows = [[{"field": "@message", "value": "m"}, {"field": "@ptr", "value": "p"}]]
    logs = FakeLogs(["Complete"], rows)
    start = datetime(2026, 1, 1, tzinfo=UTC)
    got = discover.query(logs, ["g"], None, "s" * 16, start)
    assert got.rows == [{"@message": "m"}]
    string = logs.started["queryString"]
    assert string.count("like") == 1 and '"' + "s" * 16 + '"' in string
    both = FakeLogs(["Complete"], rows)
    discover.query(both, ["g"], "t" * 32, "s" * 16, start)
    assert both.started["queryString"].count("like") == 2
    with pytest.raises(ValueError, match="session"):
        discover.query(FakeLogs(["Complete"], rows), ["g"], None, 's" or "1', start)
    with pytest.raises(ValueError):
        discover.query(FakeLogs(["Complete"], rows), ["g"], "", "s" * 16, start)


def test_coverage_names_how_an_arm_was_queried():
    assert discover.coverage({"session_id": "s", "trace_id": "t"}) == full_coverage()
    assert discover.coverage({"session_id": "s", "trace_id": None}) == {
        "session": True,
        "trace": False,
        "queried_by": "session",
    }
    assert discover.coverage({"session_id": "", "trace_id": "t"}) == {
        "session": False,
        "trace": True,
        "queried_by": "none",
    }
    assert discover.coverage({}) == {"session": False, "trace": False, "queried_by": "none"}


class MainLogs:
    """Every query completes at once with the rows given per arm, keyed by session ID."""

    def __init__(self, rows_by_session):
        self.rows_by_session, self.queries = rows_by_session, []

    def start_query(self, queryString, **kwargs):
        self.queries.append(queryString)
        session = next(s for s in self.rows_by_session if s in queryString)
        return {"queryId": session}

    def get_query_results(self, queryId):
        rows = [
            [
                {"field": "@log", "value": item["@log"]},
                {"field": "@message", "value": item["@message"]},
                {"field": "@ptr", "value": f"p{i}"},
            ]
            for i, item in enumerate(self.rows_by_session[queryId])
        ]
        return {"status": "Complete", "results": rows}


class MainSession:
    region_name = "us-east-1"

    def __init__(self, logs, agent):
        self.logs, self.agent, self.names = logs, agent, []
        self.s3 = FakeS3({})

    def client(self, name):
        self.names.append(name)
        return {
            "sts": type("Sts", (), {"get_caller_identity": lambda self: {"Account": ACCOUNT}})(),
            "logs": self.logs,
            "s3": self.s3,
            "bedrock-agentcore": self.agent,
        }[name]


SESSIONS = {
    "baseline": "0b1c2d3e-4f50-4162-8374-95a6b7c8d9e1",
    "skill": "0b1c2d3e-4f50-4162-8374-95a6b7c8d9e2",
}


def test_the_trace_id_is_in_the_form_the_backend_records(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "backend"))
    from workshop_backend.live_comparison import trace_id

    assert trace_id(TRACE) == TRACE


def main_env(monkeypatch, tmp_path, rows, rows_by_session, ids=True):
    report = {
        "scenario": "midweek",
        "exported_at": "2026-01-01T00:00:00+00:00",
        "live": {"started_at": "2026-01-01T00:00:00+00:00"},
        "rows": rows,
    }
    (tmp_path / "comparisons").mkdir()
    (tmp_path / "comparisons" / "req-00001.json").write_text(json.dumps({"report": report}))
    (tmp_path / "runtime-outputs.json").write_text(json.dumps(OUTPUTS))
    (tmp_path / "archive-outputs.json").write_text(
        json.dumps({"ArchiveBucket": "bucket", "ArchiveKeyArn": "key-arn"})
    )
    if ids:
        (tmp_path / "discovery-ids.json").write_text(
            json.dumps({"evaluator_id": "ev-1", "online_config_id": "oc-1"})
        )
    agent = FakeAgentCore({"evaluationResults": [{"label": "RECEIVED", "value": 1.0}]})
    session = MainSession(MainLogs(rows_by_session), agent)
    monkeypatch.setattr(discover, "STATE", tmp_path)
    monkeypatch.setattr(discover.boto3, "Session", lambda: session)
    monkeypatch.setattr(discover.guards, "require_region", lambda _: None)
    monkeypatch.setattr(discover.guards, "require_account", lambda *_: None)
    monkeypatch.setattr(discover.guards, "require_not_protected", lambda *_: None)
    monkeypatch.setattr(discover.time, "sleep", lambda _: None)
    monkeypatch.setattr(sys, "argv", ["discover.py", "req-00001"])
    return session


def arm_row(arm, trace=TRACE, status="COMPLETED"):
    return {"arm": arm, "session_id": SESSIONS[arm], "trace_id": trace, "status": status}


def runtime_record(session):
    return record(RUNTIME_GROUP, span("chat", {"session.id": session}))


def spans_record(session):
    return record("aws/spans", traced(span("invoke_agent", {"session.id": session})))


def complete(session, *extra):
    """A session's runtime and ``spans`` records, the positive evidence ``isolated`` needs."""
    return [runtime_record(session), spans_record(session), *extra]


LEAK = span("chat", {"gen_ai.output.messages": [{"role": "assistant", "content": CONTINUATION}]})


def test_main_halts_on_shared_content_before_any_evaluate_call(monkeypatch, tmp_path, capsys):
    rows_by_session = {
        SESSIONS["baseline"]: [runtime_record(SESSIONS["baseline"]), record("aws/spans", LEAK)],
        SESSIONS["skill"]: complete(SESSIONS["skill"]),
    }
    session = main_env(
        monkeypatch, tmp_path, [arm_row("baseline"), arm_row("skill")], rows_by_session
    )
    assert discover.main() == 1
    halt = tmp_path / "phase0" / discover.guards.HALT_NAME
    assert stat.S_IMODE(os.stat(halt).st_mode) == 0o600
    written = json.loads(halt.read_text())
    assert written["request_id"] == "req-00001"
    assert "baseline/spans: gen_ai.output.messages" in written["reason"]
    assert set(written) == {"reason", "request_id", "written_at"}
    assert CONTINUATION not in halt.read_text()
    assert session.agent.calls == [] and "bedrock-agentcore" not in session.names
    summary = json.loads((tmp_path / "phase0" / "discovery-req-00001.json").read_text())
    assert summary["isolation"] == "violation" and summary["halted"] is True
    assert summary["arms"]["baseline"]["isolation"] == "violation"
    assert summary["arms"]["skill"]["isolation"] == "isolated"
    assert "on_demand" not in summary["arms"]["baseline"]
    out = capsys.readouterr()
    assert "UpdateOnlineEvaluationConfig executionStatus=DISABLED" in out.err
    assert "oc-1" in out.err
    assert CONTINUATION not in out.out + out.err


def test_main_runs_evaluate_once_per_arm_when_isolated(monkeypatch, tmp_path):
    tool = span("execute_tool", {"gen_ai.tool.call.arguments": "SELECT 1"})
    rows_by_session = {
        SESSIONS["baseline"]: [
            runtime_record(SESSIONS["baseline"]),
            record("aws/spans", traced(tool)),
        ],
        SESSIONS["skill"]: complete(SESSIONS["skill"]),
    }
    session = main_env(
        monkeypatch, tmp_path, [arm_row("baseline"), arm_row("skill")], rows_by_session
    )
    assert discover.main() == 0
    assert not (tmp_path / "phase0" / discover.guards.HALT_NAME).exists()
    assert len(session.agent.calls) == 2
    assert [put["Key"].rpartition("/")[2] for put in session.s3.puts] == [
        "baseline.jsonl",
        "skill.jsonl",
    ]
    summary = json.loads((tmp_path / "phase0" / "discovery-req-00001.json").read_text())
    assert summary["isolation"] == "isolated" and "halted" not in summary
    baseline = summary["arms"]["baseline"]
    assert baseline["exported"]["tool_io_in_shared_groups"] == {"gen_ai.tool.call.arguments": 1}
    assert baseline["on_demand"]["label"] == "RECEIVED"
    assert baseline["coverage"] == full_coverage()


def test_main_queries_a_session_only_arm_and_reports_it_unverified(monkeypatch, tmp_path):
    rows_by_session = {
        SESSIONS["baseline"]: [runtime_record(SESSIONS["baseline"])],
        SESSIONS["skill"]: [runtime_record(SESSIONS["skill"])],
    }
    rows = [arm_row("baseline", trace=None, status="ERROR"), arm_row("skill")]
    session = main_env(monkeypatch, tmp_path, rows, rows_by_session)
    session.s3.objects = {"echo/a.json": echo_event(SESSIONS["baseline"]).encode()}
    assert discover.main() == 0
    assert len(session.logs.queries) == 2
    baseline_query = next(q for q in session.logs.queries if SESSIONS["baseline"] in q)
    assert baseline_query.count("like") == 1
    summary = json.loads((tmp_path / "phase0" / "discovery-req-00001.json").read_text())
    baseline = summary["arms"]["baseline"]
    assert baseline["coverage"] == {"session": True, "trace": False, "queried_by": "session"}
    assert baseline["isolation"] == "unverified" and baseline["exported"] is not None
    assert summary["isolation"] == "unverified"
    assert [e["session_id"] for e in summary["echoes"]] == [SESSIONS["baseline"]]
    assert len(session.agent.calls) == 2


def test_main_reports_an_arm_with_no_session_as_not_queried(monkeypatch, tmp_path):
    rows = [{"arm": "baseline", "session_id": None, "trace_id": None, "status": "NOT_RUN"}]
    session = main_env(monkeypatch, tmp_path, rows, {SESSIONS["skill"]: []})
    assert discover.main() == 0
    assert session.logs.queries == [] and session.agent.calls == []
    summary = json.loads((tmp_path / "phase0" / "discovery-req-00001.json").read_text())
    baseline = summary["arms"]["baseline"]
    assert baseline == {
        "status": "NOT_RUN",
        "exported": None,
        "coverage": {"session": False, "trace": False, "queried_by": "none"},
        "isolation": "unverified",
    }
    assert summary["isolation"] == "unverified"


def test_main_refuses_to_start_while_a_halt_file_exists(monkeypatch, tmp_path):
    session = main_env(monkeypatch, tmp_path, [arm_row("skill")], {SESSIONS["skill"]: []})
    (tmp_path / "phase0").mkdir()
    (tmp_path / "phase0" / discover.guards.HALT_NAME).write_text(
        json.dumps({"reason": "earlier violation", "request_id": "req-0", "written_at": "t"})
    )
    with pytest.raises(discover.guards.TargetMismatch, match="earlier violation"):
        discover.main()
    assert session.names == [] and session.logs.queries == []


def test_main_keeps_an_existing_halt_reason(monkeypatch, tmp_path):
    first = {"reason": "first", "request_id": "req-0", "written_at": "t"}
    monkeypatch.setattr(discover, "STATE", tmp_path)
    halt = tmp_path / "phase0" / discover.guards.HALT_NAME
    assert discover.write_halt("req-1", "second") == (halt, True)
    assert json.loads(halt.read_text())["reason"] == "second"
    halt.write_text(json.dumps(first))
    discover.write_halt("req-2", "third")
    assert json.loads(halt.read_text()) == first


class FailingLogs(MainLogs):
    """The skill arm's query fails; every other query completes."""

    def get_query_results(self, queryId):
        if queryId == SESSIONS["skill"]:
            return {"status": "Failed", "results": []}
        return super().get_query_results(queryId)


def test_halt_is_written_before_a_later_arm_is_queried(monkeypatch, tmp_path, capsys):
    rows_by_session = {
        SESSIONS["baseline"]: complete(SESSIONS["baseline"], record("aws/spans", LEAK)),
        SESSIONS["skill"]: complete(SESSIONS["skill"]),
    }
    session = main_env(
        monkeypatch, tmp_path, [arm_row("baseline"), arm_row("skill")], rows_by_session
    )
    session.logs = FailingLogs(rows_by_session)
    with pytest.raises(RuntimeError, match="Failed"):
        discover.main()
    halt = tmp_path / "phase0" / discover.guards.HALT_NAME
    assert stat.S_IMODE(os.stat(halt).st_mode) == 0o600
    written = json.loads(halt.read_text())
    assert "baseline/spans: gen_ai.output.messages" in written["reason"]
    assert set(written) == {"reason", "request_id", "written_at"}
    assert CONTINUATION not in halt.read_text()
    assert session.agent.calls == [] and "bedrock-agentcore" not in session.names
    err = capsys.readouterr().err
    assert f"{halt} written" in err
    assert "UpdateOnlineEvaluationConfig executionStatus=DISABLED on oc-1" in err


class FailingArchive(FakeS3):
    """Every archive upload fails; each attempt records whether HALT existed by then."""

    def __init__(self, halt):
        super().__init__({})
        self.halt, self.halt_existed = halt, []

    def put_object(self, **kwargs):
        self.halt_existed.append(self.halt.exists())
        raise discover.ClientError({"Error": {"Code": "AccessDenied"}}, "PutObject")


def test_halt_is_written_before_the_violating_arm_is_archived(monkeypatch, tmp_path, capsys):
    rows_by_session = {
        SESSIONS["baseline"]: complete(SESSIONS["baseline"], record("aws/spans", LEAK)),
        SESSIONS["skill"]: complete(SESSIONS["skill"]),
    }
    session = main_env(
        monkeypatch, tmp_path, [arm_row("baseline"), arm_row("skill")], rows_by_session
    )
    halt = tmp_path / "phase0" / discover.guards.HALT_NAME
    session.s3 = FailingArchive(halt)
    with pytest.raises(discover.ClientError, match="AccessDenied"):
        discover.main()
    assert session.s3.halt_existed == [True]
    assert stat.S_IMODE(os.stat(halt).st_mode) == 0o600
    assert "baseline/spans: gen_ai.output.messages" in json.loads(halt.read_text())["reason"]
    assert len(session.logs.queries) == 1
    assert session.agent.calls == [] and "bedrock-agentcore" not in session.names
    err = capsys.readouterr().err
    assert f"{halt} written" in err
    assert "UpdateOnlineEvaluationConfig executionStatus=DISABLED on oc-1" in err
    assert CONTINUATION not in err


def test_a_clean_arms_failed_archive_writes_no_halt(monkeypatch, tmp_path, capsys):
    rows_by_session = {SESSIONS["skill"]: complete(SESSIONS["skill"])}
    session = main_env(monkeypatch, tmp_path, [arm_row("skill")], rows_by_session)
    halt = tmp_path / "phase0" / discover.guards.HALT_NAME
    session.s3 = FailingArchive(halt)
    with pytest.raises(discover.ClientError):
        discover.main()
    assert not halt.exists() and "DISABLED" not in capsys.readouterr().err


def test_the_instruction_says_when_halt_already_existed(monkeypatch, tmp_path, capsys):
    rows_by_session = {
        SESSIONS["baseline"]: complete(SESSIONS["baseline"], record("aws/spans", LEAK)),
    }
    main_env(monkeypatch, tmp_path, [arm_row("baseline")], rows_by_session)
    halt = tmp_path / "phase0" / discover.guards.HALT_NAME
    write_halt = discover.write_halt

    def after_a_concurrent_run(request_id, reason):
        halt.parent.mkdir(exist_ok=True)
        halt.write_text("earlier")
        return write_halt(request_id, reason)

    monkeypatch.setattr(discover, "write_halt", after_a_concurrent_run)
    assert discover.main() == 1
    assert halt.read_text() == "earlier"
    err = capsys.readouterr().err
    assert f"{halt} already existed" in err and "written" not in err
    assert "UpdateOnlineEvaluationConfig executionStatus=DISABLED on oc-1" in err


def test_records_are_archived_under_the_validated_arm_name(monkeypatch, tmp_path):
    odd = {**arm_row("skill"), "arm": f"skill-{ACCOUNT}"}
    rows_by_session = {
        SESSIONS["baseline"]: complete(SESSIONS["baseline"]),
        SESSIONS["skill"]: complete(SESSIONS["skill"]),
    }
    session = main_env(monkeypatch, tmp_path, [arm_row("baseline"), odd], rows_by_session)
    assert discover.main() == 0
    keys = [put["Key"] for put in session.s3.puts]
    assert keys == [
        "phase0/discovery/req-00001/baseline.jsonl",
        f"phase0/discovery/req-00001/{discover.OTHER}.jsonl",
    ]
    assert not list(tmp_path.rglob(f"*{ACCOUNT}*"))


#: ``aws/spans`` rows that the query returns by the session ID but that lack the arm's trace.
WITHOUT_THE_TRACE = {
    "foreign-trace": lambda session: traced(span("x", {"session.id": session}), "0" * 31 + "1"),
    "session-only-in-a-url": lambda session: span("GET", {"url.full": f"https://h/{session}"}),
}


@pytest.mark.parametrize("value", list(WITHOUT_THE_TRACE.values()), ids=list(WITHOUT_THE_TRACE))
def test_main_needs_a_spans_record_of_the_arms_own_trace(monkeypatch, tmp_path, value):
    baseline = SESSIONS["baseline"]
    rows_by_session = {
        baseline: [runtime_record(baseline), record("aws/spans", value(baseline))],
        SESSIONS["skill"]: complete(SESSIONS["skill"]),
    }
    main_env(monkeypatch, tmp_path, [arm_row("baseline"), arm_row("skill")], rows_by_session)
    assert discover.main() == 0
    summary = json.loads((tmp_path / "phase0" / "discovery-req-00001.json").read_text())
    assert summary["arms"]["baseline"]["isolation"] == "unverified"
    assert summary["arms"]["skill"]["isolation"] == "isolated"


@pytest.mark.parametrize(
    ("status", "deep"),
    [
        pytest.param("NOT_RUN", {}, id="not-run"),
        pytest.param("COMPLETED", nest(CHAT_ATTRIBUTES, 10), id="past-the-walk-depth"),
        pytest.param("COMPLETED", stringify(CHAT_ATTRIBUTES, 5), id="past-the-json-depth"),
    ],
)
def test_main_reports_unknown_statuses_and_cut_records_as_unverified(
    monkeypatch, tmp_path, status, deep
):
    baseline = SESSIONS["baseline"]
    cut = record("aws/spans", traced(span("x", {"session.id": baseline, "deep": deep})))
    rows_by_session = {baseline: complete(baseline, cut)}
    main_env(monkeypatch, tmp_path, [arm_row("baseline", status=status)], rows_by_session)
    assert discover.main() == 0
    summary = json.loads((tmp_path / "phase0" / "discovery-req-00001.json").read_text())
    assert summary["arms"]["baseline"]["isolation"] == "unverified"


def test_write_halt_never_replaces_an_existing_file(monkeypatch, tmp_path):
    monkeypatch.setattr(discover, "STATE", tmp_path)
    halt = tmp_path / "phase0" / discover.guards.HALT_NAME
    halt.parent.mkdir()
    halt.symlink_to(tmp_path / "elsewhere")
    assert discover.write_halt("req-1", "second") == (halt, False)
    assert not (tmp_path / "elsewhere").exists()


def test_main_refuses_two_rows_for_the_same_arm(monkeypatch, tmp_path):
    rows_by_session = {SESSIONS["skill"]: complete(SESSIONS["skill"])}
    session = main_env(monkeypatch, tmp_path, [arm_row("skill"), arm_row("skill")], rows_by_session)
    with pytest.raises(ValueError, match="more than once: skill"):
        discover.main()
    assert session.logs.queries == [] and session.agent.calls == []
    assert not (tmp_path / "phase0" / discover.guards.HALT_NAME).exists()


def test_main_reports_a_completed_arm_without_spans_records_as_unverified(monkeypatch, tmp_path):
    rows_by_session = {
        SESSIONS["baseline"]: [runtime_record(SESSIONS["baseline"])],
        SESSIONS["skill"]: complete(SESSIONS["skill"]),
    }
    main_env(monkeypatch, tmp_path, [arm_row("baseline"), arm_row("skill")], rows_by_session)
    assert discover.main() == 0
    summary = json.loads((tmp_path / "phase0" / "discovery-req-00001.json").read_text())
    assert summary["arms"]["baseline"]["isolation"] == "unverified"
    assert summary["arms"]["skill"]["isolation"] == "isolated"
    assert summary["isolation"] == "unverified"


@pytest.mark.parametrize(
    ("key", "category"),
    [
        ("SecretAccessKey", "secret_access_key"),
        ("AWSSecretAccessKey", "secret_access_key"),
        ("SecretString", "secret"),
        ("secret_string", "secret"),
        ("AuthToken", "auth_token"),
        ("auth_token", "auth_token"),
        ("x_auth_token", "auth_token"),
        ("X-Auth-Token", "auth_token"),
        ("SessionToken", "session_token"),
        ("sessionToken", "session_token"),
        ("ClientSecret", "client_secret"),
        ("AccessToken", "access_token"),
        ("IdToken", "id_token"),
        ("RefreshToken", "refresh_token"),
        ("PrivateKey", "private_key"),
        ("MasterUserPassword", "password"),
        ("secret_key", "secret_access_key"),
        ("security_token", "session_token"),
        ("x_amz_security_token", "session_token"),
        ("X-Amz-Security-Token", "session_token"),
        ("http.request.header.x-amz-security-token", "session_token"),
        ("db_password", "password"),
        ("PGPASSWORD", "password"),
        ("AGENTEATS_PGPASSWORD", "password"),
        ("WORKER_PASSWORD", "password"),
        ("DAT432_SCRAM_PASSWORD", "password"),
        ("POSTGRES_PASSWORD", "password"),
        ("COGNITO_CLIENT_SECRET", "client_secret"),
        ("db_passwd", "password"),
        ("app_secret", "secret"),
        ("stripe_secret_key", "secret_access_key"),
        ("backup_secret_access_key", "secret_access_key"),
        ("sts_session_token", "session_token"),
        ("github_access_token", "access_token"),
        ("openai_api_key", "api_key"),
        ("ssh_private_key", "private_key"),
        ("cognito_client_secret", "client_secret"),
    ],
)
def test_credential_key_spellings_are_counted(key, category):
    value = "v" * 24
    summary = summary_of({"payload": {key: value}})
    assert summary["secret_keys"] == {category: 1}
    assert value not in json.dumps(summary)


@pytest.mark.parametrize(
    "key",
    [
        "next_token",
        "NextToken",
        "continuation_token",
        "ContinuationToken",
        "NextContinuationToken",
        "gen_ai.usage.input_tokens",
        "gen_ai.usage.output_tokens",
        "gen_ai.usage.prompt_tokens",
        "gen_ai.usage.completion_tokens",
        "gen_ai.usage.total_tokens",
        "gen_ai.usage.cache_read_input_tokens",
        "gen_ai.request.max_tokens",
        "gen_ai.token.type",
        "max_tokens",
        "maxTokens",
        "token_count",
        "inputTokens",
        "outputTokens",
        "totalTokens",
        "TokenType",
        "token_type",
    ],
)
def test_pagination_and_usage_token_keys_are_not_secrets(key):
    for value in ("v" * 24, 1234):
        assert summary_of({"payload": {key: value}})["secret_keys"] == {}


@pytest.mark.parametrize(
    ("name", "pattern"),
    [
        ("PGPASSWORD", "password_assignment"),
        ("AGENTEATS_PGPASSWORD", "password_assignment"),
        ("WORKER_PASSWORD", "password_assignment"),
        ("DAT432_SCRAM_PASSWORD", "password_assignment"),
        ("POSTGRES_PASSWORD", "password_assignment"),
        ("COGNITO_CLIENT_SECRET", "client_secret_assignment"),
    ],
)
def test_the_repos_credential_assignments_are_counted(name, pattern):
    value = "v" * 24
    summary = discover.summarize([record(GROUP, f"export {name}={value}")], MARKERS, "s-1")
    assert summary["secrets"][pattern] == 1
    quoted = discover.summarize([record(GROUP, f'cfg "{name}": "{value}" x')], MARKERS, "s-1")
    assert quoted["secrets"][pattern] == 1
    assert value not in json.dumps(summary) + json.dumps(quoted)


#: The experiment Runtime's opt-in (``experiment-runtime.yaml``), and the same under the
#: latest GenAI conventions.
LEGACY = "gen_ai_unredacted_attributes=gen_ai.*"
LATEST = "gen_ai_latest_experimental,gen_ai_unredacted_attributes=gen_ai.*"
STRANDS_PROBE = """
import json, sys
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from strands.telemetry.tracer import Tracer

texts = json.load(sys.stdin)
exporter = InMemorySpanExporter()
provider = TracerProvider()
provider.add_span_processor(SimpleSpanProcessor(exporter))
tracer = Tracer()
tracer.tracer = provider.get_tracer("discover-test")
chat = tracer.start_model_invoke_span(
    messages=[{"role": "user", "content": [{"text": texts["user"]}]}],
    model_id="global.anthropic.claude-opus-5",
    system_prompt=texts["system"],
)
tracer.end_model_invoke_span(
    chat,
    {"role": "assistant", "content": [{"text": texts["answer"]}]},
    {"inputTokens": 3, "outputTokens": 2, "totalTokens": 5},
    {"latencyMs": 1},
    "end_turn",
)
tool = tracer.start_tool_call_span(
    {"toolUseId": "t1", "name": "execute_read_only_db_query", "input": {"sql": texts["sql"]}}
)
tracer.end_tool_call_span(
    tool, {"toolUseId": "t1", "status": "success", "content": [{"text": texts["result"]}]}
)
records = {}
for span in exporter.get_finished_spans():
    events = [{"name": e.name, "attributes": dict(e.attributes)} for e in span.events]
    operation = span.attributes["gen_ai.operation.name"]
    records[operation] = {
        "name": span.name,
        "traceId": format(span.context.trace_id, "032x"),
        "attributes": dict(span.attributes),
        "events": events,
    }
print(json.dumps(records))
"""


@functools.cache
def strands_spans(opt_in, result="12 rows"):
    """Strands' own chat and tool spans, from its tracer and an in-memory exporter.

    Each carries its trace ID as ``aws/spans`` stores it: top-level ``traceId``, 32 lower-case
    hex, which is also how the adapter formats it (``current_trace_id``).
    The tracer runs in a child process so that Strands is never imported here
    (``test_user_prompts_are_read_without_importing_the_adapter``).
    """
    texts = {
        "user": MARKERS["user_prompt"] + " Investigate current activity.",
        "system": f"{MARKERS['system_prompt']}: agenteats\n\n{MARKERS['skill']} first.",
        "answer": MARKERS["answer"] + " starve order-b.",
        "sql": "SELECT count(*) FROM pg_stat_activity",
        "result": result,
    }
    environment = {k: v for k, v in os.environ.items() if not k.startswith("OTEL_")}
    environment["OTEL_SEMCONV_STABILITY_OPT_IN"] = opt_in
    done = subprocess.run(  # noqa: S603 - this interpreter, a fixed script, no shell
        [sys.executable, "-c", STRANDS_PROBE],
        input=json.dumps(texts),
        env=environment,
        capture_output=True,
        text=True,
        check=True,
        timeout=120,
    )
    return json.loads(done.stdout)


def strands_span(opt_in, operation, result="12 rows"):
    return copy.deepcopy(strands_spans(opt_in, result)[operation])


TOOL_IO = {
    LEGACY: {"event:gen_ai.tool.message": 1, "event:gen_ai.choice": 1},
    LATEST: {
        "gen_ai.tool.call.arguments": 1,
        "gen_ai.tool.call.result": 1,
        "gen_ai.input.messages": 1,
        "gen_ai.output.messages": 1,
    },
}
CHAT_CONTENT = {
    LEGACY: {
        "event:gen_ai.system.message": 1,
        "event:gen_ai.user.message": 1,
        "event:gen_ai.choice": 1,
    },
    LATEST: {
        "gen_ai.system_instructions": 1,
        "gen_ai.input.messages": 1,
        "gen_ai.output.messages": 1,
    },
}


@pytest.mark.parametrize("opt_in", [LEGACY, LATEST])
def test_strands_tool_spans_in_a_shared_group_are_tool_io_not_content(opt_in):
    tool = strands_span(opt_in, "execute_tool")
    summary = arm_summary([RUNTIME_ROW, record("aws/spans", tool)], tool["traceId"])
    assert summary["content_in_shared_groups"] == {}
    assert summary["tool_io_in_shared_groups"] == TOOL_IO[opt_in]
    assert summary["spans_records_with_trace"] == 1
    assert summary["depth_bounded_by_group"] == {}
    assert discover.isolation(summary, full_coverage(), "COMPLETED") == "isolated"


@pytest.mark.parametrize("opt_in", [LEGACY, LATEST])
def test_strands_chat_spans_in_a_shared_group_are_a_violation(opt_in):
    summary = arm_summary([RUNTIME_ROW, record("aws/spans", strands_span(opt_in, "chat"))])
    assert summary["content_in_shared_groups"] == CHAT_CONTENT[opt_in]
    assert discover.isolation(summary, full_coverage(), "COMPLETED") == "violation"
    reason = discover._halt_reason({"skill": {"isolation": "violation", "exported": summary}})
    assert "skill: marker:answer" in reason and "skill: marker:user_prompt" in reason
    assert "marker_in_tool_io_only" not in reason
    assert MARKERS["answer"] not in reason


@pytest.mark.parametrize("opt_in", [LEGACY, LATEST])
@pytest.mark.parametrize("known_by", ["operation", "span name"])
def test_a_tool_record_is_known_by_its_operation_or_its_span_name(opt_in, known_by):
    tool = strands_span(opt_in, "execute_tool")
    if known_by == "operation":
        tool["name"] = "tool call"
    else:
        del tool["attributes"]["gen_ai.operation.name"]
    summary = summary_of(tool, "aws/spans")
    assert summary["content_in_shared_groups"] == {}
    assert summary["tool_io_in_shared_groups"] == TOOL_IO[opt_in]


@pytest.mark.parametrize("opt_in", [LEGACY, LATEST])
def test_without_its_operation_and_span_name_a_tool_record_carries_content(opt_in):
    tool = strands_span(opt_in, "execute_tool")
    tool["name"] = "tool call"
    tool["attributes"]["gen_ai.operation.name"] = "chat"
    assert summary_of(tool, "aws/spans")["content_in_shared_groups"]


@pytest.mark.parametrize("opt_in", [LEGACY, LATEST])
def test_a_marker_only_inside_tool_io_is_labelled_distinctly_and_still_halts(opt_in):
    quoting = strands_span(opt_in, "execute_tool", f"log: {MARKERS['answer']} at 12:00")
    summary = arm_summary([RUNTIME_ROW, record("aws/spans", quoting)])
    assert summary["content_in_shared_groups"] == {}
    assert summary["markers"]["answer"] == {"spans": 1}
    assert summary["markers_outside_tool_io"]["answer"] == {}
    assert discover.isolation(summary, full_coverage(), "COMPLETED") == "violation"
    reason = discover._halt_reason({"baseline": {"isolation": "violation", "exported": summary}})
    assert reason.endswith("baseline: marker_in_tool_io_only:answer")
    assert MARKERS["answer"] not in reason


@pytest.mark.parametrize(
    "outside",
    [
        pytest.param(lambda tool: {**tool, "note": MARKERS["answer"]}, id="same-record"),
        pytest.param(lambda tool: span("x", {"note": MARKERS["answer"]}), id="other-record"),
        pytest.param(lambda tool: "unparsed " + MARKERS["answer"], id="unparsed-record"),
    ],
)
def test_a_marker_also_outside_tool_io_keeps_the_plain_label(outside):
    quoting = strands_span(LEGACY, "execute_tool", f"log: {MARKERS['answer']} at 12:00")
    records = [record("aws/spans", quoting), record("aws/spans", outside(quoting))]
    summary = arm_summary([RUNTIME_ROW, *records])
    assert summary["markers_outside_tool_io"]["answer"] == {"spans": 1}
    reason = discover._halt_reason({"baseline": {"isolation": "violation", "exported": summary}})
    assert "baseline: marker:answer" in reason
    assert "marker_in_tool_io_only" not in reason


def test_main_halts_on_a_marker_inside_tool_io_with_the_distinct_label(monkeypatch, tmp_path):
    answer = MARKERS["answer"] + " starve order-b."
    quoting = strands_span(LATEST, "execute_tool", f"log: {answer}")
    rows_by_session = {
        SESSIONS["baseline"]: complete(SESSIONS["baseline"], record("aws/spans", quoting)),
        SESSIONS["skill"]: complete(SESSIONS["skill"]),
    }
    rows = [{**arm_row("baseline"), "answer": answer}, arm_row("skill")]
    session = main_env(monkeypatch, tmp_path, rows, rows_by_session)
    assert discover.main() == 1
    halt = tmp_path / "phase0" / discover.guards.HALT_NAME
    assert "baseline: marker_in_tool_io_only:answer" in json.loads(halt.read_text())["reason"]
    assert session.agent.calls == [] and "bedrock-agentcore" not in session.names


def test_a_marker_in_tool_io_and_past_a_depth_bound_keeps_the_plain_label():
    quoting = strands_span(LATEST, "execute_tool", f"log: {MARKERS['answer']} at 12:00")
    quoting["attributes"]["deep"] = nest({"note": MARKERS["answer"]}, 10)
    summary = summary_of(quoting, "aws/spans")
    assert summary["content_in_shared_groups"] == {}
    assert summary["markers_outside_tool_io"]["answer"] == {"spans": 1}
    reason = discover._halt_reason({"baseline": {"isolation": "violation", "exported": summary}})
    assert "baseline: marker:answer" in reason
    assert "marker_in_tool_io_only" not in reason


@pytest.mark.parametrize("opt_in", [LEGACY, LATEST])
def test_a_chat_span_named_like_a_tool_span_still_carries_content(opt_in):
    chat = strands_span(opt_in, "chat")
    chat["name"] = "execute_tool lookup"
    summary = summary_of(chat, "aws/spans")
    assert summary["content_in_shared_groups"] == CHAT_CONTENT[opt_in]
    assert discover.isolation(summary, full_coverage(), "COMPLETED") == "violation"
