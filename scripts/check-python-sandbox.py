#!/usr/bin/env python3
"""Fail setup if authored Python can access the host or cannot run a valid check.

A failure prints ``MARKER``, the observed result and the launcher's own error output, so a
failed bootstrap names its cause: the editor template's failure reason reports the marker, and
the bootstrap log keeps bubblewrap's message. The probes are synthetic, so their output is safe
to print.
"""

from __future__ import annotations

import socket
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "workshop/exercises"))
from authored import AUTHORED_ENV, AuthoredTimeout, run_authored  # noqa: E402
from sandbox import invocation  # noqa: E402

#: The fixed word a failed bootstrap's reason reports (eval-skills-code-editor.yml, signal_stack).
MARKER = "PythonSandboxUnavailable"
EVIDENCE = {"probe": True}
REFUSALS = {
    "PermissionError",
    "FileNotFoundError",
    "OSError",
    "ConnectionRefusedError",
    "BlockingIOError",
}


def probes(base: Path, port: int) -> dict[str, tuple[str, bool]]:
    """Each probe's source and whether it must return True (or be refused)."""
    host_file = base / "host-file.txt"
    host_file.write_text("a file on the host, outside the sandbox")
    checks = {
        "valid check and proof import": (
            "from workshop_backend.week_proof import checkout_proof\n"
            "def recovered(evidence): return evidence == {'probe': True}",
            True,
        ),
        "host file read denied": (
            f"def recovered(evidence): return bool(open({str(host_file)!r}).read())",
            False,
        ),
        "host file write denied": (
            f"def recovered(evidence): return bool(open({str(base / 'write')!r}, 'w'))",
            False,
        ),
        "submission write denied": (
            "def recovered(evidence): return bool(open(__file__, 'w'))",
            False,
        ),
        "network denied": (
            "import socket\ndef recovered(evidence):\n"
            f"    socket.create_connection(('127.0.0.1', {port}), timeout=1)\n    return True",
            False,
        ),
        "child process denied": (
            "import os\ndef recovered(evidence):\n"
            "    if os.fork() == 0: os._exit(0)\n    return True",
            False,
        ),
    }
    if sys.platform == "linux":
        checks["unprivileged identity and hard memory limit"] = (
            "import os, resource\ndef recovered(evidence):\n"
            "    return os.getuid() == 65534 and "
            "resource.getrlimit(resource.RLIMIT_AS) == (1610612736, 1610612736)",
            True,
        )
    return checks


def observe(path: Path) -> dict:
    """Run one probe; a launcher that cannot start is a result, not a traceback."""
    try:
        return run_authored(path, "recovered", EVIDENCE, 5)
    except (AuthoredTimeout, OSError, ValueError) as error:
        return {"failed": str(error)}


def launcher_error(path: Path) -> str:
    """Run the probe again keeping stderr, where bubblewrap says why it could not start."""
    try:
        with invocation(path, "recovered", 5) as (command, scratch):
            completed = subprocess.run(  # noqa: S603 - the sandbox's own fixed argv
                command,
                input=b'{"probe": true}',
                capture_output=True,
                cwd=scratch,
                env=AUTHORED_ENV,
                timeout=10,
                check=False,
            )
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        return str(error)
    lines = completed.stderr.decode(errors="replace").strip().splitlines()
    return " | ".join(lines[-3:]) or f"no error output (exit status {completed.returncode})"


def main() -> int:
    with (
        TemporaryDirectory(prefix="agenteats-isolation-probe-") as directory,
        socket.socket() as server,
    ):
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        base = Path(directory)
        for name, (code, expected) in probes(base, server.getsockname()[1]).items():
            path = base / "probe.py"
            path.write_text(code + "\n")
            result = observe(path)
            if expected:
                passed = result == {"returned": True}
            else:
                passed = result.get("raised") in REFUSALS
            if not passed:
                print(
                    f"FAIL {name}: {MARKER}, sandbox setup is unavailable or unsafe\n"
                    f"  observed: {result}\n  launcher: {launcher_error(path)}",
                    file=sys.stderr,
                )
                return 1
            print(f"PASS {name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
