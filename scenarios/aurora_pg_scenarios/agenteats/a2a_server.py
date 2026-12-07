"""The A2A HTTP server AgentCore Runtime hosts. Stdlib only, on purpose.

No web framework. The contract is three paths and a JSON-RPC envelope, and every dependency added
here is a dependency inside the container that hosts the specialist. ``http.server`` is enough for
three routes and keeps the image to Python plus what the AgentEats Agent itself needs.

The AgentEats Agent is resolved lazily and injected, so the transport is testable without Strands,
Bedrock or a database, and so a container that cannot reach Bedrock fails on the first invocation
with a clear error rather than at import time with an opaque one.
"""

from __future__ import annotations

import json
import logging
import os
import socket
import time
from collections.abc import Callable
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from queue import Empty, Queue
from threading import BoundedSemaphore, Lock, Thread, Timer, current_thread
from typing import Any

from aurora_pg_scenarios.agenteats import a2a_adapter as adapter
from aurora_pg_scenarios.agenteats import specialist_handoff as sh

logging.basicConfig(level=os.environ.get("AGENTEATS_AGENT_LOG_LEVEL", "INFO"))
logger = logging.getLogger("agenteats_agent.a2a")

#: Injected so tests can drive the transport without a model or a database. Set by :func:`serve`.
Consult = Callable[[sh.SpecialistHandoff, str], dict[str, Any]]
SocketRequest = socket.socket | tuple[bytes, socket.socket]
EARLY_REJECTION_DRAIN_SECONDS = 0.25
REQUEST_LINE_PEEK_SECONDS = 0.05


@dataclass(frozen=True)
class A2ALimits:
    """Resource ceilings for one A2A server process."""

    max_request_bytes: int = 64 * 1024
    max_message_bytes: int = adapter.MAX_MESSAGE_BYTES
    max_requests: int = 4
    max_consultations: int = 2
    body_read_timeout_seconds: float = 5.0
    consult_timeout_seconds: float = 180.0
    shutdown_drain_timeout_seconds: float = 5.0

    def __post_init__(self) -> None:
        values = {
            "max_request_bytes": self.max_request_bytes,
            "max_message_bytes": self.max_message_bytes,
            "max_requests": self.max_requests,
            "max_consultations": self.max_consultations,
            "body_read_timeout_seconds": self.body_read_timeout_seconds,
            "consult_timeout_seconds": self.consult_timeout_seconds,
            "shutdown_drain_timeout_seconds": self.shutdown_drain_timeout_seconds,
        }
        invalid = [name for name, value in values.items() if value <= 0]
        if invalid:
            raise ValueError("A2A limits must be positive: " + ", ".join(invalid))


class _ConsultOverloaded(Exception):
    """No consultation slot is currently available."""


class _ConsultDeadlineExceeded(Exception):
    """The caller's consultation deadline elapsed."""


class _ConsultFailed(Exception):
    """A consultation raised; the original exception remains server-side only."""

    def __init__(self, cause: Exception):
        self.cause = cause
        super().__init__("specialist consultation failed")


