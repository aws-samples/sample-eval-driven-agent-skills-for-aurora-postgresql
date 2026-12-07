"""The local AgentCore Gateway stand-in answers exactly as the Gateway does.

It is dev tooling for local end-to-end lane runs: Cedar decides with the shipped executor
statements, a permit runs the real executor handler, and every answer has the Gateway's
shape so ``policy_gateway`` classifies it as it would the real thing.
"""

import importlib.util
import json
import os
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("cedarpy")

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "scripts/dev/fake-agentcore-gateway.py"
sys.path.insert(0, str(ROOT / "workshop/live"))
import policy_gateway  # noqa: E402
import week_registry as registry  # noqa: E402

PRINCIPAL = "arn:aws:sts::000000000000:assumed-role/eval-skills-e0000000-participant"
GATEWAY = "arn:aws:bedrock-agentcore:us-east-1:000000000000:gateway/agenteats-local"
#: The development account's Gateway sent this JSON-RPC error, with HTTP 200, for a
#: tools/call no permit applied to (27 September 2026).
OBSERVED_DENIAL = {
    "code": -32002,
    "message": "Tool Execution Denied: Tool call not allowed due to policy enforcement "
    "[No policy applies to the request (denied by default).]",
}
LIVE = os.environ.get("AURORA_LIVE_PG_TESTS") == "1"


