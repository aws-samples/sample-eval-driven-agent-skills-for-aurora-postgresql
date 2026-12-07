"""Bound every request body before the framework parses it.

FastAPI materializes and validates a JSON body while resolving the handler's
parameters, which is before the handler's own admission limiter runs. On the
open storefront routes that meant an anonymous caller could ship an arbitrarily
large body and have it buffered and parsed ahead of any bound. This ASGI layer
refuses an over-sized ``Content-Length`` outright and counts a chunked body as
it arrives, so nothing above the cap is ever assembled in memory.

The cap is deliberately small. Every request body this backend accepts is a
short JSON document (a checkout bag, a run or replay request); the same 64 KiB
bound is what the hosted relays and the A2A ingress apply.
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, MutableMapping
from typing import Any

from fastapi import HTTPException

Scope = MutableMapping[str, Any]
Message = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]
ASGIApp = Callable[[Scope, Receive, Send], Awaitable[None]]

MAX_REQUEST_BODY_BYTES = 64 * 1024


class RequestBodyTooLarge(HTTPException):
    """Raised while a body is being read, once it exceeds the configured cap.

    An ``HTTPException`` rather than a plain exception on purpose: FastAPI reads
    the body while resolving a handler's parameters and folds any other error
    raised there into a generic 400, which would hide the actual reason.
    """

    def __init__(self, max_bytes: int):
        super().__init__(
            status_code=413,
            detail=f"Request body exceeds {max_bytes} bytes.",
            headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
        )
        self.max_bytes = max_bytes


def _too_large_payload(max_bytes: int) -> bytes:
    return json.dumps({"detail": f"Request body exceeds {max_bytes} bytes."}).encode("utf-8")


class RequestBodyLimitMiddleware:
    """Pure ASGI middleware: 413 for a declared or streamed body above ``max_bytes``."""

    def __init__(self, app: ASGIApp, max_bytes: int = MAX_REQUEST_BODY_BYTES):
        if max_bytes <= 0:
            raise ValueError("max_bytes must be positive")
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        declared = _declared_length(scope)
        if declared is not None and declared > self.max_bytes:
            await _send_too_large(send, self.max_bytes)
            return

        received = 0

        async def bounded_receive() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_bytes:
                    raise RequestBodyTooLarge(self.max_bytes)
            return message

        await self.app(scope, bounded_receive, send)


def _declared_length(scope: Scope) -> int | None:
    for name, value in scope.get("headers", []):
        if name.lower() == b"content-length":
            try:
                return int(value.decode("latin-1").strip())
            except ValueError:
                return None
    return None


async def _send_too_large(send: Send, max_bytes: int) -> None:
    body = _too_large_payload(max_bytes)
    await send(
        {
            "type": "http.response.start",
            "status": 413,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode("ascii")),
                (b"cache-control", b"no-store"),
                (b"x-content-type-options", b"nosniff"),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body, "more_body": False})