class _ConsultGate:
    """Bound specialist work, including work that outlives its caller deadline."""

    def __init__(self, consult: Consult, max_consultations: int):
        self._consult = consult
        self._slots = BoundedSemaphore(max_consultations)
        self._state_lock = Lock()
        self._workers: set[Thread] = set()
        self._closing = False

    def run(
        self,
        handoff: sh.SpecialistHandoff,
        prompt: str,
        timeout_seconds: float,
    ) -> dict[str, Any]:
        if not self._slots.acquire(blocking=False):
            raise _ConsultOverloaded

        outcome: Queue[tuple[bool, dict[str, Any] | Exception]] = Queue(maxsize=1)

        def invoke() -> None:
            try:
                outcome.put((True, self._consult(handoff, prompt)))
            except Exception as exc:
                outcome.put((False, exc))
            finally:
                # A timed-out invocation still owns its slot until it actually exits.
                self._slots.release()
                with self._state_lock:
                    self._workers.discard(current_thread())

        worker: Thread | None = None
        with self._state_lock:
            if self._closing:
                self._slots.release()
                raise _ConsultOverloaded
            try:
                worker = Thread(target=invoke, daemon=True, name="agenteats-agent-consult")
                self._workers.add(worker)
                worker.start()
            except Exception as exc:
                if worker is not None:
                    self._workers.discard(worker)
                self._slots.release()
                raise _ConsultFailed(exc) from exc
        try:
            succeeded, value = outcome.get(timeout=timeout_seconds)
        except Empty as exc:
            raise _ConsultDeadlineExceeded from exc
        if succeeded and isinstance(value, dict):
            return value
        if isinstance(value, Exception):
            raise _ConsultFailed(value)
        raise _ConsultFailed(TypeError("consult returned a non-object result"))

    def close(self, timeout_seconds: float) -> bool:
        """Stop accepting work and wait up to the shutdown budget for workers."""
        deadline = time.monotonic() + timeout_seconds
        with self._state_lock:
            self._closing = True
            workers = list(self._workers)
        for worker in workers:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            worker.join(timeout=remaining)
        with self._state_lock:
            return not self._workers


class _BoundedThreadingHTTPServer(ThreadingHTTPServer):
    """Bound work while admitting ``/ping`` through its own reserved slot."""

    daemon_threads = True

    def __init__(
        self,
        server_address: tuple[str, int],
        handler: type[_Handler],
        limits: A2ALimits,
    ):
        self._request_slots = BoundedSemaphore(limits.max_requests)
        self._health_slots = BoundedSemaphore(1)
        self._admission_lock = Lock()
        self._admissions: dict[int, BoundedSemaphore] = {}
        self._request_timeout_seconds = limits.body_read_timeout_seconds
        self._shutdown_drain_timeout_seconds = limits.shutdown_drain_timeout_seconds
        self._consult_gate = handler.consult_gate
        super().__init__(server_address, handler)

    def process_request(
        self,
        request: SocketRequest,
        client_address: tuple[str, int],
    ) -> None:
        request_socket = request if isinstance(request, socket.socket) else request[1]
        admission = (
            self._health_slots if self._looks_like_ping(request_socket) else self._request_slots
        )
        if not admission.acquire(blocking=False):
            self._reject_overload(request_socket)
            self.shutdown_request(request)
            return
        with self._admission_lock:
            self._admissions[id(request_socket)] = admission
        request_socket.settimeout(self._request_timeout_seconds)
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._release_admission(request_socket)
            raise

    def process_request_thread(
        self,
        request: SocketRequest,
        client_address: tuple[str, int],
    ) -> None:
        request_socket = request if isinstance(request, socket.socket) else request[1]
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._release_admission(request_socket)

    def server_close(self) -> None:
        super().server_close()
        if not self._consult_gate.close(self._shutdown_drain_timeout_seconds):
            logger.error(
                "consult workers did not finish within the %.3fs shutdown budget",
                self._shutdown_drain_timeout_seconds,
            )

    def _release_admission(self, request: socket.socket) -> None:
        with self._admission_lock:
            admission = self._admissions.pop(id(request), None)
        if admission is not None:
            admission.release()

    def _looks_like_ping(self, request: socket.socket) -> bool:
        deadline = time.monotonic() + min(
            self._request_timeout_seconds,
            REQUEST_LINE_PEEK_SECONDS,
        )
        previous = b""
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            request.settimeout(remaining)
            try:
                observed = request.recv(128, socket.MSG_PEEK)
            except OSError:
                return False
            if not observed:
                return False
            request_line, separator, _ = observed.partition(b"\n")
            if separator:
                return request_line.rstrip(b"\r").startswith(b"GET /ping ")
            if len(observed) >= 128:
                return False
            if observed == previous:
                time.sleep(min(0.001, remaining))
            previous = observed

    @staticmethod
    def _reject_overload(request: socket.socket) -> None:
        payload = json.dumps(
            adapter.error_response(
                None,
                adapter.JSONRPC_OVERLOADED,
                "the A2A request limit is currently reached",
            ),
            allow_nan=False,
        ).encode()
        response = (
            b"HTTP/1.1 429 Too Many Requests\r\n"
            b"Content-Type: application/json\r\n"
            + f"Content-Length: {len(payload)}\r\n".encode()
            + b"Connection: close\r\n\r\n"
            + payload
        )
        try:
            request.sendall(response)
        except OSError:
            logger.debug("could not return the A2A overload response", exc_info=True)
            return

        # Closing a TCP socket with unread request bytes can turn the response into
        # ECONNRESET at the caller. Half-close, then drain for a fixed time budget
        # so normal bounded callers receive the 429 without accepting unbounded work.
        try:
            request.shutdown(socket.SHUT_WR)
            deadline = time.monotonic() + EARLY_REJECTION_DRAIN_SECONDS
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                request.settimeout(remaining)
                chunk = request.recv(8192)
                if not chunk:
                    break
        except OSError:
            pass


