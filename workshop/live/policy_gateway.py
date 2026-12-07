"""SigV4 client for the AgentEats executor tools on the AgentCore Gateway.

One attempt per call. Anything that is not a well-formed ``ALLOW`` payload raises
``PolicyRefused`` and the caller performs no side effect.
"""

from __future__ import annotations

import json
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, cast

from botocore.auth import SigV4Auth
from botocore.awsrequest import AWSRequest
from botocore.httpsession import URLLib3Session
from executor_policies import TARGET_NAME, TOOL_OWNERS
from week_registry import Binding, consume_authorization

REFUSAL_KINDS = frozenset({"DENIED", "UNAVAILABLE", "MALFORMED"})
PROTOCOL_VERSION = "2025-11-25"


#: Which layer decided a ``DENIED``: AgentCore Policy's Cedar evaluation at the Gateway, or
#: the executor Lambda's own check of the registry and the live session after Policy allowed.
REFUSERS = frozenset({"policy", "executor"})


class PolicyRefused(Exception):
    """The boundary did not permit the action; nothing may execute.

    ``findings`` is set only when the executor Lambda itself denied a call that Policy had
    permitted: its ``registry_matches`` and ``fresh``, each ``None`` when it did not decide
    it. A Policy denial, and every other refusal, has none. ``by`` names the layer that
    denied (``REFUSERS``), and is ``None`` for a refusal no layer decided.
    """

    def __init__(
        self,
        kind: str,
        reason: str,
        *,
        findings: dict[str, bool | None] | None = None,
        by: str | None = None,
    ) -> None:
        if kind not in REFUSAL_KINDS:
            raise ValueError(f"Unknown refusal kind {kind!r}")
        if by is not None and (kind != "DENIED" or by not in REFUSERS):
            raise ValueError(f"Only a DENIED names its layer, one of {sorted(REFUSERS)}")
        super().__init__(f"{kind}: {reason}")
        self.kind = kind
        self.reason = reason
        self.findings = findings
        self.by = by


#: The documented denial: an ``isError`` tool result whose text starts with this name.
POLICY_DENIAL_MARKER = "AuthorizeActionException"
#: The observed denial: the development account's Gateway answered a tools/call no permit
#: applied to with HTTP 200 and a JSON-RPC error with this code, whose message started
#: with this text (27 September 2026).
POLICY_DENIAL_CODE = -32002
POLICY_DENIAL_PREFIX = "Tool Execution Denied"


def _refuse_by_status(status: int) -> None:
    """Refuse any HTTP status other than 200.

    Both known policy-denial shapes, the observed one and the documented one, arrive with
    HTTP 200. Any other status comes from IAM, SigV4 or the service before a policy
    decided, so none of them is ``DENIED``.

    Args:
        status: The HTTP status the Gateway answered with.

    Raises:
        PolicyRefused: ``UNAVAILABLE`` for 401 and 403 (IAM or the SigV4 check refused
            the caller), 429 (throttled) and 5xx, and ``MALFORMED`` for any other status
            that is not 200.
    """
    if status in (401, 403):
        raise PolicyRefused(
            "UNAVAILABLE",
            f"Gateway returned HTTP {status}: the caller was refused before any policy",
        )
    if status == 429:
        raise PolicyRefused("UNAVAILABLE", "Gateway returned HTTP 429: the call was throttled")
    if status >= 500:
        raise PolicyRefused("UNAVAILABLE", f"Gateway returned HTTP {status}")
    if status != 200:
        raise PolicyRefused("MALFORMED", f"unexpected HTTP {status}")


def _refusal_for_tool_error(text: str) -> PolicyRefused:
    """Classify the text of an ``isError`` tool result.

    Args:
        text: The result's error text.

    Returns:
        ``DENIED`` when the text starts with the policy engine's
        ``AuthorizeActionException``, ``UNAVAILABLE`` for every other failed tool call,
        including one whose text only mentions it: a target or transport failure is not
        a policy decision.
    """
    if text.startswith(POLICY_DENIAL_MARKER):
        return PolicyRefused("DENIED", f"tool call failed: {text}", by="policy")
    return PolicyRefused("UNAVAILABLE", f"tool call failed: {text}")


