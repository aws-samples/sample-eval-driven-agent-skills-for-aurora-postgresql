"""Run the Incident Lab's actions: registered commands, exactly as the terminal runs them.

``REGISTRY[lab][action]`` gives, for every action in the click path (design section 4.5), the
command's arguments (never a shell), the live states it may start from, whether it binds
``--expected-run`` to the run the participant saw, its time limit, its environment and its
parameters. Live verbs reach AWS and Aurora, so they run with the operator's environment, as
the terminal does. Every other action runs with a scrubbed environment: ``PATH`` (the value
``workshop/exercises/authored.py`` gives authored code), ``AGENTEATS_COMPARISON_DIR`` when the
backend has it, and the request ID. Only ``loop-decide`` and ``loop-compare`` take parameters,
``loop-compare`` one optional ``comparison``. ``solution``,
``solution-grader``, which Friday's and Sunday's fast track also runs, and their fast-track
``solution-skill`` and ``solution-evaluator`` are actions, but only behind the page's own
confirmation (design section 4.6): they save each participant file they replace
(``SKILL.md``, ``evaluator.py``, ``grader.py``) as ``*.before-solution-<id>.*`` first, so
pressing one loses nothing.

The relay keeps every guarantee of the customer controls it replaced: the app relay's
verified Cognito participant on a single-participant host; a durable request record in
``my-work/.lab-actions/`` before the command starts; no second execution of a request ID,
even after a lost response or a backend restart; ``--expected-run`` checked by the CLI under
its command lock; and one command per lab in each slot (``Slot``), so a command that touches
only the participant's files, such as ``check`` or ``loop freeze``, runs beside a live one such
as ``inject``, and ``lint`` beside both. A refusal for a held slot names the action that holds
it when this process runs it (``Busy``). An answer is
built from the run journal record the command wrote (``run_journal``) and, for the Customer
impact actions, the run's recorded state; without its record a command is never completed.
Command output is withheld. The one exception is a refusal's own line, returned as
``reason`` only when it passes the receipt free-text rules: the journal record's ``stop`` or
Policy refusal, or, with no record and exit code 2, the last ``STOP:`` line of stderr.
"""

from __future__ import annotations

import asyncio
import fcntl
import hashlib
import json
import logging
import os
import re
import stat
import sys
import unicodedata
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from workshop_backend import run_journal
from workshop_backend.auth import require_api_key
from workshop_backend.lab_names import shown_lab
from workshop_backend.run_journal import REQUEST_VARIABLE, safe_text
from workshop_backend.workspace_files import (
    LABS,
    LANE_LAB_FOLDER,
    LANE_RUN_ID,
    REPO,
    Missing,
    Refused,
    aware_instant,
    current_run,
    directory,
    live_body,
    read_file,
    run_state,
    verified_participant,
)

LOG = logging.getLogger("workshop_backend.lab_actions")
SCRIPT = REPO / "scripts/workshop.py"
#: Every live verb's limit. A Sunday checkout the app starts waits at most 480 seconds for its
#: ticket (``superbowl_runtime.APP_TICKET_WAIT_SECONDS``), so it ends inside this.
LIVE_SECONDS = 600
#: ``check`` and ``submit``: at most 27 cases at 10 seconds each, plus the report.
SUITE_SECONDS = 600
#: ``lint`` and the eval loop: at most four grader calls at 10 seconds each.
QUICK_SECONDS = 120
#: A copy of ``authored.AUTHORED_ENV["PATH"]``: ``workshop/`` is not on the backend import path.
SCRUBBED_PATH = "/usr/bin:/bin"
#: Not secret, and ``loop compare`` reads the comparisons the backend keeps there.
PASSED_THROUGH = ("AGENTEATS_COMPARISON_DIR",)
OPEN = frozenset({"none", "stopped", "finished"})
STARTED = frozenset({"started"})
RUNNING = frozenset({"started", "incident"})
INCIDENT = frozenset({"incident"})
STOPPABLE = frozenset({"started", "incident", "expired"})
DONE = frozenset({0})
#: Exit code 1 is a result, not a refusal: a failing check, a ``NOT PROVEN`` finish, an
#: observed failed checkout or a grader that disagrees.
RESULT = frozenset({0, 1})
CHOICES = ("keep-without-skill", "revise", "withhold")
#: ``retain-baseline`` is the first choice's earlier name, which the CLI still parses.
ACCEPTED_CHOICES = (*CHOICES, "retain-baseline")
REASON_LENGTH = (25, 2_000)
#: Control characters and line or paragraph separators: a reason is one line of text.
CONTROL = frozenset({"Cc", "Zl", "Zp"})
COMPARISON_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
Expectation = Literal["started", "incident", "probe", "stopped", "finished"]
#: The relay's slots, one lease per lab each, matching the locks the CLI takes. ``command``:
#: the live run, held by every ``live`` verb and by ``loop capture``, which reads it.
#: ``authored``: the participant's own files, held by ``check``, ``submit``, ``solution`` and
#: the ``loop`` verbs, and by ``finish`` and ``capture`` too, which read or write them.
#: ``read``: ``init`` and ``lint``, which take neither CLI lock.
Slot = Literal["command", "authored", "read"]
LIVE_SLOTS: tuple[Slot, ...] = ("command",)
AUTHORED_SLOTS: tuple[Slot, ...] = ("authored",)
BOTH_SLOTS: tuple[Slot, ...] = ("command", "authored")
READ_SLOTS: tuple[Slot, ...] = ("read",)
BUSY = "Another command for this lab is running"


