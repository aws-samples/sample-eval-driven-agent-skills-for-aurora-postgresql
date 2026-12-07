"""Managed transport preserves exact reviewer requests and refuses mismatched evidence."""

from __future__ import annotations

import copy
import hashlib
import http.server
import importlib.util
import io
import json
import socket
import struct
import threading
import time
import zipfile
from pathlib import Path
from types import SimpleNamespace

import boto3
import pytest
from botocore.exceptions import ClientError
from workshop_backend import judging
from workshop_backend import managed_evaluation as managed

ROOT = Path(__file__).resolve().parents[2]
REVISION = "a" * 40
FUNCTION = "arn:aws:lambda:us-east-1:123456789012:function:test-reviewer"
ANSWER = "The checkout is blocked. Ask the owner to checkpoint."
OBSERVATIONS = [
    {
        "tool": "execute_query",
        "status": "success",
        "output": "[]",
        "observed_at": "2026-10-03T12:00:00+00:00",
    }
]


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def package(tmp_path):
    builder = load(ROOT / "scripts/build-evaluator-package.py", "evaluator_builder")
    first, second = tmp_path / "first.zip", tmp_path / "second.zip"
    assert builder.package(ROOT, first) == builder.package(ROOT, second)
    with zipfile.ZipFile(first) as archive:
        assert {name for name in archive.namelist() if name.startswith("rubrics/")} == {
            f"rubrics/{name}" for name in managed.RUBRIC_FILES
        }
        assert len(archive.namelist()) == 6 + len(managed.RUBRIC_FILES)
        for name in archive.namelist():
            target = tmp_path / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(archive.read(name))
    return tmp_path


class S3:
    def __init__(self):
        self.objects = {}

    def get_object(self, *, Bucket, Key):
        if Key not in self.objects:
            raise ClientError({"Error": {"Code": "NoSuchKey"}}, "GetObject")
        return {"Body": io.BytesIO(self.objects[Key])}

    def put_object(self, **kwargs):
        assert kwargs["IfNoneMatch"] == "*"
        assert kwargs["ServerSideEncryption"] == "aws:kms"
        self.objects[kwargs["Key"]] = kwargs["Body"]


def row():
    return {
        "status": "COMPLETED",
        "source_revision": {"backend": REVISION, "runtime": REVISION, "status": "MATCH"},
        "answer": ANSWER,
        "answer_sha256": hashlib.sha256(ANSWER.encode()).hexdigest(),
        "session_id": "abcdefab-abcd-abcd-abcd-abcdefabcdef",
        "trace_id": "b" * 32,
        "arm": "skill",
        "skill": "MUST NOT REACH REVIEWER",
        "system": "PRIVATE",
        "invocation": {
            "observations": copy.deepcopy(OBSERVATIONS),
            "started_at": "2026-10-03T12:00:00+00:00",
            "completed_at": "2026-10-03T12:00:01+00:00",
        },
    }


def event(value):
    return {
        "schemaVersion": "1.0",
        "evaluationLevel": "SESSION",
        # Observed service event: evaluatorId and evaluatorName are absent.
        "evaluationTarget": None,
        "evaluationInput": {"sessionSpans": [managed.input_span(value)]},
    }


