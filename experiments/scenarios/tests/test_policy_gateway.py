"""The Gateway client fails closed on every path that is not an explicit ALLOW."""

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "workshop/live"))
import policy_gateway as gateway  # noqa: E402
import week_registry as registry  # noqa: E402

BINDING = registry.Binding(
    "friday-1", "settlement-17", "settlement", 4127, "2026-09-26 18:40:00+00", 7, 2
)


def rpc(result=None, error=None):
    body = {"jsonrpc": "2.0", "id": 1}
    if error is not None:
        body["error"] = error
    else:
        body["result"] = result
    return json.dumps(body).encode()


def tool_result(payload, is_error=False):
    return {"content": [{"type": "text", "text": json.dumps(payload)}], "isError": is_error}


def text_result(text, is_error=True):
    return {"content": [{"type": "text", "text": text}], "isError": is_error}


#: The Gateway's documented policy-denial response, verbatim from the AgentCore
#: developer guide ("Use an AgentCore Gateway with Policy"), with the id set to 1.
DOCUMENTED_DENIAL = (
    b'{"jsonrpc":"2.0","id":1,"result":{"isError":true,"content":[{"type":"text",'
    b'"text":"AuthorizeActionException - Tool Execution Denied: Tool call not allowed due to '
    b'policy enforcement [No policy applies to the request (denied by default).]"}]}}'
)
#: What the development account's Gateway (MCP 2025-11-25, policy engine in ENFORCE)
#: answered, with HTTP 200, to a signed tools/call no permit applied to (27 September 2026).
OBSERVED_DENIAL_MESSAGE = (
    "Tool Execution Denied: Tool call not allowed due to policy enforcement "
    "[No policy applies to the request (denied by default).]"
)
OBSERVED_DENIAL = (
    b'{"jsonrpc":"2.0","id":1,"error":{"code":-32002,"message":"'
    + OBSERVED_DENIAL_MESSAGE.encode()
    + b'"}}'
)


@pytest.mark.parametrize(
    ("payload", "findings"),
    [
        (
            {"decision": "DENY", "reason": "lifecycle completed is not active"}
            | {"registry_matches": False, "fresh": False},
            {"registry_matches": False, "fresh": None},
        ),
        (
            {"decision": "DENY", "reason": "registered backend is not live"}
            | {"registry_matches": True, "fresh": False},
            {"registry_matches": True, "fresh": False},
        ),
    ],
)
def test_an_executor_denial_keeps_the_executors_own_findings(payload, findings):
    with pytest.raises(gateway.PolicyRefused) as refused:
        gateway.classify_response(200, rpc(tool_result(payload)))
    assert refused.value.kind == "DENIED" and refused.value.findings == findings
    assert refused.value.by == "executor"


@pytest.mark.parametrize("body", [DOCUMENTED_DENIAL, OBSERVED_DENIAL])
def test_a_policy_denial_carries_no_executor_findings(body):
    with pytest.raises(gateway.PolicyRefused) as refused:
        gateway.classify_response(200, body)
    assert refused.value.kind == "DENIED" and refused.value.findings is None
    assert refused.value.by == "policy"


@pytest.mark.parametrize(
    "findings",
    [
        {"registry_matches": True, "fresh": True},
        {},
        {"registry_matches": "yes", "fresh": 1},
        {"registry_matches": True},
        {"registry_matches": True, "fresh": None},
        {"registry_matches": None, "fresh": False},
    ],
    ids=["both-true", "none", "not-bools", "fresh-missing", "fresh-null", "registry-null"],
)
def test_a_deny_that_names_no_failed_finding_is_malformed(findings):
    """The executor denies only when the registry or the backend failed; a DENY that says
    neither did cannot be read as a decision, trusted-looking or otherwise."""
    body = rpc(tool_result({"decision": "DENY", "reason": "x", **findings}))
    with pytest.raises(gateway.PolicyRefused) as refused:
        gateway.classify_response(200, body)
    assert refused.value.kind == "MALFORMED" and refused.value.findings is None


def test_allow_payload_is_returned():
    record = {"authorization_id": "a", "action": "request_checkpoint"}
    payload = gateway.classify_response(
        200, rpc(tool_result({"decision": "ALLOW", "authorization": record}))
    )
    assert payload["authorization"] == record