class Busy(HTTPException):
    """409: a slot ``act`` needs is held; ``running`` names the action holding it, if known."""

    def __init__(self, running: str | None = None) -> None:
        super().__init__(409, BUSY)
        self.running = running


@dataclass(frozen=True)
class Action:
    """One button: the fixed command it runs and the rules it runs under.

    Attributes:
        argv: The arguments after ``scripts/workshop.py``.
        states: The live states it may start from; None when the live run does not matter.
        binds_run: Passes ``--expected-run``, which the CLI checks under its command lock.
        timeout: Seconds before the command is stopped and its outcome is unknown.
        env: ``operator`` for live verbs, ``scrubbed`` for every other command.
        params: The parameters it takes, each passed as one ``--<name>=<value>`` argument.
        optional: Parameters it may also take, passed the same way when present.
        accepted: Exit codes that mean the command reached its result.
        expect: For the Customer impact actions and ``finish``, what the run must show after.
        slots: The relay slots it holds while it runs (``Slot``), matching the CLI's locks.
        binds_request: Passes ``--customer-request-id``, so the probe names this request.
    """

    argv: tuple[str, ...]
    states: frozenset[str] | None = None
    binds_run: bool = False
    timeout: int = QUICK_SECONDS
    env: Literal["operator", "scrubbed"] = "scrubbed"
    params: tuple[str, ...] = ()
    optional: tuple[str, ...] = ()
    accepted: frozenset[int] = DONE
    expect: Expectation | None = None
    slots: tuple[Slot, ...] = AUTHORED_SLOTS
    binds_request: bool = False


def live(
    lab: str,
    *verb: str,
    states: frozenset[str],
    expect: Expectation | None = None,
    accepted: frozenset[int] = DONE,
    slots: tuple[Slot, ...] = LIVE_SLOTS,
) -> Action:
    """A ``live <lab> <verb>`` action: bound to the run, the operator environment, 600 s."""
    return Action(
        ("live", shown_lab(lab), *verb),
        states,
        True,
        LIVE_SECONDS,
        "operator",
        accepted=accepted,
        expect=expect,
        slots=slots,
        binds_request=verb == ("checkout",),
    )


def common(lab: str) -> dict[str, Action]:
    """The actions every lab shares: Customer impact, finish, authoring and the eval loop.

    ``init`` takes no lock, as the CLI's ``init`` takes none: it creates the folder the lock
    lives in and keeps whatever work already exists. ``finish`` runs ``evaluator.py`` and
    ``loop capture`` writes the eval files from the live run, so both hold both slots, as does
    ``start-over``, which moves the run's files and the participant's to ``my-work/.archive/``.
    """
    return {
        "live-start": live(lab, "start", states=OPEN, expect="started"),
        "live-inject": live(lab, "inject", states=STARTED, expect="incident"),
        "live-checkout": live(lab, "checkout", states=RUNNING, expect="probe", accepted=RESULT),
        "live-stop": live(lab, "stop", states=STOPPABLE, expect="stopped"),
        "live-finish": live(
            lab, "finish", states=INCIDENT, expect="finished", accepted=RESULT, slots=BOTH_SLOTS
        ),
        "init": Action(("init", shown_lab(lab)), slots=READ_SLOTS),
        "start-over": Action(("start-over", shown_lab(lab)), slots=BOTH_SLOTS),
        "lint": Action(("lint", shown_lab(lab)), accepted=RESULT, slots=READ_SLOTS),
        "check": Action(("check", shown_lab(lab)), timeout=SUITE_SECONDS, accepted=RESULT),
        "submit": Action(("submit", shown_lab(lab)), timeout=SUITE_SECONDS, accepted=RESULT),
        "solution": Action(("solution", shown_lab(lab))),
        "solution-grader": Action(("solution", shown_lab(lab), "--only", "grader")),
        "loop-capture": Action(
            ("loop", shown_lab(lab), "capture"), states=INCIDENT, slots=BOTH_SLOTS
        ),
        "loop-freeze": Action(("loop", shown_lab(lab), "freeze")),
        "loop-calibrate": Action(("loop", shown_lab(lab), "check-grader"), accepted=RESULT),
        "loop-compare": Action(("loop", shown_lab(lab), "grade"), optional=("comparison",)),
        "loop-held-out": Action(("loop", shown_lab(lab), "reserved")),
        "loop-decide": Action(("loop", shown_lab(lab), "decide"), params=("choice", "reason")),
        "loop-export": Action(("loop", shown_lab(lab), "export")),
    }


def operate(lab: str) -> dict[str, Action]:
    """Each lab's own Operate controls and advanced-track variants (design section 4.5)."""
    if lab == "midweek":
        return {
            "live-configure": live(lab, "configure", "--services", "both", states=INCIDENT),
            "live-recycle": live(lab, "recycle", states=INCIDENT),
            "live-restart": live(lab, "restart", states=INCIDENT),
        }
    if lab == "friday":
        return {
            "live-inspect": live(lab, "inspect", states=RUNNING),
            "live-terminate-settlement": live(
                lab, "terminate", "--owner", "settlement", states=INCIDENT
            ),
            "live-checkpoint": live(lab, "checkpoint", states=INCIDENT),
            "live-contain": live(lab, "contain", states=INCIDENT),
            "live-terminate-eta": live(lab, "terminate", "--owner", "eta", states=INCIDENT),
            "live-inject-eta": live(
                lab, "inject", "--blocker", "eta", states=STARTED, expect="incident"
            ),
        }
    return {
        "live-repair-consumer": live(lab, "repair-consumer", states=INCIDENT),
        "live-release-horizon": live(lab, "release-horizon", states=INCIDENT),
        "live-vacuum": live(lab, "vacuum", states=INCIDENT),
        "live-resume-kitchen": live(lab, "resume-kitchen", states=INCIDENT),
        "live-inject-stop-kitchen": live(
            lab, "inject", "--stop-kitchen", states=STARTED, expect="incident"
        ),
    }