@pytest.mark.parametrize("name", managed.RUBRIC_FILES)
@pytest.mark.parametrize("judge", judging.JUDGES)
@pytest.mark.parametrize(
    "kind",
    [
        "valid",
        "citation_out_of_range",
        "no_tool_call",
        "two_tool_calls",
        "max_tokens",
        "reason_too_long",
        "no_usage",
        "wrong_tool_name",
    ],
)
def test_lambda_preserves_exact_judge_contract(package, name, judge, kind):
    from test_judging_contract import RecordingBedrock, responses

    handler = load(package / "handler.py", "managed_handler")
    rubric = json.loads((package / "rubrics" / name).read_text())
    reviewer = judging.load_reviewer(package / "review.py")
    response = responses(rubric)[kind]
    bedrock = RecordingBedrock(response)
    s3 = S3()
    value = managed.review_input(row(), rubric, REVISION)
    assert "MUST NOT REACH REVIEWER" not in json.dumps(value)
    settings = {
        "JUDGE_MODEL_ID": judge,
        "SOURCE_REVISION": REVISION,
        "RESULTS_BUCKET": "test-results",
        "RESULTS_KEY_ARN": "test-key",
    }
    result = handler.run(
        event(value),
        SimpleNamespace(
            get_remaining_time_in_millis=lambda: 299_000, invoked_function_arn=FUNCTION
        ),
        s3=s3,
        bedrock=bedrock,
        root=package,
        settings=settings,
    )
    assert bedrock.requests == [
        judging.review_request(reviewer, rubric, ANSWER, OBSERVATIONS, judge)
    ]
    ref = json.loads(result["explanation"])
    record = json.loads(s3.objects[ref["key"]])
    assert record["retained"] == judging.retained_review(
        reviewer, rubric, ANSWER, judge, response, completed_at=record["retained"]["completed_at"]
    )
    assert len(result["explanation"]) <= 2048
    transport = managed.ManagedEvaluations.__new__(managed.ManagedEvaluations)
    transport.revision, transport.bucket, transport.s3 = REVISION, "test-results", s3
    transport.evaluators = {judge: "reviewer-abcdefghij"}
    transport.functions = {judge: FUNCTION}
    transport.client = SimpleNamespace(
        evaluate=lambda **kw: {
            "evaluationResults": [{**result, "evaluatorId": "reviewer-abcdefghij"}]
        }
    )
    kept = transport.review(rubric, row(), judge, reviewer)
    kept.pop("managed_evaluation")
    assert kept == record["retained"]
    # An identical service retry reuses the first retained result and makes no model call.
    assert (
        handler.run(
            event(value),
            SimpleNamespace(
                get_remaining_time_in_millis=lambda: 299_000, invoked_function_arn=FUNCTION
            ),
            s3=s3,
            bedrock=bedrock,
            root=package,
            settings=settings,
        )
        == result
    )
    assert len(bedrock.requests) == 1


@pytest.mark.parametrize(
    "mutation",
    [
        lambda v: v.update(skill="secret"),
        lambda v: v.update(observations=[]),
        lambda v: v.update(trace_id="0" * 32),
        lambda v: v.update(session_id="other"),
        lambda v: v.update(answer=""),
        lambda v: v.update(version=2),
        lambda v: v.update(started_at="2026-10-04T00:00:00+00:00"),
    ],
)
def test_invalid_inputs_refuse_before_a_model_call(mutation):
    rubric = json.loads((ROOT / "workshop/skill-study/midweek-rubric.json").read_text())
    value = managed.review_input(row(), rubric, REVISION)
    mutation(value)
    with pytest.raises((ValueError, TypeError)):
        managed.validate_input(value)


def test_truncated_duplicate_or_foreign_spans_refuse():
    rubric = json.loads((ROOT / "workshop/skill-study/midweek-rubric.json").read_text())
    original = event(managed.review_input(row(), rubric, REVISION))
    for spans in (
        [],
        original["evaluationInput"]["sessionSpans"] * 2,
        [{**original["evaluationInput"]["sessionSpans"][0], "traceId": "c" * 32}],
    ):
        with pytest.raises(ValueError):
            managed.extract_input({**original, "evaluationInput": {"sessionSpans": spans}})


def test_unknown_source_cannot_be_graded():
    with pytest.raises(ValueError):
        managed.review_input(row(), {}, "UNKNOWN")
    value = row()
    value["source_revision"]["status"] = "MISMATCH"
    with pytest.raises(ValueError):
        managed.review_input(value, {}, REVISION)


