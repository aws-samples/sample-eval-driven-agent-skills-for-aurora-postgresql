#!/usr/bin/env python3
"""Compile the real workload sources and test request draining without AWS or a DB."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MIDWEEK = ROOT / "experiments/scenarios/live-midweek"


def main():
    home = os.environ.get("JAVA_HOME_21_X64") or os.environ.get("JAVA_HOME")
    java = str(Path(home) / "bin/java") if home else shutil.which("java")
    javac = str(Path(home) / "bin/javac") if home else shutil.which("javac")
    if not java or not javac:
        raise RuntimeError("Install JDK 21 before validating the workloads.")
    with tempfile.TemporaryDirectory(prefix="dat432-java-") as temporary:
        directory = Path(temporary)
        for item in json.loads((MIDWEEK / "dependencies.json").read_text()):
            if not item["url"].startswith("https://repo.maven.apache.org/maven2/"):
                raise ValueError("Unexpected dependency registry.")
            if Path(item["name"]).name != item["name"]:
                raise ValueError("Dependency name must be a bare filename: " + item["name"])
            with urllib.request.urlopen(item["url"], timeout=30) as response:  # noqa: S310 - registry checked above; content pinned below
                data = response.read()
            if len(data) != item["bytes"] or hashlib.sha256(data).hexdigest() != item["sha256"]:
                raise ValueError("Dependency differs from the frozen manifest: " + item["name"])
            (directory / item["name"]).write_bytes(data)
        classes = directory / "classes"
        classes.mkdir()
        sources = [
            MIDWEEK / name
            for name in ("MidweekWorker.java", "CheckoutProbe.java", "TrafficDrainCheck.java")
        ]
        sources.append(ROOT / "experiments/scenarios/live-week/WeekCheckoutWorker.java")
        sources.append(ROOT / "experiments/scenarios/live-week/PrivateStartupCheck.java")
        subprocess.run(  # noqa: S603 - fixed JDK and workload source paths
            [
                javac,
                "--release",
                "21",
                "-cp",
                str(directory / "*"),
                "-d",
                str(classes),
                *map(str, sources),
            ],
            check=True,
            timeout=90,
        )
        subprocess.run(  # noqa: S603 - compiled bounded drain check; no database connection
            [java, "-cp", str(classes) + os.pathsep + str(directory / "*"), "TrafficDrainCheck"],
            check=True,
            timeout=30,
        )
        subprocess.run(  # noqa: S603 - actual private-input reader; no database connection
            [java, "-cp", str(classes) + os.pathsep + str(directory / "*"), "PrivateStartupCheck"],
            check=True,
            timeout=30,
        )
    print("PASS: Midweek and week workload sources compile against checksum-pinned dependencies.")


if __name__ == "__main__":
    main()
