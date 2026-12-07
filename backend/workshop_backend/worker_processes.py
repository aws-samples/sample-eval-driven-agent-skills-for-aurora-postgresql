"""Whether the worker processes a run's ``state.json`` records still run.

``state.json`` keeps each worker as ``{"pid", "birth", "identity"}`` until ``stop`` forgets it.
A host restart or a killed worker leaves them recorded, so the record alone says nothing about
the run. A worker counts as running when its pid still runs the worker's identity argument and
has the recorded start time, as ``lane.running_workers`` decides for the command line. The
lane cannot be imported here (it needs ``workshop/live`` on the path), so this keeps its own
copy of the check and ``test_worker_processes.py`` pins the two to the same answers.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

#: Replaced in tests; ``/proc`` is Linux only.
PROC = Path("/proc")
#: Field 22 of ``/proc/<pid>/stat`` is the start time; ``split`` after the command's ")" starts
#: at field 3, so it is index 19.
BIRTH_INDEX = 19


def _stat_fields(pid: int) -> list[str] | None:
    try:
        return (PROC / str(pid) / "stat").read_text().rsplit(") ", 1)[1].split()
    except (OSError, IndexError):
        return None


def _arguments(pid: int) -> list[bytes]:
    """The process's command-line arguments; empty when it is gone or a zombie."""
    try:
        data = (PROC / str(pid) / "cmdline").read_bytes()
    except OSError:
        return []
    return [argument for argument in data.split(b"\0") if argument]


def worker_running(run: str, name: str, worker: Any) -> bool:
    """Whether one recorded worker is still the process that was launched, as the lane reads it.

    A record that is only a pid (a run from before start times were kept) has no start time
    and its identity is the worker's properties file in the run folder, so it runs while its
    pid has an argument ending ``<run>/worker-<name>.properties``. A dict record needs ``pid``,
    ``identity`` and ``birth`` (None skips the start-time check). Anything else does not run.
    """
    record: dict[str, Any]
    try:
        if isinstance(worker, int):
            record = {"pid": worker, "birth": None, "identity": f"/{run}/worker-{name}.properties"}
            suffix = True
        else:
            record, suffix = dict(worker), False
        pid, birth = int(record["pid"]), record["birth"]
        identity = record["identity"].encode()
    except (KeyError, TypeError, ValueError, AttributeError):
        return False
    arguments = _arguments(pid)
    if suffix:
        if not any(argument.endswith(identity) for argument in arguments):
            return False
    elif identity not in arguments:
        return False
    if birth is None:
        return True
    fields = _stat_fields(pid)
    return fields is not None and len(fields) > BIRTH_INDEX and fields[BIRTH_INDEX] == birth


def workers_running(run: str, pids: dict[str, Any]) -> bool:
    """Whether any worker recorded for ``run`` still runs; True where ``/proc`` cannot say.

    Outside Linux there is no process to check, and the record is all there is, so it is
    trusted as before.
    """
    if not (PROC / "self").exists():
        return True
    return any(worker_running(run, name, worker) for name, worker in pids.items())
