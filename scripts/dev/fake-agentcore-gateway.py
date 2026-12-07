#!/usr/bin/env python3
"""A local stand-in for the event's AgentCore Gateway, for end-to-end lane runs on a laptop.

Development tooling only: no lane imports it and it never produces event evidence. It
serves MCP ``tools/call`` on ``http://127.0.0.1:<port>/mcp`` and IGNORES the SigV4
signature, so any credentials, even dummy ones, reach it. Each call is decided with
Plan 1's Cedar statements (``executor_policies.render_statements``) by ``cedarpy`` for
the one configured principal, as AgentCore Policy in ENFORCE mode would. A denial is the
answer the development account's Gateway gave on 27 September 2026: HTTP 200 with a
JSON-RPC error, code ``-32002``, whose message is the default-deny text. The fake's own
faults are never denials: arguments that are not an object answer ``-32602`` and a Cedar
evaluation that fails answers ``-32603``, which the lanes read as ``UNAVAILABLE``. A permit runs
``agents/agentcore-executor/handler.py`` against PostgreSQL through the psycopg Data API
shim of ``tests_live/test_policy_boundary.py`` and returns its payload as one text block.

Usage::

    scripts/dev/fake-agentcore-gateway.py --principal-arn <role ARN> \\
        --gateway-arn <gateway ARN> --port 18190 [--pghost ... --pgdatabase ...]
    export AGENTEATS_GATEWAY_URL=http://127.0.0.1:18190/mcp
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import re
import sys
import threading
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import cedarpy

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "workshop/live"))
import executor_policies  # noqa: E402

#: The JSON-RPC error the development account's Gateway returned, verbatim, for a
#: tools/call no permit applied to. The text for a failed condition or a matching forbid
#: was not observed; every denial here is Cedar's default deny, so this text fits all.
DENIAL_CODE = -32002
DENIAL = (
    "Tool Execution Denied: Tool call not allowed due to policy enforcement "
    "[No policy applies to the request (denied by default).]"
)
_TOOL_NAME = re.compile(r"[A-Za-z0-9_-]+___[A-Za-z0-9_-]+")
MAX_BODY_BYTES = 1 << 20
Invoke = Callable[[str, dict], dict]


class EngineFault(Exception):
    """The fake's Cedar engine could not evaluate a request: its fault, not a decision."""


class Gateway:
    """Decides ``tools/call`` requests with Cedar and invokes the executor on a permit."""

    def __init__(self, *, principal_arn: str, gateway_arn: str, invoke: Invoke) -> None:
        """Render the executor statements for one principal and Gateway.

        Args:
            principal_arn: The caller every request is evaluated as; the statements are
                rendered for this assumed-role ARN.
            gateway_arn: The Gateway ARN the statements name as their resource.
            invoke: Runs the executor for a permitted ``(tool name, arguments)`` call and
                returns its payload.
        """
        self.principal = principal_arn
        self.gateway_arn = gateway_arn
        self.statements = "\n".join(
            executor_policies.render_statements(gateway_arn, principal_arn).values()
        )
        self.invoke = invoke
        self.entities = json.dumps(
            [
                {
                    "uid": {"type": "AgentCore::IamEntity", "id": principal_arn},
                    "attrs": {"id": principal_arn},
                    "parents": [],
                },
                {
                    "uid": {"type": "AgentCore::Gateway", "id": gateway_arn},
                    "attrs": {},
                    "parents": [],
                },
            ]
        )

    def permits(self, name: object, arguments: dict) -> bool:
        """Return whether the Cedar statements permit the call.

        Raises:
            EngineFault: ``cedarpy`` failed to evaluate the request.
        """
        if not isinstance(name, str) or not _TOOL_NAME.fullmatch(name):
            return False
        request = {
            "principal": f'AgentCore::IamEntity::"{self.principal}"',
            "action": f'AgentCore::Action::"{name}"',
            "resource": f'AgentCore::Gateway::"{self.gateway_arn}"',
            "context": {"input": arguments},
        }
        try:
            return bool(cedarpy.is_authorized(request, self.statements, self.entities).allowed)
        except Exception as error:  # broad: any engine failure is the fake's own fault
            raise EngineFault(type(error).__name__) from error

    def respond(self, body: bytes) -> tuple[int, dict]:
        """Answer one MCP request body with an HTTP status and a JSON-RPC message."""
        try:
            message = json.loads(body)
        except (UnicodeDecodeError, ValueError):
            return 400, _rpc_error(None, -32700, "Parse error")
        if not isinstance(message, dict):
            return 400, _rpc_error(None, -32600, "Invalid Request")
        request_id = message.get("id")
        if message.get("method") != "tools/call":
            return 200, _rpc_error(request_id, -32601, "Method not found")
        params = message.get("params")
        if not isinstance(params, dict):
            params = {}
        name, arguments = params.get("name"), params.get("arguments")
        if not isinstance(arguments, dict):
            return 200, _rpc_error(request_id, -32602, "Invalid params: arguments is not an object")
        try:
            permitted = self.permits(name, arguments)
        except EngineFault as fault:
            _log(name, arguments, f"engine fault: {fault}")
            return 200, _rpc_error(request_id, -32603, f"Internal error: {fault}")
        if not permitted:
            _log(name, arguments, "DENY by policy")
            return 200, _rpc_error(request_id, DENIAL_CODE, DENIAL)
        text, is_error = self._run_target(str(name), arguments)
        result = {"content": [{"type": "text", "text": text}], "isError": is_error}
        return 200, {"jsonrpc": "2.0", "id": request_id, "result": result}

    def _run_target(self, name: str, arguments: dict) -> tuple[str, bool]:
        """Run the executor; a failed target is a failed tool call, as the Gateway reports."""
        try:
            payload = self.invoke(name, arguments)
        except Exception as error:  # the Gateway turns any target failure into isError
            _log(name, arguments, f"target failed: {type(error).__name__}")
            return f"Lambda invocation failed: {type(error).__name__}: {error}", True
        _log(name, arguments, f"{payload.get('decision')} {payload.get('reason', '')}".strip())
        return json.dumps(payload), False