def _refusal_for_rpc_error(rpc_error: object) -> PolicyRefused:
    """Classify a JSON-RPC ``error`` object.

    Args:
        rpc_error: The response's ``error`` member, of any shape.

    Returns:
        ``DENIED`` only for the Gateway's policy denial: integer code ``-32002`` and a
        message that starts with ``Tool Execution Denied``. ``UNAVAILABLE`` for every
        other JSON-RPC error: a protocol, target or transport failure is not a policy
        decision.
    """
    code = rpc_error.get("code") if isinstance(rpc_error, dict) else None
    message = rpc_error.get("message") if isinstance(rpc_error, dict) else None
    denied = (
        type(code) is int
        and code == POLICY_DENIAL_CODE
        and isinstance(message, str)
        and message.startswith(POLICY_DENIAL_PREFIX)
    )
    reason = f"JSON-RPC error: {message or rpc_error}"
    if denied:
        return PolicyRefused("DENIED", reason, by="policy")
    return PolicyRefused("UNAVAILABLE", reason)


def _json_rpc_result(body: bytes) -> dict:
    """Parse the body as a JSON-RPC response and return its ``result`` object.

    Args:
        body: The raw HTTP response body.

    Returns:
        The JSON-RPC ``result`` object.

    Raises:
        PolicyRefused: ``MALFORMED`` for a body that is not a JSON-RPC object with a
            ``result`` object; ``DENIED`` or ``UNAVAILABLE`` for a JSON-RPC ``error``
            object, as ``_refusal_for_rpc_error`` classifies it.
    """
    try:
        message = json.loads(body.decode())
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise PolicyRefused("MALFORMED", f"response is not JSON: {error}") from error
    if not isinstance(message, dict):
        raise PolicyRefused("MALFORMED", "response is not a JSON-RPC object")
    if "error" in message:
        raise _refusal_for_rpc_error(message["error"])
    result = message.get("result")
    if not isinstance(result, dict):
        raise PolicyRefused("MALFORMED", "JSON-RPC result missing")
    return result


def _text_blocks(result: dict) -> list[object]:
    """Return the ``text`` of every text content block in a tool result."""
    content = result.get("content")
    blocks = content if isinstance(content, list) else []
    return [b.get("text") for b in blocks if isinstance(b, dict) and b.get("type") == "text"]


def _payload_text(result: dict) -> str:
    """Return the tool result's single text block, refusing a tool-reported error first.

    Args:
        result: The JSON-RPC ``result`` object of a ``tools/call``.

    Returns:
        The text of the one text block, which should hold the Lambda's JSON payload.

    Raises:
        PolicyRefused: For ``isError`` results, as ``_refusal_for_tool_error``
            classifies their text, without parsing it as JSON (the Gateway's policy
            denial is plain text). ``MALFORMED`` when there is not exactly one text
            block or it is not a string.
    """
    texts = _text_blocks(result)
    if result.get("isError"):
        detail = " ".join(t for t in texts if isinstance(t, str)) or "no error text"
        raise _refusal_for_tool_error(detail)
    if len(texts) != 1:
        raise PolicyRefused("MALFORMED", "tool result must carry exactly one text block")
    text = texts[0]
    if not isinstance(text, str):
        raise PolicyRefused("MALFORMED", "tool result text block is not a string")
    return text


def executor_denial_findings(findings: Any) -> dict[str, bool | None] | None:
    """The findings of an executor DENY that names what failed, or None when it names nothing.

    The Lambda denies only when the registry did not match, or when it matched and the
    backend was not fresh; it checks freshness only after the registry matched, so ``fresh``
    is ``None`` after a mismatch. A DENY claiming anything else (both findings true, or
    either missing or not a bool) states no denial and is never read as a decision.

    Args:
        findings: The DENY payload, or findings kept from one.

    Returns:
        ``{"registry_matches": False, "fresh": None}``, ``{"registry_matches": True,
        "fresh": False}``, or None.
    """
    if not isinstance(findings, dict):
        return None
    matches, fresh = findings.get("registry_matches"), findings.get("fresh")
    if matches is False:
        return {"registry_matches": False, "fresh": None}
    if matches is True and fresh is False:
        return {"registry_matches": True, "fresh": False}
    return None


def _allow_payload(text: str) -> dict:
    """Parse the Lambda's payload and return it only when it is a well-formed ALLOW.

    Args:
        text: The tool result's text block.

    Returns:
        The ALLOW payload, which carries an ``authorization`` object.

    Raises:
        PolicyRefused: ``UNAVAILABLE`` for a DENY the Lambda marked ``unverifiable``
            (it could not reach its facts), ``DENIED`` with the executor's ``findings`` for
            a DENY that names what failed (``executor_denial_findings``), and ``MALFORMED``
            for any other DENY and anything that is not an ALLOW with an authorization.
    """
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as error:
        raise PolicyRefused("MALFORMED", f"tool payload is not JSON: {error}") from error
    if not isinstance(payload, dict):
        raise PolicyRefused("MALFORMED", f"tool payload is not an object: {payload}")
    decision = payload.get("decision")
    if decision == "DENY":
        reason = str(payload.get("reason", "denied"))
        if payload.get("unverifiable") is True:
            raise PolicyRefused("UNAVAILABLE", reason)
        findings = executor_denial_findings(payload)
        if findings is None:
            raise PolicyRefused("MALFORMED", f"a DENY that names no failed finding: {reason}")
        raise PolicyRefused("DENIED", reason, findings=findings, by="executor")
    if decision != "ALLOW" or not isinstance(payload.get("authorization"), dict):
        raise PolicyRefused(
            "MALFORMED", f"payload is not an ALLOW with an authorization: {payload}"
        )
    return payload


