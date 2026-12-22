"""Workspace loaders and bounded authored-file transfers, for verified sign-in only.

Three routes return ``SKILL.md``, the newest valid gate report and the live receipt from
the lab's folder in ``my-work/``, so the app can load them without a file picker. A fourth,
``live``, reports the lab's current run as its own files record it (``live_status``), so the
app can tell whether a comparison would record a live run, and by when the lab's last timed
verb must start. Only the app
relay's verified Cognito participant on a single-participant host may read them: the API key
relay, ``WORKSHOP_ISOLATED_PARTICIPANT_DEPLOYMENT``, an ``auth:cognito:<sub>`` identity and an
access token that ``LiveComparisons.verified_subject`` verifies for that subject. An anonymous
``local:`` identity reads nothing, whatever the deployment allows.

Every path component from the participant root down is opened without following a symlink,
and only regular files with no other name are read, each up to its limit: a hard link could
name a file outside the workspace, such as ``/workshop/.env``. A file that is absent answers
``{"error": "missing", "command": ...}`` with the command that creates it; a missing receipt
also carries ``current_run_id``, so the app learns the lab's current run before ``finish``
writes one. A file that cannot be read safely answers ``{"error": "refused"}``. Neither echoes
a path or anything read. The
backend confines and labels reads: the app validates each file as its import does. The
one judgement it adds is the skill's lint, by the same module the CLI's ``lint`` runs. A fifth
route, ``POST <lab>/lint``, runs that lint on a draft's text without reading or writing any
file, so the editor can give hints while the participant types.
The Midweek upload route accepts only six named authored files, preserves replaced content,
checks the current digest under the lab's authored-files lock (``live/.authored.lock``) and
never executes uploaded code. Only commands that read or write those files hold that lock
(``check``, ``submit``, ``solution``, every ``loop`` verb and ``live finish``); a ``live`` verb
such as ``inject`` does not, so a save is not held back while the incident starts. A save it
refuses is a 409 with one of two fixed answers: ``changed`` (the file is not the version the
save was based on) or ``busy`` (such a command is running, so the same save may be retried).
"""

from __future__ import annotations

import asyncio
import fcntl
import functools
import hashlib
import importlib.util
import json
import math
import os
import re
import stat
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType
from typing import Any, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from workshop_backend.auth import require_api_key
from workshop_backend.eval_package import FILES, GRADER_FILES, RUBRIC_FILES, VERSION
from workshop_backend.lab_names import shown_lab
from workshop_backend.live_comparison import (
    LANE_LAB_FOLDER,
    LANE_RUN_ID,
    LANE_WORKER_LIFETIME_SECONDS,
    MAX_POINTER_BYTES,
    MAX_STATE_BYTES,
    PARTICIPANT_FILE_FLAGS,
    SHA256,
    aware_instant,
    pointer_run_id,
    read_limited,
)
from workshop_backend.worker_processes import workers_running

LABS = ("midweek", "friday", "superbowl")
SKILL = "SKILL.md"
EVALUATOR = "evaluator.py"
WORKSHEET = "worksheet.md"
RECEIPT = "live-receipt.json"
#: The names ``workshop.py submit`` gives its reports, and no hidden or temporary file.
REPORT_NAME = re.compile(r"report-[A-Za-z0-9_.-]{1,64}\.json")
#: The comparison's own limit on a skill (``ComparisonRequest.skill``), in characters.
MAX_SKILL_CHARACTERS = 32_000
#: UTF-8 spends at most four bytes on a character.
MAX_SKILL_BYTES = 4 * MAX_SKILL_CHARACTERS
#: ``MAX_BYTES`` in ``workshop/exercises/report.py``: no report it writes is larger.
MAX_REPORT_BYTES = 24_000
#: ``LIVE_RECEIPT_LIMIT`` in ``agenteats-app/src/lib/workshop/live-receipt.ts``.
MAX_RECEIPT_BYTES = 65_536
#: A participant's evaluator stays far below this; a larger one is refused unread.
MAX_EVALUATOR_BYTES = 1_048_576
COMMAND = ".venv/bin/python scripts/workshop.py"
#: What creates each file, as the 404 names it.
CREATES = {
    "skill": "init {lab}",
    "report": "submit {lab}",
    "receipt": "live {lab} finish",
    "eval-loop": "loop {lab} status",
    "eval-artifacts": "init {lab}",
    "journal": "init {lab}",
    "kit": "loop {lab} export",
    "mechanism": "live {lab} start",
    "signals": "live {lab} start",
    "cases": "inspect {lab}",
    "check-results": "check {lab}",
}
DIRECTORY_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
#: Each lab's last verb that needs part of the worker lifetime, and the seconds it needs:
#: the verb that must start by the deadline the app shows. Midweek's and Friday's ``finish``
#: settle (30 s and 10 s at most), measure a 60-second window and keep a 20-second margin.
#: Sunday's ``checkout`` comes before ``finish`` and needs more: its ticket wait, the time to
#: type ``finish``, one sample and ``finish`` itself. Pinned against the lanes by
#: ``experiments/scenarios/tests/test_live_status_deadlines.py``.
DEADLINES = {"midweek": ("finish", 110), "friday": ("finish", 90), "superbowl": ("checkout", 242)}
REPO = Path(__file__).resolve().parents[2]
#: Where ``scripts/workshop.py`` imports ``lab_lint`` and ``lab_manifest`` from.
LAB_MODULES = REPO / "workshop" / "labs"


