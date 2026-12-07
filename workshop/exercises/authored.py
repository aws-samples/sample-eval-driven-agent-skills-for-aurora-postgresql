"""Run participant Python with OS filesystem/network isolation and bounded resources."""

from __future__ import annotations

import json
import os
import signal
import subprocess
from pathlib import Path
from tempfile import TemporaryFile

from sandbox import invocation

AUTHORED_ENV = {"PATH": "/usr/bin:/bin"}


class AuthoredTimeout(ValueError):
    """Authored code ran past its limit; its whole process group was killed."""


def run_authored(path: Path, function: str, evidence: object, timeout: float) -> dict:
    """Call ``function(evidence)`` from ``path`` in a scrubbed child and return its report.

    Args:
        path: The participant's file, for example ``evaluator.py`` or ``grader.py``.
        function: The function to call, ``recovered`` or ``confirmed``.
        evidence: JSON-serialisable evidence; the function gets its own parsed copy.
        timeout: Seconds before the child's process group is killed.

    Returns:
        ``{"returned": bool | None}`` (None for a non-bool), ``{"raised": type, "message":
        text}``, or ``{"failed": text}`` when the child exited with a nonzero status or
        without one result line.

    Raises:
        AuthoredTimeout: The child outlived ``timeout``.
    """
    with invocation(path, function, timeout) as (command, scratch):
        return _run(command, scratch, evidence, timeout)


def _run(command: list[str], scratch: Path, evidence: object, timeout: float) -> dict:
    # Regular output files are subject to the child's hard file-size limit. Pipes would let
    # arbitrary print output consume unbounded memory in the parent before the timeout.
    with TemporaryFile() as output, TemporaryFile() as errors:
        return _wait(command, scratch, evidence, timeout, output, errors)


def _wait(command, scratch, evidence, timeout, output, errors) -> dict:
    child = subprocess.Popen(  # noqa: S603 - this interpreter and a repository-owned runner
        command,
        stdin=subprocess.PIPE,
        stdout=output,
        stderr=errors,
        env=AUTHORED_ENV,
        start_new_session=True,
        cwd=scratch,
    )
    try:
        child.communicate(json.dumps(evidence).encode(), timeout)
    except subprocess.TimeoutExpired:
        raise AuthoredTimeout(f"Authored Python ran longer than {timeout:g} s") from None
    finally:
        try:
            os.killpg(child.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        child.wait()
    output.seek(0)
    return parse_report(output.read(1_048_577), child.returncode)


def parse_report(output: bytes, status: int) -> dict:
    """Accept exactly one well-formed result line from a child that exited with status 0.

    ``gate_child.py`` exits 0 once it wrote its line, so a nonzero status (an ``atexit`` hook
    that exits, a signal) is a failure whatever was printed, as live recovery treats it.
    """
    if status < 0:
        return {"failed": f"was ended by signal {-status}"}
    if status != 0:
        return {"failed": f"exited with status {status}"}
    try:
        lines = output.decode().splitlines()
        report = json.loads(lines[0]) if len(lines) == 1 else None
    except (UnicodeDecodeError, ValueError):
        report = None
    if isinstance(report, dict) and set(report) == {"returned"}:
        if report["returned"] is None or type(report["returned"]) is bool:
            return report
    if isinstance(report, dict) and set(report) == {"raised", "message"}:
        if all(isinstance(value, str) for value in report.values()):
            return report
    return {"failed": "ended without one result line"}
