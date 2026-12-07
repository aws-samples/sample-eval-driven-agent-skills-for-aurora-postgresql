"""A2A transport around the existing DBA Agent. Transport and adaptation only.

What this is
------------

AWS DevOps Agent delegates investigation subtasks to remote agents that speak A2A. This module is the
thinnest thing that lets the *existing* Strands DBA Agent be one of those, hosted on Bedrock
AgentCore Runtime.

It deliberately contains no diagnosis. It parses JSON-RPC, validates the handoff against the contract
in :mod:`specialist_handoff`, calls DBA Agent, and shapes the reply. Every judgement stays where it
already lives: the skill, the tools, and the read-only executor.

Why one capability rather than the tool surface
-----------------------------------------------

DevOps Agent could have been pointed at ``get_lock_info`` and friends directly. That would have let it
do the database diagnosis itself and bypass ``SKILL.md``, its applicability boundaries, and everything
the evaluation grades. It would also have duplicated an AWS-maintained capability: the
``rds-aidba`` MCP server in ``aws/tools-for-devops-agent`` already exposes 30 allowlisted read-only
PostgreSQL diagnostics over the Data API, covering most of our individual read tools.

What it does not cover is the part that is ours: applicability, plan and cardinality differential
diagnosis, evidence-gated proposals with dispositions and postconditions, and reader-endpoint
evidence, which is structurally invisible to a Data-API-only server because the Data API is
writer-only. So the exposed capability is the specialist, and the tools stay behind it.

The contract, verified against the current service docs
-------------------------------------------------------

``POST /`` JSON-RPC 2.0 ``message/send``; ``GET /.well-known/agent-card.json``; ``GET /ping``
returning ``{"status": "Healthy"}``. Host ``0.0.0.0``, port 9000, ARM64.

``time_of_last_update`` is deliberately omitted from the ping response. The docs warn that a
timestamp advancing on every ping reads as a continuous status change, which stops the idle session
timeout ever firing and exhausts the session quota.
"""

from __future__ import annotations

import json
import math
import os
from dataclasses import dataclass
from typing import Any

from aurora_pg_scenarios.agenteats import specialist_handoff as sh

#: A2A protocol version the card advertises, and the transport the card names.
PROTOCOL_VERSION = "0.3.0"
PREFERRED_TRANSPORT = "JSONRPC"

#: The port and paths the AgentCore A2A contract requires.
A2A_PORT = 9000
PATH_INVOKE = "/"
PATH_AGENT_CARD = "/.well-known/agent-card.json"
PATH_PING = "/ping"

#: JSON-RPC error codes this adapter returns. Validation is the only one it originates; the runtime
#: maps its own exceptions to the rest.
JSONRPC_INVALID_REQUEST = -32600
JSONRPC_METHOD_NOT_FOUND = -32601
JSONRPC_PARSE_ERROR = -32700
JSONRPC_VALIDATION = -32052
JSONRPC_REQUEST_TOO_LARGE = -32053
JSONRPC_OVERLOADED = -32054
JSONRPC_DEADLINE_EXCEEDED = -32055
JSONRPC_REQUEST_TIMEOUT = -32056
JSONRPC_INTERNAL = -32603

#: Maximum UTF-8 size of the A2A text assembled from message parts.
MAX_MESSAGE_BYTES = 32 * 1024

#: Environment variable carrying the image digest and source commit the runtime was built from.
#: Recorded on every response so a result can be tied to an artifact, rather than to a mutable tag.
ENV_IMAGE_DIGEST = "AGENTEATS_AGENT_IMAGE_DIGEST"
ENV_SOURCE_COMMIT = "AGENTEATS_AGENT_SOURCE_COMMIT"

#: What the card advertises. Narrow on purpose.
#:
#: Each entry is a *specialist investigation*, not a tool. Nothing here names arbitrary SQL, a
#: mutation, a session termination or a deployment action, because DevOps Agent routes subtasks by
#: reading these descriptions: a skill that mentioned terminating a backend would invite exactly the
#: delegation the authority boundary exists to prevent.
SKILLS: tuple[dict[str, Any], ...] = (
    {
        "id": sh.CHECKOUT_CONNECTION_INVESTIGATION,
        "name": "Checkout connection investigation",
        "description": (
            "Investigate checkout connection exhaustion from the role budget, two complete session "
            "population readings, transaction identity and age, client wait state, lock ownership, "
            "and the application's measured healthy checkout envelope. Returns an exact semantic "
            "target proposal or NOT_ESTABLISHED. Read-only; approval, policy, preflight, and "
            "execution remain external."
        ),
        "tags": [
            "aurora",
            "postgresql",
            "checkout",
            "connections",
            "sessions",
            "transactions",
        ],
    },
)