@pytest.fixture
def completed_review(package):
    from test_judging_contract import RecordingBedrock, responses

    handler = load(package / "handler.py", "managed_handler")
    rubric = json.loads((package / "rubrics/midweek-rubric.json").read_text())
    reviewer = judging.load_reviewer(package / "review.py")
    judge = judging.JUDGES[0]
    value = managed.review_input(row(), rubric, REVISION)
    settings = {
        "JUDGE_MODEL_ID": judge,
        "SOURCE_REVISION": REVISION,
        "RESULTS_BUCKET": "test-results",
        "RESULTS_KEY_ARN": "test-key",
    }
    s3, bedrock = S3(), RecordingBedrock(responses(rubric)["valid"])
    result = handler.run(
        event(value),
        SimpleNamespace(
            get_remaining_time_in_millis=lambda: 299_000, invoked_function_arn=FUNCTION
        ),
        s3=s3,
        bedrock=bedrock,
        root=package,
        settings=settings,
    )
    transport = managed.ManagedEvaluations.__new__(managed.ManagedEvaluations)
    transport.revision, transport.bucket, transport.s3 = REVISION, "test-results", s3
    transport.evaluators = {judge: "reviewer-abcdefghij"}
    transport.functions = {judge: FUNCTION}
    service_result = {**result, "evaluatorId": "reviewer-abcdefghij"}
    transport.client = SimpleNamespace(
        evaluate=lambda **kw: {"evaluationResults": [service_result]}
    )
    return SimpleNamespace(
        handler=handler,
        root=package,
        value=value,
        settings=settings,
        s3=s3,
        bedrock=bedrock,
        transport=transport,
        result=service_result,
        rubric=rubric,
        reviewer=reviewer,
        judge=judge,
    )


@pytest.mark.parametrize(
    "part",
    [
        "evaluator",
        "object",
        "key",
        "input",
        "summary",
        "label",
        "record_judge",
        "record_source",
        "record_function",
        "citation",
    ],
)
def test_mismatched_managed_results_never_grade(completed_review, part):
    c = completed_review
    ref = json.loads(c.result["explanation"])
    if part == "evaluator":
        c.result["evaluatorId"] = "another-abcdefghij"
    elif part == "label":
        c.result["label"] = "WRONG"
    elif part == "object":
        c.s3.objects[ref["key"]] += b" "
    elif part in {"key", "input", "summary"}:
        ref[{"key": "key", "input": "input_sha256", "summary": "checks"}[part]] = "wrong"
    else:
        record = json.loads(c.s3.objects[ref["key"]])
        if part == "record_judge":
            record["judge"] = judging.JUDGES[1]
        elif part == "record_source":
            record["source_revision"] = "c" * 40
        elif part == "record_function":
            record["evaluator_function_arn"] = FUNCTION + "-other"
        else:
            record["retained"]["review"]["criteria"][0]["quotes"] = ["Invented support"]
        data = managed.encoded(record)
        c.s3.objects[ref["key"]] = data
        ref["sha256"] = hashlib.sha256(data).hexdigest()
    c.result["explanation"] = json.dumps(ref)
    with pytest.raises(ValueError):
        c.transport.review(c.rubric, row(), c.judge, c.reviewer)


def test_timeout_is_retained_once_without_a_second_model_call(completed_review):
    c = completed_review
    c.s3.objects.clear()
    calls = []

    def timeout(**kwargs):
        calls.append(kwargs)
        raise TimeoutError("must not appear in public errors")

    result = c.handler.run(
        event(c.value),
        SimpleNamespace(
            get_remaining_time_in_millis=lambda: 299_000, invoked_function_arn=FUNCTION
        ),
        s3=c.s3,
        bedrock=SimpleNamespace(converse=timeout),
        root=c.root,
        settings=c.settings,
    )
    assert result["label"] == "INCOMPLETE"
    record = json.loads(next(iter(c.s3.objects.values())))
    assert record["retained"]["status"] == "ERROR"
    assert record["retained"]["usage_unknown"] is True
    assert "must not appear" not in json.dumps(record)
    c.handler.run(
        event(c.value),
        SimpleNamespace(
            get_remaining_time_in_millis=lambda: 299_000, invoked_function_arn=FUNCTION
        ),
        s3=c.s3,
        bedrock=SimpleNamespace(converse=timeout),
        root=c.root,
        settings=c.settings,
    )
    assert len(calls) == 1