def fast_track(lab: str) -> dict[str, Action]:
    """The solution for one file, which Friday's and Sunday's fast track runs instead of the
    whole ``solution``: it replaces the skill and the recovery check it needs and leaves
    ``grader.py``, which only grading reads, as the participant has it."""
    if lab == "midweek":
        return {}
    return {
        "solution-skill": Action(("solution", shown_lab(lab), "--only", "skill")),
        "solution-evaluator": Action(("solution", shown_lab(lab), "--only", "evaluator")),
    }


REGISTRY: dict[str, dict[str, Action]] = {
    lab: {**common(lab), **operate(lab), **fast_track(lab)} for lab in LABS
}
#: The Customer impact controls, whose latest request the customer route reports.
CUSTOMER_ACTIONS = frozenset({"live-start", "live-inject", "live-checkout", "live-stop"})


def validate_params(action: Action, params: Mapping[str, str]) -> None:
    """Refuse parameters ``action`` does not take, or values outside their contract.

    ``choice`` is one of ``CHOICES``, or the first one's earlier name. ``reason`` holds at
    most 2,000 characters, at least 25 of them inside any surrounding whitespace, and no control character or line
    separator.

    Raises:
        ValueError: A parameter is missing, extra or outside its contract.
    """
    taken = set(action.params) | set(action.optional)
    if not set(action.params) <= set(params) <= taken:
        names = ", ".join(action.params + action.optional)
        raise ValueError(f"This action takes {names or 'no parameters'}.")
    if "comparison" in params and not COMPARISON_ID.fullmatch(params["comparison"]):
        raise ValueError("Name the comparison by the ID the page shows.")
    if "choice" in params and params["choice"] not in ACCEPTED_CHOICES:
        raise ValueError(f"Choose one of {', '.join(CHOICES)}.")
    if "reason" not in params:
        return
    reason = params["reason"]
    if not isinstance(reason, str):
        raise ValueError("Write the reason as text.")
    shortest, longest = REASON_LENGTH
    if len(reason.strip()) < shortest or len(reason) > longest:
        raise ValueError("Explain the decision in 25 to 2,000 characters.")
    if any(unicodedata.category(character) in CONTROL for character in reason):
        raise ValueError("Write the reason as one line, without control characters.")


def command(
    lab: str, name: str, root: Path, job: Mapping[str, Any], params: Mapping[str, str]
) -> list[str]:
    """The exact argument vector of action ``name``; no shell ever sees it.

    Args:
        lab: The lab.
        name: The action ID, a key of ``REGISTRY[lab]``.
        root: The participant workspace, ``my-work``.
        job: The request record; ``expected_run_id`` and ``request_id`` are read.
        params: Parameters ``validate_params`` accepted.

    Returns:
        This interpreter, ``scripts/workshop.py``, the registered arguments, the workspace,
        the run and request bindings the action takes, and one ``--<name>=<value>`` per
        parameter, so a value that starts with dashes stays a value.
    """
    action = REGISTRY[lab][name]
    argv = [sys.executable, str(SCRIPT), *action.argv, "--workspace", str(root)]
    if action.binds_run:
        argv += ["--expected-run", job["expected_run_id"] or "none"]
    if action.binds_request:
        argv += ["--customer-request-id", job["request_id"]]
    return argv + [
        f"--{key}={params[key]}" for key in (*action.params, *action.optional) if key in params
    ]


NO_BYTECODE = {"PYTHONDONTWRITEBYTECODE": "1"}


def environment(action: Action, request_id: str) -> dict[str, str]:
    """The command's whole environment, with the request ID its journal record carries."""
    if action.env == "operator":
        return {**os.environ, **NO_BYTECODE, REQUEST_VARIABLE: request_id}
    passed = {key: os.environ[key] for key in PASSED_THROUGH if key in os.environ}
    return {"PATH": SCRUBBED_PATH, **passed, **NO_BYTECODE, REQUEST_VARIABLE: request_id}


# --- the relay ---------------------------------------------------------------------------

STORE = ".lab-actions"
JOB_LIMIT = 16_384
#: The longest refusal reason returned, in characters; a longer STOP line is withheld.
REASON_LIMIT = 600
STOP_PREFIX = "STOP: "
#: The most stderr kept from a command, in bytes: the end of it, where a refusal is printed.
STDERR_KEEP = 16_384
#: The exit code of a command the CLI refused before it took its lock.
REFUSED = 2
ENV = {lab: f"WORKSHOP_LIVE_{lab.upper()}" for lab in LABS}
SHA256 = re.compile(r"[0-9a-f]{64}")
MESSAGES = {
    "running": "Command running on Code Editor.",
    "completed": "Command finished. Read the recorded result.",
    "refused": "The command did not establish its result. Read its reason before continuing.",
    "unknown": (
        "Command outcome unknown. Check the run with status in Code Editor; this request "
        "will not be executed again."
    ),
}
JOB_KEYS = frozenset(
    {
        "request_id",
        "lab",
        "action",
        "expected_run_id",
        "params_sha256",
        "status",
        "checkout",
        "reason",
        "started_at",
        "finished_at",
        "journal",
    }
)


