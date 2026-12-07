"""Expose exact observation references and preserve the first submitted decision."""

from __future__ import annotations

import json
import os
from copy import deepcopy
from pathlib import Path


def reference_result(tool_use: dict, result: dict, exception=None) -> dict:
    """Make the opaque call identity visible without translating an agent citation.

    The authorization boundary still requires this exact successful pre-submission
    call. Tool names, invented references and failed calls remain unauthorized.
    """
    value = deepcopy(result)
    if (
        exception is None
        and value.get("status") == "success"
        and tool_use.get("name") != "propose_recovery"
        and isinstance(tool_use.get("toolUseId"), str)
        and isinstance(value.get("content"), list)
    ):
        value["content"].append(
            {
                "text": "Observation evidence_ref: "
                + tool_use["toolUseId"]
                + ". Copy this exact value into propose_recovery.evidence_refs; "
                "a tool name is not an observation reference."
            }
        )
    return value


def record_first(path: Path, proposal: dict) -> None:
    """A malformed/refused first submission is retained, never replaced by a retry."""
    with path.open("x") as stream:
        json.dump(proposal, stream, indent=2, default=str)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())
    descriptor = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