#: Words the card must never contain, asserted by a test. DevOps Agent routes on these descriptions,
#: so an advertised capability is an invitation.
FORBIDDEN_IN_CARD: tuple[str, ...] = (
    "arbitrary sql",
    "execute sql",
    "run sql",
    "terminate",
    "pg_terminate_backend",
    "pg_cancel_backend",
    "rollback the release",
    "deploy",
    "mutate",
    "create index",
)


def provenance() -> dict[str, str]:
    """The artifact this process was built from.

    Digest rather than tag, because a tag can be moved and a result that cannot be tied to an
    artifact is not evidence. Absent values are reported as ``unrecorded`` rather than omitted, so a
    response never looks provenanced when it is not.
    """
    return {
        "image_digest": os.environ.get(ENV_IMAGE_DIGEST, "unrecorded"),
        "source_commit": os.environ.get(ENV_SOURCE_COMMIT, "unrecorded"),
    }


def agent_card(url: str = "") -> dict[str, Any]:
    """The A2A agent card. Describes a narrow Aurora PostgreSQL investigation specialist."""
    resolved_url = url or os.environ.get("AGENTEATS_AGENT_RUNTIME_URL", "")
    card = {
        "name": "DBA Agent",
        "description": (
            "Aurora PostgreSQL specialist for the Friday checkout-connection consultation. Gathers "
            "fresh database evidence, applies the abandoned-checkout classification contract, and "
            "returns structured findings plus an approval-required proposal when supported. "
            "Read-only: it holds no execution authority and performs no database change."
        ),
        "version": "1.0.0",
        # AgentCore's A2A runtime contract still reads these legacy top-level fields.
        "url": resolved_url,
        "protocolVersion": PROTOCOL_VERSION,
        "preferredTransport": PREFERRED_TRANSPORT,
        "capabilities": {"streaming": False},
        "defaultInputModes": ["text"],
        "defaultOutputModes": ["text"],
        "skills": list(SKILLS),
        "provenance": provenance(),
    }
    if resolved_url:
        # AWS DevOps Agent discovers remote A2A services through the current Agent Card interface
        # list. Retain the legacy fields above because AgentCore Runtime still documents them.
        card["supportedInterfaces"] = [
            {
                "url": resolved_url,
                "protocolBinding": PREFERRED_TRANSPORT,
                "protocolVersion": PROTOCOL_VERSION,
            }
        ]
    return card


def ping() -> dict[str, str]:
    """Health. No ``time_of_last_update``: see the module docstring."""
    return {"status": "Healthy"}


@dataclass
class ParsedRequest:
    """A validated ``message/send`` carrying a specialist handoff."""

    request_id: Any
    handoff: sh.SpecialistHandoff
    prompt: str


class JsonRpcError(Exception):
    """An error to return as a JSON-RPC error object."""

    def __init__(self, code: int, message: str):
        self.code = code
        self.message = message
        super().__init__(message)


def valid_request_id(value: Any) -> bool:
    """Whether a value is a JSON-RPC scalar id."""
    if value is None or isinstance(value, str):
        return True
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return True
    return isinstance(value, float) and math.isfinite(value)


def _text_parts(params: dict[str, Any], *, max_message_bytes: int) -> str:
    message = params.get("message")
    if not isinstance(message, dict):
        raise JsonRpcError(JSONRPC_VALIDATION, "params.message must be an object")
    parts = message.get("parts")
    if not isinstance(parts, list) or not parts:
        raise JsonRpcError(JSONRPC_VALIDATION, "params.message.parts must be a non-empty array")
    texts: list[str] = []
    for part in parts:
        if not isinstance(part, dict) or part.get("kind") != "text":
            continue
        text = part.get("text")
        if not isinstance(text, str):
            raise JsonRpcError(JSONRPC_VALIDATION, "text parts must contain a string")
        if text:
            texts.append(text)
    joined = "\n".join(t for t in texts if t)
    if not joined:
        raise JsonRpcError(JSONRPC_VALIDATION, "no text part found in params.message.parts")
    if len(joined.encode("utf-8")) > max_message_bytes:
        raise JsonRpcError(
            JSONRPC_REQUEST_TOO_LARGE,
            f"message text exceeds the {max_message_bytes}-byte limit",
        )
    return joined