@pytest.mark.parametrize("problem", ["time", "package", "source", "rubric"])
def test_lambda_refuses_before_model_call(completed_review, problem):
    c = completed_review
    c.s3.objects.clear()
    c.bedrock.requests.clear()
    remaining = 299_000
    if problem == "time":
        remaining = 269_999
    elif problem == "package":
        (c.root / "review.py").write_text("changed")
    elif problem == "source":
        c.settings["SOURCE_REVISION"] = "c" * 40
    else:
        c.value["rubric_sha256"] = "c" * 64
    with pytest.raises(ValueError):
        c.handler.run(
            event(c.value),
            SimpleNamespace(
                get_remaining_time_in_millis=lambda: remaining, invoked_function_arn=FUNCTION
            ),
            s3=c.s3,
            bedrock=c.bedrock,
            root=c.root,
            settings=c.settings,
        )
    assert c.bedrock.requests == []


def test_escaped_payload_is_bounded_before_service_call():
    rubric = json.loads((ROOT / "workshop/skill-study/midweek-rubric.json").read_text())
    value = managed.review_input(row(), rubric, REVISION)
    value["observations"][0]["output"] = '"' * 1_600_000
    managed.validate_input(value)  # The inner value fits; double JSON encoding does not.
    with pytest.raises(ValueError, match="payload budget"):
        managed.input_span(value)


@pytest.mark.parametrize("status", ["CREATING", "CREATE_FAILED", "DELETING"])
def test_inactive_evaluator_refuses_startup(monkeypatch, status):
    monkeypatch.setenv("WORKSHOP_EVALUATION_RESULTS_BUCKET", "test-results")
    for name, value in zip(
        managed.ID_SETTINGS, ["opus-abcdefghij", "sonnet-abcdefghij"], strict=True
    ):
        monkeypatch.setenv(name, value)
    control = SimpleNamespace(
        get_evaluator=lambda **kw: {
            "status": status,
            "level": "SESSION",
            "evaluatorConfig": {"codeBased": {}},
        }
    )
    with pytest.raises(ValueError, match="active session"):
        managed.ManagedEvaluations(None, control, REVISION)


def test_managed_transport_error_cannot_fall_back_to_backend(completed_review):
    from workshop_backend.live_comparison import LiveComparisons

    c = completed_review

    def unavailable(**kwargs):
        raise TimeoutError("service did not answer")

    c.transport.client = SimpleNamespace(evaluate=unavailable)
    service = SimpleNamespace(managed_evaluations=c.transport, bedrock=None)
    with pytest.raises(TimeoutError):
        LiveComparisons.review(service, c.rubric, row(), c.judge)


@pytest.mark.parametrize("identity", [None, "", "not-an-arn"])
def test_missing_lambda_identity_refuses_before_model_call(completed_review, identity):
    c = completed_review
    c.bedrock.requests.clear()
    with pytest.raises(ValueError, match="Lambda identity"):
        c.handler.run(
            event(c.value),
            SimpleNamespace(
                invoked_function_arn=identity, get_remaining_time_in_millis=lambda: 299_000
            ),
            s3=c.s3,
            bedrock=c.bedrock,
            root=c.root,
            settings=c.settings,
        )
    assert not c.bedrock.requests


def test_cached_review_from_another_lambda_is_refused(completed_review):
    c = completed_review
    c.bedrock.requests.clear()
    with pytest.raises(ValueError, match="identity mismatch"):
        c.handler.run(
            event(c.value),
            SimpleNamespace(
                invoked_function_arn=FUNCTION + "-other",
                get_remaining_time_in_millis=lambda: 299_000,
            ),
            s3=c.s3,
            bedrock=c.bedrock,
            root=c.root,
            settings=c.settings,
        )
    assert not c.bedrock.requests