class Missing(Exception):
    """The file, or a directory above it, does not exist."""


class ReceiptMissing(Missing):
    """No live receipt yet; ``current_run`` is the run ``live/current.txt`` names, if any."""

    def __init__(self, current_run: str | None) -> None:
        super().__init__()
        self.current_run = current_run


class Refused(Exception):
    """A path component is a link or the wrong type, or the file is unreadable or too large."""


class Linked(Refused):
    """The file has another name, which may lie outside the workspace."""


def _open(name: str | Path, flags: int, at: int | None) -> int:
    try:
        return os.open(name, flags, dir_fd=at)
    except FileNotFoundError:
        raise Missing from None
    except OSError:
        raise Refused from None


@contextmanager
def directory(path: str | Path, *below: str, at: int | None = None) -> Iterator[int]:
    """Open ``path``, then each directory ``below`` it in turn, following no symlink.

    Args:
        path: The first directory, absolute or relative to ``at``.
        below: Directory names under ``path``, outermost first.
        at: The open directory that a relative ``path`` names an entry of.

    Yields:
        The innermost directory's descriptor, closed on exit.

    Raises:
        Missing: A directory does not exist.
        Refused: A component is a symlink or not a directory, or cannot be opened.
    """
    handle = _open(path, DIRECTORY_FLAGS, at)
    try:
        for name in below:
            inner = _open(name, DIRECTORY_FLAGS, handle)
            os.close(handle)
            handle = inner
        yield handle
    finally:
        os.close(handle)


def read_file(folder: int, name: str, limit: int) -> tuple[bytes, float]:
    """Read the regular file ``name`` in ``folder`` of at most ``limit`` bytes, and its mtime.

    Raises:
        Missing: The file does not exist.
        Linked: It is a regular file with another name, a hard link.
        Refused: It is a symlink, not a regular file, unreadable, or longer than ``limit``.
    """
    handle = _open(name, PARTICIPANT_FILE_FLAGS, folder)
    try:
        status = os.fstat(handle)
        if not stat.S_ISREG(status.st_mode):
            raise Refused
        # 0 is no link: the file was replaced after it was opened, and this is the whole earlier
        # version. Every record is written by replacing it, so a poll meets this in normal use.
        if status.st_nlink > 1:
            raise Linked
        data = read_limited(handle, limit)
    except OSError:
        raise Refused from None
    finally:
        os.close(handle)
    if data is None:
        raise Refused
    return data, status.st_mtime


def parsed_json(data: bytes) -> Any:
    """Parse UTF-8 JSON that the response can carry back unchanged.

    Raises:
        ValueError: The bytes are not UTF-8 or not JSON, nest too deeply, or hold ``NaN``,
            ``Infinity`` or a lone surrogate, which a JSON response cannot encode.
    """
    try:
        value = json.loads(data.decode("utf-8"))
        json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8")
    except (UnicodeError, RecursionError) as error:
        raise ValueError("not UTF-8 JSON") from error
    return value


def _parsed_report(data: bytes) -> tuple[datetime, dict[str, Any]] | None:
    """A report and the instant it was exported, or None when it cannot be used."""
    try:
        record = parsed_json(data)
    except ValueError:
        return None
    if not isinstance(record, dict):
        return None
    exported = aware_instant(record.get("exported_at"))
    return (exported, record) if exported is not None else None


def newest_report(folder: int) -> tuple[str, dict[str, Any]] | None:
    """The newest usable report by its own ``exported_at``; a tie goes to the later file name.

    A report that does not parse, is not an object, or lacks a timezone-aware
    ``exported_at`` is skipped, as is one with another name: ``write_json`` links a new report
    into place before it removes the temporary name, so a report being published is skipped
    rather than refused. Hidden and temporary files never match ``REPORT_NAME``.

    Raises:
        Refused: The folder cannot be listed, or a report is a symlink, not a regular file,
            unreadable or larger than ``MAX_REPORT_BYTES``.
    """
    try:
        names = sorted(name for name in os.listdir(folder) if REPORT_NAME.fullmatch(name))
    except OSError:
        raise Refused from None
    best: tuple[datetime, str, dict[str, Any]] | None = None
    for name in names:
        try:
            data, _ = read_file(folder, name, MAX_REPORT_BYTES)
        except (Missing, Linked):
            continue
        parsed = _parsed_report(data)
        if parsed is not None and (best is None or (parsed[0], name) > best[:2]):
            best = (parsed[0], name, parsed[1])
    return (best[1], best[2]) if best else None


