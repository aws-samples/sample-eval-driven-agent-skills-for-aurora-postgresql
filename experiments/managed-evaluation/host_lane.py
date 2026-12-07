"""Run one lane verb on the rehearsal stack's Code Editor host through SSM Run Command.

The lanes need the host: its workers, its Aurora access and the participant files. The
experiment therefore drives them there and runs the comparison elsewhere. Only these verbs
are allowed, only on the instance the operator names, and each one names the run it expects
with ``--expected-run``, which the lane checks under its command lock.
"""

from __future__ import annotations

import json
import re
import shlex
import time

LABS = ("midweek", "friday", "superbowl")
VERBS = ("start", "inject", "stop")
#: The final values of ``GetCommandInvocation``'s ``Status`` in botocore's SSM model. Its
#: other values (Pending, InProgress, Delayed and Cancelling) are not final.
TERMINAL = frozenset({"Success", "Failed", "Cancelled", "TimedOut"})
#: ``RUN_ID`` of ``workshop/live/lane.py``, copied so this helper imports nothing from the
#: lanes; a test pins the two together.
RUN_ID = re.compile(r"(midweek|friday|superbowl)-\d{8}T\d{6}Z-[0-9a-f]{8}")
#: What ``--expected-run`` names when the lab has no current run (``require_expected_run``).
NO_RUN = "none"
#: The one state, besides ``incident``, in which a run may still establish its incident. Every
#: other state of ``live_status`` (none, unknown, finished, stopped, expired) is final.
WAITING = "started"
POLL_SECONDS = 20
COMMAND_POLL_SECONDS = 5
#: How long an abandoned command may take to end once cancelled, before its abort propagates.
SETTLE_SECONDS = 120


def expected_run_allowed(lab: str, expected_run: str) -> bool:
    """Whether ``expected_run`` is ``none`` or one of ``lab``'s run IDs, as the lanes accept."""
    if expected_run == NO_RUN:
        return True
    return RUN_ID.fullmatch(expected_run) is not None and expected_run.startswith(f"{lab}-")


def commands(lab: str, verb: str | None, expected_run: str | None = None) -> list[str]:
    """The shell commands for one lane verb, or for the lab's status when ``verb`` is None.

    Args:
        lab: ``midweek``, ``friday`` or ``superbowl``.
        verb: ``start``, ``inject`` or ``stop``; None for ``status <lab> --json``.
        expected_run: The run the lane must still name when it takes its command lock,
            passed as ``--expected-run``: one of the lab's run IDs, or ``none`` for no run.

    Raises:
        ValueError: The lab, verb or expected run is not one the experiment may pass.
    """
    if lab not in LABS or (verb is not None and verb not in VERBS):
        raise ValueError(f"Not an experiment lane action: {lab} {verb}")
    cli = f"live {lab} {verb}" if verb else f"status {lab} --json"
    if expected_run is not None:
        if verb is None or not expected_run_allowed(lab, expected_run):
            raise ValueError(f"Not an expected {lab} run for {verb}: {expected_run!r}")
        cli += f" --expected-run {expected_run}"
    inner = (
        "cd /workshop && set -a && . ./.env && set +a && "
        f".venv/bin/python scripts/workshop.py {cli}"
    )
    run = f"runuser -u participant -- env HOME=/home/participant bash -c {shlex.quote(inner)}"
    return ["set -eu", run]


def final_invocation(ssm, command_id: str, instance_id: str, seconds: float) -> dict | None:
    """Poll one command's invocation until its ``Status`` is final; None after ``seconds``."""
    deadline = time.monotonic() + seconds
    while True:
        time.sleep(COMMAND_POLL_SECONDS)
        try:
            result = ssm.get_command_invocation(CommandId=command_id, InstanceId=instance_id)
        except ssm.exceptions.InvocationDoesNotExist:
            result = {"Status": "Pending"}
        if result["Status"] in TERMINAL:
            return result
        if time.monotonic() > deadline:
            return None


