"""API-key authentication for the participant-facing FastAPI routes.

The header is the only accepted channel. An ``api_key`` query parameter would be
convenient for SSE ``EventSource`` (which cannot set custom headers), but query
strings are recorded by proxies, load balancers, and browser history. The
dashboard instead reaches the backend through its server-side proxy.

The comparison uses ``hmac.compare_digest`` on the UTF-8 bytes of both values to
avoid leaking the key via timing. Bytes rather than str because ``compare_digest``
rejects str operands holding non-ASCII characters, and the presented value comes
straight off the wire.
"""

from __future__ import annotations

import hashlib
import hmac
import logging

from fastapi import Header, HTTPException, Request

logger = logging.getLogger("workshop_backend.auth")

_warned_open = False
_CLIENT_ID_HEADER = "X-Workshop-Client-ID"
_MAX_CLIENT_ID_LENGTH = 256


def _settings(request: Request):
    return request.app.state.settings


def _api_key_matches(presented: str | None, configured: str) -> bool:
    return hmac.compare_digest(
        (presented or "").encode("utf-8"),
        configured.encode("utf-8"),
    )


def request_subject(request: Request) -> str:
    """Return a bounded, non-spoofable participant identity."""
    peer = request.client.host if request.client else "unknown"
    configured = _settings(request).api_key
    client_id = request.headers.get(_CLIENT_ID_HEADER, "").strip()
    if (
        configured
        and client_id
        and len(client_id) <= _MAX_CLIENT_ID_LENGTH
        and _api_key_matches(request.headers.get("X-API-Key"), configured)
    ):
        digest = hashlib.sha256(client_id.encode("utf-8")).hexdigest()
        return f"client:{digest}"
    return f"peer:{peer}"


async def require_api_key(
    request: Request,
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
) -> None:
    configured = _settings(request).api_key
    if not configured:
        global _warned_open
        if not _warned_open:
            logger.warning(
                "WORKSHOP_API_KEY is not set — using the validated loopback-only "
                "local development mode."
            )
            _warned_open = True
        return

    # Compare as bytes, not str: hmac.compare_digest refuses str operands that
    # contain non-ASCII characters, and the presented value is attacker-controlled
    # (the header is bytes on the wire). Comparing the str forms raised TypeError
    # — a 500 instead of a 401 — for any non-ASCII byte.
    if not _api_key_matches(x_api_key, configured):
        raise HTTPException(status_code=401, detail="Invalid or missing API key")