class ActionRequest(BaseModel):
    """One button press: the request ID the browser keeps, the action and its bindings."""

    model_config = ConfigDict(extra="forbid")
    request_id: UUID
    action: str = Field(pattern=r"^[a-z][a-z0-9-]{1,63}$")
    expected_run_id: str | None
    params: dict[str, str] = Field(default_factory=dict, max_length=4)
    require_idle: bool = False


@dataclass(frozen=True)
class CommandOutcome:
    """A finished command: its exit code and, for a refusal before the lock, its STOP line.

    ``reason`` is read from stderr only for exit code 2. Once the command's own journal
    record exists, its reason comes from that record instead (see ``reason_for``).
    """

    code: int
    reason: str | None = None


@dataclass(frozen=True)
class Observed:
    """What the lab's files say once a command ended."""

    state: str
    run_id: str | None
    journal: dict[str, Any] | None
    probe: dict[str, Any] | None


async def read_tail(stream: asyncio.StreamReader | None, keep: int = STDERR_KEEP) -> bytes:
    """Read ``stream`` to its end and return only its last ``keep`` bytes."""
    tail = bytearray()
    while stream is not None and (chunk := await stream.read(65_536)):
        tail += chunk
        del tail[:-keep]
    return bytes(tail)


def refusal_reason(stderr: bytes) -> str | None:
    """The command's last ``STOP:`` line when it is safe to show, else None.

    The CLI prints each refusal as one ``STOP: <message>`` line on stderr. Only that message
    is kept, and only when it fits ``REASON_LIMIT`` and no receipt free-text class matches it:
    a path, host, endpoint, identifier or credential withholds the whole line.
    """
    lines = stderr.decode("utf-8", errors="replace").splitlines()
    stops = [line[len(STOP_PREFIX) :].strip() for line in lines if line.startswith(STOP_PREFIX)]
    return safe_text(stops[-1], REASON_LIMIT) if stops else None


def enabled(lab: str) -> bool:
    """Whether this host runs the lab's live verbs: Linux and ``WORKSHOP_LIVE_<LAB>=1``."""
    return sys.platform == "linux" and os.environ.get(ENV[lab]) == "1"


def params_digest(params: Mapping[str, str]) -> str:
    """The SHA-256 that binds a request ID to its parameters without storing the reason."""
    return hashlib.sha256(json.dumps(dict(params), sort_keys=True).encode()).hexdigest()


def probe_counts(probe: dict[str, Any], order: str) -> tuple[int, int | None] | None:
    """The probe's committed Aurora rows and kitchen tickets, or None when either is malformed."""
    rows = probe.get("database_rows")
    ids = probe.get("database_order_ids")
    if isinstance(ids, list) and all(item == order for item in ids):
        rows = len(ids)
    if type(rows) is not int or not 0 <= rows <= 10_000:
        return None
    tickets = probe.get("tickets")
    if tickets is not None and (type(tickets) is not int or not 0 <= tickets <= 10_000):
        return None
    return rows, tickets


def customer_probe(state: dict[str, Any] | None, run: str | None) -> dict[str, Any] | None:
    """Only a well-formed, current-run probe; never raw errors or private state."""
    if state is None or run is None or state.get("run_id") != run:
        return None
    probes = state.get("probes")
    if not isinstance(probes, list) or not probes or not isinstance(probes[-1], dict):
        return None
    probe = probes[-1]
    order = probe.get("order_id")
    if not isinstance(order, str) or not re.fullmatch(
        re.escape(run) + r"-[A-Za-z0-9-]{1,80}", order
    ):
        return None
    if probe.get("run_id", run) != run or probe.get("outcome") not in ("COMMITTED", "ERROR"):
        return None
    counts = probe_counts(probe, order)
    if counts is None:
        return None
    rows, tickets = counts
    stamp = aware_instant(probe.get("finished_at") or probe.get("at"))
    if stamp is None:
        return None
    sqlstate = probe.get("sqlstate")
    return {
        "run_id": run,
        "order_id": order,
        "participant_attempt": order.startswith(run + "-manual-")
        or order.startswith(run + "-probe-"),
        "outcome": probe["outcome"],
        "database_rows": rows,
        "kitchen_tickets": tickets,
        "observed_at": stamp.isoformat(),
        "sqlstate": sqlstate
        if isinstance(sqlstate, str) and re.fullmatch(r"[A-Z0-9]{5}", sqlstate)
        else None,
        "incident_phase": probe.get("incident_phase")
        if probe.get("incident_phase") in ("before", "during")
        else None,
    }


def snapshot(root: Path, lab: str) -> dict[str, Any]:
    """The customer route's answer, without its job.

    Returns the live run, its latest probe, its last twelve well-formed probes and whether
    this host runs the lab's live verbs.
    """
    status = live_body(root, lab)
    probe = None
    attempts = []
    if status["run_id"]:
        with directory(root, LANE_LAB_FOLDER[lab]) as folder:
            run = current_run(folder, lab)
            # Do not combine a status from one run with another run's evidence.
            if run is not None and run == status["run_id"]:
                state = run_state(folder, run)
                probe = customer_probe(state, run)
                if state is not None and isinstance(state.get("probes"), list):
                    for raw in state["probes"][-12:]:
                        observed = customer_probe({"run_id": run, "probes": [raw]}, run)
                        if observed is not None:
                            attempts.append(observed)
    return {
        "lab": lab,
        "live": status,
        "checkout": probe,
        "attempts": attempts,
        "controls_enabled": enabled(lab),
    }