def sha256_or_none(folder: int, name: str, limit: int) -> str | None:
    """The SHA-256 of a file in ``folder``, or None when it does not exist."""
    try:
        data, _ = read_file(folder, name, limit)
    except Missing:
        return None
    return hashlib.sha256(data).hexdigest()


def recorded_evaluator(record: dict[str, Any]) -> str | None:
    """The evaluator hash a report records in ``artifacts``, or None when it has none."""
    artifacts = record.get("artifacts")
    value = artifacts.get(EVALUATOR) if isinstance(artifacts, dict) else None
    return value if isinstance(value, str) and SHA256.fullmatch(value) else None


def current_run(folder: int, lab: str) -> str | None:
    """The run ``<lab>/live/current.txt`` names when it is one of ``lab``'s, else None.

    A finished or stopped run's pointer still names it: liveness is not required.

    Raises:
        Refused: ``live`` or the pointer is a symlink or the wrong type, or is unreadable
            or too large.
    """
    try:
        with directory("live", at=folder) as live:
            pointer, _ = read_file(live, "current.txt", MAX_POINTER_BYTES)
    except Missing:
        return None
    return pointer_run_id(pointer, lab)


def module_at(path: Path, qualified: str) -> ModuleType:
    """The workshop module at ``path``, loaded by path under the name ``qualified``.

    Raises:
        ImportError, SyntaxError: The module has no valid spec, or fails to import. Either
            way, ``sys.modules`` keeps no trace of the failed load.
    """
    spec = importlib.util.spec_from_file_location(qualified, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"{path.relative_to(REPO)} cannot be loaded")
    module = importlib.util.module_from_spec(spec)
    # A dataclass looks its own module up while the class is built.
    sys.modules[qualified] = module
    try:
        spec.loader.exec_module(module)
    except Exception:
        sys.modules.pop(qualified, None)
        raise
    return module


@functools.cache
def lab_module(name: str) -> ModuleType:
    """``workshop/labs/<name>.py``, the very module the CLI's ``lint`` command imports.

    ``functools.cache`` does not cache a failed load, so a later call, after a fix is
    deployed, imports fresh.
    """
    return module_at(LAB_MODULES / f"{name}.py", f"workshop_labs_{name}")


#: Manifests read so far. A failed read is not kept, so one transient error cannot turn lint
#: off for the rest of the process.
MANIFESTS: dict[str, dict[str, Any]] = {}

#: ``.max(100)`` on ``lint.problems`` in ``agenteats-app/src/lib/workshop/workspace-files.ts``:
#: a longer list fails that schema, and the app falls back to no lint at all. Cap here instead,
#: so a skill with many findings still gets a verdict.
MAX_LINT_PROBLEMS = 100


def lab_manifest(lab: str) -> dict[str, Any] | None:
    """The lab's validated manifest, or None when it cannot be read."""
    if lab not in MANIFESTS:
        try:
            MANIFESTS[lab] = lab_module("lab_manifest").load_manifest(REPO, lab)
        except Exception:
            return None
    return MANIFESTS[lab]


def starting_skill(manifest: dict[str, Any]) -> bytes | None:
    """The lab's starting SKILL.md, or None when it cannot be read: lint then skips the
    unchanged-starter rule and still reports every finding."""
    try:
        return (REPO / str(manifest["scaffold"]["path"])).read_bytes()
    except (OSError, KeyError, TypeError):
        return None


def skill_lint(data: bytes, lab: str) -> dict[str, Any] | None:
    """What ``workshop.py lint <lab>`` says of these bytes: whether it passes, which means no
    error, and every finding in line order, capped at ``MAX_LINT_PROBLEMS``. None when the
    lab's manifest cannot be read, or its lint module cannot be imported or run."""
    manifest = lab_manifest(lab)
    if manifest is None:
        return None
    try:
        lint = lab_module("lab_lint")
        findings = lint.lint_skill(data, manifest, starting_skill(manifest))
        passed = not lint.has_errors(findings)
    except Exception:
        return None
    return {
        "passed": passed,
        "problems": [
            {"level": finding.level, "line": finding.line, "message": finding.message}
            for finding in findings[:MAX_LINT_PROBLEMS]
        ],
    }


def skill_body(root: Path, lab: str) -> dict[str, Any]:
    """``SKILL.md`` with its SHA-256, saved time, text and lint."""
    with directory(root, LANE_LAB_FOLDER[lab]) as folder:
        data, modified = read_file(folder, SKILL, MAX_SKILL_BYTES)
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise Refused from None
    if len(text) > MAX_SKILL_CHARACTERS:
        raise Refused
    return {
        "lab": lab,
        "file": SKILL,
        "sha256": hashlib.sha256(data).hexdigest(),
        "modified_at": datetime.fromtimestamp(modified, UTC).isoformat(),
        "text": text,
        "lint": skill_lint(data, lab),
    }