def settle(ssm, command_id: str, instance_id: str) -> str:
    """Cancel a command this client abandoned and wait, at most ``SETTLE_SECONDS``, for its end.

    The lane's command lock refuses every other live command while one runs, the cleanup
    ``stop`` included, so the abort must not return while the command may still hold it.
    This never raises an ``Exception``: the caller re-raises the abort that led here.

    Returns:
        A note for that abort: how the command ended, or why its end is unknown.
    """
    cancel = ""
    try:
        ssm.cancel_command(CommandId=command_id, InstanceIds=[instance_id])
    except Exception as error:
        cancel = f"; cancel_command failed: {error!r}"
    try:
        result = final_invocation(ssm, command_id, instance_id, SETTLE_SECONDS)
    except Exception as error:
        return f"SSM command {command_id}'s end is unknown{cancel}; reading it failed: {error!r}"
    if result is None:
        return (
            f"SSM command {command_id} did not end within {SETTLE_SECONDS} s of the abort"
            f"{cancel}; the lane's command lock may refuse the next live command"
        )
    return f"SSM command {command_id} ended {result['Status']} after the abort{cancel}"


def run(
    ssm,
    instance_id: str,
    lab: str,
    verb: str | None,
    *,
    timeout: int = 900,
    expected_run: str | None = None,
) -> str:
    """Run one action on the host and return its standard output.

    A command this client stops waiting for, through its own deadline, an SSM error, an
    interrupt or a signal's ``SystemExit``, is cancelled and awaited (``settle``) before that
    error propagates, with a note saying how the command ended.

    Raises:
        ValueError: The action or expected run is not allowed; nothing is sent.
        RuntimeError: The command did not succeed; its status details and standard error
            tail are included.
        TimeoutError: SSM did not report a final status in time.
    """
    lines = commands(lab, verb, expected_run)
    label = f"{lab} {verb or 'status'}"
    sent = ssm.send_command(
        InstanceIds=[instance_id],
        DocumentName="AWS-RunShellScript",
        Parameters={"commands": lines, "executionTimeout": [str(timeout)]},
        Comment=f"dat432-mee {label}",
    )
    command_id = sent["Command"]["CommandId"]
    try:
        result = final_invocation(ssm, command_id, instance_id, timeout + 120)
        if result is None:
            raise TimeoutError(f"{label}: SSM command {command_id} did not finish")
    except BaseException as abort:
        abort.add_note(settle(ssm, command_id, instance_id))
        raise
    if result["Status"] != "Success":
        details = result.get("StatusDetails", "")
        stderr = result.get("StandardErrorContent", "")[-2000:]
        raise RuntimeError(f"{label} {result['Status']} ({details}): {stderr}")
    return result.get("StandardOutputContent", "")


def status(ssm, instance_id: str, lab: str) -> dict:
    """The lab's live status as the participant CLI prints it with ``--json``."""
    return json.loads(run(ssm, instance_id, lab, None, timeout=120))


def wait_for_incident(ssm, instance_id: str, lab: str, run_id: str, timeout: int = 900) -> dict:
    """Poll the lab's status until ``run_id`` has established its incident.

    Raises:
        RuntimeError: The lab's current run is not ``run_id``, or it is in a final state
            without an established incident.
        TimeoutError: No incident was established within ``timeout`` seconds.
    """
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        current = status(ssm, instance_id, lab)
        if current["run_id"] != run_id:
            raise RuntimeError(f"The {lab} lane's current run is {current['run_id']}, not {run_id}")
        if current["state"] == "incident":
            return current
        if current["state"] != WAITING:
            raise RuntimeError(f"The {lab} run is {current['state']}, not establishing an incident")
        time.sleep(POLL_SECONDS)
    raise TimeoutError(f"{lab}: no established incident within {timeout} s")
