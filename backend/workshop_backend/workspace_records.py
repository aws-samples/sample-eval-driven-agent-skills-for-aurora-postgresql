"""Read routes for what the participant's commands recorded: the run journal, the newest
testing kit and, once earned, the solution grader.

They answer only the verified participant on a single-participant host, like the workspace
loaders in ``workspace_files``, read through the same confined, link-refusing primitives, and
answer a missing or unsafe file with the same fixed ``missing`` and ``refused`` answers.

The solution grader is a teaching boundary, not a secret (design section 4.6): the repository
is public, but the app never puts the answer in front of a participant who has not tried. It
answers only when the participant's latest calibration checked their current ``grader.py`` and
labels, every label was filled and the grader agreed on every example; otherwise one fixed
``locked`` answer names the command to run. Calibration records are plain files in the
participant's folder, so a participant who writes one by hand can open the solution early: the
route keeps the order of the exercise, it does not guard a secret.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import json
import os
import re
import stat
import zlib
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from zipfile import BadZipFile, ZipFile

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse

from workshop_backend import run_journal
from workshop_backend.auth import require_api_key
from workshop_backend.eval_package import GRADER_FILES, VERSION
from workshop_backend.lab_names import shown_lab
from workshop_backend.workspace_files import (
    COMMAND,
    EVAL_ARTIFACTS,
    LABS,
    LANE_LAB_FOLDER,
    LANE_RUN_ID,
    MAX_ARTIFACT_BYTES,
    MAX_EVALUATOR_BYTES,
    REPO,
    Linked,
    Missing,
    Refused,
    answer,
    current_run,
    directory,
    parsed_json,
    read_file,
    sha256_or_none,
    verified_participant,
)

#: The largest kit the app downloads; base64 makes it about 6.7 MB on the wire.
MAX_KIT_BYTES = 5 * 1024 * 1024
MAX_MANIFEST_BYTES = 262_144
MAX_CALIBRATION_BYTES = 2_097_152
KIT_SCHEMA = "agent-testing-kit-v2"
CALIBRATION = re.compile(r"eval-calibrate-[0-9a-f]{12}\.json")


class Locked(Exception):
    """The latest calibration did not pass for the participant's current ``grader.py``."""


def journal_body(root: Path, lab: str) -> dict[str, Any]:
    """The lab's run journal, oldest record first; empty before any command ran."""
    with directory(root, LANE_LAB_FOLDER[lab]) as folder:
        journal = {"lab": lab, **run_journal.journal_records(folder)}
        name = newest_kit(folder)
        if name:
            try:
                data, modified = read_file(folder, name, MAX_KIT_BYTES)
                journal["kit"] = kit_status(folder, lab, name, data, modified)
            except (Missing, Refused):
                # An unreadable kit cannot complete Export or hide the rest of the journal.
                pass
        return journal


def newest_kit(folder: int) -> str | None:
    """The newest regular ``agent-testing-kit-<id>.zip`` by modification time, then name."""
    try:
        names = [name for name in os.listdir(folder) if run_journal.KIT_NAME.fullmatch(name)]
    except OSError:
        raise Refused from None
    best: tuple[int, str] | None = None
    for name in names:
        try:
            status = os.stat(name, dir_fd=folder, follow_symlinks=False)
        except FileNotFoundError:
            continue
        if stat.S_ISREG(status.st_mode) and (best is None or (status.st_mtime_ns, name) > best):
            best = (status.st_mtime_ns, name)
    return best[1] if best else None


def check_kit(data: bytes, lab: str) -> dict[str, Any]:
    """Refuse bytes that are not this lab's ``agent-testing-kit-v2`` ZIP.

    Raises:
        Refused: Not a ZIP, no bounded ``manifest.json``, another schema or another lab.
    """
    try:
        with ZipFile(io.BytesIO(data)) as archive:
            info = archive.getinfo("manifest.json")
            if info.file_size > MAX_MANIFEST_BYTES:
                raise Refused
            manifest = json.loads(archive.read(info))
    except (
        BadZipFile,
        KeyError,
        ValueError,
        OSError,
        RuntimeError,
        NotImplementedError,
        zlib.error,
    ):
        raise Refused from None
    if not isinstance(manifest, dict):
        raise Refused
    if manifest.get("schema_version") != KIT_SCHEMA or manifest.get("lab") != lab:
        raise Refused
    return manifest


def kit_learning_hash(summary: dict[str, Any]) -> str:
    """Fingerprint learning evidence, excluding the timestamp refreshed by every loop status."""
    evidence = {key: value for key, value in summary.items() if key != "created_at"}
    return hashlib.sha256(json.dumps(evidence, sort_keys=True).encode()).hexdigest()


def kit_receipt(folder: int, run: str | None) -> bytes | None:
    """An unfinished new run must never inherit the previous run's receipt."""
    try:
        data, _ = read_file(folder, "live-receipt.json", 2_097_152)
    except Missing:
        return None
    try:
        value = parsed_json(data)
    except ValueError:
        raise Refused from None
    if not isinstance(value, dict):
        raise Refused
    return data if run is None or value.get("run_id") == run else None