def report_body(root: Path, lab: str) -> dict[str, Any]:
    """The newest usable report, the evaluator it tested and the evaluator now."""
    with directory(root, LANE_LAB_FOLDER[lab]) as folder:
        newest = newest_report(folder)
        if newest is None:
            raise Missing
        current = sha256_or_none(folder, EVALUATOR, MAX_EVALUATOR_BYTES)
    name, record = newest
    recorded = recorded_evaluator(record)
    return {
        "lab": lab,
        "file": name,
        "exported_at": record["exported_at"],
        "report": record,
        "report_evaluator_sha256": recorded,
        "current_evaluator_sha256": current,
        "matches_current_evaluator": recorded is not None and recorded == current,
    }


def receipt_body(root: Path, lab: str) -> dict[str, Any]:
    """The live receipt, labelled with its run and the lab's current run.

    Raises:
        ReceiptMissing: No receipt yet, with the current run for the missing answer.
    """
    with directory(root, LANE_LAB_FOLDER[lab]) as folder:
        try:
            data, _ = read_file(folder, RECEIPT, MAX_RECEIPT_BYTES)
        except Missing:
            raise ReceiptMissing(current_run(folder, lab)) from None
        current = current_run(folder, lab)
    try:
        receipt = parsed_json(data)
    except ValueError:
        raise Refused from None
    run = receipt.get("run_id") if isinstance(receipt, dict) else None
    labelled = run if isinstance(run, str) and LANE_RUN_ID.fullmatch(run) else None
    return {
        "lab": lab,
        "current_run_id": current,
        "receipt_run_id": labelled,
        "matches_current_run": labelled is not None and labelled == current,
        "receipt": receipt,
    }


def run_state(folder: int, run: str) -> dict[str, Any] | None:
    """``live/<run>/state.json`` as an object, or None when it is absent or not one.

    Raises:
        Refused: A component is a link or the wrong type, or the file is too large.
    """
    try:
        with directory("live", run, at=folder) as run_folder:
            data, _ = read_file(run_folder, "state.json", MAX_STATE_BYTES)
    except Missing:
        return None
    try:
        state = parsed_json(data)
    except ValueError:
        return None
    return state if isinstance(state, dict) else None


def saved_receipt(folder: int) -> dict[str, Any] | None:
    """The live receipt as an object, or None when there is none or it does not parse.

    Raises:
        Refused: The receipt is a link, the wrong type, unreadable or too large.
    """
    try:
        data, _ = read_file(folder, RECEIPT, MAX_RECEIPT_BYTES)
    except Missing:
        return None
    try:
        receipt = parsed_json(data)
    except ValueError:
        return None
    return receipt if isinstance(receipt, dict) else None


def incident_established(state: dict[str, Any]) -> bool:
    """Whether ``inject`` established the incident: Midweek and Friday set
    ``incident_established``; Sunday sets ``incident.established``."""
    incident = state.get("incident")
    nested = isinstance(incident, dict) and incident.get("established") is True
    return state.get("incident_established") is True or nested


#: A Start incident record's ID: a stage, a condition or an observation's name.
START_ID = re.compile(r"[a-z][a-z0-9_]{0,31}")
#: At most this many stages, conditions per stage and observations per stage or condition.
START_MOST = 8
#: The longest text an observation may hold, such as an owner's state.
START_TEXT = 40
START_OUTCOMES = (None, "established", "not_established")


def _start_items(value: object) -> list[Any]:
    if not isinstance(value, list) or len(value) > START_MOST:
        raise ValueError
    return value


def _start_id(value: object) -> str:
    if not isinstance(value, str) or START_ID.fullmatch(value) is None:
        raise ValueError
    return value


def _start_instant(value: object, *, optional: bool = False) -> str | None:
    if value is None and optional:
        return None
    if aware_instant(value) is None:
        raise ValueError
    return str(value)


def _start_scalar(value: object) -> bool | int | float | str | None:
    if value is None or isinstance(value, bool | int):
        return value
    if isinstance(value, float) and math.isfinite(value):
        return value
    if isinstance(value, str) and len(value) <= START_TEXT:
        return value
    raise ValueError


def _start_observed(value: object) -> dict[str, Any]:
    if not isinstance(value, dict) or len(value) > START_MOST:
        raise ValueError
    return {_start_id(key): _start_scalar(item) for key, item in value.items()}


def _start_stage(value: object) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError
    limit = value.get("limit_seconds")
    if limit is not None and (isinstance(limit, bool) or not isinstance(limit, int) or limit < 1):
        raise ValueError
    conditions = []
    for item in _start_items(value.get("conditions", [])):
        if not isinstance(item, dict) or item.get("met") not in (True, False, None):
            raise ValueError
        conditions.append(
            {
                "id": _start_id(item["id"]),
                "met": item["met"],
                "observed": _start_observed(item["observed"]),
            }
        )
    return {
        "id": _start_id(value.get("id")),
        "started_at": _start_instant(value.get("started_at")),
        "finished_at": _start_instant(value.get("finished_at"), optional=True),
        "limit_seconds": limit,
        "observed": _start_observed(value.get("observed", {})),
        "conditions": conditions,
    }


