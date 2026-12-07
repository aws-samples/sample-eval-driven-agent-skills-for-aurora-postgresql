"""Refuse to start a trial when the previous one did not clean up after itself.

An unattended controller makes a failure mode cheap that was previously loud: a
batch dies, its cleanup dies with it, and the next batch starts against services
still carrying the last run's configuration. Every cycle after that is measuring
something nobody declared, and the receipts look ordinary.

Two independent conditions have to hold, because either alone can be satisfied by
accident. The environment must currently look like standby, and the previous run
must have recorded that its cleanup completed. A batch that is interrupted leaves
no completion marker even if it happens to leave the services looking healthy, and
a batch that wrote a marker cannot excuse services that drifted afterwards.
"""

from __future__ import annotations

import json
import os
import tempfile

STANDBY_RUN_PREFIX = "standby-"
SERVICES = ("menu-app-service", "checkout-service")


def state_reasons(states: list[dict], expected_services: int = 2) -> list[str]:
    """Return every reason the live environment is not a clean standby.

    Args:
        states: One status record per registered service.
        expected_services: How many services the experiment registers.

    Returns:
        Reasons, empty when the environment is clean.
    """
    reasons: list[str] = []
    if not isinstance(states, list) or any(not isinstance(s, dict) for s in states):
        return ["service observations must be a list of objects"]
    if len(states) != expected_services:
        reasons.append(f"expected {expected_services} services, found {len(states)}")
    names = [s.get("service") for s in states]
    if any(not isinstance(n, str) for n in names) or sorted(names) != sorted(SERVICES):
        reasons.append("observations must identify each registered service exactly once")
    for state in states:
        name = state.get("service", "<unnamed>")
        run = str(state.get("run_id", ""))
        if not run.startswith(STANDBY_RUN_PREFIX):
            reasons.append(f"{name} is still on run {run!r}, not a standby run")
        if type(state.get("config_version")) is not int or state["config_version"] != 0:
            reasons.append(f"{name} is at version {state.get('config_version')}, not 0")
        if state.get("redundant_set") is not False:
            reasons.append(f"{name} has an enabled or unknown redundant setting")
        if type(state.get("pool_waiting")) is not int or state["pool_waiting"] != 0:
            reasons.append(f"{name} has unknown or nonzero requests waiting for a connection")
    runs = {str(s.get("run_id")) for s in states}
    if len(runs) > 1:
        reasons.append(f"services belong to different runs: {sorted(runs)}")
    return reasons


def marker_reasons(marker: dict | None, current_batch: str) -> list[str]:
    """Return every reason the previous run's cleanup cannot be trusted.

    Args:
        marker: Parsed cleanup marker from the previous run, or None.
        current_batch: Identifier of the batch about to start.

    Returns:
        Reasons, empty when the previous run recorded a completed cleanup.
    """
    if marker is None:
        return ["no cleanup marker from the previous run; assume contaminated state"]
    if not isinstance(marker, dict):
        return ["cleanup marker must be an object"]
    reasons = []
    if marker.get("cleanup") != "COMPLETED":
        reasons.append(f"previous run recorded cleanup={marker.get('cleanup')!r}")
    if not marker.get("batch"):
        reasons.append("cleanup marker does not name the batch it belongs to")
    elif marker["batch"] == current_batch:
        reasons.append(f"cleanup marker already belongs to this batch {current_batch!r}")
    if not isinstance(marker.get("standby_run_id"), str) or not marker["standby_run_id"].startswith(
        STANDBY_RUN_PREFIX
    ):
        reasons.append("cleanup marker must identify the observed standby run")
    return reasons


def may_start(states: list[dict], marker: dict | None, current_batch: str) -> dict:
    """Decide whether a new batch may start, and say exactly why not.

    Returns:
        A verdict carrying ``allowed`` and the reasons from both conditions, kept
        apart so a drifted environment is never confused with a missing marker.
    """
    environment = state_reasons(states)
    previous = marker_reasons(marker, current_batch)
    if (
        not environment
        and not previous
        and any(state["run_id"] != marker["standby_run_id"] for state in states)
    ):
        previous.append("cleanup marker belongs to another standby run")
    return {
        "allowed": not environment and not previous,
        "environment_reasons": environment,
        "previous_run_reasons": previous,
        "batch": current_batch,
    }


def write_marker(path, batch: str, cleanup: str, standby_run_id: str | None = None) -> None:
    """Atomically record cleanup and its observed run, never a torn completion marker."""
    if cleanup == "COMPLETED" and (
        not isinstance(standby_run_id, str) or not standby_run_id.startswith(STANDBY_RUN_PREFIX)
    ):
        raise ValueError("completed cleanup requires its observed standby_run_id")
    payload = {"batch": batch, "cleanup": cleanup, "standby_run_id": standby_run_id}
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as handle:
            temporary = handle.name
            handle.write(json.dumps(payload, indent=1))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if temporary and os.path.exists(temporary):
            os.unlink(temporary)
