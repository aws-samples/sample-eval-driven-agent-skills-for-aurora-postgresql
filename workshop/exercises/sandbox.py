"""OS isolation for participant Python, with no unsandboxed fallback.

Linux uses bubblewrap user, mount, PID and network namespaces. Only the Python runtime,
copied exercise inputs and a bounded scratch mount are visible. macOS development uses
Seatbelt with the same read allowlist, no network and no child processes. Neither path
mounts the checkout, home directory, credentials or an existing socket.
"""

from __future__ import annotations

import json
import subprocess
import sys
import sysconfig
from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SCRATCH_BYTES = 16 * 1024 * 1024


@lru_cache(maxsize=1)
def mac_runtime_reads() -> tuple[Path, ...]:
    """Python's installation and its linked Homebrew libraries, never the whole prefix."""
    base = Path(sys.base_prefix).resolve()
    executable = Path(sys.executable).resolve()
    modules = list((Path(sysconfig.get_path("stdlib")) / "lib-dynload").glob("*.so"))
    binaries = [executable, *modules]
    framework = base / "Python"
    if framework.is_file():
        binaries.append(framework)
    result = subprocess.run(  # noqa: S603 - fixed tool and interpreter-owned binaries
        ["/usr/bin/otool", "-L", *map(str, binaries)],
        check=True,
        capture_output=True,
        text=True,
    )
    paths = {base, executable, Path("/usr/lib"), Path("/System/Library")}
    for line in result.stdout.splitlines():
        if line.startswith("\t/"):
            path = Path(line.strip().split(" (", 1)[0])
            if path.exists():
                paths.update((path, path.resolve()))
    return tuple(sorted(paths))


def mac_command(inputs: Path, scratch: Path, timeout: float, function: str) -> list[str]:
    executable = Path(sys.executable).resolve()
    app = Path(sys.base_prefix).resolve() / "Resources/Python.app/Contents/MacOS/Python"
    if app.is_file():
        executable = app
    if not Path("/usr/bin/sandbox-exec").is_file():
        raise ValueError("Python isolation is unavailable. Install the supported sandbox first.")
    reads = [*mac_runtime_reads(), inputs, Path("/dev/null"), Path("/dev/urandom")]
    rules = [
        "(version 1)",
        "(deny default)",
        "(allow file-read-metadata)",
        '(allow file-read-data (literal "/"))',
        '(allow mach-lookup (global-name "com.apple.system.opendirectoryd.libinfo"))',
        "(allow sysctl-read)",
        "(allow signal (target self))",
        f"(allow process-exec (literal {json.dumps(str(executable))}))",
        "(allow file-read* "
        + " ".join(
            f"({'subpath' if p.is_dir() else 'literal'} {json.dumps(str(p))})" for p in reads
        )
        + ")",
        f"(allow file-read* file-write* (subpath {json.dumps(str(scratch))}))",
        '(allow file-write-data (literal "/dev/null"))',
    ]
    return [
        "/usr/bin/sandbox-exec",
        "-p",
        "\n".join(rules),
        str(executable),
        "-I",
        "-S",
        "-B",
        str(inputs / "gate_child.py"),
        str(inputs / "authored.py"),
        str(inputs),
        str(timeout),
        function,
    ]


def linux_command(inputs: Path, timeout: float, function: str) -> list[str]:
    bwrap = Path("/usr/bin/bwrap")
    if not bwrap.is_file():
        raise ValueError("Python isolation needs bubblewrap. Ask the facilitator to repair setup.")
    executable = Path(sys.executable).resolve()
    command = [
        str(bwrap),
        "--unshare-all",
        "--unshare-user",
        "--die-with-parent",
        "--new-session",
        "--disable-userns",
        "--uid",
        "65534",
        "--gid",
        "65534",
        "--cap-drop",
        "ALL",
        "--clearenv",
        "--setenv",
        "PATH",
        "/usr/bin:/bin",
    ]
    paths = {executable, Path(sys.base_prefix).resolve()}
    paths.update(Path(p) for p in ("/usr/lib", "/usr/lib64", "/lib", "/lib64") if Path(p).exists())
    # Never bind /usr or /: only libraries, the interpreter and its installation when external.
    paths.discard(Path("/usr"))
    paths.discard(Path("/"))
    for path in sorted(paths):
        command += ["--ro-bind", str(path), str(path)]
    command += [
        "--ro-bind",
        str(inputs),
        "/inputs",
        "--proc",
        "/proc",
        "--dev",
        "/dev",
        "--size",
        str(SCRATCH_BYTES),
        "--tmpfs",
        "/scratch",
        "--chdir",
        "/scratch",
        str(executable),
        "-I",
        "-S",
        "-B",
        "/inputs/gate_child.py",
        "/inputs/authored.py",
        "/inputs",
        str(timeout),
        function,
    ]
    return command


@contextmanager
def invocation(path: Path, function: str, timeout: float) -> Iterator[tuple[list[str], Path]]:
    """Copy the submitted file and proof helpers into an otherwise empty execution view."""
    if function not in {"recovered", "confirmed"}:
        raise ValueError("Only the recovery check and focused grader run here.")
    with TemporaryDirectory(prefix="agenteats-check-") as directory:
        base = Path(directory).resolve()
        inputs, scratch = base / "inputs", base / "scratch"
        inputs.mkdir()
        scratch.mkdir()
        (inputs / "authored.py").write_bytes(path.read_bytes())
        (inputs / "gate_child.py").write_bytes(
            (
                HERE / "gate_child.py"
                if (HERE / "gate_child.py").is_file()
                else ROOT / "workshop/live/gate_child.py"
            ).read_bytes()
        )
        package = inputs / "workshop_backend"
        package.mkdir()
        (package / "__init__.py").write_text("")
        (package / "week_proof.py").write_bytes(
            (
                HERE / "workshop_backend/week_proof.py"
                if (HERE / "workshop_backend/week_proof.py").is_file()
                else ROOT / "backend/workshop_backend/week_proof.py"
            ).read_bytes()
        )
        if sys.platform == "linux":
            command = linux_command(inputs, timeout, function)
        elif sys.platform == "darwin":
            command = mac_command(inputs, scratch, timeout, function)
        else:
            raise ValueError(
                "This platform has no supported Python sandbox. Use the workshop host."
            )
        yield command, scratch