#: The blocker each ``track`` ``friday_runtime`` records at ``inject`` names: ``inject`` starts the
#: settlement payout job by default and the ETA recompute with ``--blocker eta``.
FRIDAY_TRACK_BLOCKER = {"protected": "settlement", "eta": "eta"}


def started_blocker(lab: str, state: dict[str, Any]) -> str | None:
    """The blocker Friday's ``inject`` started this run with, once it established the incident.

    ``inject`` writes the run's ``track`` into ``state.json`` before it watches for the incident,
    so a refused or inconclusive inject (no established incident) names no blocker, as the
    journal's finished ``inject --blocker eta`` record never existed for it. Other labs have no
    blocker choice.
    """
    if lab != "friday" or not incident_established(state):
        return None
    track = state.get("track")
    return FRIDAY_TRACK_BLOCKER.get(track) if isinstance(track, str) else None


def start_progress(state: dict[str, Any]) -> dict[str, Any] | None:
    """The run's Start incident record (``workshop/live/start_progress.py``) as ``inject`` wrote
    it, or None when there is none or any part of it lacks the record's shape: the app then
    shows only the elapsed wait, never a guessed stage.
    """
    record = state.get("start_progress")
    if not isinstance(record, dict):
        return None
    try:
        if record.get("outcome") not in START_OUTCOMES:
            raise ValueError
        return {
            "stages": [_start_stage(item) for item in _start_items(record.get("stages"))],
            "observed_at": _start_instant(record.get("observed_at"), optional=True),
            "outcome": record.get("outcome"),
        }
    except (KeyError, TypeError, ValueError):
        return None


#: How long a Finish may hold its ``finishing_at`` mark: ``finish`` measures, drains and judges
#: within a few minutes, so an older mark is a Finish that was killed, and the run is stopped.
FINISHING_SECONDS = 600


def finishing(state: dict[str, Any], now: datetime) -> bool:
    """Whether ``finish`` has stopped the run's workers and is still writing its receipt."""
    marked = aware_instant(state.get("finishing_at"))
    age = now - marked if marked is not None else None
    return age is not None and timedelta(0) <= age < timedelta(seconds=FINISHING_SECONDS)


def live_status(
    lab: str,
    run: str | None,
    state: dict[str, Any] | None,
    receipt: dict[str, Any] | None,
    now: datetime,
) -> dict[str, Any]:
    """The lab's current run as its own files record it, with its deadlines.

    ``state`` is one of ``none`` (no run), ``unknown`` (its ``state.json`` cannot be read),
    ``finished`` (the receipt is this run's), ``stopped`` (it owns no workers), ``expired``
    (its worker lifetime has passed), ``incident`` (``inject`` established the incident) or
    ``started``. These are the run's recorded worker state, not a database health check.
    ``blocker`` is Friday's ``settlement`` or ``eta`` once ``inject`` established the incident, from
    the run's own ``state.json``, else None.
    ``deadline_at`` is the latest time ``deadline_verb`` can start and still fit the lifetime.
    A receipt is written only after every worker has stopped, so ``finished`` never hides a
    run that ``lane_run_id`` would still record. A run whose Finish has stopped its workers and
    not yet written the receipt (``finishing_at``, at most ``FINISHING_SECONDS`` old) keeps its
    ``incident`` state: it is still being finished, not stopped, and no new run may start.
    """
    verb, need = DEADLINES[lab]
    body: dict[str, Any] = {
        "lab": lab,
        "run_id": run,
        "state": "none",
        "started_at": None,
        "expires_at": None,
        "deadline_verb": verb,
        "deadline_at": None,
        "incident_established": False,
        "recovered": None,
        "observed_at": now.isoformat(),
        "start": None,
        "blocker": None,
    }
    if run is None:
        return body
    started = None
    if state is not None and state.get("run_id") == run:
        started = aware_instant(state.get("started_at"))
    if started is not None and state is not None:
        expires = started + timedelta(seconds=LANE_WORKER_LIFETIME_SECONDS)
        body["started_at"] = started.isoformat()
        body["expires_at"] = expires.isoformat()
        body["deadline_at"] = (expires - timedelta(seconds=need)).isoformat()
        body["incident_established"] = incident_established(state)
        body["start"] = start_progress(state)
        body["blocker"] = started_blocker(lab, state)
    if receipt is not None and receipt.get("run_id") == run:
        return {**body, "state": "finished", "recovered": receipt.get("recovered") is True}
    if started is None or state is None:
        return {**body, "state": "unknown"}
    pids = state.get("pids")
    if not isinstance(pids, dict) or not pids or not workers_running(run, pids):
        if finishing(state, now):
            return {**body, "state": "incident" if body["incident_established"] else "started"}
        return {**body, "state": "stopped"}
    if now >= started + timedelta(seconds=LANE_WORKER_LIFETIME_SECONDS):
        return {**body, "state": "expired"}
    return {**body, "state": "incident" if body["incident_established"] else "started"}