@pytest.mark.parametrize("function", [FUNCTION, "", None, "not-an-arn"])
def test_startup_binds_each_reviewer_to_configured_lambda(monkeypatch, function):
    monkeypatch.setenv("WORKSHOP_EVALUATION_RESULTS_BUCKET", "test-results")
    for name, value in zip(
        managed.ID_SETTINGS, ["opus-abcdefghij", "sonnet-abcdefghij"], strict=True
    ):
        monkeypatch.setenv(name, value)
    control = SimpleNamespace(
        get_evaluator=lambda **kw: {
            "status": "ACTIVE",
            "level": "SESSION",
            "evaluatorConfig": {"codeBased": {"lambdaConfig": {"lambdaArn": function}}},
        }
    )
    session = SimpleNamespace(client=lambda *a, **kw: object())
    if function == FUNCTION:
        transport = managed.ManagedEvaluations(session, control, REVISION)
        assert transport.functions == dict.fromkeys(judging.JUDGES, FUNCTION)
    else:
        with pytest.raises(ValueError, match="Lambda function"):
            managed.ManagedEvaluations(session, control, REVISION)


#: Seconds of silence after which the proxy forgets a connection, like a NAT gateway
#: past its 350-second idle timeout, scaled down.
IDLE_SECONDS = 0.5


@pytest.fixture
def idle_resetting_endpoint():
    """An Evaluate endpoint behind a proxy that resets connections left idle.

    The proxy answers the first packet on a forgotten connection with RST and never
    forwards it, so the client's pooled connection looks open until it is reused.
    """
    answer: dict = {}
    requests: list[str] = []

    class Evaluate(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            requests.append(self.path)
            body = json.dumps(answer["body"]).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Evaluate)
    proxy = socket.create_server(("127.0.0.1", 0))

    def forward(source, target, last, *, reset_when_idle):
        try:
            while data := source.recv(65536):
                if reset_when_idle and time.monotonic() - last[0] > IDLE_SECONDS:
                    source.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
                    break
                last[0] = time.monotonic()
                target.sendall(data)
        except OSError:
            pass
        source.close()
        target.close()

    def accept():
        while True:
            try:
                client, _ = proxy.accept()
            except OSError:
                return
            upstream = socket.create_connection(server.server_address)
            last = [time.monotonic()]
            for source, target, reset in ((client, upstream, True), (upstream, client, False)):
                threading.Thread(
                    target=forward,
                    args=(source, target, last),
                    kwargs={"reset_when_idle": reset},
                    daemon=True,
                ).start()

    threading.Thread(target=server.serve_forever, daemon=True).start()
    threading.Thread(target=accept, daemon=True).start()
    yield SimpleNamespace(
        url=f"http://127.0.0.1:{proxy.getsockname()[1]}", answer=answer, requests=requests
    )
    proxy.close()
    server.shutdown()
    server.server_close()


def test_review_survives_a_connection_dropped_while_idle(
    monkeypatch, completed_review, idle_resetting_endpoint
):
    c, endpoint = completed_review, idle_resetting_endpoint
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("WORKSHOP_EVALUATION_RESULTS_BUCKET", "test-results")
    ids = dict(zip(judging.JUDGES, managed.ID_SETTINGS, strict=True))
    monkeypatch.setenv(ids[c.judge], "reviewer-abcdefghij")
    monkeypatch.setenv(next(v for k, v in ids.items() if k != c.judge), "other-abcdefghij")
    endpoint.answer["body"] = {"evaluationResults": [c.result]}
    control = SimpleNamespace(
        get_evaluator=lambda **kw: {
            "status": "ACTIVE",
            "level": "SESSION",
            "evaluatorConfig": {"codeBased": {"lambdaConfig": {"lambdaArn": FUNCTION}}},
        }
    )
    aws = boto3.Session(
        aws_access_key_id="test", aws_secret_access_key="test", region_name="us-east-1"
    )

    def client(name, *, config):
        if name == "s3":
            return c.s3
        return aws.client(name, endpoint_url=endpoint.url, config=config)

    transport = managed.ManagedEvaluations(SimpleNamespace(client=client), control, REVISION)
    first = transport.review(c.rubric, row(), c.judge, c.reviewer)
    time.sleep(IDLE_SECONDS * 2)
    second = transport.review(c.rubric, row(), c.judge, c.reviewer)

    assert second == first
    assert second["status"] == "COMPLETED"
    # The reset attempt never reached the service; only the warm call and the retry did.
    assert len(endpoint.requests) == 2