def request_checkout(root: Path, lab: str, run: str, request_id: str) -> dict[str, Any] | None:
    """The exact button attempt, even if a terminal checkout follows it immediately."""
    with directory(root, LANE_LAB_FOLDER[lab]) as folder:
        if current_run(folder, lab) != run:
            return None
        state = run_state(folder, run)
    if state is None or state.get("run_id") != run or not isinstance(state.get("probes"), list):
        return None
    for raw in reversed(state["probes"]):
        if isinstance(raw, dict) and raw.get("customer_request_id") == request_id:
            return customer_probe({"run_id": run, "probes": [raw]}, run)
    return None


def read_job(root: Path, name: str) -> dict[str, Any] | None:
    """A JSON object from the request store, or None when it does not exist.

    Raises:
        Refused: The store or the file is a link, unreadable, too large or not an object.
    """
    try:
        with directory(root, STORE) as folder:
            data, _ = read_file(folder, name, JOB_LIMIT)
    except Missing:
        return None
    try:
        value = json.loads(data)
    except (ValueError, UnicodeDecodeError):
        raise Refused from None
    if not isinstance(value, dict):
        raise Refused
    return value


def ensure_store(root: Path) -> None:
    """Create the private request store, refusing a link in its place."""
    root.mkdir(parents=True, exist_ok=True)
    with directory(root) as parent:
        try:
            os.mkdir(STORE, mode=0o700, dir_fd=parent)
        except FileExistsError:
            pass
        with directory(STORE, at=parent):
            pass


def write_job(root: Path, name: str, value: dict[str, Any], *, exclusive: bool = False) -> None:
    """Write ``value`` durably: exclusively for a new request, else by atomic replacement."""
    ensure_store(root)
    with directory(root, STORE) as folder:
        temporary = name if exclusive else f"{uuid4()}.tmp"
        handle = os.open(
            temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=folder
        )
        try:
            with os.fdopen(handle, "w") as output:
                json.dump(value, output)
                output.flush()
                os.fsync(output.fileno())
            if not exclusive:
                os.replace(temporary, name, src_dir_fd=folder, dst_dir_fd=folder)
            os.fsync(folder)
        finally:
            if not exclusive:
                try:
                    os.unlink(temporary, dir_fd=folder)
                except FileNotFoundError:
                    pass


def command_lease(root: Path, lab: str, slot: str) -> int:
    """Hold one of the lab's slots (``Slot``) across backend processes.

    Raises:
        Busy: Another process holds the slot.
        Refused: The lease file is a link or has another name.
    """
    with directory(root, STORE) as folder:
        handle = os.open(
            f"{lab}-{slot}.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600, dir_fd=folder
        )
    try:
        info = os.fstat(handle)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise Refused
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return handle
    except BlockingIOError:
        os.close(handle)
        raise Busy from None
    except BaseException:
        os.close(handle)
        raise


def _bound_run(value: object, lab: object) -> bool:
    if value is None:
        return True
    return (
        isinstance(value, str)
        and LANE_RUN_ID.fullmatch(value) is not None
        and value.startswith(f"{lab}-")
    )


def _instant_or_none(value: object) -> bool:
    return value is None or aware_instant(value) is not None


def stored_job(job: object) -> dict[str, Any]:
    """A request record exactly as ``LabActions`` writes it.

    Raises:
        Refused: A key or a field differs; the store may have been edited by hand.
    """
    if not isinstance(job, dict) or set(job) != JOB_KEYS:
        raise Refused
    try:
        checks = (
            str(UUID(job["request_id"])) == job["request_id"],
            job["action"] in REGISTRY[job["lab"]],
            job["status"] in MESSAGES,
            _bound_run(job["expected_run_id"], job["lab"]),
            SHA256.fullmatch(job["params_sha256"]) is not None,
            job["reason"] is None or safe_text(job["reason"], REASON_LIMIT) == job["reason"],
            _instant_or_none(job["started_at"]) and _instant_or_none(job["finished_at"]),
            job["journal"] is None or run_journal.RECORD_NAME.fullmatch(job["journal"]),
            job["checkout"] is None or isinstance(job["checkout"], dict),
        )
    except (KeyError, TypeError, ValueError, AttributeError):
        raise Refused from None
    if not all(checks):
        raise Refused
    return job


def saved_checkout(saved: object) -> dict[str, Any] | None:
    """A stored button probe, checked again as ``customer_probe`` checks a fresh one.

    Raises:
        Refused: It is not a probe this module stored.
    """
    if saved is None:
        return None
    if not isinstance(saved, dict):
        raise Refused
    run = saved.get("run_id")
    if not isinstance(run, str) or LANE_RUN_ID.fullmatch(run) is None:
        raise Refused
    probe = {
        **saved,
        "finished_at": saved.get("observed_at"),
        "tickets": saved.get("kitchen_tickets"),
    }
    checked = customer_probe({"run_id": run, "probes": [probe]}, run)
    if checked is None:
        raise Refused
    return checked


def present(root: Path, job: dict[str, Any]) -> dict[str, Any]:
    """The request as the app may see it: a fixed message, a safe reason, the re-checked
    probe and the projected journal record its command wrote.

    A journal record that is gone or unreadable leaves ``result`` empty and the settled
    status as recorded: the participant's own files cannot unsettle a request.

    Raises:
        Refused: The request's own record is not what this module writes.
    """
    stored_job(job)
    result = None
    if job["journal"] is not None:
        with directory(root, LANE_LAB_FOLDER[job["lab"]]) as folder:
            try:
                result = run_journal.named_record(folder, job["journal"])
            except (Missing, Refused):
                result = None
    started, finished = aware_instant(job["started_at"]), aware_instant(job["finished_at"])
    return {
        "request_id": job["request_id"],
        "action": job["action"],
        "expected_run_id": job["expected_run_id"],
        "status": job["status"],
        "message": MESSAGES[job["status"]],
        "checkout": saved_checkout(job["checkout"]),
        "reason": job["reason"],
        "started_at": started.isoformat() if started else None,
        "finished_at": finished.isoformat() if finished else None,
        "result": result,
    }


