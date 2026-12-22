"""Participant-owned, live AgentCore comparisons with retained per-attempt evidence."""

from __future__ import annotations

import asyncio
import fcntl
import functools
import hashlib
import json
import logging
import os
import re
import secrets
import socket
import stat
import time
from collections.abc import Awaitable, Callable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal, TypeGuard
from urllib.parse import quote
from uuid import UUID, uuid4

import httpx
import jwt
from botocore.exceptions import ClientError
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, model_validator

from workshop_backend import judging
from workshop_backend.agentcore_auth import access_subject
from workshop_backend.auth import request_subject, require_api_key
from workshop_backend.judging import utf16_units
from workshop_backend.request_limit import PartitionedRequestLimiter, RequestLimited
from workshop_backend.worker_processes import workers_running

#: The host's own record of why a run or review failed, with the IDs that find its trace. It
#: reaches the backend's journal (``journalctl -u eval-skills-backend``), never a report: a
#: report keeps only the error type and the fixed refusals.
LOG = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parents[2]
PACK = ROOT / "workshop/skill-study"
RUNTIME_ARN = re.compile(
    r"arn:aws:bedrock-agentcore:([a-z0-9-]+):([0-9]{12}):runtime/([A-Za-z0-9_-]+)"
)
CASES = {
    "midweek": "midweek-pinning",
    "friday": "friday-protected",
    "superbowl": "superbowl-compound",
}
#: Cases graded by a rubric other than their scenario's. Sunday's compound case adds the
#: session table's vacuum horizon to delivery, which the locked delivery rubric cannot grade.
CASE_RUBRICS = {
    "friday-protected": "friday-live-rubric.json",
    "midweek-pinning": "midweek-live-rubric.json",
    "superbowl-compound": "superbowl-compound-rubric.json",
}
SOURCE_REVISION = "69bbd15e6ba8cc4caa224063de00beac4d221236"
TRACE_ID = re.compile(r"[0-9a-f]{32}")
SHA256 = re.compile(r"[0-9a-f]{64}")
REVISION = re.compile(r"[0-9a-f]{40}")
UNKNOWN = "UNKNOWN"
#: The retained comparisons one lab's list returns, newest first.
LIST_LIMIT = 10
#: The app imports an answer of at most this many UTF-16 code units (skill-comparison.ts);
#: one longer answer would make the whole report unimportable, so it is not retained.
MAX_ANSWER_UNITS = 100_000
PAIR_CONCURRENCY = "WORKSHOP_COMPARISON_PAIR_CONCURRENCY"
JUDGE_CONCURRENCY = "WORKSHOP_COMPARISON_JUDGE_CONCURRENCY"
#: The run ID the participant's live lane writes to ``<lab>/live/current.txt`` (lane.RUN_ID).
LANE_RUN_ID = re.compile(r"(midweek|friday|superbowl)-\d{8}T\d{6}Z-[0-9a-f]{8}")
#: The lane writes one run ID and a newline, under 40 bytes; a longer pointer is refused.
MAX_POINTER_BYTES = 64
#: A run's ``state.json`` stays far below this; a larger one is refused unread.
MAX_STATE_BYTES = 1_048_576
#: ``lane.WORKER_LIFETIME_SECONDS``: a run's workers stop this long after its start. The lane
#: needs ``workshop/live`` on the import path, so the backend keeps a copy a test pins.
LANE_WORKER_LIFETIME_SECONDS = 14_400
#: ``lane.LAB_FOLDER``, each lab's folder in the participant workspace, copied for the same
#: reason; ``test_lab_folders.py`` pins both to ``labs/*/lab.json``.
LANE_LAB_FOLDER = {
    "midweek": "01-midweek-munch",
    "friday": "02-friday-frenzy",
    "superbowl": "03-super-bowl-sunday",
}
#: An access token is reused while it stays valid at least this long. The Runtime checks it
#: when an arm is invoked, so this covers the request reaching the Runtime, not the arm.
TOKEN_MARGIN_SECONDS = 300
#: Token counts that ``usage_summary`` totals for the agent and for the judges.
USAGE_KEYS = ("inputTokens", "outputTokens", "cacheReadInputTokens", "cacheWriteInputTokens")
#: The largest count JavaScript holds exactly; the app's parser refuses an infinite number.
MAX_COUNT = 2**53 - 1
#: How long the backend waits for the Runtime to stop an abandoned session.
STOP_TIMEOUT_SECONDS = 10
#: The event VPC's NAT gateway drops a connection idle for 350 seconds, and an invocation sends
#: no bytes until the agent answers, which on Sunday can take six minutes. TCP keepalive probes
#: every 30 seconds after 60 idle ones keep the NAT's flow open, as the NAT gateway
#: troubleshooting guide advises; without them the answer is lost and the backend waits out
#: its 720-second read timeout.
KEEPALIVE_IDLE_SECONDS = 60
KEEPALIVE_INTERVAL_SECONDS = 30
KEEPALIVE_PROBES = 5


def keepalive_options() -> list[tuple[int, int, int]]:
    """The socket options that keep a long, silent Runtime invocation alive through the NAT."""
    options = [(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)]
    # Linux names the idle time TCP_KEEPIDLE and macOS TCP_KEEPALIVE.
    idle = getattr(socket, "TCP_KEEPIDLE", None) or getattr(socket, "TCP_KEEPALIVE", None)
    if idle is not None:
        options.append((socket.IPPROTO_TCP, idle, KEEPALIVE_IDLE_SECONDS))
    if hasattr(socket, "TCP_KEEPINTVL"):
        options.append((socket.IPPROTO_TCP, socket.TCP_KEEPINTVL, KEEPALIVE_INTERVAL_SECONDS))
    if hasattr(socket, "TCP_KEEPCNT"):
        options.append((socket.IPPROTO_TCP, socket.TCP_KEEPCNT, KEEPALIVE_PROBES))
    return options


ARMS = ("baseline", "skill")
ARM_WORDS = {"baseline": "without", "skill": "with"}
#: A fast-track run's one arm: the agent investigates once, with the skill, and no reviewer
#: grades it, so the participant who has done Midweek can watch it and finish the lab sooner.
FAST_TRACK_ARMS = ("skill",)
FAST_TRACK_ANSWERED = "The agent answered. A fast-track run is not graded."


def now() -> str:
    return datetime.now(UTC).isoformat()


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def canonical_json(value: object) -> str:
    """Return the value as canonical JSON, the form ``comparison-provenance.ts`` also writes.

    Keys are sorted, no whitespace is written, and a number is its integer when whole and
    otherwise fixed to six decimals with trailing zeros trimmed, so ``12.0`` and ``12`` agree
    and neither language's float formatting can differ.
    """
    if isinstance(value, dict):
        members = (
            f"{json.dumps(key, ensure_ascii=False)}:{canonical_json(value[key])}"
            for key in sorted(value)
        )
        return "{" + ",".join(members) + "}"
    if isinstance(value, list):
        return "[" + ",".join(canonical_json(item) for item in value) + "]"
    if isinstance(value, float):
        if value.is_integer():
            return str(int(value))
        return format(value, ".6f").rstrip("0").rstrip(".")
    return json.dumps(value, ensure_ascii=False)


def report_digest(report: dict) -> str:
    """The SHA-256 of a report's canonical JSON, computed from its content alone."""
    return digest(canonical_json(report))


def rubric_text(scenario: str) -> str:
    """Return the rubric that grades the scenario's live case: its own, or its scenario's."""
    case = CASES[scenario]
    return (PACK / CASE_RUBRICS.get(case, f"{scenario}-rubric.json")).read_text()


def trace_id(value: object) -> str | None:
    """Return the Runtime's OpenTelemetry trace ID, or None when it is absent or malformed.

    Args:
        value: The ``trace_id`` field of a Runtime response.

    Returns:
        The 32-lowercase-hex trace ID; None for anything else, including the all-zero
        invalid ID, so a report never links to a trace that cannot exist.
    """
    if isinstance(value, str) and TRACE_ID.fullmatch(value) and value.strip("0"):
        return value
    return None


class StaleRuntime(ValueError):
    """The Runtime answered from a source revision other than the backend's."""


def known_revision(value: object) -> str:
    """Return a 40-lowercase-hex source revision, or ``UNKNOWN`` for anything else."""
    return value if isinstance(value, str) and REVISION.fullmatch(value) else UNKNOWN


def backend_revision() -> str:
    """The source revision this backend runs, from ``WORKSHOP_SOURCE_REVISION``."""
    return known_revision(os.environ.get("WORKSHOP_SOURCE_REVISION", ""))


def revision_check(result: dict, backend: str) -> dict:
    """Compare the Runtime's reported source revision with the backend's.

    Returns:
        Both revisions and ``MATCH``, ``MISMATCH``, or ``UNKNOWN`` when either side is
        unknown (local development, or a Runtime deployed without its revision).
    """
    runtime = known_revision(result.get("source_revision"))
    if UNKNOWN in (runtime, backend):
        status = UNKNOWN
    else:
        status = "MATCH" if runtime == backend else "MISMATCH"
    return {"runtime": runtime, "backend": backend, "status": status}


def revision_summary(rows: list[dict]) -> tuple[str, bool]:
    """The comparison's revision status and whether it is live-verified.

    Live-verified means at least one arm answered and every arm that answered did so from a
    Runtime deployed from the backend's own revision.
    """
    statuses = {row["source_revision"]["status"] for row in rows if "source_revision" in row}
    if "MISMATCH" in statuses:
        return "MISMATCH", False
    if statuses == {"MATCH"}:
        return "MATCH", True
    return UNKNOWN, False


NO_LIVE_EVIDENCE = (
    "Every database and metric call the agent made failed or was refused, so its answer rests "
    "on no live evidence and was not counted. Its calls and their errors are listed with the run."
)
ANSWER_LOST = (
    "The Runtime's answer arrived without its text or with a digest that does not match it, so "
    "it was not counted."
)
INCIDENT_CHANGED = (
    "The live incident changed while the comparison ran (an order was placed, a control ran, or "
    "the run was reset, restarted, recovered or expired), so this run was not counted. Leave the "
    "incident as it is until both runs answer."
)
RUNTIME_TOO_OLD = (
    "The Runtime image is older than the host's workshop files: it does not accept the "
    "run-start field this comparison sends, so nothing was investigated. Update the Runtime "
    "image to the same release as the host, then run the comparison again."
)
PROVENANCE_DIFFERS = "Runtime provenance differs from the configured comparison"
NO_TOOL_LIST = "Runtime did not record the tools it offered the model"
NO_PROMPT_DIGEST = "Runtime did not record its prompt digest"
ANSWER_TOO_LONG = (
    f"Runtime answer is longer than the {MAX_ANSWER_UNITS:,} characters the app imports"
)
#: The backend's own refusals, in fixed words; only these reach a row's ``refusal``.
FIXED_REFUSALS = frozenset(
    {
        NO_LIVE_EVIDENCE,
        ANSWER_LOST,
        INCIDENT_CHANGED,
        RUNTIME_TOO_OLD,
        PROVENANCE_DIFFERS,
        NO_TOOL_LIST,
        NO_PROMPT_DIGEST,
        ANSWER_TOO_LONG,
    }
)