def live_body(root: Path, lab: str) -> dict[str, Any]:
    """The ``live`` route's answer: ``live_status`` of the lab's current run.

    A lab with no folder yet has no run. Nothing but the participant's files is read.

    Raises:
        Refused: The pointer, the run folder, its state or the receipt cannot be read safely.
    """
    try:
        with directory(root, LANE_LAB_FOLDER[lab]) as folder:
            run = current_run(folder, lab)
            state = run_state(folder, run) if run is not None else None
            receipt = saved_receipt(folder) if run is not None else None
    except Missing:
        run, state, receipt = None, None, None
    return live_status(lab, run, state, receipt, datetime.now(UTC))


def isolated_deployment() -> bool:
    """Whether this host serves exactly one participant, read as the app relay reads it."""
    value = os.environ.get("WORKSHOP_ISOLATED_PARTICIPANT_DEPLOYMENT", "").strip()
    return re.fullmatch(r"1|true|yes", value, re.IGNORECASE) is not None


async def verified_participant(request: Request) -> None:
    """Admit only the app relay's verified Cognito participant; nothing is read otherwise.

    The workspace belongs to the host's one participant, so the loaders are off unless
    ``WORKSHOP_ISOLATED_PARTICIPANT_DEPLOYMENT`` says the host serves exactly one.

    Raises:
        HTTPException: 403 without the API key relay, outside an isolated participant
            deployment, or for any identity but ``auth:cognito:<sub>``, including an isolated
            deployment's anonymous ``local:`` identity; 401 or 403 from
            ``LiveComparisons.verified_subject`` for the access token.
    """
    if not request.app.state.settings.api_key:
        raise HTTPException(403, "Workspace files require the authenticated app relay")
    if not isolated_deployment():
        raise HTTPException(403, "Workspace files are off outside a single-participant deployment")
    client_id = request.headers.get("x-workshop-client-id", "")
    if not client_id.startswith("auth:cognito:"):
        raise HTTPException(403, "Workspace files require a verified sign-in")
    await request.app.state.live_comparisons.verified_subject(
        client_id, request.headers.get("x-workshop-agent-token", "")
    )


router = APIRouter(
    prefix="/agenteats/workspace",
    dependencies=[Depends(require_api_key), Depends(verified_participant)],
)


class LintDraft(BaseModel):
    """A draft ``SKILL.md`` to lint: only its text, never a path."""

    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=MAX_SKILL_CHARACTERS)


async def answer(
    request: Request, lab: str, kind: str, body: Callable[[Path, str], dict[str, Any]]
) -> JSONResponse:
    """Run one loader off the event loop and turn its outcome into the contract's answer."""
    if lab not in LABS:
        raise HTTPException(404, "Not found")
    root = request.app.state.live_comparisons.participant
    try:
        return JSONResponse(await asyncio.to_thread(body, root, lab))
    except Missing as missing:
        command = f"{COMMAND} {CREATES[kind].format(lab=shown_lab(lab))}"
        payload: dict[str, Any] = {"error": "missing", "command": command}
        if kind == "receipt":
            payload["current_run_id"] = getattr(missing, "current_run", None)
        return JSONResponse(payload, status_code=404)
    except Refused:
        return JSONResponse({"error": "refused"}, status_code=404)


@router.get("/{lab}/skill")
async def read_skill(lab: str, request: Request) -> JSONResponse:
    return await answer(request, lab, "skill", skill_body)


@router.get("/{lab}/report")
async def read_report(lab: str, request: Request) -> JSONResponse:
    return await answer(request, lab, "report", report_body)


@router.get("/{lab}/receipt")
async def read_receipt(lab: str, request: Request) -> JSONResponse:
    return await answer(request, lab, "receipt", receipt_body)


@router.get("/{lab}/live")
async def read_live(lab: str, request: Request) -> JSONResponse:
    return await answer(request, lab, "live", live_body)


def capture_is_current(capture: Any, run: str | None) -> bool:
    """Whether a live capture belongs to ``run``; no capture, run or recorded run counts as yes."""
    if not isinstance(capture, dict) or capture.get("capture_status") != "CAPTURED" or not run:
        return True
    source = capture.get("source_run_id")
    return source is None or source == run


