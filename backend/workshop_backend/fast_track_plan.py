"""Fast track's plan and rules: the steps, when a step's own command counts as done, why one
failed, and whether a failed one runs again.

The steps come from ``labs/fast-track.json``, the one list the host's job, the page and the
local fake host all read. Friday and Sunday only: Midweek has no fast track.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from functools import cache
from typing import TYPE_CHECKING, Any, Literal

from workshop_backend.workspace_files import LANE_LAB_FOLDER, REPO

STEPS_FILE = REPO / "labs/fast-track.json"
FAST_LABS = ("friday", "superbowl")

#: How long to wait before sending a request again after the relay refused it, as when another
#: command holds the slot.
RESEND_SECONDS = 4.0
#: How long a record the host waits for (Start incident's order, the grader's inputs) may stay
#: missing after its command settled before fast track says it cannot go on.
BLOCK_GRACE_SECONDS = 45.0
#: A failed setup step is run again by itself at most this many times, after this pause.
RETRY_MAX = 2
RETRY_PAUSE_SECONDS = 4.0
#: The agent's run is asked for again after this wait when the service refused it, at most this
#: many sends in all.
AGENT_RESEND_SECONDS = 15.0
AGENT_SENDS_MAX = 8
#: The live steps of setup that make a run: a new run starts again from the first of them.
RUN_STEP_IDS = ("start-traffic", "place-order", "start-incident")
#: The steps whose command is refused on a run an earlier attempt left behind.
NEEDS_FRESH_RUN = ("start-traffic", "start-incident")
LEFT_RUNNING = ("started", "incident")
#: The commands that end a job when they are not its own: a reset and a start over.
ENDS_THE_JOB = ("live-stop", "start-over")

Lane = Literal["live", "files", "agent"]
Phase = Literal["setup", "finish"]


@dataclass(frozen=True)
class Step:
    """One fast-track step, as ``labs/fast-track.json`` lists it for one lab."""

    id: str
    phase: Phase
    lane: Lane
    action: str | None
    card: str | None
    task: str
    text: str
    label: str
    trusts_job: bool
    after: tuple[str, ...]


@cache
def _document() -> dict[str, Any]:
    document: dict[str, Any] = json.loads(STEPS_FILE.read_text(encoding="utf-8"))
    return document


@cache
def steps_for(lab: str) -> tuple[Step, ...]:
    """The lab's steps in the order the sheet lists them.

    Raises:
        KeyError: The lab has no fast track.
    """
    entry = _document()["labs"][lab]
    lead = entry["lead"]
    return tuple(
        Step(
            id=raw["id"],
            phase=raw["phase"],
            lane=raw["lane"],
            action=raw["action"],
            card=raw["card"],
            task=raw["task"],
            text=raw["text"].replace("{lead}", lead),
            label=raw["label"].replace("{lead}", lead),
            trusts_job=raw["trusts_job"],
            after=tuple(raw["after"]),
        )
        for raw in entry["steps"]
    )


def step_name(step: Step) -> str:
    """The step's name for the card's line: its text up to the first colon, comma or full stop."""
    return re.split(r"[:,.]", step.text)[0]


def step_named(lab: str, step_id: str) -> Step:
    """One step of the lab by ID."""
    return next(item for item in steps_for(lab) if item.id == step_id)


@cache
def expected_refusal_head(lab: str) -> str | None:
    """The refuser and kind Try terminating's card expects, such as ``Refused by policy: DENIED``."""
    path = REPO / "labs" / LANE_LAB_FOLDER[lab] / "actions.json"
    cards = json.loads(path.read_text(encoding="utf-8"))["cards"]
    expected = next((c.get("expected") for c in cards if c["id"] == "try-terminate"), None)
    found = re.match(r"(Refused by [^:]+: [A-Z_]+): ", expected or "")
    return found[1] if found else None


# --- messages ----------------------------------------------------------------------------

#: The lines the document holds, read when first asked for: a host whose copy of the document is
#: missing still starts, and only fast track says why it cannot run.
_LINES = {
    "FAST_NO_TICKET": "no_ticket",
    "FAST_NOT_ONE_TICKET": "not_one_ticket",
    "FAST_EARLIER_RUN_DENIAL": "earlier_run_denial",
    "ORDER_NOT_TRIED": "order_not_tried",
    "RESTART_REASON": "restart",
    "AGENT_UNREACHABLE": "agent_unreachable",
    "AGENT_STILL_RUNNING": "agent_still_running",
    "RESET_FAILED": "reset_failed",
}
if TYPE_CHECKING:
    FAST_NO_TICKET: str
    FAST_NOT_ONE_TICKET: str
    FAST_EARLIER_RUN_DENIAL: str
    ORDER_NOT_TRIED: str
    RESTART_REASON: str
    AGENT_UNREACHABLE: str
    AGENT_STILL_RUNNING: str
    RESET_FAILED: str


def _line(key: str) -> str:
    line: str = _document()["messages"][key]
    return line


def __getattr__(name: str) -> str:
    if name in _LINES:
        return _line(_LINES[name])
    raise AttributeError(name)