def admit(lab: str, body: ActionRequest) -> Action:
    """The registered action ``body`` names, once its bindings and parameters are well formed.

    Raises:
        HTTPException: 422 for an unknown action, a run binding the action does not take, a
            malformed run, or parameters outside the action's contract.
    """
    action = REGISTRY[lab].get(body.action)
    if action is None:
        raise HTTPException(422, "Unknown action for this lab")
    run = body.expected_run_id
    if body.require_idle and (body.action != "live-stop" or run is None):
        raise HTTPException(422, "An idle-run check requires a stop bound to the current run")
    if run is not None and not action.binds_run:
        raise HTTPException(422, "This action takes no expected run")
    if run is not None and (LANE_RUN_ID.fullmatch(run) is None or not run.startswith(lab + "-")):
        raise HTTPException(422, "Invalid expected run")
    try:
        validate_params(action, body.params)
    except ValueError:
        raise HTTPException(422, "Invalid action parameters") from None
    return action


def precheck(root: Path, lab: str, action: Action, expected_run: str | None) -> None:
    """Refuse before anything is recorded: a host without live controls, a changed run, or a
    live state the action does not start from.

    Raises:
        HTTPException: 403 or 409 with the fixed refusal the app relay passes through.
        Refused: The lab's run files cannot be read safely.
    """
    if action.env == "operator" and not enabled(lab):
        raise HTTPException(403, "Live controls require the provisioned Code Editor host")
    if action.states is None and not action.binds_run:
        return
    live = live_body(root, lab)
    if action.binds_run and live["run_id"] != expected_run:
        raise HTTPException(409, "The current run changed")
    if action.states is not None and live["state"] not in action.states:
        raise HTTPException(409, "Inspect the current run before this action")


def open_job(root: Path, record: dict[str, Any], slots: tuple[Slot, ...]) -> list[int]:
    """Take the lab's slot leases, then record the request durably before anything runs.

    A crash after this leaves a running record that is never replayed: its outcome is
    unknown.

    Returns:
        The leases; the caller closes them once the command ended.
    """
    ensure_store(root)
    leases: list[int] = []
    try:
        for slot in slots:
            leases.append(command_lease(root, record["lab"], slot))
        write_job(root, f"{record['request_id']}.json", record, exclusive=True)
        if record["action"] in CUSTOMER_ACTIONS:
            pointer = {"request_id": record["request_id"]}
            write_job(root, f"customer-{record['lab']}.json", pointer)
    except BaseException:
        for lease in leases:
            os.close(lease)
        raise
    return leases


def observe(root: Path, job: Mapping[str, Any]) -> Observed:
    """The request's own journal record and, for an action that reads the live run, the
    run's state and, for checkout, its probe.

    Authoring actions never read the live files, so a broken run cannot unsettle them.
    """
    lab = job["lab"]
    action = REGISTRY[lab][job["action"]]
    reads_run = action.binds_run or action.binds_request or action.expect is not None
    live: dict[str, Any] = (
        live_body(root, lab) if reads_run else {"state": "unknown", "run_id": None}
    )
    try:
        with directory(root, LANE_LAB_FOLDER[lab]) as folder:
            journal = run_journal.request_record(folder, job["request_id"])
    except Missing:
        journal = None
    probe = None
    if action.binds_request and live["run_id"] == job["expected_run_id"]:
        probe = request_checkout(root, lab, live["run_id"], job["request_id"])
    return Observed(live["state"], live["run_id"], journal, probe)


def met(action: Action, code: int, observed: Observed, same: bool) -> bool:
    """Whether the command reached its result; Customer impact also needs the run to show it."""
    if action.expect == "started":
        return code == 0 and observed.state == "started"
    if action.expect in ("incident", "stopped"):
        return code == 0 and same and observed.state == action.expect
    if action.expect == "probe":
        return code in action.accepted and same and observed.probe is not None
    if action.expect == "finished":
        return code in action.accepted and same and observed.state == "finished"
    return code in action.accepted


def settle(action: Action, code: int, observed: Observed, same: bool) -> str:
    """``completed``, ``refused`` or ``unknown`` for a command that exited with ``code``.

    Without its journal record a command never ran under the lock (exit 2: refused) or its
    outcome cannot be verified (unknown); a record whose exit code differs is unknown.
    """
    journal = observed.journal
    if journal is None or journal["exit_code"] != code:
        return "refused" if journal is None and code == 2 else "unknown"
    if met(action, code, observed, same):
        return "completed"
    return "refused" if code == 2 or action.expect is not None else "unknown"


def reason_for(outcome: CommandOutcome, observed: Observed) -> str | None:
    """The participant-safe reason a command did not complete.

    With the command's own journal record, only the CLI's in-process lines count: its
    ``STOP:`` line, else the Policy refusal line. Authored code can print to the shared stderr,
    so stderr is trusted only when no record exists and the exit code says the CLI refused
    before it took its lock, so that no authored code ran.
    """
    journal = observed.journal
    if journal is not None:
        line = journal["stop"] or journal["policy_refusal"]
        return safe_text(line, REASON_LIMIT)
    return outcome.reason if outcome.code == REFUSED else None