def classify_response(status: int, body: bytes) -> dict:
    """Turn an HTTP status and MCP body into an ALLOW payload or a refusal.

    The Gateway reports a policy denial with HTTP 200 in one of two shapes. The
    development account's Gateway sent a JSON-RPC ``error`` with code ``-32002`` and a
    message beginning ``Tool Execution Denied``. The developer guide documents a
    ``result`` whose ``isError`` is true and whose text begins ``AuthorizeActionException
    - Tool Execution Denied``. Both are ``DENIED``; neither text is parsed as the payload.

    Args:
        status: The HTTP status the Gateway answered with.
        body: The raw HTTP response body.

    Returns:
        The Lambda's ALLOW payload, with its ``authorization`` object.

    Raises:
        PolicyRefused: ``DENIED`` for a policy or registry denial, ``UNAVAILABLE``
            when the boundary could not decide (transport, an IAM or SigV4 refusal,
            target failure or an unverifiable Lambda), ``MALFORMED`` for any other shape.
    """
    _refuse_by_status(status)
    return _allow_payload(_payload_text(_json_rpc_result(body)))


@dataclass
class GatewayClient:
    """Signs and sends ``tools/call`` requests for the executor target."""

    url: str
    region: str
    session: Any
    timeout: float = 10.0

    def _send(self, request: AWSRequest):
        return URLLib3Session(timeout=self.timeout).send(request.prepare())

    def call_tool(self, tool: str, arguments: dict) -> dict:
        body = json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": f"{TARGET_NAME}___{tool}", "arguments": arguments},
            }
        )
        request = AWSRequest(
            method="POST",
            url=self.url,
            data=body,
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json, text/event-stream",
                "MCP-Protocol-Version": PROTOCOL_VERSION,
            },
        )
        try:
            credentials = self.session.get_credentials()
            if credentials is None:
                raise PolicyRefused(
                    "UNAVAILABLE", "no AWS credentials available to sign the Gateway request"
                )
            frozen = credentials.get_frozen_credentials()
            SigV4Auth(frozen, "bedrock-agentcore", self.region).add_auth(request)
            response = self._send(request)
        except PolicyRefused:
            raise
        except Exception as error:  # broad on purpose: every transport failure is a refusal
            raise PolicyRefused("UNAVAILABLE", f"{type(error).__name__}: {error}") from error
        return classify_response(response.status_code, response.content)

    def authorize(self, tool: str, binding: Binding) -> dict:
        """Request an authorization record for ``tool`` bound to ``binding``."""
        if tool not in TOOL_OWNERS:
            raise PolicyRefused("DENIED", f"{tool!r} is not an executor tool")
        payload = self.call_tool(tool, binding.as_arguments(secrets.token_urlsafe(16)))
        return cast(dict, payload["authorization"])


def execute_authorized[T](
    client: GatewayClient,
    connection,
    tool: str,
    binding: Binding,
    *,
    action: Callable[[], T],
    consumer: str,
) -> tuple[dict, T]:
    """Authorize through the Gateway, consume the record, then run ``action`` once.

    Raises ``PolicyRefused`` or ``AuthorizationRejected`` before ``action`` is called,
    so a refused or rejected authorization never reaches the guarded action.

    Args:
        client: The signed Gateway client to request the authorization from.
        connection: An open psycopg connection used to consume the authorization
            record inside its own transaction.
        tool: The executor tool name; requested from the Gateway and required to
            match the authorization record's ``action``.
        binding: The resource identity to authorize and consume against.
        action: The guarded zero-argument callable to run after the record is
            consumed.
        consumer: Identifies who is consuming the record, stored on the row.

    Returns:
        A tuple of the consumed authorization row and ``action``'s return value.

    Raises:
        PolicyRefused: The Gateway did not return an ALLOW.
        AuthorizationRejected: The record could not be consumed.
    """
    record = client.authorize(tool, binding)
    consumed = consume_authorization(connection, record, binding, consumer, action=tool)
    return consumed, action()