@pytest.mark.parametrize(
    ("status", "body", "kind"),
    [
        (
            200,
            rpc(
                tool_result(
                    {"decision": "DENY", "reason": "owner eta is not settlement"}
                    | {"registry_matches": False, "fresh": False}
                )
            ),
            "DENIED",
        ),
        (200, DOCUMENTED_DENIAL, "DENIED"),
        (200, OBSERVED_DENIAL, "DENIED"),
        (
            200,
            rpc(error={"code": -32002, "message": "Tool Execution Denied: [forbid applies]"}),
            "DENIED",
        ),
        # A JSON-RPC error object is a protocol or transport failure unless it is the
        # observed policy denial: code -32002 with a message that starts with its text.
        (200, rpc(error={"code": -32002, "message": "Internal error"}), "UNAVAILABLE"),
        (200, rpc(error={"code": -32002}), "UNAVAILABLE"),
        (
            200,
            rpc(error={"code": -32002, "message": f"Error: {OBSERVED_DENIAL_MESSAGE}"}),
            "UNAVAILABLE",
        ),
        (
            200,
            rpc(error={"code": -32002, "message": "AuthorizeActionException - denied"}),
            "UNAVAILABLE",
        ),
        (200, rpc(error={"code": -32003, "message": OBSERVED_DENIAL_MESSAGE}), "UNAVAILABLE"),
        (200, rpc(error={"code": -32603, "message": OBSERVED_DENIAL_MESSAGE}), "UNAVAILABLE"),
        (200, rpc(error={"code": "-32002", "message": OBSERVED_DENIAL_MESSAGE}), "UNAVAILABLE"),
        (200, rpc(error={"code": -32002.0, "message": OBSERVED_DENIAL_MESSAGE}), "UNAVAILABLE"),
        (200, rpc(error={"message": OBSERVED_DENIAL_MESSAGE}), "UNAVAILABLE"),
        (200, rpc(error={"code": -32003, "message": "Access denied by policy"}), "UNAVAILABLE"),
        (200, rpc(error="bare string"), "UNAVAILABLE"),
        (200, rpc(error=OBSERVED_DENIAL_MESSAGE), "UNAVAILABLE"),
        # The documented isError text is a denial only when it starts with the exception
        # name; a target failure that merely mentions it is not a policy decision.
        (
            200,
            rpc(text_result("Lambda failed: AuthorizeActionException raised by the target")),
            "UNAVAILABLE",
        ),
        (200, rpc(text_result(" AuthorizeActionException - Tool Execution Denied")), "UNAVAILABLE"),
        (200, rpc(text_result("Lambda function timed out after 10.00 seconds")), "UNAVAILABLE"),
        (200, rpc({"isError": True, "content": []}), "UNAVAILABLE"),
        (200, rpc(tool_result({"decision": "DENY", "reason": "x"}, is_error=True)), "UNAVAILABLE"),
        (
            200,
            rpc(
                tool_result(
                    {
                        "decision": "DENY",
                        "reason": "UNVERIFIABLE: TimeoutError",
                        "unverifiable": True,
                    }
                )
            ),
            "UNAVAILABLE",
        ),
        # IAM or SigV4 refused the caller before any policy was evaluated.
        (403, b'{"message":"Forbidden"}', "UNAVAILABLE"),
        (401, b'{"message":"Unauthorized"}', "UNAVAILABLE"),
        # Throttling is the service declining to decide now, not a malformed answer.
        (429, b'{"message":"Too Many Requests"}', "UNAVAILABLE"),
        (404, b"", "MALFORMED"),
        (200, rpc(tool_result({"decision": "MAYBE"})), "MALFORMED"),
        (200, b"not json", "MALFORMED"),
        (200, rpc(tool_result({"nope": 1})), "MALFORMED"),
        (200, rpc(tool_result([1, 2])), "MALFORMED"),
        (200, rpc(text_result("not json either", is_error=False)), "MALFORMED"),
        (500, b"", "UNAVAILABLE"),
        (503, b"", "UNAVAILABLE"),
    ],
)
def test_everything_else_is_refused(status, body, kind):
    with pytest.raises(gateway.PolicyRefused) as info:
        gateway.classify_response(status, body)
    assert info.value.kind == kind
    assert info.value.by is None or kind == "DENIED", "only a DENIED names a layer"


def test_documented_denial_keeps_the_gateways_text_as_the_reason():
    with pytest.raises(gateway.PolicyRefused) as info:
        gateway.classify_response(200, DOCUMENTED_DENIAL)
    assert info.value.kind == "DENIED"
    assert "AuthorizeActionException - Tool Execution Denied" in info.value.reason


def test_the_observed_denial_is_denied_with_the_gateways_text_as_the_reason():
    with pytest.raises(gateway.PolicyRefused) as info:
        gateway.classify_response(200, OBSERVED_DENIAL)
    assert info.value.kind == "DENIED"
    assert info.value.reason == f"JSON-RPC error: {OBSERVED_DENIAL_MESSAGE}"


def test_an_iam_refusal_is_unavailable_and_says_no_policy_decided():
    body = b'{"message":"User is not authorized to perform: bedrock-agentcore:InvokeGateway"}'
    with pytest.raises(gateway.PolicyRefused) as info:
        gateway.classify_response(403, body)
    assert info.value.kind == "UNAVAILABLE"
    assert (
        info.value.reason == "Gateway returned HTTP 403: the caller was refused before any policy"
    )


def test_an_ordinary_lambda_deny_is_denied_not_unavailable():
    body = rpc(
        tool_result(
            {"decision": "DENY", "reason": "lifecycle", "unverifiable": False}
            | {"registry_matches": False, "fresh": False}
        )
    )
    with pytest.raises(gateway.PolicyRefused) as info:
        gateway.classify_response(200, body)
    assert info.value.kind == "DENIED" and info.value.reason == "lifecycle"


