"""Evaluate one submitted function inside the OS sandbox built by exercises/sandbox.py.

Only a copied submission and the trusted proof helper are importable. Before participant
code is imported, hard limits bound CPU time, output size and open files; Linux additionally
bounds memory and prohibits processes/threads. macOS denies child processes through Seatbelt
but has no equivalent memory hard limit. The parent kills the process group on timeout.
Linux bubblewrap ends the PID namespace if its parent dies; the macOS watchdog covers parent
loss. The sandbox denies host files and networking on both platforms.

stdin is one JSON evidence object. stdout is exactly one result line: returned bool/null,
or an exception type and message. Participant print output goes to bounded stderr. Missing
results, nonzero exits and timeouts cannot pass.
"""

from __future__ import annotations

import json
import math
import os
import resource
import runpy
import signal
import sys
import threading
import time

WATCH_INTERVAL_SECONDS = 0.2
GRACE_SECONDS = 5


def _message(error: BaseException) -> str:
    try:
        return str(error)
    except KeyboardInterrupt:
        raise
    except BaseException:  # an exception whose str() fails is still reported by type
        return "<message could not be printed>"


def _watch(parent: int, deadline: float) -> None:
    while os.getppid() == parent and time.monotonic() < deadline:
        time.sleep(WATCH_INTERVAL_SECONDS)
    os.killpg(os.getpgid(0), signal.SIGKILL)


def _start_watchdog(timeout: float) -> None:
    """Kill this process group if the lane goes away or overstays its own timeout."""
    if os.getpgid(0) != os.getpid():  # only the leader of its own group may end the group
        return
    deadline = time.monotonic() + timeout + GRACE_SECONDS
    threading.Thread(target=_watch, args=(os.getppid(), deadline), daemon=True).start()


#: Linux memory bounds. Midweek's evidence lists every order ID twice, so the child grows with
#: the run, which lasts four hours at most. In CI a 600,000-order run fitted the earlier 256 MiB
#: data bound (15 November 2026); a four-hour run was not measured against it, so the bound has
#: margin for one. It stays below 1 GiB so a 1 GiB allocation still fails.
DATA_LIMIT_BYTES = 805_306_368
ADDRESS_SPACE_LIMIT_BYTES = 1_610_612_736


def hard_limits(platform: str, timeout: float) -> dict[int, int]:
    """The resource limits the child sets before it imports participant code."""
    limits = {
        resource.RLIMIT_CPU: math.ceil(timeout) + 1,
        resource.RLIMIT_FSIZE: 1_048_576,
        resource.RLIMIT_NOFILE: 32,
        resource.RLIMIT_CORE: 0,
    }
    if platform == "linux":
        limits[resource.RLIMIT_DATA] = DATA_LIMIT_BYTES
        limits[resource.RLIMIT_AS] = ADDRESS_SPACE_LIMIT_BYTES
        limits[resource.RLIMIT_NPROC] = 0
    return limits


def main() -> int:
    """Evaluate once and write the one result line; the exit status is 0 when it was written."""
    evaluator, backend, timeout = sys.argv[1], sys.argv[2], float(sys.argv[3])
    function = sys.argv[4] if len(sys.argv) > 4 else "recovered"
    # Hard limits are applied before importing any participant code and cannot be raised by it.
    limits = hard_limits(sys.platform, timeout)
    for kind, limit in limits.items():
        _, hard = resource.getrlimit(kind)
        if hard != resource.RLIM_INFINITY:
            limit = min(limit, hard)
        resource.setrlimit(kind, (limit, limit))
    if sys.platform != "linux":
        _start_watchdog(timeout)
    sys.path.insert(0, backend)
    raw = sys.stdin.read()
    evidence = json.loads(raw)
    channel, sys.stdout = sys.stdout, sys.stderr
    report: dict[str, object]
    try:
        outcome = runpy.run_path(evaluator)[function](evidence)
    except BaseException as error:  # the participant's failure, reported by type and text
        report = {"raised": type(error).__name__, "message": _message(error)}
    else:
        report = {"returned": outcome if isinstance(outcome, bool) else None}
    channel.write(json.dumps(report) + "\n")
    channel.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
