"""The observer's routes: ``GET /agenteats/workspace/<lab>/mechanism`` and ``…/agent-calls``.

Both answers come from ``workshop/live/observe.py``, loaded by path as the lint modules are, so
the backend and ``watch`` share one reader.

``mechanism`` is ``observe.mechanism_view``, the request waterfall and the run's phase. It reads
the participant's files alone, through the same confined, link-refusing primitives as the other
loaders: no database session and no AWS call, so it answers during a comparison as at any other
time.

``agent-calls`` is ``observe.agent_calls_view``: while the participant's own comparison of the lab
runs, the arm investigating now and its tool calls from ``aws/spans``, through the Logs Insights
reader ``watch`` uses. It opens no database session at any time (its sources have no database
connection) and reads only the participant's own running comparison, from the jobs this backend
runs. Where the host cannot read ``aws/spans`` it says so ("unavailable on this host") rather
than guess. The app asks every two seconds; the spans are read at most every
``observe.FEED_SPAN_SECONDS``, one read at a time.

Only the verified participant of a single-participant host reads either (``verified_participant``).
"""

from __future__ import annotations

import asyncio
import functools
import os
import re
import threading
from pathlib import Path
from types import ModuleType
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse

from workshop_backend.auth import request_subject, require_api_key
from workshop_backend.workspace_files import (
    LABS,
    REPO,
    Refused,
    answer,
    module_at,
    verified_participant,
)

OBSERVE = REPO / "workshop/live/observe.py"
#: Where a region is read from, in order: the Runtime whose spans these are, the cluster, the host.
REGIONED_ARN = re.compile(r"^arn:aws:[a-z-]+:([a-z]{2}(?:-[a-z]+)+-\d{1,2}):\d{12}:")
REGION = re.compile(r"^[a-z]{2}(?:-[a-z]+)+-\d{1,2}$")


@functools.cache
def observe_module() -> ModuleType:
    """``workshop/live/observe.py``; it imports only ``workshop_backend`` helpers, no lane code."""
    return module_at(OBSERVE, "workshop_live_observe")


def mechanism_body(root: Path, lab: str) -> dict[str, Any]:
    """The lab's waterfall view.

    Raises:
        Refused: A file of the run cannot be read safely, or the view is not an object.
    """
    view = observe_module().mechanism_view(root, lab)
    if not isinstance(view, dict):
        raise Refused
    return view


def spans_region() -> str | None:
    """The region of the Runtime's spans: the Runtime ARN's, else the cluster's, else the host's."""
    for name in ("WORKSHOP_AGENTCORE_RUNTIME_ARN", "AURORA_CLUSTER_ARN"):
        match = REGIONED_ARN.match(os.environ.get(name, "").strip())
        if match:
            return match.group(1)
    configured = (
        os.environ.get("AWS_REGION") or os.environ.get("AWS_DEFAULT_REGION") or ""
    ).strip()
    return configured if REGION.fullmatch(configured) else None


@functools.cache
def spans_client() -> Any:
    """A CloudWatch Logs client for ``aws/spans`` with ``watch``'s short timeouts, or None where
    this host has no region or no AWS SDK. Credentials come from the host (the Code Editor
    instance role); a refused call is reported by the feed, never retried here."""
    region = spans_region()
    if region is None:
        return None
    try:
        import boto3
        from botocore.config import Config
    except ImportError:
        return None
    config = Config(
        connect_timeout=3, read_timeout=5, retries={"mode": "standard", "total_max_attempts": 1}
    )
    return boto3.Session(region_name=region).client("logs", config=config)


def running_snapshot(jobs: dict[str, dict[str, Any]], owner: str) -> dict[str, Any] | None:
    """The participant's newest running comparison, as the fields ``agent_calls_view`` reads.

    Taken on the event loop, where the comparison's own tasks write the job, so the read off
    the loop never sees a job mid-change. Another participant's job is never returned.
    """
    mine = [
        job for job in jobs.values() if job.get("owner") == owner and job.get("status") == "RUNNING"
    ]
    if not mine:
        return None
    job = max(mine, key=lambda item: str(item["report"].get("live", {}).get("started_at", "")))
    report = job["report"]
    rows = [
        {
            key: row[key]
            for key in ("id", "pair", "arm", "status", "error_type", "session_id")
            if key in row
        }
        | (
            {"invocation": {"started_at": row["invocation"].get("started_at")}}
            if isinstance(row.get("invocation"), dict)
            else {}
        )
        for row in report.get("rows", [])
        if isinstance(row, dict)
    ]
    return {
        "id": job.get("id"),
        "status": job.get("status"),
        "report": {"scenario": report.get("scenario"), "rows": rows},
    }


#: The feed's span reads, kept across requests, and the lock that keeps them one at a time.
FEED_CACHE_LOCK = threading.Lock()


@functools.cache
def feed_cache() -> Any:
    return observe_module().Cached()


def agent_calls_body(lab: str, running: dict[str, Any] | None) -> dict[str, Any]:
    """The feed's answer for ``lab``; ``running`` is the participant's running comparison."""
    observe = observe_module()
    sources = observe.Sources(
        running=lambda: running, latest=lambda _lab: None, logs=spans_client()
    )
    with FEED_CACHE_LOCK:
        view: dict[str, Any] = observe.agent_calls_view(lab, sources, feed_cache())
    return view


router = APIRouter(
    prefix="/agenteats/workspace",
    dependencies=[Depends(require_api_key), Depends(verified_participant)],
)


@router.get("/{lab}/mechanism")
async def read_mechanism(lab: str, request: Request) -> JSONResponse:
    return await answer(request, lab, "mechanism", mechanism_body)


@router.get("/{lab}/agent-calls")
async def read_agent_calls(lab: str, request: Request) -> JSONResponse:
    if lab not in LABS:
        raise HTTPException(404, "Not found")
    running = running_snapshot(request.app.state.live_comparisons.jobs, request_subject(request))
    return JSONResponse(await asyncio.to_thread(agent_calls_body, lab, running))
