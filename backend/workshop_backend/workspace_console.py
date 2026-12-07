"""``GET /agenteats/workspace/<lab>/console``: the names the AWS console links need.

The event host's ``.env`` already holds the region, the cluster, the writer instance and, for
Midweek, the RDS Proxy name. The answer repeats only those values the console URLs are built
from, each checked against the shape AWS gives it, so a malformed setting is left out and the
page links to the service instead. It reads no file of the participant's and calls no AWS API.
Only the verified participant of a single-participant host reads it (``verified_participant``).
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from workshop_backend.auth import require_api_key
from workshop_backend.workspace_files import answer, verified_participant

SCHEMA_VERSION = "console-v1"
CLUSTER_ARN = re.compile(
    r"^arn:aws:rds:([a-z]{2}(?:-[a-z]+)+-\d{1,2}):\d{12}:cluster:([A-Za-z][A-Za-z0-9-]{0,62})$"
)
REGION = re.compile(r"^[a-z]{2}(?:-[a-z]+)+-\d{1,2}$")
IDENTIFIER = re.compile(r"^[A-Za-z][A-Za-z0-9-]{0,62}$")
PROXY_LAB = "midweek"


def _identifier(name: str) -> str | None:
    value = os.environ.get(name, "").strip()
    return value if IDENTIFIER.fullmatch(value) else None


def console_body(root: Path, lab: str) -> dict[str, Any]:
    """The region, cluster, writer and (Midweek only) proxy this host's console links use."""
    del root
    cluster = CLUSTER_ARN.fullmatch(os.environ.get("AURORA_CLUSTER_ARN", "").strip())
    region = cluster.group(1) if cluster else None
    if region is None:
        configured = os.environ.get("AWS_REGION") or os.environ.get("AWS_DEFAULT_REGION") or ""
        region = configured.strip() if REGION.fullmatch(configured.strip()) else None
    return {
        "schema_version": SCHEMA_VERSION,
        "region": region,
        "cluster": cluster.group(2) if cluster else None,
        "writer": _identifier("AURORA_WRITER_INSTANCE_ID"),
        "proxy": _identifier("MIDWEEK_PROXY_NAME") if lab == PROXY_LAB else None,
    }


router = APIRouter(
    prefix="/agenteats/workspace",
    dependencies=[Depends(require_api_key), Depends(verified_participant)],
)


@router.get("/{lab}/console")
async def read_console(lab: str, request: Request) -> JSONResponse:
    return await answer(request, lab, "console", console_body)