def test_request_is_a_signed_tools_call_with_binding_arguments(monkeypatch):
    sent = {}

    def fake_send(self, request):
        sent["url"], sent["headers"], sent["body"] = (
            request.url,
            dict(request.headers),
            request.body,
        )
        return SimpleNamespace(
            status_code=200,
            content=rpc(
                tool_result({"decision": "ALLOW", "authorization": {"authorization_id": "x"}})
            ),
        )

    monkeypatch.setattr(gateway.GatewayClient, "_send", fake_send)
    session = SimpleNamespace(
        get_credentials=lambda: SimpleNamespace(
            get_frozen_credentials=lambda: SimpleNamespace(
                access_key="AK", secret_key="SK", token=None
            )
        )
    )
    client = gateway.GatewayClient("https://gw.example/mcp", "us-east-1", session)
    record = client.authorize("request_checkpoint", BINDING)
    assert record == {"authorization_id": "x"}
    body = json.loads(sent["body"])
    assert body["method"] == "tools/call"
    assert body["params"]["name"] == "AgentEatsExecutor___request_checkpoint"
    arguments = body["params"]["arguments"]
    nonce = arguments["nonce"]
    assert len(nonce) >= 16
    assert arguments == BINDING.as_arguments(nonce)
    assert len(arguments) == 8
    assert sent["headers"]["MCP-Protocol-Version"] == "2025-11-25"
    assert (
        "Authorization" in sent["headers"]
        and "AWS4-HMAC-SHA256" in sent["headers"]["Authorization"]
    )


def test_unknown_tool_is_refused_before_any_request():
    client = gateway.GatewayClient("https://gw.example/mcp", "us-east-1", session=None)
    with pytest.raises(gateway.PolicyRefused) as info:
        client.authorize("drop_slot", BINDING)
    assert info.value.kind == "DENIED"


def test_transport_error_is_unavailable(monkeypatch):
    def failing_send(self, request):
        raise OSError("connection refused")

    monkeypatch.setattr(gateway.GatewayClient, "_send", failing_send)
    session = SimpleNamespace(
        get_credentials=lambda: SimpleNamespace(
            get_frozen_credentials=lambda: SimpleNamespace(
                access_key="AK", secret_key="SK", token=None
            )
        )
    )
    client = gateway.GatewayClient("https://gw.example/mcp", "us-east-1", session)
    with pytest.raises(gateway.PolicyRefused) as info:
        client.authorize("request_checkpoint", BINDING)
    assert info.value.kind == "UNAVAILABLE"


def test_missing_credentials_refuse_as_unavailable(monkeypatch):
    calls = []

    def recording_send(self, request):
        calls.append(request)
        return SimpleNamespace(status_code=200, content=b"")

    monkeypatch.setattr(gateway.GatewayClient, "_send", recording_send)
    session = SimpleNamespace(get_credentials=lambda: None)
    client = gateway.GatewayClient("https://gw.example/mcp", "us-east-1", session)
    with pytest.raises(gateway.PolicyRefused) as info:
        client.authorize("request_checkpoint", BINDING)
    assert info.value.kind == "UNAVAILABLE"
    assert calls == []


def test_credential_provider_failure_refuses_as_unavailable(monkeypatch):
    calls = []

    def recording_send(self, request):
        calls.append(request)
        return SimpleNamespace(status_code=200, content=b"")

    def failing_get_credentials():
        raise RuntimeError("IMDS timeout")

    monkeypatch.setattr(gateway.GatewayClient, "_send", recording_send)
    session = SimpleNamespace(get_credentials=failing_get_credentials)
    client = gateway.GatewayClient("https://gw.example/mcp", "us-east-1", session)
    with pytest.raises(gateway.PolicyRefused) as info:
        client.authorize("request_checkpoint", BINDING)
    assert info.value.kind == "UNAVAILABLE"
    assert "RuntimeError" in info.value.reason
    assert calls == []


def test_execute_authorized_takes_its_action_and_consumer_by_name():
    """Positional arguments could swap the guarded action and the consumer; by name they cannot."""

    class Refusing:
        def authorize(self, tool, binding):
            raise gateway.PolicyRefused("DENIED", "refused before any record")

    ran = []
    with pytest.raises(TypeError):
        gateway.execute_authorized(
            Refusing(), None, "request_checkpoint", None, lambda: ran.append(1), "test"
        )
    with pytest.raises(gateway.PolicyRefused):
        gateway.execute_authorized(
            Refusing(),
            None,
            "request_checkpoint",
            None,
            action=lambda: ran.append(1),
            consumer="test",
        )
    assert ran == []


def test_only_a_denied_names_the_layer_that_refused():
    with pytest.raises(ValueError):
        gateway.PolicyRefused("UNAVAILABLE", "x", by="policy")
    with pytest.raises(ValueError):
        gateway.PolicyRefused("DENIED", "x", by="lambda")
    assert gateway.PolicyRefused("DENIED", "x").by is None