def failed_line(step_id: str) -> str | None:
    """The line a step that did not end as it should falls back to, if the document has one."""
    lines: dict[str, str] = _document()["messages"]["failed"]
    return lines.get(step_id)


SIGNED_OUT = (
    "Your sign-in ended, so fast track cannot start the agent. Sign in again, then start it again."
)


def grader_record_unreadable(cli_lab: str) -> str:
    """Why a learning record that exists but cannot be read stops the solution grader."""
    return (
        "Fast track cannot read your learning record, eval-loop.json, so it will not replace a "
        "grader you may have checked. In the terminal, run .venv/bin/python scripts/workshop.py "
        f"loop {cli_lab} status, then start fast track again."
    )


GRADER_FILE_UNREADABLE = (
    "Fast track cannot read grader.py, which is over 32,000 bytes or cannot be opened, so it "
    "will not replace it. Keep grader.py under 32,000 bytes, or use the solution grader in 3 "
    "Evaluate yourself."
)


# --- outcomes ----------------------------------------------------------------------------

Outcome = Literal["ok", "failed", "running"]


def result_of(job: Mapping[str, Any] | None) -> Mapping[str, Any] | None:
    """The journal record a job carries, if any."""
    result = job.get("result") if job else None
    return result if isinstance(result, Mapping) else None


def job_outcome(
    step: Step, job: Mapping[str, Any] | None, lab: str, run: str | None
) -> Outcome | None:
    """How a step's own command ended: as it should, otherwise, or still running.

    Trying to terminate the payout job is meant to be refused, but only by the policy denial the
    card expects, recorded on this run: a failed Gateway call or an earlier run's denial is not
    it. Sunday's order after the repairs proves delivery only with its order and one kitchen
    ticket.
    """
    if job is None:
        return None
    if job["status"] == "running":
        return "running"
    result = result_of(job)
    if step.id == "try-terminate":
        head = expected_refusal_head(lab)
        refusal = (result or {}).get("policy_refusal")
        refused = (
            result is not None
            and run is not None
            and result.get("run_id") == run
            and head is not None
            and isinstance(refusal, str)
            and refusal.startswith(f"{head}: ")
        )
        return "ok" if refused else "failed"
    if step.id == "order-after-repair" and job["status"] == "completed" and lab == "superbowl":
        order = job.get("checkout")
        if not order or order.get("kitchen_tickets") != 1:
            return "failed"
    done = job["status"] == "completed" and (result or {}).get("outcome") == "done"
    return "ok" if done else "failed"


def failure(step: Step, job: Mapping[str, Any] | None, lab: str, run: str | None) -> str:
    """The plain line for a step whose command did not end as it should."""
    order = (job or {}).get("checkout")
    if (
        step.id == "order-after-repair"
        and job is not None
        and job["status"] == "completed"
        and lab == "superbowl"
    ):
        return (
            _line("no_ticket")
            if order and order.get("kitchen_tickets") == 0
            else _line("not_one_ticket")
        )
    result = result_of(job) or {}
    said = (job or {}).get("reason") or result.get("stop") or result.get("policy_refusal")
    if step.id == "try-terminate" and result and result.get("run_id") != run:
        return _line("earlier_run_denial")
    fallback = failed_line(step.id)
    if fallback:
        return said or fallback
    return said or f"{re.sub(r'[.]$', '', step.text.split(':')[0])} did not finish as it should."


# --- retries -----------------------------------------------------------------------------


@dataclass(frozen=True)
class Retry:
    """Whether a failed step runs again, and whether the run it left behind is reset first."""

    again: bool
    reset: bool = False
    why: str = ""


def retry_decision(
    step: Step,
    *,
    phase: Phase,
    job: Mapping[str, Any] | None,
    reason: str | None,
    retries: int,
    live_state: str | None,
    owns_run: bool,
) -> Retry:
    """Whether a failed step runs again by itself, and whether its run is reset first.

    Never: anything past setup (a repair or Finish changes the incident), the agent's run (which
    has its own resends), a policy refusal, a run whose lifetime ended (a new run is the
    participant's choice) and a step already run three times. A failed Start traffic or Start
    incident leaves a started run that the same command refuses, so a run fast track started is
    reset and begun again from Start traffic; a run the participant made is left alone.
    """
    if phase != "setup" or step.phase != "setup" or not step.action:
        return Retry(False, why="phase")
    result = result_of(job) or {}
    said = f"{reason or ''} {(job or {}).get('reason') or ''} {result.get('stop') or ''}"
    if result.get("policy_refusal") or re.search(r"Refused by policy", said, re.IGNORECASE):
        return Retry(False, why="policy")
    if live_state == "expired" or re.search(r"worker lifetime|\bexpired\b", said, re.IGNORECASE):
        return Retry(False, why="lifetime")
    if retries >= RETRY_MAX:
        return Retry(False, why="attempts")
    reset = step.id in NEEDS_FRESH_RUN and live_state in LEFT_RUNNING
    if reset and not owns_run:
        return Retry(False, why="not-ours")
    return Retry(True, reset=reset)