def eval_loop_body(root: Path, lab: str) -> dict[str, Any]:
    """Read an authored learning record, never an execution or recovery receipt."""
    with directory(root, LANE_LAB_FOLDER[lab]) as folder:
        data, _ = read_file(folder, "eval-loop.json", 2_097_152)
        try:
            value = parsed_json(data)
            if not isinstance(value, dict):
                raise ValueError
            version = value.get("schema_version")
            if version not in ("midweek-eval-v1", VERSION):
                raise ValueError
            if (version == "midweek-eval-v1" and lab != "midweek") or (
                version == VERSION and value.get("scenario") != lab
            ):
                raise ValueError
            records = value["records"]
            frozen = records.get("freeze", {}).get("versions", {}).get("artifacts", {})
            if frozen and set(frozen) != set(RUBRIC_FILES if version == VERSION else FILES):
                raise ValueError
            checked = (
                records.get("calibrate", {}).get("artifacts", {}) if version == VERSION else {}
            )
            if checked and set(checked) != set(GRADER_FILES):
                raise ValueError
            rubric_changed = any(
                sha256_or_none(folder, name, MAX_EVALUATOR_BYTES) != digest
                for name, digest in frozen.items()
            )
            # A record written before ``freeze_stale`` existed reads its freeze as ``stale`` said.
            written = value.get("freeze_stale")
            value["freeze_stale"] = (
                bool(value.get("stale")) if written is None else bool(written)
            ) or rubric_changed
            value["stale"] = bool(value.get("stale")) or rubric_changed
            # The view is written by the last `loop` command, so a run started since is not in
            # it: a live capture of an earlier run is not the current run's, whoever froze it.
            value["capture_current"] = capture_is_current(
                records.get("capture"), current_run(folder, lab)
            )
            if not value["capture_current"] and records.get("freeze"):
                value["freeze_stale"] = value["stale"] = True
            value["grader_stale"] = bool(value.get("grader_stale")) or any(
                sha256_or_none(folder, name, MAX_EVALUATOR_BYTES) != digest
                for name, digest in checked.items()
            )
            comparison = records.get("compare")
            if comparison:
                value["stale"] |= (
                    sha256_or_none(folder, "SKILL.md", MAX_SKILL_BYTES)
                    != comparison["participant_skill_sha256"]
                    or sha256_or_none(folder, "response-grades.json", MAX_REPORT_BYTES)
                    != comparison["assessment_sha256"]
                )
            return value
        except (ValueError, KeyError, TypeError, AttributeError):
            raise Refused from None


@router.get("/{lab}/eval-loop")
async def read_eval_loop(lab: str, request: Request) -> JSONResponse:
    return await answer(request, lab, "eval-loop", eval_loop_body)


EVAL_ARTIFACTS = (
    "expected-behavior.json",
    "rubric.json",
    "grader.py",
    "calibration-labels.json",
    "response-grades.json",
    "SKILL.md",
    EVALUATOR,
    WORKSHEET,
)
MAX_ARTIFACT_BYTES = 32_000
#: The marked block of ``evaluator.py`` that the participant writes: ``scripts/workshop.py``'s
#: ``START`` and ``END``, which ``solution`` replaces. A save may change only what lies between.
BLOCK_START = "        # WORKSHOP START"
BLOCK_END = "        # WORKSHOP END"


class ArtifactUpload(BaseModel):
    """Only participant-authored lab files; never a run record or a path."""

    model_config = ConfigDict(extra="forbid")
    file: Literal[
        "expected-behavior.json",
        "rubric.json",
        "grader.py",
        "calibration-labels.json",
        "response-grades.json",
        "SKILL.md",
        "evaluator.py",
        "worksheet.md",
    ]
    text: str = Field(min_length=1, max_length=MAX_ARTIFACT_BYTES)
    expected_sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")


class ArtifactBusy(Exception):
    """A command holds the lab's lock, so nothing was written; the same save may be retried."""


class ArtifactChanged(Exception):
    """The file is not the version the save was based on; nothing was written."""


def marked_block(text: str) -> tuple[str, str] | None:
    """The text before and after ``evaluator.py``'s marked block, or None unless the file holds
    exactly one ``WORKSHOP START`` line followed by exactly one ``WORKSHOP END`` line.

    The first part runs up to and including the start marker, the second from the end marker
    on, so equal parts around different blocks mean only the block changed.
    """
    if text.count(BLOCK_START) != 1 or text.count(BLOCK_END) != 1:
        return None
    before, rest = text.split(BLOCK_START, 1)
    if BLOCK_END not in rest:
        return None
    return before + BLOCK_START, BLOCK_END + rest.split(BLOCK_END, 1)[1]


def block_edit_allowed(current: bytes | None, saved: bytes) -> bool:
    """Whether ``saved`` differs from ``current`` only between the two markers.

    A new ``evaluator.py`` is never created by a save (``init`` writes it), and a file whose
    markers are gone cannot be saved over from here: both are refused.
    """
    if current is None:
        return False
    try:
        old, new = marked_block(current.decode("utf-8")), marked_block(saved.decode("utf-8"))
    except UnicodeError:
        return False
    return old is not None and old == new