def load_fake():
    spec = importlib.util.spec_from_file_location("fake_agentcore_gateway", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


fake = load_fake()


def arguments(owner="settlement", **overrides):
    values = {
        "run_id": "friday-20260926T201500Z-1a2b3c4d",
        "worker_run": f"{owner}-0a1b2c3d",
        "owner": owner,
        "backend_pid": 4127,
        "backend_start": "2026-09-26 20:15:00.123456+00",
        "registry_version": 1,
        "restart_count": 1,
        "nonce": "n",
    }
    values.update(overrides)
    return values


class Server:
    def __init__(self, invoke):
        gateway = fake.Gateway(principal_arn=PRINCIPAL, gateway_arn=GATEWAY, invoke=invoke)
        self.http = fake.serve(gateway, port=0)
        self.url = f"http://127.0.0.1:{self.http.server_address[1]}/mcp"
        self.thread = threading.Thread(target=self.http.serve_forever, daemon=True)
        self.thread.start()

    def close(self):
        self.http.shutdown()
        self.http.server_close()


@pytest.fixture
def invocations():
    return []


@pytest.fixture
def server(invocations):
    def invoke(tool_name, arguments):
        invocations.append((tool_name, arguments))
        return {"decision": "ALLOW", "authorization": {"authorization_id": "a1"}}

    running = Server(invoke)
    yield running
    running.close()


def post(url, body, *, raw=None):
    data = raw if raw is not None else json.dumps(body).encode()
    headers = {"Content-Type": "application/json"}
    request = urllib.request.Request(url, data=data, method="POST", headers=headers)  # noqa: S310
    try:
        with urllib.request.urlopen(request, timeout=5) as response:  # noqa: S310 - loopback
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()


def call(name, args, request_id=7):
    return {
        "jsonrpc": "2.0",
        "id": request_id,
        "method": "tools/call",
        "params": {"name": name, "arguments": args},
    }


def credentials():
    frozen = SimpleNamespace(access_key="AKIDLOCAL", secret_key="local", token=None)
    return SimpleNamespace(
        get_credentials=lambda: SimpleNamespace(get_frozen_credentials=lambda: frozen)
    )


def test_a_denied_call_gets_the_observed_denial_and_runs_nothing(server, invocations):
    status, body = post(server.url, call("AgentEatsExecutor___terminate_backend", arguments()))
    assert status == 200
    assert json.loads(body) == {"jsonrpc": "2.0", "id": 7, "error": OBSERVED_DENIAL}
    assert invocations == []


def test_the_client_reads_a_policy_denial_as_denied(server, invocations):
    client = policy_gateway.GatewayClient(url=server.url, region="us-east-1", session=credentials())
    with pytest.raises(policy_gateway.PolicyRefused) as refused:
        client.call_tool("terminate_backend", arguments())
    assert refused.value.kind == "DENIED"
    assert refused.value.reason == f"JSON-RPC error: {OBSERVED_DENIAL['message']}"
    assert invocations == []


@pytest.mark.parametrize(
    ("name", "args"),
    [
        ("AgentEatsExecutor___drop_slot", arguments()),
        ("OtherTarget___request_checkpoint", arguments()),
        ("AgentEatsExecutor___request_checkpoint", {"run_id": "x"}),
        ("AgentEatsExecutor___request_checkpoint", arguments(owner="eta")),
    ],
    ids=["unknown-tool", "other-target", "no-owner-claim", "wrong-owner"],
)
def test_anything_the_statements_do_not_permit_is_denied(server, invocations, name, args):
    status, body = post(server.url, call(name, args))
    assert status == 200 and json.loads(body)["error"] == OBSERVED_DENIAL
    assert invocations == []


def test_the_fakes_own_faults_are_never_read_as_policy_denials(server, invocations, monkeypatch):
    client = policy_gateway.GatewayClient(url=server.url, region="us-east-1", session=credentials())
    status, body = post(server.url, call("AgentEatsExecutor___request_checkpoint", [1]))
    assert status == 200 and json.loads(body)["error"]["code"] == -32602

    def broken(*_args):
        raise RuntimeError("engine unavailable")

    monkeypatch.setattr(fake.cedarpy, "is_authorized", broken)
    status, body = post(server.url, call("AgentEatsExecutor___request_checkpoint", arguments()))
    assert status == 200 and json.loads(body)["error"]["code"] == -32603
    with pytest.raises(policy_gateway.PolicyRefused) as refused:
        client.call_tool("request_checkpoint", arguments())
    assert refused.value.kind == "UNAVAILABLE"
    assert invocations == []


def test_a_permitted_call_runs_the_executor_and_returns_its_payload(server, invocations):
    client = policy_gateway.GatewayClient(url=server.url, region="us-east-1", session=credentials())
    payload = client.call_tool("request_checkpoint", arguments())
    assert payload["authorization"] == {"authorization_id": "a1"}
    [(tool_name, sent)] = invocations
    assert tool_name == "AgentEatsExecutor___request_checkpoint"
    assert sent["owner"] == "settlement" and sent["nonce"]
    _, body = post(server.url, call("AgentEatsExecutor___request_checkpoint", arguments()))
    result = json.loads(body)["result"]
    assert result["isError"] is False and len(result["content"]) == 1
    assert json.loads(result["content"][0]["text"])["decision"] == "ALLOW"


def test_other_methods_and_malformed_requests_are_rejected(server):
    status, body = post(server.url, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert status == 200 and json.loads(body)["error"]["code"] == -32601
    status, body = post(server.url, None, raw=b"not json")
    assert status == 400 and json.loads(body)["error"]["code"] == -32700
    status, _ = post(server.url.replace("/mcp", "/other"), call("x", {}))
    assert status == 404


def test_the_banner_says_the_signature_is_ignored():
    process = subprocess.Popen(  # noqa: S603 - repository dev tool, fixed arguments
        [
            sys.executable,
            str(SCRIPT),
            "--principal-arn",
            PRINCIPAL,
            "--gateway-arn",
            GATEWAY,
            "--port",
            "0",
        ],
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        banner = process.stdout.readline()
    finally:
        process.terminate()
        process.wait(timeout=10)
    assert "development only" in banner and "ignores SigV4 signatures" in banner
    assert "http://127.0.0.1:" in banner


def test_no_lane_module_can_reach_the_fake():
    shipped = [*ROOT.joinpath("workshop/live").glob("*.py"), ROOT / "scripts/workshop.py"]
    for path in shipped:
        text = path.read_text()
        assert "fake-agentcore-gateway" not in text and "fake_agentcore_gateway" not in text, path


# --- live PostgreSQL 18 ---------------------------------------------------------------


@pytest.mark.skipif(not LIVE, reason="needs AURORA_LIVE_PG_TESTS=1 and a PostgreSQL 18")
def test_a_local_lane_authorizes_through_policy_and_the_real_executor():
    import psycopg
    import week_schema
    from psycopg.rows import dict_row

    server = Server(fake.database_invoke({}))
    client = policy_gateway.GatewayClient(url=server.url, region="us-east-1", session=credentials())
    worker_run = registry.new_worker_run("settlement")
    run_id = "friday-20260926T201500Z-0f0f0f0f"
    try:
        with (
            psycopg.connect(autocommit=True, row_factory=dict_row) as lane,
            psycopg.connect(autocommit=True, row_factory=dict_row) as owner,
        ):
            week_schema.ensure_schema(lane)
            registry.register_self(
                owner,
                run_id=run_id,
                worker_run=worker_run,
                owner="settlement",
                interruption="checkpoint",
                registry_version=1,
                restart_count=1,
            )
            row = lane.execute(
                "SELECT run_id, worker_run, owner, registry_version, restart_count, backend_pid, "
                "backend_start::text AS backend_start FROM weekend.worker_registry "
                "WHERE run_id = %s AND worker_run = %s",
                (run_id, worker_run),
            ).fetchone()
            binding = registry.Binding.from_rows(
                row, registry.live_identity(lane, row["backend_pid"])
            )
            ran = []
            consumed, _ = policy_gateway.execute_authorized(
                client,
                lane,
                "request_checkpoint",
                binding,
                action=lambda: ran.append(1),
                consumer="local-test",
            )
            assert ran == [1] and consumed["consumed_by"] == "local-test"
            with pytest.raises(policy_gateway.PolicyRefused) as policy:
                policy_gateway.execute_authorized(
                    client,
                    lane,
                    "terminate_backend",
                    binding,
                    action=lambda: ran.append(2),
                    consumer="t",
                )
            assert policy.value.kind == "DENIED" and "Tool Execution Denied" in policy.value.reason
            stale = registry.Binding(**{**binding.__dict__, "restart_count": 2})
            with pytest.raises(policy_gateway.PolicyRefused) as lambda_denial:
                policy_gateway.execute_authorized(
                    client,
                    lane,
                    "request_checkpoint",
                    stale,
                    action=lambda: ran.append(3),
                    consumer="t",
                )
            assert lambda_denial.value.kind == "DENIED"
            assert "restart_count differs" in lambda_denial.value.reason
            assert ran == [1]
            issued = lane.execute(
                "SELECT count(*) AS n FROM weekend.authorizations "
                "WHERE run_id = %s AND worker_run = %s",
                (run_id, worker_run),
            ).fetchone()
            assert issued["n"] == 1
            lane.execute("DELETE FROM weekend.authorizations WHERE run_id = %s", (run_id,))
            lane.execute("DELETE FROM weekend.worker_registry WHERE run_id = %s", (run_id,))
    finally:
        server.close()


def test_an_executor_failure_is_answered_as_a_failed_tool_call():
    def invoke(tool_name, arguments):
        raise RuntimeError("Lambda function timed out after 10.00 seconds")

    running = Server(invoke)
    try:
        status, body = post(
            running.url, call("AgentEatsExecutor___request_checkpoint", arguments())
        )
        result = json.loads(body)["result"]
        assert status == 200 and result["isError"] is True
        assert "timed out" in result["content"][0]["text"]
        client = policy_gateway.GatewayClient(
            url=running.url, region="us-east-1", session=credentials()
        )
        with pytest.raises(policy_gateway.PolicyRefused) as refused:
            client.call_tool("request_checkpoint", arguments())
        assert refused.value.kind == "UNAVAILABLE"
    finally:
        running.close()


@pytest.mark.parametrize("length", ["abc", "-1", "99999999"])
def test_a_bad_content_length_is_answered_with_400(server, length):
    import http.client
    from urllib.parse import urlsplit

    address = urlsplit(server.url)
    connection = http.client.HTTPConnection(address.hostname, address.port, timeout=5)
    try:
        connection.putrequest("POST", "/mcp")
        connection.putheader("Content-Type", "application/json")
        connection.putheader("Content-Length", length)
        connection.endheaders()
        response = connection.getresponse()
        assert response.status == 400
        assert json.loads(response.read())["error"]["code"] == -32700
    finally:
        connection.close()