def _provenance_error(result: dict, model: str, cluster: str) -> str | None:
    if (
        result.get("agent") != "agenteats-dba-agent"
        or result.get("agent_source_revision") != SOURCE_REVISION
        or result.get("model_id") != model
        or result.get("cluster_arn") != cluster
    ):
        return PROVENANCE_DIFFERS
    tools, prompt = result.get("tools"), result.get("prompt_sha256")
    if not isinstance(tools, list) or not all(isinstance(name, str) for name in tools):
        return NO_TOOL_LIST
    if not isinstance(prompt, str) or not SHA256.fullmatch(prompt):
        return NO_PROMPT_DIGEST
    return None


def accept_result(
    row: dict, result: dict, *, model: str, cluster: str, revision: str = UNKNOWN
) -> None:
    """Retain one Runtime answer on its row, refusing one that cannot count as evidence.

    The retained invocation record always carries the row's ``session_id``, including when
    the answer is then refused, because the app requires it on every invoked row.

    Args:
        row: The row being attempted, already holding its ``session_id``; updated in place.
        result: The Runtime's response.
        model: The configured model, which the Runtime must report.
        cluster: The configured cluster ARN, which the Runtime must report.
        revision: The backend's source revision, or ``UNKNOWN``; recorded on the row next to
            the Runtime's own.

    Raises:
        StaleRuntime: Both revisions are known and differ: the Runtime was deployed from
            other source, so its prompt and adapter may not be the ones this backend grades.
        ValueError: The provenance, the offered tool list or the prompt digest is missing
            or wrong, the answer is longer than the app imports (``MAX_ANSWER_UNITS``), or a
            completed answer lacks its text, its digest or at least one successful live
            observation. A refused or failed tool call is not evidence.
    """
    reason = _provenance_error(result, model, cluster)
    if reason:
        raise ValueError(reason)
    check = revision_check(result, revision)
    row["source_revision"] = check
    if check["status"] == "MISMATCH":
        raise StaleRuntime(
            f"The Runtime was deployed from source {check['runtime']}, but this backend runs "
            f"{check['backend']}, so the arm was not counted. Redeploy the Runtime from "
            f"{check['backend']}, then run the comparison again."
        )
    answer = result.get("answer")
    if isinstance(answer, str) and utf16_units(answer) > MAX_ANSWER_UNITS:
        raise ValueError(ANSWER_TOO_LONG)
    invocation = {**result["invocation"], "session_id": row["session_id"]}
    for key in ("status", "answer", "answer_sha256", "elapsed_seconds", "usage"):
        row[key] = result[key]
    row["invocation"] = invocation
    row["tools"], row["prompt_sha256"] = result["tools"], result["prompt_sha256"]
    if result.get("error_type"):
        row["error_type"] = str(result["error_type"])[:100]
    observations = row["invocation"].get("observations") or []
    live = [
        item for item in observations if isinstance(item, dict) and item.get("status") == "success"
    ]
    if row["status"] != "COMPLETED":
        return
    if not live:
        raise ValueError(NO_LIVE_EVIDENCE)
    if not row["answer"].strip() or digest(row["answer"]) != row["answer_sha256"]:
        raise ValueError(ANSWER_LOST)


def concurrency_setting(name: str, default: int, highest: int) -> int:
    """Read a whole number from 1 to ``highest`` from the environment, or ``default`` if unset.

    Raises:
        ValueError: The variable is set to anything else, including an empty value, so the
            backend refuses to start rather than guess what the operator meant.
    """
    raw = os.environ.get(name)
    if raw is None:
        return default
    if not re.fullmatch(r"[0-9]{1,2}", raw) or not 1 <= int(raw) <= highest:
        raise ValueError(
            f"{name} must be a whole number from 1 to {highest}, not {raw!r}. "
            f"Set it within that range, or unset it for the default, {default}."
        )
    return int(raw)


def pair_arms(pair: int, first_arm: str) -> tuple[str, str]:
    """The arms of ``pair`` in the order they run: ``first_arm`` leads the odd pairs."""
    other = ARMS[1 - ARMS.index(first_arm)]
    return (first_arm, other) if pair % 2 else (other, first_arm)


#: How a participant-owned file is opened: without following a symlink, without blocking and
#: without taking a terminal, so a link, named pipe or device in its place cannot redirect or
#: stall the backend.
PARTICIPANT_FILE_FLAGS = os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW | os.O_NOCTTY


def read_limited(handle: int, limit: int) -> bytes | None:
    """Read an open regular file of at most ``limit`` bytes; None for any other file.

    Raises:
        OSError: Reading the file failed.
    """
    if not stat.S_ISREG(os.fstat(handle).st_mode):
        return None
    chunks: list[bytes] = []
    size = 0
    while chunk := os.read(handle, limit + 1 - size):
        chunks.append(chunk)
        size += len(chunk)
        if size > limit:
            return None
    return b"".join(chunks)


def read_participant_file(path: Path, limit: int) -> bytes | None:
    """Read a participant-owned regular file of at most ``limit`` bytes, else None.

    The file is opened with ``PARTICIPANT_FILE_FLAGS``. Anything unreadable, not a regular
    file, or longer than ``limit`` gives None.
    """
    try:
        handle = os.open(path, PARTICIPANT_FILE_FLAGS)
    except OSError:
        return None
    try:
        return read_limited(handle, limit)
    except OSError:
        return None
    finally:
        os.close(handle)


def aware_instant(value: object) -> datetime | None:
    """A timezone-aware ISO 8601 time, as the lane's ``now()`` writes it, else None."""
    if not isinstance(value, str):
        return None
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return None
    return moment if moment.tzinfo is not None else None


def run_is_live(data: bytes | None, run: str) -> bool:
    """Whether a run's ``state.json`` names ``run``, still owns workers, and they have not expired.

    Owning workers is a non-empty ``pids`` with a worker that still runs (``worker_processes``):
    after a host restart the record stays and no process does. Workers stop
    ``LANE_WORKER_LIFETIME_SECONDS`` after ``started_at`` whatever ``pids`` says.
    Unreadable, non-UTF-8 or malformed state is not live.
    """
    try:
        state = json.loads(data.decode("utf-8")) if data is not None else None
    except (UnicodeDecodeError, ValueError, RecursionError):
        return False
    if not isinstance(state, dict) or state.get("run_id") != run:
        return False
    pids, started = state.get("pids"), aware_instant(state.get("started_at"))
    if not isinstance(pids, dict) or not pids or started is None:
        return False
    if not workers_running(run, pids):
        return False
    return (datetime.now(UTC) - started).total_seconds() < LANE_WORKER_LIFETIME_SECONDS


#: What a command may write into the lock file to be named (``lane.command_lock``): words of the
#: command line. The file is the participant's, so anything else is not shown.
LOCK_COMMAND = re.compile(r"[A-Za-z0-9][A-Za-z0-9 _.,=:/-]{0,119}")