def _rpc_error(request_id: Any, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


def _log(name: object, arguments: object, outcome: str) -> None:
    owner = arguments.get("owner") if isinstance(arguments, dict) else None
    print(f"{name} owner={owner}: {outcome}", flush=True)


class _Handler(BaseHTTPRequestHandler):
    server: _Server

    def do_POST(self) -> None:
        if self.path != "/mcp":
            self._send(404, {"message": "Not Found"})
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if not 0 <= length <= MAX_BODY_BYTES:
            self._send(400, _rpc_error(None, -32700, "Parse error: bad Content-Length"))
            return
        status, message = self.server.gateway.respond(self.rfile.read(length))
        self._send(status, message)

    def do_GET(self) -> None:
        self._send(405, {"message": "Method Not Allowed"})

    def _send(self, status: int, message: dict) -> None:
        data = json.dumps(message).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, format: str, *args: Any) -> None:
        """Silence per-request access lines; ``Gateway`` prints one decision line per call."""


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    gateway: Gateway


def serve(gateway: Gateway, port: int) -> ThreadingHTTPServer:
    """Bind the Gateway to loopback only; ``port`` 0 picks a free port."""
    server = _Server(("127.0.0.1", port), _Handler)
    server.gateway = gateway
    return server


def _policy_boundary_module() -> ModuleType:
    """Load Plan 1's boundary test module for its executor handler and Data API shim."""
    spec = importlib.util.spec_from_file_location(
        "policy_boundary_shim", ROOT / "tests_live/test_policy_boundary.py"
    )
    if spec is None or spec.loader is None:
        raise RuntimeError("tests_live/test_policy_boundary.py is missing")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def database_invoke(libpq: dict) -> Invoke:
    """Run the real executor handler with the psycopg Data API shim on each call.

    Args:
        libpq: psycopg connection keywords; empty uses the libpq environment.

    Returns:
        A serialized ``invoke(tool_name, arguments)``. A database failure happens inside
        the handler, so it answers with its own ``unverifiable`` DENY, as the Lambda does.
    """
    import psycopg
    from psycopg.rows import dict_row

    boundary = _policy_boundary_module()
    handler, shim = boundary.handler, boundary.PsycopgDataApiClient
    lock = threading.Lock()

    def invoke(tool_name: str, arguments: dict) -> dict:
        opened: list[Any] = []

        def data_api() -> Any:
            connection = psycopg.connect(autocommit=True, row_factory=dict_row, **libpq)
            opened.append(connection)
            return handler.DataApi("local-cluster", "local-secret", "local", shim(connection))

        context = SimpleNamespace(
            client_context=SimpleNamespace(custom={"bedrockAgentCoreToolName": tool_name})
        )
        with lock:
            handler.data_api = data_api
            try:
                return dict(handler.lambda_handler(arguments, context))
            finally:
                for connection in opened:
                    connection.close()

    return invoke


def main(argv: list[str] | None = None) -> None:
    """Serve the fake Gateway until interrupted."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--principal-arn", required=True, help="assumed-role ARN of the caller")
    parser.add_argument("--gateway-arn", required=True, help="Gateway ARN in the statements")
    parser.add_argument("--port", type=int, required=True, help="loopback port; 0 picks one")
    parser.add_argument("--pghost")
    parser.add_argument("--pgport")
    parser.add_argument("--pgdatabase")
    parser.add_argument("--pguser")
    args = parser.parse_args(argv)
    libpq = {
        key: value
        for key, value in (
            ("host", args.pghost),
            ("port", args.pgport),
            ("dbname", args.pgdatabase),
            ("user", args.pguser),
        )
        if value
    }
    gateway = Gateway(
        principal_arn=args.principal_arn,
        gateway_arn=args.gateway_arn,
        invoke=database_invoke(libpq),
    )
    server = serve(gateway, args.port)
    print(
        f"Fake AgentCore Gateway (development only) at "
        f"http://127.0.0.1:{server.server_address[1]}/mcp: it ignores SigV4 signatures and "
        f"decides with the executor's Cedar statements for {args.principal_arn}. "
        "Never cite it as event evidence.",
        flush=True,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
