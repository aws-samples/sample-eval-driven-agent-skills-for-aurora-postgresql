#!/usr/bin/env python3
"""Package pinned JDBC dependencies, or verify and compile the live workloads.

Packaging happens before Studio publication. Event bootstrap reads the archive
from its own asset snapshot and never resolves unpinned Maven dependencies.
``install`` compiles Midweek's services and the Friday and Sunday checkout worker
into one runtime directory and lists each source, by repository path, in its
manifest.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKLOAD = ROOT / "experiments/scenarios/live-midweek"
SOURCES = (
    "experiments/scenarios/live-midweek/MidweekWorker.java",
    "experiments/scenarios/live-midweek/CheckoutProbe.java",
    "experiments/scenarios/live-midweek/TrafficDrainCheck.java",
    "experiments/scenarios/live-week/WeekCheckoutWorker.java",
)


def manifest() -> list[dict]:
    return json.loads((WORKLOAD / "dependencies.json").read_text())


def verify(data: bytes, entry: dict) -> None:
    if len(data) != entry["bytes"] or hashlib.sha256(data).hexdigest() != entry["sha256"]:
        raise ValueError(f"Dependency integrity mismatch: {entry['name']}")


def executable(name: str) -> str:
    path = shutil.which(name)
    if not path:
        raise ValueError(f"Required executable is missing: {name}")
    return path


def package(output: Path) -> None:
    payloads = []
    for entry in manifest():
        if not entry["url"].startswith("https://repo.maven.apache.org/maven2/"):
            raise ValueError("Only the pinned Maven repository is allowed")
        with urllib.request.urlopen(entry["url"], timeout=60) as response:  # noqa: S310 - HTTPS allowlist above
            data = response.read(entry["bytes"] + 1)
        verify(data, entry)
        payloads.append((entry["name"], data))
    output.parent.mkdir(parents=True, exist_ok=True)
    handle, name = tempfile.mkstemp(prefix=".midweek-jdbc-", dir=output.parent)
    os.close(handle)
    temporary = Path(name)
    try:
        with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for name, data in sorted(payloads):
                info = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = 0o100644 << 16
                archive.writestr(info, data)
        os.replace(temporary, output)
    finally:
        temporary.unlink(missing_ok=True)
    print(f"Packaged {len(payloads)} checksum-verified dependencies: {output}")


def install(archive_path: Path, destination: Path) -> None:
    entries = manifest()
    with zipfile.ZipFile(archive_path) as archive:
        if sorted(archive.namelist()) != sorted(entry["name"] for entry in entries):
            raise ValueError("The JDBC archive must contain exactly the pinned dependency files")
        payloads = []
        for entry in entries:
            if Path(entry["name"]).name != entry["name"]:
                raise ValueError("Dependency paths must be simple filenames")
            data = archive.read(entry["name"])
            verify(data, entry)
            payloads.append((entry["name"], data))
    version = subprocess.run(  # noqa: S603 - resolved tool, fixed arguments
        [executable("java"), "-version"], capture_output=True, text=True, check=True
    )
    if not re.search(r'version "21\.', version.stderr + version.stdout):
        raise ValueError("The live Midweek workload requires Java 21")
    destination.mkdir(parents=True, exist_ok=True)
    for name, data in payloads:
        (destination / name).write_bytes(data)
    classpath = os.pathsep.join(str(destination / entry["name"]) for entry in entries)
    subprocess.run(  # noqa: S603 - verified jars and repository-owned Java sources
        [
            executable("javac"),
            "-cp",
            classpath,
            "-d",
            str(destination),
            *(str(ROOT / name) for name in SOURCES),
        ],
        check=True,
    )
    subprocess.run(  # noqa: S603 - verified jars and repository-owned Java sources
        [executable("java"), "-cp", str(destination) + os.pathsep + classpath, "TrafficDrainCheck"],
        check=True,
    )
    identity = {
        "sources": {
            name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in SOURCES
        },
        "dependencies": {entry["name"]: entry["sha256"] for entry in entries},
        "java": (version.stderr + version.stdout).splitlines()[0],
    }
    (destination / "runtime-manifest.json").write_text(json.dumps(identity, indent=2) + "\n")
    print("Live Midweek runtime verified, compiled, and drain-tested.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    pack = commands.add_parser("package")
    pack.add_argument("--output", type=Path, required=True)
    setup = commands.add_parser("install")
    setup.add_argument("--archive", type=Path, required=True)
    setup.add_argument("--destination", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "package":
        package(args.output.resolve())
    else:
        install(args.archive.resolve(), args.destination.resolve())


if __name__ == "__main__":
    main()