def eval_artifacts_body(root: Path, lab: str) -> dict[str, Any]:
    files = {}
    with directory(root, LANE_LAB_FOLDER[lab]) as folder:
        for name in EVAL_ARTIFACTS:
            try:
                data, _ = read_file(folder, name, MAX_ARTIFACT_BYTES)
                files[name] = {
                    "text": data.decode("utf-8"),
                    "sha256": hashlib.sha256(data).hexdigest(),
                }
            except Missing:
                continue
            except (Refused, UnicodeError):
                # An evaluator or worksheet that is too large, linked or not text is only left
                # out, so it never hides the other files.
                if name not in (EVALUATOR, WORKSHEET):
                    raise Refused from None
    return {"files": files}


def save_eval_artifact(root: Path, upload: ArtifactUpload, lab: str = "midweek") -> dict[str, Any]:
    """Save only bytes, never execute Python. Confine paths, lock and preserve the prior file."""
    try:
        data = upload.text.encode("utf-8")
        if len(data) > MAX_ARTIFACT_BYTES:
            raise ValueError
        if upload.file.endswith(".json") and not isinstance(parsed_json(data), dict):
            raise ValueError
    except (UnicodeError, ValueError):
        raise Refused from None
    if lab not in LABS:
        raise Refused
    with directory(root, LANE_LAB_FOLDER[lab]) as folder:
        try:
            os.mkdir("live", mode=0o700, dir_fd=folder)
        except FileExistsError:
            pass
        with directory("live", at=folder) as live_folder:
            lock = _open(
                ".authored.lock",
                os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK,
                live_folder,
            )
            try:
                lock_stat = os.fstat(lock)
                if not stat.S_ISREG(lock_stat.st_mode) or lock_stat.st_nlink != 1:
                    raise Refused
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    raise ArtifactBusy from None
                try:
                    before, _ = read_file(folder, upload.file, MAX_ARTIFACT_BYTES)
                    current = hashlib.sha256(before).hexdigest()
                except Missing:
                    before, current = None, None
                digest = hashlib.sha256(data).hexdigest()
                if current == digest:
                    return {"file": upload.file, "sha256": digest, "saved": True, "unchanged": True}
                if current != upload.expected_sha256:
                    raise ArtifactChanged
                if upload.file == EVALUATOR and not block_edit_allowed(before, data):
                    raise Refused
                backup = f"{upload.file}.before-upload-{uuid4().hex}"
                temporary = f".eval-upload-{uuid4().hex}"
                if before is not None:
                    descriptor = os.open(
                        backup, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=folder
                    )
                    with os.fdopen(descriptor, "wb") as handle:
                        handle.write(before)
                        handle.flush()
                        os.fsync(handle.fileno())
                descriptor = os.open(
                    temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=folder
                )
                try:
                    with os.fdopen(descriptor, "wb") as handle:
                        handle.write(data)
                        handle.flush()
                        os.fsync(handle.fileno())
                    os.replace(temporary, upload.file, src_dir_fd=folder, dst_dir_fd=folder)
                finally:
                    try:
                        os.unlink(temporary, dir_fd=folder)
                    except FileNotFoundError:
                        pass
                return {
                    "file": upload.file,
                    "sha256": digest,
                    "saved": True,
                    "backup": backup if before is not None else None,
                }
            finally:
                os.close(lock)


@router.get("/{lab}/eval-artifacts")
async def read_eval_artifacts(lab: str, request: Request) -> JSONResponse:
    return await answer(request, lab, "eval-artifacts", eval_artifacts_body)


@router.post("/{lab}/eval-artifacts")
async def upload_eval_artifact(lab: str, upload: ArtifactUpload, request: Request) -> JSONResponse:
    try:
        value = await asyncio.to_thread(
            save_eval_artifact, request.app.state.live_comparisons.participant, upload, lab
        )
        return JSONResponse(value)
    except ArtifactBusy:
        return JSONResponse({"error": "busy"}, status_code=409)
    except ArtifactChanged:
        return JSONResponse({"error": "changed"}, status_code=409)
    except (Refused, OSError):
        return JSONResponse({"error": "refused"}, status_code=400)
    except Missing:
        return JSONResponse(
            {"error": "missing", "command": f"{COMMAND} init {shown_lab(lab)}"}, status_code=404
        )


@router.post("/{lab}/lint")
async def lint_draft(lab: str, draft: LintDraft, request: Request) -> JSONResponse:
    """What ``workshop.py lint <lab>`` would say of this text, without saving it.

    The answer is the loader's own lint shape plus the draft's SHA-256, so the app can match
    it to the text it sent. Nothing is read from or written to the participant's folder: no
    lock is taken and no file is touched, so it runs beside any command. It is guidance for
    the editor; ``lint`` on the saved file still decides.
    """
    if lab not in LABS:
        raise HTTPException(404, "Not found")
    data = draft.text.encode("utf-8")
    result = await asyncio.to_thread(skill_lint, data, lab)
    if result is None:
        return JSONResponse({"error": "unavailable"}, status_code=503)
    return JSONResponse({"lab": lab, "sha256": hashlib.sha256(data).hexdigest(), "lint": result})