def command_holding_lock(workspace: Path, lab: str) -> str | None:
    """The command running under the lab's command lock, or None when no command holds it.

    ``lane.command_lock`` is an ``flock`` on ``<folder>/live/.command.lock``, which the
    command's process holds while it runs and the system releases when it ends, however it
    ends. A held lock gives the command line it wrote into the file, or an empty string when it
    wrote none or the file's text is not a command line.

    Returns:
        None when the lock is free or absent, else the command line (possibly empty).
    """
    path = workspace / LANE_LAB_FOLDER[lab] / "live" / ".command.lock"
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            return None
        try:
            fcntl.flock(descriptor, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            text = os.pread(descriptor, 128, 0).decode("utf-8", "replace").strip()
            return text if LOCK_COMMAND.fullmatch(text) else ""
        fcntl.flock(descriptor, fcntl.LOCK_UN)
        return None
    finally:
        os.close(descriptor)


def lane_run_id(workspace: Path, lab: str) -> str | None:
    """The participant's current run for ``lab`` while its workers are live, else None.

    ``<folder>/live/current.txt`` must hold one of this lab's run IDs, and that run's
    ``state.json`` must show it live (``run_is_live``). ``stop`` leaves the pointer in place
    but empties ``pids``, so a stopped or expired run gives None. Both files are the
    participant's, so nothing about them can fail a comparison.

    Args:
        workspace: The participant workspace, ``my-work`` in the repository, holding each
            lab's folder under its ``LANE_LAB_FOLDER`` name.
        lab: ``midweek``, ``friday`` or ``superbowl``.

    Returns:
        The run ID, or None.
    """
    live = _live_run(workspace, lab)
    return live[0] if live else None


def _live_run(workspace: Path, lab: str) -> tuple[str, bytes] | None:
    """The live run's ID and its ``state.json`` bytes, read once, or None when it is not live."""
    run = lane_pointer(workspace, lab)
    if run is None:
        return None
    state = read_participant_file(
        workspace / LANE_LAB_FOLDER[lab] / "live" / run / "state.json", MAX_STATE_BYTES
    )
    return (run, state) if state is not None and run_is_live(state, run) else None


#: A run that has ended bounds the agent only while it is this recent: an older start would
#: reach back further than the tools' own 24-hour default.
LAST_RUN_MAX_AGE = timedelta(hours=24)


def lane_run_window(workspace: Path, lab: str) -> tuple[str | None, str | None, str | None]:
    """The lab's live run and the start that bounds the agent, from one read of its state.

    The run is the one ``<folder>/live/current.txt`` points at, live or not. Its ``state.json``
    must name that same run and hold a readable ``started_at``. Start over moves the whole
    ``live`` folder, pointer included, so an archived run has no pointer; a run that ended more
    than ``LAST_RUN_MAX_AGE`` ago bounds nothing.

    Returns:
        ``(run, since, source)``. ``run`` is the live run's ID (None for an ended run, which is
        not recorded as the run). ``since`` is the run's start in UTC to the second as
        ``YYYY-MM-DDTHH:MM:SSZ``, never later than now, or None. ``source`` is ``"live"``,
        ``"last"`` (an ended run) or None when ``since`` is None.
    """
    pointer = lane_pointer(workspace, lab)
    if pointer is None:
        return None, None, None
    data = read_participant_file(
        workspace / LANE_LAB_FOLDER[lab] / "live" / pointer / "state.json", MAX_STATE_BYTES
    )
    live = data is not None and run_is_live(data, pointer)
    run = pointer if live else None
    try:
        state = json.loads((data or b"").decode("utf-8"))
        started = aware_instant(state.get("started_at"))
        if state.get("run_id") != pointer or started is None:
            return run, None, None
        now_utc = datetime.now(UTC)
        if not live and now_utc - started > LAST_RUN_MAX_AGE:
            return run, None, None
        stamp = min(started, now_utc).astimezone(UTC)
    except (UnicodeDecodeError, ValueError, RecursionError, AttributeError, OverflowError):
        return run, None, None
    return run, stamp.strftime("%Y-%m-%dT%H:%M:%SZ"), "live" if live else "last"


def lane_run_started_at(workspace: Path, lab: str) -> str | None:
    """The start ``lane_run_window`` names for the lab's most recent run, live or not."""
    return lane_run_window(workspace, lab)[1]


def lane_pointer(workspace: Path, lab: str) -> str | None:
    """The run ``<folder>/live/current.txt`` names for ``lab``, live or not, else None.

    A stopped or expired run keeps the pointer and Start over archives the folder with it, so
    this is the run a lab's finished results belong to; ``lane_run_id`` is the live run.
    """
    folder = workspace / LANE_LAB_FOLDER[lab] / "live"
    return pointer_run_id(read_participant_file(folder / "current.txt", MAX_POINTER_BYTES), lab)


def pointer_run_id(pointer: bytes | None, lab: str) -> str | None:
    """The run a ``<lab>/live/current.txt`` pointer names when it is one of ``lab``'s, else None.

    The pointer is one run ID and a newline, in ASCII; whether the run is live is not read.
    """
    try:
        run = (pointer or b"").decode("ascii").strip()
    except UnicodeDecodeError:
        return None
    if not LANE_RUN_ID.fullmatch(run) or not run.startswith(f"{lab}-"):
        return None
    return run


def is_count(value: object) -> TypeGuard[int]:
    """Whether ``value`` is a token count the app imports: a non-negative integer."""
    return isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= MAX_COUNT


def agent_usage(usage: object) -> dict[str, int]:
    """The Runtime's usage with only its non-negative integer counts, cache counts included."""
    if not isinstance(usage, dict):
        return {}
    return {key: value for key, value in usage.items() if isinstance(key, str) and is_count(value)}


def usage_totals(usages: list, calls: int, failed_calls: int, unknown_calls: int) -> dict:
    """Sum each ``USAGE_KEYS`` count over ``usages``, counting an absent or bad value as 0.

    ``unknown_calls`` counts the calls whose usage could not be recovered, so their tokens
    are missing from the sums rather than counted as zero.
    """
    totals = {
        key: sum(
            usage[key] for usage in usages if isinstance(usage, dict) and is_count(usage.get(key))
        )
        for key in USAGE_KEYS
    }
    return {**totals, "calls": calls, "failed_calls": failed_calls, "unknown_calls": unknown_calls}


def usage_summary(
    rows: list[dict], raw_reviews: dict[str, list[dict]], running: list[dict] | None = None
) -> dict:
    """What a comparison has spent so far on the agent and on the judges.

    Args:
        rows: The report's rows.
        raw_reviews: Every retained judge call per row ID, each with its Converse ``usage``
            when the judge answered.
        running: Rows whose attempt is still investigating; not yet counted.

    Returns:
        ``agent`` and ``judges``, each the ``USAGE_KEYS`` totals with ``calls``,
        ``failed_calls`` (an agent call is a started attempt, failed unless ``COMPLETED``, and
        each session in a row's ``earlier_attempts`` is one more failed call whose reported
        usage is totalled with the rest; a judge call is one retained review, failed unless
        ``COMPLETED``) and ``unknown_calls`` (an agent call marked ``usage_unknown``, or an
        earlier attempt that kept no usage; a judge call marked ``usage_unknown``, one that
        had not returned when the job stopped waiting), and ``planned_attempts``
        and ``completed_attempts``.
    """
    busy = {row["id"] for row in running or []}
    attempted = [row for row in rows if "invocation" in row and row["id"] not in busy]
    # A session abandoned after a gateway or model error was a Runtime call of its own and
    # always failed. Its reported usage was spent, so it is totalled with the retry's; it is
    # unknown only when it reported none (or an older report kept none).
    abandoned = [earlier for row in attempted for earlier in row.get("earlier_attempts", [])]
    reviews = [review for retained in raw_reviews.values() for review in retained]
    return {
        "agent": usage_totals(
            [row.get("usage") for row in attempted]
            + [earlier.get("usage") for earlier in abandoned],
            len(attempted) + len(abandoned),
            sum(row["status"] != "COMPLETED" for row in attempted) + len(abandoned),
            sum(row.get("usage_unknown") is True for row in attempted)
            + sum(
                earlier.get("usage_unknown") is True or not earlier.get("usage")
                for earlier in abandoned
            ),
        ),
        "judges": usage_totals(
            [review.get("usage") for review in reviews],
            len(reviews),
            sum(review.get("status") != "COMPLETED" for review in reviews),
            sum(review.get("usage_unknown") is True for review in reviews),
        ),
        "planned_attempts": len(rows),
        "completed_attempts": sum(row["status"] == "COMPLETED" for row in rows),
    }


def recount_usage(job: dict) -> None:
    """Recount a stopped job's usage, now that no attempt of it is still investigating.

    A report from before ``usage_summary`` existed is left without one.
    """
    report = job.get("report")
    if isinstance(report, dict) and "usage_summary" in report:
        report["usage_summary"] = usage_summary(report["rows"], job.get("raw_reviews", {}))


def mark_abandoned(job: dict) -> None:
    """Mark the attempts a backend restart abandoned mid-investigation.

    Their Runtime sessions may have run on, but the access token is not retained, so no stop
    can be requested, and their usage is unknown rather than zero.
    """
    report = job.get("report")
    for row in report.get("rows", []) if isinstance(report, dict) else []:
        if "invocation" in row and row.get("status") == "ERROR" and "error_type" not in row:
            row.update(error_type="Cancelled", usage_unknown=True, session_stop="NOT_REQUESTED")


def valid_for(token: str, seconds: float) -> bool:
    """Whether an access token, already verified when it was obtained, stays valid ``seconds``.

    Only the expiry is read here: ``start`` verified the participant's token and
    ``refresh_access`` verifies every renewed one, subject included.
    """
    try:
        expiry = jwt.decode(token, options={"verify_signature": False}).get("exp")
    except jwt.PyJWTError:
        return False
    return is_count(expiry) and expiry - time.time() > seconds


class ParticipantAccess:
    """One job's access token: reused while valid, and refreshed by one attempt at a time.

    Each job holds its own, built from its participant's tokens, so concurrent pairs share a
    single refresh and no attempt can ever be sent with another participant's token.
    """

    def __init__(self, token: str, refresh: Callable[[], Awaitable[str]]):
        self._token = token
        self._refresh = refresh
        self._lock = asyncio.Lock()

    async def __call__(self) -> str:
        async with self._lock:
            if not valid_for(self._token, TOKEN_MARGIN_SECONDS):
                self._token = await self._refresh()
            return self._token


#: Why a comparison or Fast track cannot start while the participant's fast-track run of the
#: agent is still investigating: it holds the one slot, though Stop fast track ended the job.
FAST_TRACK_RUN_ACTIVE = (
    "The earlier Fast track investigation is still running. Try again when it ends."
)


def is_fast_track(job: dict) -> bool:
    """Whether a retained job is a fast-track run, never a comparison."""
    report = job.get("report")
    return isinstance(report, dict) and report.get("mode") == "fast_track"


def investigating_phase(rows: list[dict]) -> str:
    """Say which arms are investigating, naming every pair when several run at once.

    A pair's two arms investigate together, so a pair with both rows running reads
    "with and without".
    """
    words: dict[int, list[str]] = {}
    for row in sorted(rows, key=lambda row: (row["pair"], ARMS.index(row["arm"]))):
        words.setdefault(row["pair"], []).append(ARM_WORDS[row["arm"]])
    named = {pair: " and ".join(sorted(arms)) for pair, arms in words.items()}
    if len(named) == 1:
        pair, arms = next(iter(named.items()))
        return f"R{pair}: the agent is investigating {arms} your skill."
    listed = ", ".join(f"R{pair} investigating {arms} skill" for pair, arms in named.items())
    return f"{len(named)} pairs are running at once: {listed}."


#: What a row says when a reviewer's review failed validation: it has no grades, whatever the
#: other reviewer said.
INCOMPLETE_REVIEW_NOTE = (
    "This answer is incomplete: one AI review failed or was invalid, so it has no grades and "
    "counts as neither a pass nor a fail. Run the comparison again to get both reviews."
)


def empty_rows(
    rubric: dict, pairs: int, first_arm: str = "baseline", arms: tuple[str, ...] = ARMS
) -> list[dict]:
    """Return one not-yet-run row per pair and arm, every criterion not assessable.

    Args:
        rubric: The scenario rubric; its criteria name the grades.
        pairs: The number of matched pairs.
        first_arm: The arm that pair 1 runs first; ``order`` follows from it.
        arms: The arms each pair runs: both for a comparison, the skill's alone for a fast
            track.

    Returns:
        Rows in pair order, baseline before skill, each with ``order``, its position within
        its pair. ``session_id`` is absent until the row is sent to the Runtime (never
        null); ``trace_id`` is null until the Runtime answers.
    """
    return [
        {
            "id": f"pair-{pair}-{arm}",
            "pair": pair,
            "arm": arm,
            "order": [item for item in pair_arms(pair, first_arm) if item in arms].index(arm) + 1,
            "status": "NOT_RUN",
            "reviews": [],
            "failed_reviews": 0,
            "grades": {criterion["id"]: "NOT_ASSESSABLE" for criterion in rubric["criteria"]},
            "answer": "",
            "answer_sha256": None,
            "elapsed_seconds": 0,
            "usage": {},
            "trace_id": None,
        }
        for pair in range(1, pairs + 1)
        for arm in arms
    ]


def record_failure(row: dict, error: Exception) -> None:
    """Mark an attempt failed with bounded metadata, never an arbitrary error message.

    The row records the error type; a revision refusal and the backend's own fixed refusals
    (``FIXED_REFUSALS``) also keep their text, and a Runtime HTTP error its
    ``<ServiceError>_<status>`` code.
    """
    row.update(status="ERROR", error_type=type(error).__name__)
    if isinstance(error, StaleRuntime) or (
        isinstance(error, ValueError) and str(error) in FIXED_REFUSALS
    ):
        row["refusal"] = str(error)
    if isinstance(error, RuntimeError) and re.fullmatch(r"[A-Za-z]+_[0-9]{3}", str(error)):
        row["error_type"] = str(error)
    row["invocation"]["completed_at"] = now()


def read_reviewer():
    return judging.load_reviewer(PACK / "review.py")


#: A Runtime front-end error before any answer: the arm runs once more in a new session.
GATEWAY_ERROR = re.compile(r"[A-Za-z]+_50[234]")
#: A run the Runtime ended on a transient Bedrock error (three 503s inside ConverseStream in
#: ten minutes on the 22 October 2026 test event) runs once more the same way. The Runtime
#: names the Bedrock code after its own retries; an older Runtime names only the stream error.
#: A refusal before the stream starts arrives as the bare Bedrock exception (one at 22:30 that day).
TRANSIENT_MODEL_ERROR = re.compile(
    r"(?:EventLoopException:)?(?:"
    r"(?:EventStreamError|ModelThrottledException)"
    r"(?::(?:[sS]erviceUnavailable|[iI]nternalServer|[mM]odelStreamError|[tT]hrottling)Exception)?"
    r"|(?:ServiceUnavailable|InternalServer|ModelStreamError|Throttling)Exception)"
)
RUNTIME_ATTEMPTS = 2
#: Seconds to wait before running an arm again after a transient Bedrock error: on the 22 October
#: 2026 test event the 503s came in bursts (four in 34 seconds), and an immediate rerun landed in
#: the same burst.
MODEL_RETRY_PAUSE_SECONDS = 45
#: The stop outcomes that let the arm run again: the session ended, or had already.
STOP_CONFIRMED = frozenset({"STOPPED", "NOT_FOUND"})


#: A judge whose review fails validation is asked once more: a malformed review says nothing
#: about the answer, and validation itself stays as strict.
REVIEW_ATTEMPTS = 2
#: A judge call Bedrock refuses with a transient error (``transient_refusal``), after botocore's
#: own one retry, is made again after each of these bounds in seconds: doubling from 15 and
#: stopping at the arm's ``MODEL_RETRY_PAUSE_SECONDS``. Each wait is drawn between half its bound
#: and the bound (``judge_retry_pause``), so the backends of a room do not call again in step,
#: and the last call comes at least 45 seconds after the first refusal: the 503s of the 22 October
#: 2026 test event came in bursts, four in 34 seconds.
JUDGE_RETRY_PAUSES = (15, 30, 45)


def judge_retry_pause(bound: float) -> float:
    """A wait in seconds drawn at random between half ``bound`` and ``bound``."""
    return secrets.SystemRandom().uniform(bound / 2, bound)


def transient_refusal(error: Exception) -> bool:
    """Whether Bedrock refused a call with a transient error code (``TRANSIENT_MODEL_ERROR``)."""
    if not isinstance(error, ClientError):
        return False
    code = error.response.get("Error", {}).get("Code") or ""
    return TRANSIENT_MODEL_ERROR.fullmatch(str(code)) is not None


def rejection(review: dict, rubric: dict, answer: str) -> str:
    """Why a retained review was rejected, for the backend's log (``judging.rejection``)."""
    return judging.rejection(read_reviewer(), review, rubric, answer)


class ComparisonRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID
    scenario: Literal["midweek", "friday", "superbowl"]
    skill: str = Field(min_length=1, max_length=32000)
    pairs: Literal[1, 3, 5] = 1
    eval_freeze: str | None = Field(default=None, pattern=r"^eval-freeze-[a-f0-9]{12}\.json$")
    #: ``fast_track`` runs the agent once, with the skill, and grades nothing.
    mode: Literal["comparison", "fast_track"] = "comparison"

    @model_validator(mode="after")
    def _one_ungraded_run(self) -> ComparisonRequest:
        if self.mode == "fast_track" and (self.pairs != 1 or self.eval_freeze is not None):
            raise ValueError("A fast-track run is one run, with no learning package")
        return self


class VerifyRequest(BaseModel):
    """A downloaded report's canonical digest, computed by the app from the file's content."""

    model_config = ConfigDict(extra="forbid")
    comparison_id: UUID
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


@dataclass
class Batch:
    """What the pairs of one running comparison share."""

    job: dict
    payload: ComparisonRequest
    rubric: dict
    access: ParticipantAccess
    slots: asyncio.Semaphore
    reviews: list[asyncio.Task] = field(default_factory=list)
    #: The rows investigating now, by row ID: a pair's two arms run at the same time.
    investigating: dict[str, dict] = field(default_factory=dict)

    def running(self) -> list[dict]:
        return list(self.investigating.values())


class LiveComparisons:
    def __init__(
        self,
        *,
        lane_runs: Callable[[str], str | None] | None = None,
        lane_pointers: Callable[[str], str | None] | None = None,
        lane_starts: Callable[[str], str | None] | None = None,
    ):
        """Read the settings from the environment.

        Args:
            lane_runs: Names a lab's live run, or None, for a new comparison's report. The
                default reads the participant workspace through ``lane_run_id``.
            lane_pointers: Names the run a lab's folder points at, live or not, for the
                retained list's ``current_run``. The default reads the workspace through
                ``lane_pointer``.
            lane_starts: Names when a lab's live run started (UTC, ``...Z``), or None, for a
                new comparison's agent window. The default reads the participant workspace
                through ``lane_run_started_at``.
        """
        self.arn = os.environ.get("WORKSHOP_AGENTCORE_RUNTIME_ARN", "")
        self.issuer = os.environ.get("COGNITO_ISSUER", "")
        self.client_id = os.environ.get("COGNITO_CLIENT_ID", "")
        self.client_secret = os.environ.get("COGNITO_CLIENT_SECRET", "")
        self.token_endpoint = ""
        self.cluster = os.environ.get("AURORA_CLUSTER_ARN", "")
        self.model = os.environ.get("WORKSHOP_AGENT_MODEL_ID", "global.anthropic.claude-opus-5")
        self.judges = judging.JUDGES
        self.directory = Path(
            os.environ.get("AGENTEATS_COMPARISON_DIR", str(ROOT / ".local/live-comparisons"))
        )
        self.tasks: dict[str, asyncio.Task] = {}
        #: Requests to stop abandoned Runtime sessions; ``close`` waits for them.
        self.stops: set[asyncio.Task] = set()
        self.jobs: dict[str, dict] = {}
        # Host starts, agent admissions and cross-lab stops share this short admission window.
        # Running the agent and executing a command happen outside it.
        self.admission = asyncio.Lock()
        self.pending_command: Callable[[str], str | None] = lambda _lab: None
        self.ready = False
        self.bedrock: Any = None
        self.managed_evaluations: Any = None
        self.evaluation_provider = os.environ.get("WORKSHOP_EVALUATION_PROVIDER", "backend")
        if self.evaluation_provider not in {"backend", "agentcore"}:
            raise ValueError("WORKSHOP_EVALUATION_PROVIDER must be backend or agentcore")
        self.runtime_version = ""
        self.image_uri = ""
        self.limiter = PartitionedRequestLimiter(
            label="live comparison",
            global_max_concurrent=2,
            global_max_per_minute=4,
            subject_max_concurrent=1,
            subject_max_per_minute=2,
        )
        self.pair_concurrency = concurrency_setting(PAIR_CONCURRENCY, default=1, highest=5)
        self.judge_concurrency = concurrency_setting(JUDGE_CONCURRENCY, default=2, highest=8)
        #: Every judge call runs on these workers and nowhere else. At most
        #: ``judge_concurrency`` Bedrock calls are in flight across every job, counting a
        #: call a cancelled job left running, which keeps its worker until it returns; and the
        #: default pool stays free for the storefront, token checks and other thread work.
        self.judge_pool = ThreadPoolExecutor(
            max_workers=self.judge_concurrency, thread_name_prefix="comparison-judge"
        )
        #: The participant workspace, whose ``<folder>/live/current.txt`` names the live run.
        self.participant = ROOT / "my-work"
        self.lane_runs: Callable[[str], str | None] = (
            (lambda lab: lane_run_id(self.participant, lab)) if lane_runs is None else lane_runs
        )
        #: With neither resolver injected, a new comparison reads the run and its start together.
        self.read_run_together = lane_runs is None and lane_starts is None
        self.lane_starts: Callable[[str], str | None] = (
            (lambda lab: lane_run_started_at(self.participant, lab))
            if lane_starts is None
            else lane_starts
        )
        self.lane_pointers: Callable[[str], str | None] = (
            (lambda lab: lane_pointer(self.participant, lab))
            if lane_pointers is None
            else lane_pointers
        )

    async def initialize(self):
        if not self.arn:
            return
        match = self._configured_runtime()
        import boto3
        from botocore.config import Config

        session = boto3.Session(region_name=match[1])
        config = Config(
            connect_timeout=10,
            read_timeout=300,
            retries={"total_max_attempts": 2, "mode": "adaptive"},
        )
        control = session.client("bedrock-agentcore-control", config=config)
        runtime = await asyncio.to_thread(control.get_agent_runtime, agentRuntimeId=match[3])
        self._require_ready(runtime)
        self.runtime_version = runtime["agentRuntimeVersion"]
        self.image_uri = runtime["agentRuntimeArtifact"]["containerConfiguration"]["containerUri"]
        if self.evaluation_provider == "agentcore":
            from workshop_backend.managed_evaluation import ManagedEvaluations

            self.managed_evaluations = await asyncio.to_thread(
                ManagedEvaluations, session, control, backend_revision()
            )
        else:
            self.bedrock = session.client("bedrock-runtime", config=config)
        await self._discover_token_endpoint()
        self._reload_jobs()
        self.ready = True

    def _configured_runtime(self) -> re.Match[str]:
        """The Runtime ARN's parts, once the Cognito client and same-account cluster are set."""
        match = RUNTIME_ARN.fullmatch(self.arn)
        if (
            not match
            or not self.client_id
            or not self.client_secret
            or not self.issuer
            or not self.cluster.startswith(f"arn:aws:rds:{match[1]}:{match[2]}:cluster:")
        ):
            raise ValueError(
                "Live comparison configuration must identify one Cognito client and same-account Aurora runtime"
            )
        return match

    def _require_ready(self, runtime: dict) -> None:
        """Refuse a Runtime that is not READY behind this workshop's Cognito authorizer."""
        authorizer = runtime.get("authorizerConfiguration", {}).get("customJWTAuthorizer", {})
        if (
            runtime["status"] != "READY"
            or authorizer.get("discoveryUrl") != f"{self.issuer}/.well-known/openid-configuration"
            or authorizer.get("allowedClients") != [self.client_id]
        ):
            raise ValueError("AgentCore is not READY with this workshop's Cognito authorizer")

    async def _discover_token_endpoint(self) -> None:
        """Read the issuer's token endpoint from its OpenID discovery document; HTTPS only."""
        async with httpx.AsyncClient(timeout=15, follow_redirects=False) as client:
            discovery = await client.get(f"{self.issuer}/.well-known/openid-configuration")
            discovery.raise_for_status()
            self.token_endpoint = discovery.json()["token_endpoint"]
            if not self.token_endpoint.startswith("https://"):
                raise ValueError("Cognito token endpoint must use HTTPS")

    def _reload_jobs(self) -> None:
        """Load retained jobs; a job the backend was running when it stopped is interrupted."""
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        for path in self.directory.glob("*.json"):
            try:
                job = json.loads(path.read_text())
                if str(UUID(job["id"])) != path.stem:
                    continue
                if job["status"] == "RUNNING":
                    job.update(
                        status="INTERRUPTED",
                        phase="The backend restarted. Completed attempts are retained; start a new comparison.",
                    )
                    mark_abandoned(job)
                    recount_usage(job)
                    self.save(job)
                self.jobs[job["id"]] = job
            except (ValueError, KeyError):
                continue

    def save(self, job: dict):
        path = self.directory / f"{job['id']}.json"
        temporary = path.with_suffix(".tmp")
        with open(temporary, "w", opener=lambda name, flags: os.open(name, flags, 0o600)) as file:
            json.dump(job, file, ensure_ascii=False)
        temporary.replace(path)

    def view(self, job: dict) -> dict:
        return {key: job[key] for key in ("id", "status", "phase", "report")}

    def get(self, run_id: str, owner: str):
        job = self.jobs.get(run_id)
        if not job or job["owner"] != owner:
            raise HTTPException(404, "Comparison not found")
        return self.view(job)

    def retained_for(self, owner: str, scenario: str, include: str | None = None) -> list[dict]:
        """The participant's retained comparisons of one lab, newest first, at most ``LIST_LIMIT``,
        and also the comparison ``include`` names and the one ``loop <lab> grade`` takes, however
        old, so the page can always find what it shows and what it may grade.

        Each item says whether ``grade`` would take it (``grade_target``) and, if not, why
        (``grade_skip``), by ``grading_choice.choose``, which the terminal uses too. With no
        current freeze, or one gone stale, ``grade`` refuses every comparison, so each item says
        ``stale_freeze``.

        Raises:
            HTTPException: 404 for a lab the workshop does not have.
        """
        from workshop_backend import grading_choice

        if scenario not in CASES:
            raise HTTPException(404, "Lab not found")
        mine = self._mine(owner, scenario, fast_track=False)
        current = self.lane_pointers(scenario)
        facts = grading_choice.workspace_facts(self.participant, scenario)
        choice = grading_choice.choose(mine, **facts) if facts else None
        wanted = {include, choice.target if choice else None}
        jobs = mine[:LIST_LIMIT] + [j for j in mine[LIST_LIMIT:] if j["id"] in wanted]
        items = [self.summary(job, current) for job in jobs]
        for item in items:
            if choice is None:
                item["grade_target"], item["grade_skip"] = False, "stale_freeze"
            else:
                item["grade_target"] = item["id"] == choice.target
                item["grade_skip"] = choice.skipped.get(item["id"])
        return items

    def running_fast_track(self, owner: str, scenario: str | None) -> str | None:
        """The ID of the owner's fast-track run of the agent that is still investigating, on
        ``scenario`` or (None) on any lab, newest first; None when there is none."""
        running = [
            job
            for job in self.jobs.values()
            if job.get("owner") == owner
            and job.get("status") == "RUNNING"
            and is_fast_track(job)
            and scenario in (None, job["report"].get("scenario"))
        ]
        running.sort(key=lambda job: job["report"]["live"]["started_at"], reverse=True)
        return str(running[0]["id"]) if running else None

    def fast_tracks_for(self, owner: str, scenario: str) -> list[dict]:
        """The participant's fast-track runs of one lab, newest first, at most ``LIST_LIMIT``:
        kept apart from the comparisons, which they never count as.

        Raises:
            HTTPException: 404 for a lab the workshop does not have.
        """
        if scenario not in CASES:
            raise HTTPException(404, "Lab not found")
        mine = self._mine(owner, scenario, fast_track=True)
        return [
            {
                "id": job["id"],
                "status": job["status"],
                "started_at": job["report"]["live"]["started_at"],
                "lane_run_id": job["report"]["live"].get("lane_run_id"),
            }
            for job in mine[:LIST_LIMIT]
        ]

    def _mine(self, owner: str, scenario: str, *, fast_track: bool) -> list[dict]:
        """The owner's retained jobs of one lab, of one mode, newest first."""
        mine = [
            job
            for job in self.jobs.values()
            if job.get("owner") == owner
            and job["report"].get("scenario") == scenario
            and is_fast_track(job) == fast_track
        ]
        mine.sort(key=lambda job: job["report"]["live"]["started_at"], reverse=True)
        return mine

    def summary(self, job: dict, current_run: str | None = None) -> dict:
        """What a participant needs to pick a retained comparison to reopen.

        ``current_run`` is the run the lab's folder points at as the list is read (its
        ``live/current.txt``, which a stopped or expired run keeps and Start over archives), so
        each item says whether it is that run's (``current_run``): the app opens a finished
        comparison by itself only then, so a finished lab shows its result in a second browser
        while a lab started over, or a newer run in the same folder, brings no old result back.
        """
        report = job["report"]
        reviewed = sum(
            row["status"] == "COMPLETED"
            and len({review["judge"] for review in row["reviews"]}) >= len(self.judges)
            for row in report["rows"]
        )
        lane_run = report["live"].get("lane_run_id")
        return {
            "id": job["id"],
            "status": job["status"],
            "started_at": report["live"]["started_at"],
            "pairs": report["pairs"],
            "runs_reviewed": reviewed,
            "runs_planned": len(report["rows"]),
            "lane_run_id": lane_run,
            "current_run": current_run is not None and lane_run == current_run,
        }

    def verify(self, run_id: str, sha256: str, owner: str) -> dict:
        """Whether a file's canonical digest equals the participant's own retained report.

        An unknown ID and another participant's comparison answer exactly as a file that
        differs does, so the answer tells nothing about other participants.
        """
        job = self.jobs.get(run_id)
        if not job or job["owner"] != owner:
            return {"verified": False}
        return {"verified": secrets.compare_digest(report_digest(job["report"]), sha256)}

    async def start(
        self, payload: ComparisonRequest, owner: str, client_id: str, token: str, refresh_token: str
    ):
        runtime = RUNTIME_ARN.fullmatch(self.arn)
        if not self.ready or runtime is None:
            raise HTTPException(503, "The live agent is unavailable")
        sub = await self._participant(client_id, token, refresh_token)
        async with self.admission:
            return await self._start_verified(payload, owner, token, refresh_token, sub, runtime[1])

    async def _start_verified(
        self,
        payload: ComparisonRequest,
        owner: str,
        token: str,
        refresh_token: str,
        sub: str,
        region: str,
    ):
        run_id = str(payload.request_id)
        fingerprint = digest(payload.model_dump_json())
        existing = self.jobs.get(run_id)
        if existing:
            return self._retry(existing, owner, fingerprint)
        self._require_no_running_command(payload.scenario)
        self._admit(payload, owner)
        try:
            package = None
            if payload.eval_freeze:
                from workshop_backend.eval_package import incident_condition, load_package
                from workshop_backend.workspace_files import (
                    Missing,
                    Refused,
                    isolated_deployment,
                )

                if not isolated_deployment():
                    raise HTTPException(
                        403, "Learning packages require an isolated participant workspace"
                    )
                if payload.pairs != 1:
                    raise HTTPException(
                        422, "The learning loop uses one pair; repeated qualification is separate"
                    )
                try:
                    package = await asyncio.to_thread(
                        load_package,
                        self.participant,
                        payload.scenario,
                        payload.eval_freeze,
                        payload.skill,
                    )
                    current = await asyncio.to_thread(
                        incident_condition, self.participant, payload.scenario
                    )
                except (
                    ValueError,
                    KeyError,
                    TypeError,
                    AttributeError,
                    OSError,
                    Missing,
                    Refused,
                ) as error:
                    raise HTTPException(
                        409,
                        "The learning package or live incident is not current. Check the grader, freeze and reload.",
                    ) from error
                rubric_source = package["rubric_source"]
            else:
                rubric_source = rubric_text(payload.scenario)
            rubric = json.loads(rubric_source)
            job = self._new_job(payload, owner, fingerprint, region, rubric_source)
            if package:
                job["report"]["eval_package"] = {
                    "file": package["file"],
                    "sha256": package["sha256"],
                    "criterion": package["package"]["criterion"],
                    "dataset_sha256": package["package"]["versions"]["dataset"],
                    "scope": "Current live incident; development contrasts are not all executed",
                    "condition_sha256": current["state_sha256"],
                }
                job["report"]["live"]["lane_run_id"] = current["run_id"]
            self.save(job)
            self.jobs[run_id] = job
            self.tasks[run_id] = asyncio.create_task(
                self.run(
                    job,
                    payload,
                    token=token,
                    refresh_token=refresh_token,
                    subject=sub,
                    rubric=rubric,
                )
            )
        except Exception:
            self.limiter.release(owner)
            raise
        return self.view(job)

    async def _participant(self, client_id: str, token: str, refresh_token: str) -> str:
        """The Cognito subject of the access token, which must be the signed-in participant's."""
        if not refresh_token or len(refresh_token) > 16000:
            raise HTTPException(401, "Server-held Cognito refresh credentials are required")
        return await self.verified_subject(client_id, token)

    async def verified_subject(self, client_id: str, token: str) -> str:
        """Verify the relay's Cognito access token and return its subject.

        Args:
            client_id: The relay's participant identity, ``auth:cognito:<sub>`` when signed in.
            token: The server-held access token the relay forwarded.

        Raises:
            HTTPException: 401 when the token does not verify against this workshop's user pool
                and app client; 403 when it belongs to anyone but ``client_id``.
        """
        try:
            sub = await asyncio.to_thread(access_subject, token, self.issuer, self.client_id)
        except Exception:
            raise HTTPException(401, "Cognito access token rejected") from None
        if client_id != f"auth:cognito:{sub}":
            raise HTTPException(403, "The agent token does not belong to the signed-in participant")
        return sub

    def _retry(self, existing: dict, owner: str, fingerprint: str) -> dict:
        """The retained job for a repeated request identity: same owner and same inputs only."""
        if existing["owner"] != owner:
            raise HTTPException(404, "Comparison not found")
        if existing["request_sha256"] != fingerprint:
            raise HTTPException(409, "This request identity already has different inputs")
        return self.view(existing)

    def _require_no_running_command(self, scenario: str) -> None:
        """Refuse while a command still runs in the lab: it would change the incident mid-run.

        Both rows bind the hash of the lab's ``state.json``, which a running command rewrites,
        so a comparison started now would end with "The live incident changed".
        """
        running = self.pending_command(scenario)
        if running is None:
            running = command_holding_lock(self.participant, scenario)
        if running is None:
            return
        raise HTTPException(
            409,
            (
                f"Your command {running} is still running. Wait for it to "
                "finish, then run the live comparison again."
                if running
                else "Another command is still running. Wait for it to "
                "finish, then run the live comparison again."
            ),
        )

    def _admit(self, payload: ComparisonRequest, owner: str) -> None:
        """Refuse a new comparison when storage is full, the skill is empty or it is busy."""
        if len(self.jobs) >= 500:
            raise HTTPException(
                429, "Comparison storage is full; export results and contact the facilitator"
            )
        if not payload.skill.strip():
            raise HTTPException(422, "A nonempty operating skill is required")
        try:
            self.limiter.acquire(owner)
        except RequestLimited:
            held = self.running_fast_track(owner, None)
            raise HTTPException(
                429,
                FAST_TRACK_RUN_ACTIVE
                if held
                else "A comparison is already active or the service is busy",
            ) from None

    def _new_job(
        self,
        payload: ComparisonRequest,
        owner: str,
        fingerprint: str,
        region: str,
        rubric_source: str,
    ) -> dict:
        """A new running job whose report holds one not-yet-run row per pair and arm.

        Pair 1 starts with the baseline when the participant's earlier retained comparisons
        of this lab are even in number, else with the skill, so successive comparisons
        reverse the split of starting arms.
        """
        fast = payload.mode == "fast_track"
        first_arm = "skill" if fast else ARMS[self._earlier(owner, payload.scenario) % 2]
        rows = empty_rows(
            json.loads(rubric_source),
            payload.pairs,
            first_arm,
            FAST_TRACK_ARMS if fast else ARMS,
        )
        started = now()
        lane_run, since, source = self._lane_run(payload.scenario)
        LOG.info(
            "Comparison %s: the agent's metric reads %s",
            payload.request_id,
            {
                "live": f"start at the live run's start, {since}",
                "last": f"start at the lab's last run (not live), {since}",
            }.get(source or "", "are not bounded (no run for this lab)"),
        )
        job: dict[str, Any] = {
            "id": str(payload.request_id),
            "owner": owner,
            "request_sha256": fingerprint,
            "status": "RUNNING",
            "phase": "Starting live investigation",
            "raw_reviews": {},
            "report": {
                "schema_version": "skill-comparison-v2",
                "exported_at": started,
                "model_id": self.model,
                "case": CASES[payload.scenario],
                "scenario": payload.scenario,
                "evidence_kind": "live_aurora",
                "case_sha256": digest(
                    json.dumps(
                        {"scenario": payload.scenario, "cluster": self.cluster}, sort_keys=True
                    )
                ),
                "skill_sha256": digest(payload.skill),
                "rubric_sha256": digest(rubric_source),
                "comparison_id": str(payload.request_id),
                "pairs": payload.pairs,
                "live_recovery": False,
                "observability": {"region": region},
                "live": {
                    "agent": "agenteats-dba-agent",
                    **(
                        {"evaluation_provider": "agentcore"}
                        if self.evaluation_provider == "agentcore"
                        else {}
                    ),
                    "agent_source_revision": SOURCE_REVISION,
                    "runtime_arn": self.arn,
                    "runtime_version": self.runtime_version,
                    "image_uri": self.image_uri,
                    "cluster_arn": self.cluster,
                    "started_at": started,
                    "completed_at": started,
                    "source_revision": backend_revision(),
                    "revision_check": UNKNOWN,
                    "verified": False,
                    "pair_concurrency": min(payload.pairs, self.pair_concurrency),
                    "first_arm": first_arm,
                    "lane_run_id": lane_run,
                    # The start the agent's metric reads were bounded to, read once so every
                    # row of every pair gets the same window; null when not bounded.
                    "metrics_since": since,
                },
                "rows": rows,
                "usage_summary": usage_summary(rows, {}),
            },
        }
        if fast:
            job["report"]["mode"] = "fast_track"
        return job

    def _lane_run(self, scenario: str) -> tuple[str | None, str | None, str | None]:
        """The lab's live run, the start that bounds the agent and where that start came from.

        By default all three come from one read of the run's state, so a restart between two
        reads cannot pair one run's ID with another's start. Injected resolvers name the live
        run and the start separately.
        """
        if self.read_run_together:
            return lane_run_window(self.participant, scenario)
        run = self.lane_runs(scenario)
        since = self.lane_starts(scenario)
        return run, since, ("live" if run else "last") if since else None

    def _earlier(self, owner: str, scenario: str) -> int:
        """How many retained comparisons the participant has already started for the lab."""
        return sum(
            job.get("owner") == owner
            and isinstance(job.get("report"), dict)
            and job["report"].get("scenario") == scenario
            and not is_fast_track(job)
            for job in self.jobs.values()
        )

    async def refresh_access(self, refresh_token: str, subject: str) -> str:
        async with httpx.AsyncClient(timeout=15, follow_redirects=False) as client:
            response = await client.post(
                self.token_endpoint,
                auth=(self.client_id, self.client_secret),
                data={
                    "grant_type": "refresh_token",
                    "client_id": self.client_id,
                    "refresh_token": refresh_token,
                },
            )
            response.raise_for_status()
            token = response.json()["access_token"]
            if not isinstance(token, str):
                raise ValueError("Cognito returned invalid refresh credentials")
        renewed_subject = await asyncio.to_thread(
            access_subject, token, self.issuer, self.client_id
        )
        if renewed_subject != subject:
            raise ValueError("Refreshed token belongs to a different participant")
        return token

    async def invoke(
        self,
        scenario: str,
        arm: str,
        skill: str,
        token: str,
        session_id: str,
        metrics_since: str | None = None,
    ):
        """Send one arm's investigation to the Runtime and return its JSON answer.

        Args:
            scenario: The lab.
            arm: ``baseline`` or ``skill``.
            skill: The skill text for ``skill``, else empty.
            token: The participant's access token.
            session_id: The Runtime session for this attempt.
            metrics_since: The start of the lab's most recent run. The Runtime keeps the agent's metric reads
                from starting before it; both arms of a comparison pass the same value.
                Omitted when the lab has no live run, and then the request is as before.
        """
        match = RUNTIME_ARN.fullmatch(self.arn)
        if match is None:
            raise ValueError("Invalid runtime ARN")
        region = match[1]
        url = f"https://bedrock-agentcore.{region}.amazonaws.com/runtimes/{quote(self.arn, safe='')}/invocations?qualifier=DEFAULT"
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(720, connect=15),
            follow_redirects=False,
            transport=httpx.AsyncHTTPTransport(socket_options=keepalive_options()),
        ) as client:
            response = await client.post(
                url,
                headers={
                    "Authorization": f"Bearer {token}",
                    "X-Amzn-Bedrock-AgentCore-Runtime-Session-Id": session_id,
                },
                json={
                    "scenario": scenario,
                    "arm": arm,
                    "skill": skill if arm == "skill" else "",
                    **({"metrics_since": metrics_since} if metrics_since else {}),
                },
            )
            if response.status_code == 422 and metrics_since:
                # The request model forbids extra fields, so a Runtime built before
                # `metrics_since` existed refuses it here and nowhere else.
                raise ValueError(RUNTIME_TOO_OLD)
            if not response.is_success:
                # Retain only bounded service error metadata, never headers or OAuth tokens.
                name = response.headers.get("x-amzn-errortype", "RuntimeHTTPError").split(":", 1)[0]
                raise RuntimeError(f"{name}_{response.status_code}")
            if len(response.content) > 500000:
                raise ValueError("Runtime response exceeded the retained-evidence budget")
            return response.json()

    async def stop_session(self, session_id: str, token: str) -> str:
        """Ask the Runtime to stop one session, with the token that invoked it.

        Never raises, because it runs while a comparison is being abandoned.

        Returns:
            ``STOPPED``; ``NOT_FOUND`` when the session had already ended; otherwise
            ``FAILED_<error>`` with only the service's bounded error name and status.
        """
        match = RUNTIME_ARN.fullmatch(self.arn)
        if match is None:
            return "FAILED_InvalidRuntimeArn"
        url = f"https://bedrock-agentcore.{match[1]}.amazonaws.com/runtimes/{quote(self.arn, safe='')}/stopruntimesession?qualifier=DEFAULT"
        try:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(STOP_TIMEOUT_SECONDS, connect=5), follow_redirects=False
            ) as client:
                response = await client.post(
                    url,
                    headers={
                        "Authorization": f"Bearer {token}",
                        "X-Amzn-Bedrock-AgentCore-Runtime-Session-Id": session_id,
                    },
                    json={},
                )
        except Exception as error:
            return f"FAILED_{type(error).__name__}"
        if response.status_code == 404:
            return "NOT_FOUND"
        if response.is_success:
            return "STOPPED"
        name = response.headers.get("x-amzn-errortype", "RuntimeHTTPError").split(":", 1)[0]
        return f"FAILED_{name}_{response.status_code}"

    def stop_later(
        self,
        job: dict,
        row: dict,
        session_id: str,
        token: str,
        access: Callable[[], Awaitable[str]] | None = None,
    ) -> asyncio.Task[None]:
        """Request a stop of an abandoned session as its own task and record the outcome.

        The interruption that abandoned the attempt cannot cancel this task; ``close`` waits
        for it before the backend exits.
        """
        row["session_stop"] = "REQUESTED"

        async def stop() -> None:
            try:
                # A long invocation may outlast the token that started it. Refresh through
                # the same participant-bound provider, without retaining credentials.
                fresh = await access() if access else token
                row["session_stop"] = await self.stop_session(session_id, fresh)
            except Exception as error:
                row["session_stop"] = f"FAILED_{type(error).__name__}"
            self.save(job)

        task = asyncio.create_task(stop())
        self.stops.add(task)
        task.add_done_callback(self.stops.discard)
        return task

    def retain_late(
        self, job: dict, row: dict, judge: str, call: Future, loop: asyncio.AbstractEventLoop
    ) -> None:
        """Keep the usage of a judge call the job stopped waiting for, whenever it returns.

        A call that had not started is cancelled and costs nothing. A running one is retained
        as ``CANCELLED`` with unknown usage; if it returns while the backend runs, its usage
        replaces the unknown, and its review still grades nothing.
        """
        if call.cancel():
            return
        entry = {"judge": judge, "status": "CANCELLED", "usage_unknown": True}
        job["raw_reviews"].setdefault(row["id"], []).append(entry)

        def record(done: Future) -> None:
            if done.cancelled() or done.exception() is not None:
                return
            late = done.result()
            entry.update(usage=late.get("usage", {}), usage_unknown=False)
            recount_usage(job)
            self.save(job)

        def arrived(done: Future) -> None:
            try:
                loop.call_soon_threadsafe(record, done)
            except RuntimeError:
                pass  # The backend's loop has closed; the usage stays unknown.

        call.add_done_callback(arrived)

    def review(self, rubric: dict, row: dict, judge: str):
        reviewer = read_reviewer()
        if getattr(self, "managed_evaluations", None) is not None:
            return self.managed_evaluations.review(rubric, row, judge, reviewer)
        response = self.bedrock.converse(
            **judging.review_request(
                reviewer, rubric, row["answer"], row["invocation"]["observations"], judge
            )
        )
        return judging.retained_review(
            reviewer, rubric, row["answer"], judge, response, completed_at=now()
        )

    async def run(
        self,
        job: dict,
        payload: ComparisonRequest,
        *,
        token: str,
        refresh_token: str,
        subject: str,
        rubric: dict,
    ):
        """Run every pair, at most ``live.pair_concurrency`` at once, then await the judges."""
        report = job["report"]
        batch = Batch(
            job=job,
            payload=payload,
            rubric=rubric,
            access=ParticipantAccess(
                token, functools.partial(self.refresh_access, refresh_token, subject)
            ),
            slots=asyncio.Semaphore(report["live"]["pair_concurrency"]),
        )
        try:
            await self.run_pairs(batch)
            self.record_progress(batch)
            await asyncio.gather(*batch.reviews)
            job.update(
                status="COMPLETE",
                phase=FAST_TRACK_ANSWERED
                if is_fast_track(job)
                else "Comparison finished. Read the results by check above.",
            )
        except asyncio.CancelledError:
            job.update(
                status="INTERRUPTED",
                phase="Comparison interrupted. Completed attempts are retained.",
            )
            raise
        except Exception as error:
            job.update(
                status="ERROR",
                phase=f"Comparison stopped ({type(error).__name__}). Completed attempts are retained.",
            )
        finally:
            for task in batch.reviews:
                task.cancel()
            report["usage_summary"] = usage_summary(report["rows"], job["raw_reviews"])
            report["live"]["completed_at"] = now()
            report["exported_at"] = now()
            try:
                self.save(job)
            finally:
                self.limiter.release(job["owner"])
                self.tasks.pop(job["id"], None)

    async def run_pairs(self, batch: Batch) -> None:
        """Run every pair as its own task and wait for all of them.

        Pairs beyond ``live.pair_concurrency`` wait for a slot. When one pair fails or the
        job is interrupted, every other pair is cancelled and awaited.
        """
        pairs = [
            asyncio.create_task(self.run_pair(batch, pair))
            for pair in range(1, batch.job["report"]["pairs"] + 1)
        ]
        try:
            await asyncio.gather(*pairs)
        finally:
            for task in pairs:
                task.cancel()
            await asyncio.gather(*pairs, return_exceptions=True)

    async def run_pair(self, batch: Batch, pair: int) -> None:
        """Run one pair's arms at the same time, once a slot is free.

        The invocations are sent in the rows' recorded order (``order``), each in its own
        Runtime session, and each answer is judged as soon as it arrives, while the other
        arm, or another pair, still investigates; the judges read only the recorded answer
        and observations. A row that fails is recorded and leaves the other arm alone. An
        interruption, or a failure of the backend itself, cancels both arms and waits until
        each has asked the Runtime to stop its session.
        """
        rows = sorted(
            (row for row in batch.job["report"]["rows"] if row["pair"] == pair),
            key=lambda row: row["order"],
        )
        async with batch.slots:
            arms = [asyncio.create_task(self.run_arm(batch, row)) for row in rows]
            try:
                await asyncio.gather(*arms)
            finally:
                for task in arms:
                    task.cancel()
                await asyncio.gather(*arms, return_exceptions=True)

    async def run_arm(self, batch: Batch, row: dict) -> None:
        """Invoke one row's arm, then start its review as soon as the answer is recorded."""
        batch.investigating[row["id"]] = row
        batch.job["phase"] = investigating_phase(batch.running())
        try:
            await self.attempt(batch.job, row, batch.payload, batch.access)
        finally:
            del batch.investigating[row["id"]]
        if row["status"] == "COMPLETED" and not is_fast_track(batch.job):
            batch.reviews.append(asyncio.create_task(self.judge(batch, row)))
        self.record_progress(batch)

    async def judge(self, batch: Batch, row: dict) -> None:
        await self.review_row(batch.job, row, batch.rubric)
        self.record_progress(batch)

    def record_progress(self, batch: Batch) -> None:
        """Save the job with a phase that says what is running and the usage spent so far."""
        job, report = batch.job, batch.job["report"]
        if batch.investigating:
            job["phase"] = investigating_phase(batch.running())
        elif any(row["status"] == "NOT_RUN" for row in report["rows"]):
            job["phase"] = "Starting the next attempt."
        elif not all(task.done() for task in batch.reviews):
            job["phase"] = "The two AI reviewers are checking both answers."
        elif is_fast_track(job):
            job["phase"] = FAST_TRACK_ANSWERED
        else:
            job["phase"] = "Every attempt and review has finished."
        report["usage_summary"] = usage_summary(report["rows"], job["raw_reviews"], batch.running())
        report["live"]["completed_at"] = now()
        report["exported_at"] = now()
        self.save(job)

    async def attempt(
        self,
        job: dict,
        row: dict,
        payload: ComparisonRequest,
        access: Callable[[], Awaitable[str]],
    ) -> None:
        """Invoke the Runtime for one row, once more in a new session after a gateway error.

        A 502, 503 or 504 before any answer comes from the Runtime's front end while the
        session may still be investigating (seen on the 21 October 2026 test event 28 seconds
        into a run). That session is kept under ``earlier_attempts`` with unknown usage and
        asked to stop, and the arm runs again only once the Runtime confirms the stop, so one
        arm never has two sessions investigating at once (the other arm is unaffected). A run
        the Runtime ended on a transient Bedrock error (``TRANSIENT_MODEL_ERROR``) is retried
        the same way, keeping its known usage. A stop that is not confirmed, and any other failure, is final.
        """
        for remaining in reversed(range(RUNTIME_ATTEMPTS)):
            abandoned = await self.invoke_once(job, row, payload, access)
            if abandoned is None:
                return
            session_id, token = abandoned
            if not remaining:
                # The last attempt's failure is the row's own: stop it like any other.
                self.stop_later(job, row, session_id, token, access)
                return
            earlier = {
                "session_id": session_id,
                "error_type": row.get("error_type"),
                "elapsed_seconds": row.get("elapsed_seconds", 0),
                "usage_unknown": row.get("usage_unknown", not row.get("usage")),
            }
            if row.get("usage"):
                earlier["usage"] = row["usage"]
            if row.get("trace_id"):
                earlier["trace_id"] = row["trace_id"]
            # The task is shielded so a cancellation here still lets the stop finish.
            await asyncio.shield(self.stop_later(job, earlier, session_id, token, access))
            if earlier["session_stop"] not in STOP_CONFIRMED:
                # No second session while this one may still investigate: the failure is
                # final and the row keeps it, with the stop's outcome.
                row["session_stop"] = earlier["session_stop"]
                self.save(job)
                return
            row.setdefault("earlier_attempts", []).append(earlier)
            row.update(elapsed_seconds=0, trace_id=None, answer="", answer_sha256=None)
            # The earlier attempt keeps its usage; the row's own is the next attempt's alone, so
            # a retry that fails before answering does not count the first attempt's tokens twice.
            # Its trace and partial answer go too, or a second failure would show the first's.
            for key in (
                "error_type",
                "refusal",
                "usage_unknown",
                "usage",
                "prompt_sha256",
                "tools",
            ):
                row.pop(key, None)
            if TRANSIENT_MODEL_ERROR.fullmatch(earlier["error_type"] or ""):
                self.save(job)
                await asyncio.sleep(MODEL_RETRY_PAUSE_SECONDS)

    async def invoke_once(
        self,
        job: dict,
        row: dict,
        payload: ComparisonRequest,
        access: Callable[[], Awaitable[str]],
    ) -> tuple[str, str] | None:
        """Invoke the Runtime for one row and record the result; failures are recorded.

        The row keeps the usage the Runtime reports even when its answer is then refused,
        because those tokens were spent.

        Args:
            job: The comparison job, saved before the Runtime is called.
            row: The row for one pair and arm.
            payload: The participant's request.
            access: Returns the access token for this attempt.

        Returns:
            The session and token of an attempt the Runtime's front end failed with a 502,
            503 or 504 before any answer, or that the Runtime ended on a transient Bedrock
            error, for ``attempt`` to stop and retry; otherwise None.
        """
        session_id = str(uuid4())
        row["session_id"] = session_id
        row["invocation"] = {
            "session_id": session_id,
            "started_at": now(),
            "completed_at": now(),
            "observations": [],
        }
        # A process interruption never leaves a started attempt marked not run.
        row["status"] = "ERROR"
        self.save(job)
        token = None
        received = False
        started = time.monotonic()
        try:
            await self.check_eval_incident(job, payload.scenario)
            token = await access()
            result = await self.invoke(
                payload.scenario,
                row["arm"],
                payload.skill if row["arm"] == "skill" else "",
                token,
                session_id,
                # Sent only when the lab has a run to bound from, so a call without one is as before.
                **(
                    {"metrics_since": job["report"]["live"]["metrics_since"]}
                    if job["report"]["live"].get("metrics_since")
                    else {}
                ),
            )
            received = True
            row["trace_id"] = trace_id(result.get("trace_id"))
            row["usage"] = agent_usage(result.get("usage"))
            if result.get("status") != "COMPLETED" and not row["usage"]:
                row["usage_unknown"] = True
            if "usage" in result:
                result = {**result, "usage": row["usage"]}
            live = job["report"]["live"]
            try:
                accept_result(
                    row,
                    result,
                    model=self.model,
                    cluster=self.cluster,
                    revision=live["source_revision"],
                )
            finally:
                live["revision_check"], live["verified"] = revision_summary(job["report"]["rows"])
            if row["status"] == "ERROR" and TRANSIENT_MODEL_ERROR.fullmatch(
                row.get("error_type", "")
            ):
                # `attempt` confirms the ended session stopped and runs the arm once more.
                return session_id, token
            await self.check_eval_incident(job, payload.scenario)
        except asyncio.CancelledError:
            # The backend stopped waiting; the Runtime session may still be investigating, so
            # it is asked to stop, and what it spent is unknown rather than zero.
            row["error_type"] = "Cancelled"
            row["invocation"]["completed_at"] = now()
            if token is not None:
                row["usage_unknown"] = True
                self.stop_later(job, row, session_id, token, access)
            raise
        except Exception as error:
            record_failure(row, error)
            LOG.warning(
                "Comparison %s %s failed (session %s, trace %s): %s: %s",
                job["id"],
                row["id"],
                session_id,
                row.get("trace_id"),
                type(error).__name__,
                error,
            )
            if token is not None and not received:
                # A timeout or broken response does not prove the remote session stopped.
                # Preserve the failure, request cleanup, and never report unknown spend as zero.
                row["elapsed_seconds"] = round(time.monotonic() - started, 3)
                row["usage_unknown"] = True
                if GATEWAY_ERROR.fullmatch(row["error_type"]):
                    # `attempt` asks this session to stop and decides whether to run again.
                    return session_id, token
                self.stop_later(job, row, session_id, token, access)
        return None

    async def check_eval_incident(self, job: dict, lab: str) -> None:
        """Refuse a learning pair if its incident was stopped, replaced or recovered."""
        if "eval_package" not in job["report"]:
            return
        from workshop_backend.eval_package import incident_condition

        try:
            current = await asyncio.to_thread(incident_condition, self.participant, lab)
        except ValueError:
            # A stopped, expired or recovered incident has no comparable condition. Keep
            # the same participant-safe reason as a changed run/hash, not a bare ValueError.
            raise ValueError(INCIDENT_CHANGED) from None
        if (
            current["run_id"] != job["report"]["live"]["lane_run_id"]
            or current["state_sha256"] != job["report"]["eval_package"]["condition_sha256"]
        ):
            raise ValueError(INCIDENT_CHANGED)

    async def judge_call(
        self, job: dict, row: dict, rubric: dict, judge: str, loop: asyncio.AbstractEventLoop
    ) -> dict:
        """One judge's review of a row, made again after a transient Bedrock refusal.

        Each refused call is retained with unknown usage, and the job saved, before a pause from
        ``JUDGE_RETRY_PAUSES``. The pause runs on the event loop, so the judge workers serve other
        calls meanwhile. A refusal after the last pause, any other failure, and a managed
        evaluator's failure are raised.
        """
        bounds = list(JUDGE_RETRY_PAUSES)
        if getattr(self, "managed_evaluations", None) is not None:
            bounds = []
        while True:
            call = self.judge_pool.submit(self.review, rubric, row, judge)
            try:
                review: dict = await asyncio.wrap_future(call)
                return review
            except asyncio.CancelledError:
                self.retain_late(job, row, judge, call, loop)
                raise
            except Exception as error:
                if not bounds or not transient_refusal(error):
                    raise
                pause = judge_retry_pause(bounds.pop(0))
                LOG.warning(
                    "Comparison %s %s review by %s failed (session %s, trace %s): %s: %s; "
                    "asking again in %.0f s, %d more time(s) at most",
                    job["id"],
                    row["id"],
                    judge,
                    row.get("session_id"),
                    row.get("trace_id"),
                    type(error).__name__,
                    error,
                    pause,
                    len(bounds) + 1,
                )
                refused = {
                    "judge": judge,
                    "status": "ERROR",
                    "error_type": type(error).__name__,
                    "usage_unknown": True,
                }
                job["raw_reviews"].setdefault(row["id"], []).append(refused)
                self.save(job)
                await asyncio.sleep(pause)

    async def review_row(self, job: dict, row: dict, rubric: dict) -> None:
        """Run both judges on a completed row at once, retaining every review and failure.

        Reviews are recorded in the order of ``self.judges`` whichever judge finishes first.
        Every judge call waits for a worker of ``judge_pool``; a call Bedrock refuses with a
        transient error is made again (``judge_call``), and a review that fails validation is
        asked for once more (``REVIEW_ATTEMPTS``), each on its own count.
        """
        loop = asyncio.get_running_loop()

        # A managed evaluator returns its retained record for a repeated input, so asking it
        # again cannot change an invalid review.
        attempts = 1 if getattr(self, "managed_evaluations", None) is not None else REVIEW_ATTEMPTS

        async def judged(judge: str) -> dict:
            for attempt in range(1, attempts + 1):
                try:
                    review = await self.judge_call(job, row, rubric, judge, loop)
                except Exception as error:
                    LOG.warning(
                        "Comparison %s %s review by %s failed (session %s, trace %s): %s: %s",
                        job["id"],
                        row["id"],
                        judge,
                        row.get("session_id"),
                        row.get("trace_id"),
                        type(error).__name__,
                        error,
                    )
                    return {
                        "judge": judge,
                        "status": "ERROR",
                        "error_type": type(error).__name__,
                        "usage_unknown": True,
                    }
                if review["status"] == "COMPLETED":
                    return review
                LOG.warning(
                    "Comparison %s %s review by %s was rejected, attempt %d of %d "
                    "(session %s, trace %s): %s",
                    job["id"],
                    row["id"],
                    judge,
                    attempt,
                    attempts,
                    row.get("session_id"),
                    row.get("trace_id"),
                    rejection(review, rubric, row["answer"]),
                )
                if attempt == attempts or review.get("error_type") != "InvalidReview":
                    return review
                # The rejected review stays retained, with its usage, beside the retry.
                job["raw_reviews"].setdefault(row["id"], []).append(review)
            return review

        for review in await asyncio.gather(*(judged(judge) for judge in self.judges)):
            job["raw_reviews"].setdefault(row["id"], []).append(review)
            if review["status"] == "COMPLETED":
                row["reviews"].append(review["review"])
            else:
                row["failed_reviews"] += 1
        if row["failed_reviews"] and len(row["reviews"]) < len(self.judges):
            # One reviewer's grades are not the row's grades: a lone PASS would read as agreed.
            # The retained review stays in ``reviews``; the row says it is incomplete.
            row["review_note"] = INCOMPLETE_REVIEW_NOTE
        elif row["reviews"]:
            row["grades"] = read_reviewer().agreement(row["reviews"], rubric)
        self.save(job)

    async def close(self):
        """Interrupt every running job, then shut the judge pool down without waiting.

        The Runtime sessions the jobs abandoned are asked to stop, for up to
        ``STOP_TIMEOUT_SECONDS`` and a margin. Queued judge calls are dropped; a call already
        running finishes on its worker after the loop has gone, so its usage stays unknown.
        """
        tasks = list(self.tasks.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        if self.stops:
            await asyncio.wait(set(self.stops), timeout=STOP_TIMEOUT_SECONDS + 5)
        self.judge_pool.shutdown(wait=False, cancel_futures=True)


router = APIRouter(prefix="/agenteats/agent", dependencies=[Depends(require_api_key)])


@router.get("/availability")
async def availability(request: Request):
    return {"enabled": request.app.state.live_comparisons.ready, "agent": "AgentEats Agent"}


@router.post("/comparisons", status_code=202)
async def start_comparison(payload: ComparisonRequest, request: Request):
    if not request.app.state.settings.api_key:
        raise HTTPException(503, "Live comparisons require the authenticated app relay")
    return await request.app.state.live_comparisons.start(
        payload,
        request_subject(request),
        request.headers.get("x-workshop-client-id", ""),
        request.headers.get("x-workshop-agent-token", ""),
        request.headers.get("x-workshop-agent-refresh-token", ""),
    )


@router.get("/comparisons/lab/{lab}")
async def list_comparisons(lab: str, request: Request, include: UUID | None = None):
    return request.app.state.live_comparisons.retained_for(
        request_subject(request), lab, str(include) if include else None
    )


@router.get("/fast-track/lab/{lab}")
async def list_fast_tracks(lab: str, request: Request):
    return request.app.state.live_comparisons.fast_tracks_for(request_subject(request), lab)


@router.post("/comparisons/verify")
async def verify_comparison(payload: VerifyRequest, request: Request):
    return request.app.state.live_comparisons.verify(
        str(payload.comparison_id), payload.sha256, request_subject(request)
    )


@router.get("/comparisons/{run_id}")
async def read_comparison(run_id: UUID, request: Request):
    return request.app.state.live_comparisons.get(str(run_id), request_subject(request))