def conclude(
    action: Action, job: Mapping[str, Any], outcome: CommandOutcome, observed: Observed
) -> dict[str, Any]:
    """The fields a finished request's record takes."""
    status = settle(action, outcome.code, observed, observed.run_id == job["expected_run_id"])
    return {
        "status": status,
        "checkout": observed.probe if status == "completed" and action.binds_request else None,
        "reason": None if status == "completed" else reason_for(outcome, observed),
        "finished_at": datetime.now(UTC).isoformat(),
        "journal": observed.journal["name"] if observed.journal else None,
    }


class LabActions:
    """Runs registered actions: never a request twice, one command per lab in each slot."""

    def __init__(self) -> None:
        self.tasks: set[asyncio.Task[Any]] = set()
        #: The request holding each (lab, slot), and each running request's action.
        self.active: dict[tuple[str, str], str] = {}
        self.actions: dict[str, str] = {}
        self.lock = asyncio.Lock()
        #: Called with (lab, action, request ID) for each new request this process accepts, so
        #: fast track's job can end when a reset or a start over is not its own.
        self.observers: list[Callable[[str, str, str], None]] = []

    def command(self, lab: str) -> str | None:
        """The accepted command, including the interval before its subprocess takes the lock."""
        return self.actions.get(self.active.get((lab, "command"), ""))

    def owned(self, name: str) -> bool:
        """Whether this process is running request ``name`` right now.

        Its slots are released just before its ended record is written, so ownership lasts
        until that write (``actions``), not only while the slots are held.
        """
        return name in self.actions

    def read_record(self, root: Path, name: str) -> dict[str, Any] | None:
        """Request ``name``'s record, re-read once when it says running but is not ours."""
        record = read_job(root, f"{name}.json")
        if record is None:
            return None
        stored_job(record)
        if record["status"] == "running" and not self.owned(name):
            # Completion can replace the file and release ownership after this read.
            # Re-read before calling a stale running snapshot ambiguous.
            record = read_job(root, f"{name}.json")
            if record is None:
                raise Refused
            stored_job(record)
        return record

    def settled(self, record: dict[str, Any]) -> dict[str, Any]:
        """A running request this process does not own is ambiguous: unknown, never rerun."""
        if record["status"] == "running" and not self.owned(record["request_id"]):
            return {**record, "status": "unknown"}
        return record

    def job(self, root: Path, lab: str, name: str) -> dict[str, Any] | None:
        """Request ``name`` of ``lab`` as the app may see it; None when there is none."""
        record = self.read_record(root, name)
        if record is None or record["lab"] != lab:
            return None
        return present(root, self.settled(record))

    def customer_job(self, root: Path, lab: str) -> dict[str, Any] | None:
        """The latest Customer impact request of ``lab``, as the app may see it."""
        pointer = read_job(root, f"customer-{lab}.json")
        if pointer is None:
            return None
        try:
            name = str(UUID(pointer["request_id"]))
        except (KeyError, ValueError, TypeError, AttributeError):
            raise Refused from None
        record = self.read_record(root, name)
        if record is None or record["lab"] != lab:
            raise Refused
        return present(root, self.settled(record))

    def replay(
        self, root: Path, record: dict[str, Any], binding: Mapping[str, Any]
    ) -> dict[str, Any]:
        """A known request ID's answer, refusing one reused for anything else."""
        if any(record[key] != value for key, value in binding.items()):
            raise HTTPException(409, "This request ID belongs to a different action")
        return present(root, self.settled(record))

    async def submit(
        self,
        root: Path,
        lab: str,
        body: ActionRequest,
        before_start: Callable[[], None] | None = None,
    ) -> dict[str, Any]:
        """Record and start one action, or answer a known request ID without rerunning it.

        A caller cancelled meanwhile (Stop fast track) does not cancel the acceptance: its leases
        are taken in a thread that finishes anyway, and with nobody to release them the lab's
        slots would stay held until the backend restarts.
        """
        accepting = asyncio.create_task(self._accept(root, lab, body, before_start))
        self.tasks.add(accepting)
        accepting.add_done_callback(self.tasks.discard)
        return await asyncio.shield(accepting)

    async def _accept(
        self,
        root: Path,
        lab: str,
        body: ActionRequest,
        before_start: Callable[[], None] | None,
    ) -> dict[str, Any]:
        """``submit``'s work, run to its end once begun."""
        action = admit(lab, body)
        name = str(body.request_id)
        binding = {
            "lab": lab,
            "action": body.action,
            "expected_run_id": body.expected_run_id,
            "params_sha256": params_digest(
                {**body.params, "require_idle": "true"} if body.require_idle else body.params
            ),
        }
        async with self.lock:
            existing = await asyncio.to_thread(self.read_record, root, name)
            if existing is not None:
                return await asyncio.to_thread(self.replay, root, existing, binding)
            if before_start is not None:
                before_start()
            held = [self.active[(lab, slot)] for slot in action.slots if (lab, slot) in self.active]
            if held:
                raise Busy(self.actions.get(held[0]))
            await asyncio.to_thread(precheck, root, lab, action, body.expected_run_id)
            record = {
                **binding,
                "request_id": name,
                "status": "running",
                "checkout": None,
                "reason": None,
                "started_at": datetime.now(UTC).isoformat(),
                "finished_at": None,
                "journal": None,
            }
            leases = await asyncio.to_thread(open_job, root, record, action.slots)
            for slot in action.slots:
                self.active[(lab, slot)] = name
            self.actions[name] = body.action
            for observer in self.observers:
                try:
                    observer(lab, body.action, name)
                except Exception:
                    LOG.warning("A lab action observer failed for %s", body.action, exc_info=False)
            task = asyncio.create_task(self.execute(root, record, dict(body.params), leases))
            self.tasks.add(task)
            task.add_done_callback(self.tasks.discard)
            return present(root, record)

    async def run_command(
        self, root: Path, job: Mapping[str, Any], params: Mapping[str, str]
    ) -> CommandOutcome:
        """Run the job's registered command; keep only its exit code and safe refusal."""
        action = REGISTRY[job["lab"]][job["action"]]
        process = await asyncio.create_subprocess_exec(
            *command(job["lab"], job["action"], root, job, params),
            cwd=REPO,
            env=environment(action, job["request_id"]),
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            stderr, _ = await asyncio.wait_for(
                asyncio.gather(read_tail(process.stderr), process.wait()), action.timeout
            )
            code = process.returncode if process.returncode is not None else -1
            return CommandOutcome(code, refusal_reason(stderr) if code == REFUSED else None)
        finally:
            if process.returncode is None:
                process.terminate()
                try:
                    await asyncio.wait_for(process.wait(), 5)
                except TimeoutError:
                    process.kill()
                    await process.wait()

    async def execute(
        self, root: Path, job: dict[str, Any], params: dict[str, str], leases: list[int]
    ) -> None:
        """Run the command, settle the record from what it wrote, release its slots."""
        action = REGISTRY[job["lab"]][job["action"]]
        try:
            outcome = await self.run_command(root, job, params)
            observed = await asyncio.to_thread(observe, root, job)
            job.update(conclude(action, job, outcome, observed))
        except (Exception, asyncio.CancelledError):
            job.update(status="unknown", finished_at=datetime.now(UTC).isoformat())
        finally:
            # The slots are free before the record says the command ended, so a client that
            # reads the ended record and presses the next action at once never meets a slot this
            # finished command still holds (a 409 seen in CI on 22 October 2026).
            for lease in leases:
                os.close(lease)
            for slot in action.slots:
                self.active.pop((job["lab"], slot), None)
            try:
                await asyncio.to_thread(write_job, root, f"{job['request_id']}.json", job)
            except (OSError, Refused):
                # The accepted record stays running: ambiguous, and never replayed.
                pass
            finally:
                self.actions.pop(job["request_id"], None)

    async def close(self) -> None:
        """Cancel running commands and wait for their cleanup."""
        for task in list(self.tasks):
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)


