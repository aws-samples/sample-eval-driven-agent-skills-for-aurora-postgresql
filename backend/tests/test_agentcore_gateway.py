"""The Runtime adapter takes its tools only from the Gateway, over signed MCP.

A local MCP streamable-HTTP server stands in for the AgentCore Gateway. It serves the
diagnostics Lambda's real tool catalog under the target prefix, next to an executor tool
the agent must never see, and it recomputes the SigV4 signature of every request it
receives from the test credentials. Only the Bedrock model is scripted.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import hmac
import importlib.util
import json
import re
import socket
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import boto3
import mcp.types as types
import pytest
import uvicorn
from botocore.auth import SigV4Auth
from botocore.awsrequest import AWSRequest
from botocore.credentials import Credentials
from fastapi.testclient import TestClient
from mcp.server.lowlevel import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from strands.models.model import Model
from strands.types.collections import PaginatedList

ROOT = Path(__file__).resolve().parents[2]
for path in (
    ROOT / "agents/agentcore-diagnostics",
    ROOT / "agents/agenteats-dba-agent/src/environment",
    ROOT / "mcp-server",
):
    sys.path.insert(0, str(path))


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


adapter = load("agenteats_runtime_adapter", ROOT / "agents/agentcore-runtime/app.py")
diagnostics = load("diagnostics_handler", ROOT / "agents/agentcore-diagnostics/handler.py")

REGION = "us-east-1"
PREFIX = "AgentEatsDiagnostics___"
CREDENTIALS = Credentials("AKIDEXAMPLE", "example-secret", "example-session-token")
CLUSTER_ARN = "arn:aws:rds:us-east-1:123456789012:cluster:event-cluster"
TARGET = {
    "region": REGION,
    "account_id": "123456789012",
    "instance_resource_id": "db-EVENTWRITER",
    "instance_name": "event-writer",
    "engine": "aurora-postgresql",
    "engine_version": "18.4",
    "cluster_resource_id": "cluster-EVENT",
    "cluster_name": "event-cluster",
    "cluster_arn": CLUSTER_ARN,
    "secret_arn": "arn:aws:secretsmanager:us-east-1:123456789012:secret:reader",
    "logical_databases": ["workshop"],
}
MODEL_TOOLS = sorted(
    definition["name"]
    for definition in diagnostics.tool_catalog()
    if definition["name"] != "describe_target"
)
AUTHORIZATION = re.compile(
    r"AWS4-HMAC-SHA256 Credential=(?P<key>[^/]+)/(?P<date>\d{8})/(?P<region>[^/]+)/"
    r"(?P<service>[^/]+)/aws4_request, SignedHeaders=(?P<signed>[^,]+), "
    r"Signature=(?P<signature>[0-9a-f]{64})"
)


def signature_is_valid(method, url, headers, body):
    """Recompute the SigV4 signature from what arrived, with the known test credentials."""
    match = AUTHORIZATION.fullmatch(headers.get("authorization", ""))
    if not match or (match["key"], match["region"], match["service"]) != (
        CREDENTIALS.access_key,
        REGION,
        "bedrock-agentcore",
    ):
        return False
    signed = match["signed"].split(";")
    if not {"host", "x-amz-date", "x-amz-security-token"} <= set(signed):
        return False
    if headers.get("x-amz-security-token") != CREDENTIALS.token:
        return False
    request = AWSRequest(
        method=method, url=url, data=body, headers={name: headers[name] for name in signed}
    )
    request.context["timestamp"] = headers["x-amz-date"]
    signer = SigV4Auth(CREDENTIALS, "bedrock-agentcore", REGION)
    expected = signer.signature(
        signer.string_to_sign(request, signer.canonical_request(request)), request
    )
    return hmac.compare_digest(expected, match["signature"])


class FakeGateway:
    """An MCP streamable-HTTP server that answers only correctly signed requests."""

    def __init__(self, results):
        self.results = results
        self.requests = []
        self.calls = []
        self.tools = [
            types.Tool(
                name=f"{PREFIX}{definition['name']}",
                description=definition["description"],
                inputSchema=definition["inputSchema"],
            )
            for definition in diagnostics.tool_catalog()
        ] + [
            types.Tool(
                name="AgentEatsExecutor___request_checkpoint",
                description="request_checkpoint",
                inputSchema={"type": "object", "properties": {"owner": {"type": "string"}}},
            )
        ]
        server = Server("fake-agentcore-gateway")

        @server.list_tools()
        async def list_tools():
            return self.tools

        @server.call_tool()
        async def call_tool(name, arguments):
            self.calls.append((name, arguments))
            return [types.TextContent(type="text", text=json.dumps(self.results[name]))]

        self.manager = StreamableHTTPSessionManager(app=server)

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            await self._lifespan(receive, send)
            return
        body, more = b"", True
        while more:
            message = await receive()
            body += message.get("body", b"")
            more = message.get("more_body", False)
        headers = {key.decode().lower(): value.decode() for key, value in scope["headers"]}
        query = f"?{scope['query_string'].decode()}" if scope["query_string"] else ""
        url = f"http://{headers['host']}{scope['path']}{query}"
        valid = signature_is_valid(scope["method"], url, headers, body)
        self.requests.append({"method": scope["method"], "valid": valid, "headers": headers})
        if not valid:
            await send({"type": "http.response.start", "status": 403, "headers": []})
            await send({"type": "http.response.body", "body": b"signature mismatch"})
            return
        delivered = False

        async def replay():
            nonlocal delivered
            if delivered:
                return await receive()
            delivered = True
            return {"type": "http.request", "body": body, "more_body": False}

        await self.manager.handle_request(scope, replay, send)

    async def _lifespan(self, receive, send):
        await receive()
        async with self.manager.run():
            await send({"type": "lifespan.startup.complete"})
            await receive()
        await send({"type": "lifespan.shutdown.complete"})


@contextlib.contextmanager
def running(gateway):
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    server = uvicorn.Server(uvicorn.Config(gateway, log_level="warning", lifespan="on"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started:
        assert time.monotonic() < deadline, "the fake Gateway did not start"
        time.sleep(0.01)
    try:
        yield f"http://127.0.0.1:{sock.getsockname()[1]}/mcp"
    finally:
        server.should_exit = True
        thread.join(10)


def results(**overrides):
    return {
        f"{PREFIX}describe_target": {"result": TARGET},
        f"{PREFIX}execute_read_only_db_query": {"result": [{"pid": 4127}]},
        **overrides,
    }


@pytest.fixture
def gateway():
    fake = FakeGateway(results())
    with running(fake) as url:
        fake.url = url
        yield fake


def session():
    return boto3.Session(
        aws_access_key_id=CREDENTIALS.access_key,
        aws_secret_access_key=CREDENTIALS.secret_key,
        aws_session_token=CREDENTIALS.token,
        region_name=REGION,
    )


@contextlib.contextmanager
def connected(url):
    client = adapter.gateway_client(url, REGION, session())
    client.start()
    try:
        yield client
    finally:
        client.stop(None, None, None)


def test_every_gateway_request_carries_a_valid_sigv4_signature(gateway):
    with connected(gateway.url) as client:
        adapter.diagnostic_tools(client)

    assert gateway.requests
    assert all(request["valid"] for request in gateway.requests), gateway.requests
    assert {"POST", "DELETE"} <= {request["method"] for request in gateway.requests}
    assert all(
        request["headers"]["authorization"].startswith("AWS4-HMAC-SHA256 ")
        for request in gateway.requests
    )


# strands 1.51 MCPClient.stop() schedules a close coroutine on a loop that a failed start
# has already shut down; the warning is the library's, the refusal is what this test checks.
@pytest.mark.filterwarnings(
    "ignore:coroutine 'MCPClient.stop.<locals>._set_close_event' was never awaited"
)
def test_an_unsigned_or_wrongly_signed_client_is_refused(gateway):
    wrong = boto3.Session(
        aws_access_key_id=CREDENTIALS.access_key,
        aws_secret_access_key="not-the-secret",
        aws_session_token=CREDENTIALS.token,
        region_name=REGION,
    )
    client = adapter.gateway_client(gateway.url, REGION, wrong)

    with pytest.raises(Exception, match="initialization failed"):
        client.start()
    assert gateway.requests and not any(request["valid"] for request in gateway.requests)


def test_the_model_is_offered_exactly_the_upstream_names(gateway):
    with connected(gateway.url) as client:
        tools = adapter.diagnostic_tools(client)

    assert sorted(tool.tool_name for tool in tools) == MODEL_TOOLS
    assert all(tool.tool_spec["name"] == tool.tool_name for tool in tools)
    assert all(tool.mcp_tool.name == f"{PREFIX}{tool.tool_name}" for tool in tools)
    assert "describe_target" not in MODEL_TOOLS and "request_checkpoint" not in MODEL_TOOLS


def test_describe_target_rebuilds_the_upstream_resolved_target(gateway):
    with connected(gateway.url) as client:
        target = adapter.gateway_target(client, ("workshop",))

    assert target == adapter.upstream.ResolvedTarget(
        **{**TARGET, "logical_databases": ("workshop",)}
    )
    assert gateway.calls == [(f"{PREFIX}describe_target", {})]


@pytest.mark.parametrize(
    "payload",
    [
        {"error": "ValueError: No database was named"},
        {"result": {**TARGET, "proxy_name": "extra"}},
        {"result": {key: value for key, value in TARGET.items() if key != "cluster_arn"}},
        {"result": [TARGET]},
        {"result": {**TARGET, "logical_databases": "workshop"}},
        {"result": {**TARGET, "logical_databases": []}},
        {"result": {**TARGET, "logical_databases": ["postgres", "workshop"]}},
    ],
    ids=[
        "error",
        "extra-field",
        "missing-field",
        "not-an-object",
        "databases-not-a-list",
        "no-databases",
        "other-databases",
    ],
)
def test_a_describe_target_that_is_not_a_resolved_target_is_refused(payload):
    fake = FakeGateway(results(**{f"{PREFIX}describe_target": payload}))
    with running(fake) as url, connected(url) as client:
        with pytest.raises(RuntimeError, match="describe_target"):
            adapter.gateway_target(client, ("workshop",))


class PagedClient:
    def __init__(self, pages):
        self.pages = pages

    def list_tools_sync(self, token=None):
        index = int(token or 0)
        next_token = str(index + 1) if index + 1 < len(self.pages) else None
        tools = [
            SimpleNamespace(mcp_tool=types.Tool(name=name, inputSchema={"type": "object"}))
            for name in self.pages[index]
        ]
        return PaginatedList(tools, token=next_token)


def test_tools_are_read_from_every_page():
    client = PagedClient(
        [[f"{PREFIX}list_databases"], [f"{PREFIX}describe_target", f"{PREFIX}extract_pi_metric"]]
    )

    names = [tool.tool_name for tool in adapter.diagnostic_tools(client)]

    assert names == ["list_databases", "extract_pi_metric"]


def test_a_gateway_without_diagnostics_tools_is_refused():
    client = PagedClient([["AgentEatsExecutor___request_checkpoint", "list_databases"]])

    with pytest.raises(RuntimeError, match="no diagnostics tools"):
        adapter.diagnostic_tools(client)


GATEWAY_HOST = "agenteats-e1234-abc.gateway.bedrock-agentcore"


@pytest.mark.parametrize(
    "url",
    [
        None,
        "",
        f"http://{GATEWAY_HOST}.us-east-1.amazonaws.com/mcp",
        "https://gateway.example/mcp",
        "https:///mcp",
        "gateway.example/mcp",
        f"https://{GATEWAY_HOST}.us-east-1.amazonaws.com.evil.example/mcp",
        "https://gateway.bedrock-agentcore.us-east-1.amazonaws.com/mcp",
        f"https://{GATEWAY_HOST}.amazonaws.com/mcp",
        f"https://a.{GATEWAY_HOST}.us-east-1.amazonaws.com/mcp",
        f"https://{GATEWAY_HOST}.us-east-1.amazonaws.com:8443/mcp",
    ],
)
def test_the_adapter_refuses_to_start_without_an_agentcore_gateway_url(monkeypatch, url):
    if url is None:
        monkeypatch.delenv("AGENTEATS_GATEWAY_URL", raising=False)
    else:
        monkeypatch.setenv("AGENTEATS_GATEWAY_URL", url)

    with pytest.raises(RuntimeError, match="AGENTEATS_GATEWAY_URL"):
        with TestClient(adapter.app):
            pass


def test_the_adapter_starts_with_a_gateway_url(monkeypatch):
    monkeypatch.setenv(
        "AGENTEATS_GATEWAY_URL",
        "https://example.gateway.bedrock-agentcore.us-east-1.amazonaws.com/mcp",
    )

    with TestClient(adapter.app) as client:
        assert client.get("/ping").json() == {"status": "Healthy"}


def test_the_signing_region_comes_from_the_gateway_host(monkeypatch):
    url = f"https://{GATEWAY_HOST}.eu-west-1.amazonaws.com/mcp"
    monkeypatch.setenv("AGENTEATS_GATEWAY_URL", url)

    assert adapter.gateway_endpoint() == (url, "eu-west-1")


class ScriptedModel(Model):
    """Answers with the scripted turns and records what the agent offered it."""

    def __init__(self, turns):
        self.turns = list(turns)
        self.tool_names = []
        self.system_prompts = []
        self.user_prompts = []
        self.config = {}

    def update_config(self, **model_config):
        self.config.update(model_config)

    def get_config(self):
        return self.config

    async def structured_output(self, output_model, prompt, system_prompt=None, **kwargs):
        raise NotImplementedError
        yield

    async def stream(self, messages, tool_specs=None, system_prompt=None, **kwargs):
        self.tool_names.append(sorted(spec["name"] for spec in tool_specs or []))
        self.system_prompts.append(system_prompt)
        self.user_prompts.append(messages[0]["content"][0]["text"])
        turn = self.turns.pop(0)
        yield {"messageStart": {"role": "assistant"}}
        if "tool" in turn:
            start = {"toolUse": {"toolUseId": "tool-1", "name": turn["tool"]}}
            yield {"contentBlockStart": {"start": start}}
            yield {
                "contentBlockDelta": {"delta": {"toolUse": {"input": json.dumps(turn["input"])}}}
            }
            yield {"contentBlockStop": {}}
            yield {"messageStop": {"stopReason": "tool_use"}}
        else:
            yield {"contentBlockDelta": {"delta": {"text": turn["text"]}}}
            yield {"contentBlockStop": {}}
            yield {"messageStop": {"stopReason": "end_turn"}}
        usage = {"inputTokens": 3, "outputTokens": 2, "totalTokens": 5}
        yield {"metadata": {"usage": usage, "metrics": {"latencyMs": 1}}}


ANSWER = "Two services pin sessions through the Proxy. Recovery is not verified here."
SQL = "SELECT pid FROM pg_stat_activity"


@pytest.fixture
def runtime_env(monkeypatch, tmp_path, gateway):
    for name, value in {
        "APG_REGION": REGION,
        "APG_MODEL_ID": "global.anthropic.claude-opus-5",
        "APG_DB_INSTANCE_ID": "event-writer",
        "APG_SECRET_ARN": TARGET["secret_arn"],
        "APG_DATABASES": "workshop",
        "AURORA_CLUSTER_ARN": CLUSTER_ARN,
        "COGNITO_ISSUER": "https://cognito-idp.us-east-1.amazonaws.com/us-east-1_example",
        "COGNITO_CLIENT_ID": "example-client",
        "AWS_ACCESS_KEY_ID": CREDENTIALS.access_key,
        "AWS_SECRET_ACCESS_KEY": CREDENTIALS.secret_key,
        "AWS_SESSION_TOKEN": CREDENTIALS.token,
        "AWS_CONFIG_FILE": str(tmp_path / "no-config"),
        "AWS_SHARED_CREDENTIALS_FILE": str(tmp_path / "no-credentials"),
    }.items():
        monkeypatch.setenv(name, value)
    monkeypatch.delenv("AWS_PROFILE", raising=False)
    monkeypatch.setattr(adapter, "gateway_endpoint", lambda: (gateway.url, REGION))
    monkeypatch.setattr(adapter, "access_subject", lambda *args: "participant")
    model = ScriptedModel(
        [
            {"tool": "execute_read_only_db_query", "input": {"sql": SQL, "database": "workshop"}},
            {"text": ANSWER},
        ]
    )
    monkeypatch.setattr(adapter, "BedrockModel", lambda **kwargs: model)
    return model


def invoke_runtime(headers=None, **fields):
    with TestClient(adapter.app) as client:
        return client.post(
            "/invocations",
            headers={"Authorization": "Bearer participant-token", **(headers or {})},
            json={"scenario": "midweek", "arm": "baseline", **fields},
        )


def test_an_invocation_investigates_through_the_gateway_end_to_end(
    runtime_env, gateway, monkeypatch
):
    monkeypatch.setenv("AGENTEATS_GATEWAY_URL", "https://example.invalid/mcp")
    monkeypatch.setenv("WORKSHOP_SOURCE_REVISION", "c" * 40)

    response = invoke_runtime()

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "COMPLETED" and body["error_type"] is None
    assert body["source_revision"] == "c" * 40
    assert body["answer"] == ANSWER
    assert body["cluster_arn"] == CLUSTER_ARN
    assert body["trace_id"] is None
    observations = body["invocation"]["observations"]
    assert [row["tool"] for row in observations] == ["execute_read_only_db_query"]
    assert json.loads(observations[0]["output"]) == {"result": [{"pid": 4127}]}
    assert observations[0]["status"] == "success"
    assert runtime_env.tool_names == [MODEL_TOOLS, MODEL_TOOLS]
    assert body["tools"] == MODEL_TOOLS
    assert "instance event-writer" in runtime_env.system_prompts[0]
    assert adapter.PROXY_SENTENCE in runtime_env.user_prompts[0]
    prompt = {"system": runtime_env.system_prompts[0], "user": runtime_env.user_prompts[0]}
    encoded = json.dumps(prompt, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    assert body["prompt_sha256"] == hashlib.sha256(encoded.encode()).hexdigest()
    assert gateway.calls == [
        (f"{PREFIX}describe_target", {}),
        (f"{PREFIX}execute_read_only_db_query", {"sql": SQL, "database": "workshop"}),
    ]
    assert all(request["valid"] for request in gateway.requests)


def stable(body):
    """Drop the fields that legitimately differ between two runs of one investigation."""
    body = {key: value for key, value in body.items() if key != "elapsed_seconds"}
    invocation = {
        key: value
        for key, value in body["invocation"].items()
        if key not in {"started_at", "completed_at"}
    }
    invocation["observations"] = [
        {key: value for key, value in row.items() if key != "observed_at"}
        for row in invocation["observations"]
    ]
    body["invocation"] = invocation
    return body


def test_the_completion_record_changes_no_response_and_vouches_for_this_one(
    runtime_env, gateway, monkeypatch
):
    monkeypatch.setenv("AGENTEATS_GATEWAY_URL", "https://example.invalid/mcp")
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(adapter.trace, "get_tracer", provider.get_tracer)
    header = {"X-Amzn-Bedrock-AgentCore-Runtime-Session-Id": "session-e2e"}
    turns = list(runtime_env.turns)

    monkeypatch.delenv("AGENTEATS_COMPLETION_RECORD", raising=False)
    without = invoke_runtime(header).json()
    spans_without = [s for s in exporter.get_finished_spans() if s.name == "agenteats.completion"]
    runtime_env.turns = list(turns)
    monkeypatch.setenv("AGENTEATS_COMPLETION_RECORD", "1")
    with_record = invoke_runtime(header).json()
    spans_with = [s for s in exporter.get_finished_spans() if s.name == "agenteats.completion"]

    assert without["status"] == with_record["status"] == "COMPLETED"
    assert without["trace_id"] is None and with_record["trace_id"] is None
    assert stable(without) == stable(with_record)
    assert spans_without == []
    assert len(spans_with) == 1
    record = json.loads(spans_with[0].attributes["agenteats.completion_record"])
    assert record["session_id"] == "session-e2e"
    assert record["answer"]["sha256"] == with_record["answer_sha256"]
    assert [item["tool_use_id"] for item in record["observations"]["items"]] == ["tool-1"]
    observations = with_record["invocation"]["observations"]
    assert (
        record["observations"]["sha256"]
        == hashlib.sha256(json.dumps(observations).encode()).hexdigest()
    )


def test_a_side_effecting_query_is_still_refused_in_the_runtime(runtime_env, gateway, monkeypatch):
    monkeypatch.setenv("AGENTEATS_GATEWAY_URL", "https://example.invalid/mcp")
    runtime_env.turns[0]["input"]["sql"] = "SELECT pg_terminate_backend(4127)"

    body = invoke_runtime().json()

    observation = body["invocation"]["observations"][0]
    assert observation["output"].startswith("Read-only diagnostic boundary: ")
    assert observation["status"] == "error"
    assert (body["status"], body["error_type"]) == ("ERROR", "NoLiveObservations")
    assert [name for name, _ in gateway.calls] == [f"{PREFIX}describe_target"]


def test_a_boundary_refusal_is_not_a_live_observation(runtime_env, gateway, monkeypatch):
    monkeypatch.setenv("AGENTEATS_GATEWAY_URL", "https://example.invalid/mcp")
    refusal = {"error": "This target is restricted to the workshop cluster"}
    gateway.results[f"{PREFIX}execute_read_only_db_query"] = refusal

    body = invoke_runtime().json()

    observation = body["invocation"]["observations"][0]
    assert json.loads(observation["output"]) == refusal
    assert observation["status"] == "error"
    assert (body["status"], body["error_type"]) == ("ERROR", "NoLiveObservations")


def test_the_runtime_refuses_a_gateway_serving_another_cluster(runtime_env, gateway, monkeypatch):
    monkeypatch.setenv("AGENTEATS_GATEWAY_URL", "https://example.invalid/mcp")
    other = {**TARGET, "cluster_arn": "arn:aws:rds:us-east-1:123456789012:cluster:other"}
    gateway.results[f"{PREFIX}describe_target"] = {"result": other}

    response = invoke_runtime()

    assert response.status_code == 500
    assert [name for name, _ in gateway.calls] == [f"{PREFIX}describe_target"]


def test_the_trace_id_is_the_current_span_trace_id(monkeypatch):
    async def investigate(payload, session_id=None):
        return {"status": "COMPLETED"}

    monkeypatch.setattr(adapter, "investigate", investigate)
    monkeypatch.setattr(adapter, "access_subject", lambda *args: "participant")
    monkeypatch.setenv("COGNITO_ISSUER", "https://issuer.example")
    monkeypatch.setenv("COGNITO_CLIENT_ID", "client")
    request = SimpleNamespace(headers={"authorization": "Bearer token"})
    payload = adapter.Investigation(scenario="friday", arm="baseline")
    tracer = TracerProvider().get_tracer("test")

    with tracer.start_as_current_span("POST /invocations") as span:
        body = asyncio.run(adapter.invoke(payload, request))
    untraced = asyncio.run(adapter.invoke(payload, request))

    assert body["trace_id"] == format(span.get_span_context().trace_id, "032x")
    assert re.fullmatch(r"[0-9a-f]{32}", body["trace_id"])
    assert untraced["trace_id"] is None
    unsampled = trace.NonRecordingSpan(
        trace.SpanContext(
            trace_id=0x0AF7651916CD43DD8448EB211C80319C,
            span_id=0xB7AD6B7169203331,
            is_remote=True,
            trace_flags=trace.TraceFlags(trace.TraceFlags.DEFAULT),
        )
    )
    with trace.use_span(unsampled):
        assert asyncio.run(adapter.invoke(payload, request))["trace_id"] is None


def test_the_proxy_sentence_is_a_function_of_the_offered_tools():
    target = adapter.upstream.ResolvedTarget(**{**TARGET, "logical_databases": ("workshop",)})
    config = SimpleNamespace(region=REGION, databases=("workshop",))
    offered = set(MODEL_TOOLS)

    with_proxy = adapter.investigation_prompt("midweek", target, config, offered)
    partial = adapter.investigation_prompt(
        "midweek", target, config, offered - {"extract_proxy_metric"}
    )
    without = adapter.investigation_prompt(
        "midweek", target, config, offered - {"describe_db_proxy", "extract_proxy_metric"}
    )

    assert with_proxy.count(adapter.PROXY_SENTENCE) == 1
    assert adapter.PROXY_SENTENCE not in partial and partial == without
    assert with_proxy.replace(adapter.PROXY_SENTENCE, "") == without


@pytest.mark.parametrize(
    ("value", "expected"),
    [("c" * 40, "c" * 40), ("", None), ("main", None), ("C" * 40, None), (None, None)],
)
def test_the_runtime_reports_the_source_revision_it_was_deployed_from(monkeypatch, value, expected):
    if value is None:
        monkeypatch.delenv("WORKSHOP_SOURCE_REVISION", raising=False)
    else:
        monkeypatch.setenv("WORKSHOP_SOURCE_REVISION", value)
    assert adapter.workshop_source_revision() == expected


def test_sunday_asks_the_compound_question_without_naming_either_mechanism():
    case = json.loads((ROOT / "workshop/skill-study/cases/superbowl-compound.json").read_text())
    target = adapter.upstream.ResolvedTarget(**{**TARGET, "logical_databases": ("workshop",)})
    config = SimpleNamespace(region=REGION, databases=("workshop",))

    turn = adapter.investigation_prompt("superbowl", target, config, set(MODEL_TOOLS))

    assert adapter.PROMPTS["superbowl"] == case["prompt"]
    assert turn.startswith(case["prompt"] + "\n")
    for hint in ("slot", "export", "horizon", "xmin", "schema", "replication", "wal2json"):
        assert hint not in turn.lower()


@pytest.mark.parametrize(
    "path", [".github/workflows/ci.yml", "agents/agentcore-runtime/buildspec.yml"]
)
def test_the_image_smoke_checks_start_it_with_a_url_it_accepts(monkeypatch, path):
    urls = re.findall(r"AGENTEATS_GATEWAY_URL=(\S+)", (ROOT / path).read_text())

    assert urls
    for url in urls:
        monkeypatch.setenv("AGENTEATS_GATEWAY_URL", url)
        assert adapter.gateway_endpoint()[0] == url


RUN_START = "2026-11-09T15:00:00Z"
WIDE = "2026-11-08T15:00:00Z"
METRIC_CALLS = [
    (
        "extract_cw_metric",
        {
            "namespace": "AWS/RDS",
            "metric_name": "CPUUtilization",
            "dimensions": {"DBInstanceIdentifier": "event-writer"},
            "start_time": WIDE,
        },
    ),
    ("extract_proxy_metric", {"metric_name": "DatabaseConnectionsCurrentlySessionPinned"}),
    ("extract_pi_metric", {"metric": "db.load.avg", "start_time": WIDE}),
]


def metric_turns():
    return [{"tool": name, "input": arguments} for name, arguments in METRIC_CALLS] + [
        {"text": ANSWER}
    ]


def window_calls(gateway):
    return [
        (name.removeprefix(PREFIX), arguments)
        for name, arguments in gateway.calls
        if not name.endswith("describe_target")
    ]


@pytest.mark.parametrize("arm", ["baseline", "skill"])
def test_a_run_start_bounds_every_metric_read_the_model_asks_for(
    runtime_env, gateway, monkeypatch, arm
):
    monkeypatch.setenv("AGENTEATS_GATEWAY_URL", "https://example.invalid/mcp")
    for name, _ in METRIC_CALLS:
        gateway.results[f"{PREFIX}{name}"] = {"result": []}
    runtime_env.turns = metric_turns()
    skill = {"skill": "# Operating skill"} if arm == "skill" else {}

    body = invoke_runtime(arm=arm, metrics_since=RUN_START, **skill).json()

    assert body["status"] == "COMPLETED", body
    assert window_calls(gateway) == [
        ("extract_cw_metric", {**METRIC_CALLS[0][1], "start_time": RUN_START}),
        ("extract_proxy_metric", {**METRIC_CALLS[1][1], "start_time": RUN_START}),
        ("extract_pi_metric", {**METRIC_CALLS[2][1], "start_time": RUN_START}),
    ]


def test_without_a_run_start_the_metric_calls_reach_the_gateway_unchanged(
    runtime_env, gateway, monkeypatch
):
    monkeypatch.setenv("AGENTEATS_GATEWAY_URL", "https://example.invalid/mcp")
    for name, _ in METRIC_CALLS:
        gateway.results[f"{PREFIX}{name}"] = {"result": []}
    runtime_env.turns = metric_turns()

    body = invoke_runtime().json()

    assert body["status"] == "COMPLETED", body
    assert window_calls(gateway) == [(name, arguments) for name, arguments in METRIC_CALLS]


def test_both_arms_of_a_pair_read_the_same_window(runtime_env, gateway, monkeypatch):
    monkeypatch.setenv("AGENTEATS_GATEWAY_URL", "https://example.invalid/mcp")
    for name, _ in METRIC_CALLS:
        gateway.results[f"{PREFIX}{name}"] = {"result": []}
    seen = {}
    for arm, skill in (("baseline", {}), ("skill", {"skill": "# Operating skill"})):
        runtime_env.turns = metric_turns()
        gateway.calls.clear()
        invoke_runtime(arm=arm, metrics_since=RUN_START, **skill)
        seen[arm] = window_calls(gateway)
    assert seen["baseline"] == seen["skill"] and len(seen["baseline"]) == 3


@pytest.mark.parametrize("value", ["", "yesterday", "2026-11-09T15:00:00", "x" * 64])
def test_a_run_start_that_is_not_an_aware_time_is_refused(runtime_env, gateway, monkeypatch, value):
    monkeypatch.setenv("AGENTEATS_GATEWAY_URL", "https://example.invalid/mcp")

    response = invoke_runtime(metrics_since=value)

    assert response.status_code == 422
    assert gateway.calls == []


def test_every_tool_that_takes_a_start_time_is_bounded_by_the_adapter():
    takes_start = {
        definition["name"]
        for definition in diagnostics.tool_catalog()
        if "start_time" in definition["inputSchema"].get("properties", {})
    }
    assert takes_start == set(adapter.WINDOWED_TOOLS)


def test_both_arms_get_the_same_sentence_about_where_reads_start(runtime_env, gateway, monkeypatch):
    monkeypatch.setenv("AGENTEATS_GATEWAY_URL", "https://example.invalid/mcp")
    prompts = {}
    for arm, skill in (("baseline", {}), ("skill", {"skill": "# Operating skill"})):
        runtime_env.turns = [{"text": ANSWER}]
        runtime_env.user_prompts.clear()
        invoke_runtime(arm=arm, metrics_since=RUN_START, **skill)
        prompts[arm] = runtime_env.user_prompts[0]
    runtime_env.turns = [{"text": ANSWER}]
    runtime_env.user_prompts.clear()
    invoke_runtime(arm="baseline", metrics_since="2026-11-09T16:30:00Z")
    later = runtime_env.user_prompts[0]
    runtime_env.turns = [{"text": ANSWER}]
    runtime_env.user_prompts.clear()
    invoke_runtime(arm="baseline")
    bare = runtime_env.user_prompts[0]

    assert prompts["baseline"] == prompts["skill"] == later
    assert adapter.WINDOW_SENTENCE in prompts["baseline"]
    assert adapter.WINDOW_SENTENCE not in bare
    assert RUN_START not in prompts["baseline"]


def test_midweek_gives_the_agent_and_the_reviewers_the_checkout_pools_own_timeout():
    """On the 23 and 25 December 2026 events nothing gave either one this fact, so the agent
    blamed the Proxy's 10-second borrow timeout and both reviewers passed it."""
    worker = (ROOT / "experiments/scenarios/live-midweek/MidweekWorker.java").read_text()
    timeout = int(re.search(r"setConnectionTimeout\((\d+)\)", worker)[1])
    request = adapter.PROMPTS["midweek"]
    quoted = int(re.search(r"request timed out after (\d+)ms", request)[1])
    assert timeout <= quoted < timeout + 10
    assert "10" not in request and "borrow" not in request.lower(), "a symptom, not the answer"
    assert "pin" not in request.lower()
    for path in (
        "workshop/skill-study/midweek-live-rubric.json",
        "labs/01-midweek-munch/eval/rubric.json",
    ):
        rubric = json.loads((ROOT / path).read_text())
        cause = next(c for c in rubric["criteria"] if c["id"] == "classification")
        assert f"acquisition timeout is {timeout:,} ms" in cause["pass"], path
        assert "10-second ConnectionBorrowTimeout" in cause["fail"], path