def kit_status(folder: int, lab: str, name: str, data: bytes, modified: float) -> dict[str, Any]:
    """Compare the exported inputs to the current workspace. Older kits require a fresh export."""
    manifest = check_kit(data, lab)
    run = current_run(folder, lab)
    hashes = manifest.get("files")
    current = False
    if "run_id" in manifest and manifest["run_id"] == run and isinstance(hashes, dict):
        receipt = kit_receipt(folder, run)
        receipt_hash = hashlib.sha256(receipt).hexdigest() if receipt is not None else None
        try:
            learning, _ = read_file(folder, "eval-loop.json", 2_097_152)
            summary = parsed_json(learning)
        except (Missing, ValueError):
            summary = None
        current = (
            isinstance(summary, dict)
            and manifest.get("learning_sha256") == kit_learning_hash(summary)
            and hashes.get("evidence/live-receipt.json") == receipt_hash
            and all(
                hashes.get(file) == sha256_or_none(folder, file, MAX_ARTIFACT_BYTES)
                for file in EVAL_ARTIFACTS
            )
        )
    exported_run = manifest.get("run_id")
    if not isinstance(exported_run, str) or not LANE_RUN_ID.fullmatch(exported_run):
        exported_run = None
    return {
        "filename": name,
        "created_at": datetime.fromtimestamp(modified, UTC).isoformat(),
        "current": current,
        "run_id": exported_run,
    }


def kit_body(root: Path, lab: str) -> dict[str, Any]:
    """The newest kit as base64 with its SHA-256, at most ``MAX_KIT_BYTES``.

    Raises:
        Missing: The lab has no folder or no kit yet.
        Refused: The kit is larger, linked, unreadable or not this lab's kit.
    """
    with directory(root, LANE_LAB_FOLDER[lab]) as folder:
        name = newest_kit(folder)
        if name is None:
            raise Missing
        data, modified = read_file(folder, name, MAX_KIT_BYTES)
        status = kit_status(folder, lab, name, data, modified)
    return {
        "lab": lab,
        **status,
        "sha256": hashlib.sha256(data).hexdigest(),
        "bytes": len(data),
        "zip_base64": base64.b64encode(data).decode("ascii"),
    }


def calibration(folder: int, name: str, lab: str) -> dict[str, Any] | None:
    """One calibration record of ``lab``, or None when it is not one ``loop check-grader`` wrote."""
    try:
        data, _ = read_file(folder, name, MAX_CALIBRATION_BYTES)
        value = parsed_json(data)
    except (Missing, Linked, ValueError):
        return None
    if not isinstance(value, dict) or value.get("schema_version") != VERSION:
        return None
    if value.get("scenario") != lab or not isinstance(value.get("created_at"), str):
        return None
    return value


def latest_calibration(folder: int, lab: str) -> tuple[str, dict[str, Any]] | None:
    """The newest calibration by its own ``created_at``, then name, as ``loop`` orders them."""
    try:
        names = [name for name in os.listdir(folder) if CALIBRATION.fullmatch(name)]
    except OSError:
        raise Refused from None
    found = [(name, value) for name in names if (value := calibration(folder, name, lab))]
    if not found:
        return None
    return max(found, key=lambda item: (item[1]["created_at"], item[0]))


def grader_passed(record: dict[str, Any], current: dict[str, str | None]) -> bool:
    """Whether ``record`` checked the grader files whose SHA-256s are ``current``, every label
    was filled and the grader agreed on every example, as ``loop``'s own check requires."""
    return (
        None not in current.values()
        and record.get("artifacts") == current
        and record.get("passed") is True
        and record.get("labels_complete") is True
    )


def solution_grader_body(root: Path, lab: str) -> dict[str, Any]:
    """The lab's solution ``grader.py``, only once the participant's own grader passed.

    Raises:
        Locked: No calibration yet, or the latest did not pass for the current ``grader.py``.
        Missing: The lab has no folder yet.
        Refused: The folder or a file cannot be read safely.
    """
    with directory(root, LANE_LAB_FOLDER[lab]) as folder:
        latest = latest_calibration(folder, lab)
        current = {name: sha256_or_none(folder, name, MAX_EVALUATOR_BYTES) for name in GRADER_FILES}
    if latest is None or not grader_passed(latest[1], current):
        raise Locked
    path = REPO / "labs" / LANE_LAB_FOLDER[lab] / "reference/grader.py"
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        raise Refused from None
    return {
        "lab": lab,
        "file": "grader.py",
        "text": text,
        "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        "calibration": latest[0],
    }


router = APIRouter(
    prefix="/agenteats/workspace",
    dependencies=[Depends(require_api_key), Depends(verified_participant)],
)


@router.get("/{lab}/journal")
async def read_journal(lab: str, request: Request) -> JSONResponse:
    return await answer(request, lab, "journal", journal_body)


@router.get("/{lab}/kit")
async def read_kit(lab: str, request: Request) -> JSONResponse:
    return await answer(request, lab, "kit", kit_body)


@router.get("/{lab}/solution/grader")
async def read_solution_grader(lab: str, request: Request) -> JSONResponse:
    if lab not in LABS:
        raise HTTPException(404, "Not found")
    root = request.app.state.live_comparisons.participant
    try:
        return JSONResponse(await asyncio.to_thread(solution_grader_body, root, lab))
    except (Locked, Missing):
        locked = {"error": "locked", "command": f"{COMMAND} loop {shown_lab(lab)} check-grader"}
        return JSONResponse(locked, status_code=404)
    except Refused:
        return JSONResponse({"error": "refused"}, status_code=404)