router = APIRouter(
    prefix="/agenteats/workspace",
    dependencies=[Depends(require_api_key), Depends(verified_participant)],
)


@router.get("/{lab}/customer")
async def read_customer(lab: str, request: Request) -> dict[str, Any]:
    """Answer the live run, its probes and the latest Customer impact job; 409 if unreadable."""
    if lab not in LABS:
        raise HTTPException(404, "Not found")
    root = request.app.state.live_comparisons.participant
    service: LabActions = request.app.state.lab_actions
    try:
        result = await asyncio.to_thread(snapshot, root, lab)
        result["job"] = await asyncio.to_thread(service.customer_job, root, lab)
        return result
    except (Missing, Refused, OSError):
        raise HTTPException(409, "The live customer evidence cannot be read safely") from None


def require_idle(request: Request, labs: set[str]) -> None:
    """Under the admission lock, protect both the full host job and independently running agents."""
    state = request.app.state
    if any(state.fast_tracks.running(lab) for lab in labs):
        raise HTTPException(409, "Fast track is still running. Return to its lab to see progress")
    if any(
        job["status"] == "RUNNING" and job["report"].get("scenario") in labs
        for job in state.live_comparisons.jobs.values()
    ):
        raise HTTPException(409, "An agent run is still running. Return to its lab to see progress")
    if any(state.lab_actions.command(lab) == "live-start" for lab in labs):
        raise HTTPException(409, "Traffic is starting. Wait for it to finish")


@router.post("/{lab}/actions", response_model=None)
async def act(lab: str, body: ActionRequest, request: Request) -> dict[str, Any] | JSONResponse:
    """Run or replay one registered action and answer its job.

    A held slot answers 409 with ``running``, the action holding it when this process runs
    it, else null; a request that cannot be recorded answers 409 too.
    """
    if lab not in LABS:
        raise HTTPException(404, "Not found")
    service: LabActions = request.app.state.lab_actions
    try:
        comparisons = request.app.state.live_comparisons
        if body.require_idle or body.action == "live-start":
            targets = {lab} if body.require_idle else set(LABS) - {lab}
            async with comparisons.admission:
                return await service.submit(
                    comparisons.participant, lab, body, lambda: require_idle(request, targets)
                )
        return await service.submit(comparisons.participant, lab, body)
    except Busy as busy:
        return JSONResponse({"detail": BUSY, "running": busy.running}, status_code=409)
    except (Missing, Refused, OSError):
        raise HTTPException(409, "The action could not be recorded safely") from None


@router.get("/{lab}/actions/{request_id}")
async def read_action(lab: str, request_id: UUID, request: Request) -> dict[str, Any]:
    """Answer one request's job; 404 when unknown, 409 when its record is unreadable."""
    if lab not in LABS:
        raise HTTPException(404, "Not found")
    service: LabActions = request.app.state.lab_actions
    root = request.app.state.live_comparisons.participant
    try:
        job = await asyncio.to_thread(service.job, root, lab, str(request_id))
    except (Missing, Refused, OSError):
        raise HTTPException(409, "The action record cannot be read safely") from None
    if job is None:
        raise HTTPException(404, "Not found")
    return job