def _unavailable(handoff: sh.SpecialistHandoff, prompt: str) -> dict[str, Any]:
    """The default consult: refuse rather than invent.

    A transport-only container is a legitimate deployment for proving the boundary, and it must not be
    able to return something that reads like a specialist result. So the default says exactly what is
    missing and returns ``INCONCLUSIVE`` with ``independently_verified`` false.
    """
    del prompt
    return sh.SpecialistResult(
        incident_id=handoff.incident_id,
        source_actor=handoff.target_actor,
        target_actor=handoff.source_actor,
        applicability=sh.INCONCLUSIVE,
        causal_interpretation=(
            "no specialist runtime is configured in this process, so no database evidence was "
            "gathered and no interpretation is offered"
        ),
        unknowns=["every database fact: DBA Agent was not invoked"],
        next_evidence_required=["a configured DBA Agent runtime with access to its evidence plane"],
        independently_verified=False,
    ).facts()


def _reject_json_constant(value: str) -> None:
    raise ValueError(f"non-standard JSON constant {value}")


class _Handler(BaseHTTPRequestHandler):
    server_version = "DBAAgentA2A/1.0"
    limits = A2ALimits()
    consult_gate = _ConsultGate(_unavailable, limits.max_consultations)

    def setup(self) -> None:
        super().setup()
        self._header_deadline_expired = False
        self._header_timer = Timer(
            type(self).limits.body_read_timeout_seconds,
            self._expire_headers,
        )
        self._header_timer.daemon = True
        self._header_timer.start()

    def _expire_headers(self) -> None:
        self._header_deadline_expired = True
        try:
            self.connection.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass

    def parse_request(self) -> bool:
        try:
            return super().parse_request()
        finally:
            self._header_timer.cancel()

    def handle(self) -> None:
        try:
            super().handle()
        except OSError:
            if not self._header_deadline_expired:
                raise

    def finish(self) -> None:
        self._header_timer.cancel()
        try:
            super().finish()
        except OSError:
            if not self._header_deadline_expired:
                raise

    def log_message(self, fmt: str, *args: Any) -> None:
        logger.info("%s - %s", self.address_string(), fmt % args)

    def _send(
        self,
        status: int,
        body: dict[str, Any],
        *,
        connection_close: bool = False,
    ) -> None:
        payload = json.dumps(body, default=str, allow_nan=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        if connection_close:
            self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(payload)

    def _send_and_drain(self, status: int, body: dict[str, Any]) -> None:
        self.close_connection = True
        self._send(status, body, connection_close=True)
        try:
            self.wfile.flush()
            self.connection.shutdown(socket.SHUT_WR)
            deadline = time.monotonic() + EARLY_REJECTION_DRAIN_SECONDS
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                self.connection.settimeout(remaining)
                chunk = self.rfile.read1(8192)
                if not chunk:
                    break
        except OSError:
            pass

    def do_GET(self) -> None:
        if self.path == adapter.PATH_PING:
            self._send(200, adapter.ping())
            return
        if self.path == adapter.PATH_AGENT_CARD:
            self._send(200, adapter.agent_card())
            return
        self._send(404, {"error": f"no such path {self.path}"})

    def do_POST(self) -> None:
        if self.path.rstrip("/") not in ("", adapter.PATH_INVOKE.rstrip("/")):
            self._send(404, {"error": f"no such path {self.path}"})
            return
        request_id: Any = None
        content_length = self.headers.get("Content-Length")
        if content_length is None:
            self._send(
                411,
                adapter.error_response(
                    None,
                    adapter.JSONRPC_INVALID_REQUEST,
                    "Content-Length is required",
                ),
            )
            return
        try:
            length = int(content_length)
        except ValueError:
            self._send(
                400,
                adapter.error_response(
                    None,
                    adapter.JSONRPC_INVALID_REQUEST,
                    "Content-Length must be an integer",
                ),
            )
            return
        if length < 0:
            self._send(
                400,
                adapter.error_response(
                    None,
                    adapter.JSONRPC_INVALID_REQUEST,
                    "Content-Length must not be negative",
                ),
            )
            return
        if length > type(self).limits.max_request_bytes:
            self._send_and_drain(
                adapter.http_status_for(adapter.JSONRPC_REQUEST_TOO_LARGE),
                adapter.error_response(
                    None,
                    adapter.JSONRPC_REQUEST_TOO_LARGE,
                    f"request exceeds the {type(self).limits.max_request_bytes}-byte limit",
                ),
            )
            return
        try:
            raw = self._read_body(length)
        except TimeoutError:
            self._send(
                adapter.http_status_for(adapter.JSONRPC_REQUEST_TIMEOUT),
                adapter.error_response(
                    None,
                    adapter.JSONRPC_REQUEST_TIMEOUT,
                    "request body read timed out",
                ),
            )
            return
        if len(raw) != length:
            self._send(
                400,
                adapter.error_response(
                    None,
                    adapter.JSONRPC_INVALID_REQUEST,
                    "request body ended before Content-Length bytes were received",
                ),
            )
            return
        try:
            payload = json.loads(
                raw or b"{}",
                parse_constant=_reject_json_constant,
            )
            candidate_id = payload.get("id") if isinstance(payload, dict) else None
            request_id = candidate_id if adapter.valid_request_id(candidate_id) else None
            parsed = adapter.parse_request(
                payload,
                max_message_bytes=type(self).limits.max_message_bytes,
            )
        except (UnicodeDecodeError, ValueError, RecursionError):
            self._send(
                400,
                adapter.error_response(
                    None,
                    adapter.JSONRPC_PARSE_ERROR,
                    "request body must be valid UTF-8 JSON",
                ),
            )
            return
        except adapter.JsonRpcError as exc:
            self._send(
                adapter.http_status_for(exc.code),
                adapter.error_response(request_id, exc.code, exc.message),
            )
            return

        # The session id the platform injects, logged so a result can be correlated to a session.
        session = self.headers.get("X-Amzn-Bedrock-AgentCore-Runtime-Session-Id", "none")
        logger.info("consult incident=%s session=%s", parsed.handoff.incident_id, session)
        try:
            result = type(self).consult_gate.run(
                parsed.handoff,
                parsed.prompt,
                type(self).limits.consult_timeout_seconds,
            )
        except _ConsultOverloaded:
            self._send(
                adapter.http_status_for(adapter.JSONRPC_OVERLOADED),
                adapter.error_response(
                    parsed.request_id,
                    adapter.JSONRPC_OVERLOADED,
                    "the specialist consultation limit is currently reached",
                ),
            )
            return
        except _ConsultDeadlineExceeded:
            self._send(
                adapter.http_status_for(adapter.JSONRPC_DEADLINE_EXCEEDED),
                adapter.error_response(
                    parsed.request_id,
                    adapter.JSONRPC_DEADLINE_EXCEEDED,
                    "specialist consultation deadline exceeded",
                ),
            )
            return
        except _ConsultFailed as exc:
            cause = exc.cause
            logger.error(
                "consult failed",
                exc_info=(type(cause), cause, cause.__traceback__),
            )
            self._send(
                500,
                adapter.error_response(
                    parsed.request_id,
                    adapter.JSONRPC_INTERNAL,
                    "specialist consultation failed",
                ),
            )
            return
        try:
            response = adapter.artifact_response(parsed.request_id, result)
        except (TypeError, ValueError):
            logger.exception("consult result could not be encoded as strict JSON")
            self._send(
                500,
                adapter.error_response(
                    parsed.request_id,
                    adapter.JSONRPC_INTERNAL,
                    "specialist consultation failed",
                ),
            )
            return
        self._send(200, response)

    def _read_body(self, length: int) -> bytes:
        deadline = time.monotonic() + type(self).limits.body_read_timeout_seconds
        remaining = length
        chunks: list[bytes] = []
        while remaining:
            timeout = deadline - time.monotonic()
            if timeout <= 0:
                raise TimeoutError
            self.connection.settimeout(timeout)
            chunk = self.rfile.read1(min(8192, remaining))
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        return b"".join(chunks)


def build_handler(
    consult: Consult | None = None,
    limits: A2ALimits | None = None,
) -> type[_Handler]:
    """A handler class bound to one consult implementation."""
    resolved_limits = limits or A2ALimits()
    resolved_consult = consult or _unavailable
    return type(
        "BoundHandler",
        (_Handler,),
        {
            "limits": resolved_limits,
            "consult_gate": _ConsultGate(
                resolved_consult,
                resolved_limits.max_consultations,
            ),
        },
    )


def make_server(
    host: str,
    port: int,
    *,
    consult: Consult | None = None,
    limits: A2ALimits | None = None,
) -> ThreadingHTTPServer:
    """Build a daemon-threaded server with process-local resource gates."""
    resolved_limits = limits or A2ALimits()
    return _BoundedThreadingHTTPServer(
        (host, port),
        build_handler(consult, resolved_limits),
        resolved_limits,
    )


def serve(
    port: int = adapter.A2A_PORT,
    consult: Consult | None = None,
    limits: A2ALimits | None = None,
    host: str | None = None,
) -> None:
    """Listen on every interface by default, as the container contract requires.

    The server carries no application-layer credential, so a host that only ever
    consults it over loopback (the Workshop Studio Code Editor host, where the
    backend reaches it at 127.0.0.1) sets ``AGENTEATS_AGENT_A2A_HOST=127.0.0.1``.
    """
    if consult is None:
        consult = _resolve_consult()
    resolved_limits = limits or A2ALimits()
    bind = host or os.environ.get("AGENTEATS_AGENT_A2A_HOST", "").strip() or "0.0.0.0"  # noqa: S104
    server = make_server(bind, port, consult=consult, limits=resolved_limits)
    logger.info(
        "AgentEats Agent A2A listening on %s:%s provenance=%s limits=%s",
        bind,
        port,
        adapter.provenance(),
        resolved_limits,
    )
    try:
        server.serve_forever()
    finally:
        server.server_close()


def _resolve_consult() -> Consult:
    """Bind the real specialist if its dependencies are present, else refuse honestly.

    Imported here rather than at module scope so the transport can be exercised, and the container
    can start and answer ``/ping``, without Strands or Bedrock. A runtime that could not load the
    specialist must still be diagnosable through its own health endpoint.
    """
    try:
        from aurora_pg_scenarios.agenteats.specialist_runtime import consult_agent
    except Exception as exc:
        logger.warning("specialist runtime unavailable, serving transport only: %s", exc)
        return _unavailable
    return consult_agent


if __name__ == "__main__":
    serve()