def parse_request(
    payload: Any,
    *,
    max_message_bytes: int = MAX_MESSAGE_BYTES,
) -> ParsedRequest:
    """Validate a JSON-RPC ``message/send`` and the handoff inside it.

    The handoff is validated by :class:`specialist_handoff.SpecialistHandoff` rather than by anything
    here, so there is exactly one definition of what a handoff may contain. A rejected handoff comes
    back as a JSON-RPC validation error carrying the contract's own reason, which is more useful to
    the caller than "bad request".
    """
    if not isinstance(payload, dict):
        raise JsonRpcError(JSONRPC_INVALID_REQUEST, "request body must be a JSON object")
    if payload.get("jsonrpc") != "2.0":
        raise JsonRpcError(JSONRPC_INVALID_REQUEST, "jsonrpc must be '2.0'")
    request_id = payload.get("id")
    if not valid_request_id(request_id):
        raise JsonRpcError(JSONRPC_INVALID_REQUEST, "id must be a string, number, or null")
    method = payload.get("method")
    if method != "message/send":
        raise JsonRpcError(JSONRPC_METHOD_NOT_FOUND, f"unsupported method {method!r}")
    params = payload.get("params")
    if not isinstance(params, dict):
        raise JsonRpcError(JSONRPC_VALIDATION, "params must be an object")

    text = _text_parts(params, max_message_bytes=max_message_bytes)
    try:
        body = json.loads(text)
    except json.JSONDecodeError as exc:
        raise JsonRpcError(
            JSONRPC_VALIDATION,
            "the text part must be a JSON specialist handoff: " + str(exc),
        ) from exc
    if not isinstance(body, dict):
        raise JsonRpcError(JSONRPC_VALIDATION, "the handoff must be a JSON object")

    prompt = str(body.pop("prompt", "")).strip()
    allowed = {
        "incident_id",
        "source_actor",
        "target_actor",
        "customer_symptom",
        "affected_service",
        "consultation_type",
        "reason_for_consultation",
        "observed_operational_signals",
        "change_context",
        "dependency_context",
        "established_facts",
        "unproven_hypotheses",
        "evidence_references",
    }
    unknown = sorted(set(body) - allowed)
    if unknown:
        raise JsonRpcError(JSONRPC_VALIDATION, f"unknown handoff fields: {', '.join(unknown)}")
    missing = sorted(
        {
            "incident_id",
            "source_actor",
            "target_actor",
            "customer_symptom",
            "affected_service",
            "consultation_type",
            "reason_for_consultation",
        }
        - set(body)
    )
    if missing:
        raise JsonRpcError(JSONRPC_VALIDATION, f"missing handoff fields: {', '.join(missing)}")
    try:
        handoff = sh.SpecialistHandoff(**body)
    except sh.HandoffRejected as exc:
        raise JsonRpcError(JSONRPC_VALIDATION, str(exc)) from exc
    return ParsedRequest(request_id=request_id, handoff=handoff, prompt=prompt)


def artifact_response(request_id: Any, result: dict[str, Any]) -> dict[str, Any]:
    """Wrap a specialist result as a JSON-RPC success with an A2A artifact."""
    return {
        "jsonrpc": "2.0",
        "id": request_id,
        "result": {
            "artifacts": [
                {
                    "artifactId": f"specialist-result-{request_id}",
                    "name": "specialist_result",
                    "parts": [
                        {
                            "kind": "text",
                            "text": json.dumps(result, default=str, allow_nan=False),
                        }
                    ],
                }
            ]
        },
    }


def error_response(request_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


def http_status_for(code: int) -> int:
    """AgentCore returns real HTTP status codes rather than the A2A convention of 200."""
    return {
        JSONRPC_VALIDATION: 400,
        JSONRPC_INVALID_REQUEST: 400,
        JSONRPC_PARSE_ERROR: 400,
        JSONRPC_METHOD_NOT_FOUND: 404,
        JSONRPC_REQUEST_TOO_LARGE: 413,
        JSONRPC_OVERLOADED: 429,
        JSONRPC_DEADLINE_EXCEEDED: 504,
        JSONRPC_REQUEST_TIMEOUT: 408,
    }.get(code, 500)
