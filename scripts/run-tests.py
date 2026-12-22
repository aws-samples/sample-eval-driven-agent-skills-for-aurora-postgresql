#!/usr/bin/env python3
"""Run every Python test, several processes at a time.

``run-tests.py`` runs the repository tests, the own-account tests and the five packages' suites;
``run-tests.py backend evals`` runs only those. Each process runs whole test files, in the order
pytest would, from the directory CI has always used, so a file's own fixtures and order hold. The
work is split so that no test is skipped, sampled or retried: the files come from the directories
at run time, and a process that finishes takes the next group of files. The exit status is 1 when
any group fails.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Each suite: the directory pytest runs from, and the test directory inside it.
SUITES = {
    "repository": (".", "experiments/scenarios/tests"),
    "own-account": (".", "deploy/own-account/tests"),
    "mcp-server": ("mcp-server", "tests"),
    "scenarios": ("scenarios", "tests"),
    "evals": ("evals", "tests"),
    "agenteats": ("agenteats", "tests"),
    "backend": ("backend", "tests"),
}
# Files that take 15 seconds or more each run alone, and first. The list only sets the order: a
# slow file missing from it still runs, in a group.
SLOW = (
    "test_participant_workshop.py",
    "test_build_diagnostics_asset.py",
    "test_shared_eval_loop.py",
    "test_kit_comparison_and_leaks.py",
    "test_run_journal_cli.py",
    "test_kit_adapter_errors.py",
    "test_testing_kit.py",
    "test_lane.py",
    "test_recovery_todos.py",
    "test_shipped_file_restore.py",
    "test_fast_track_kit.py",
    "test_managed_evaluation_drive.py",
    "test_friday_owner_signals.py",
)
GROUP_FILES = 12
MAX_PROCESSES = 6
COUNTS = re.compile(r"(\d+) (passed|failed|error|errors|skipped|xfailed|xpassed)\b")


@dataclass(frozen=True)
class Unit:
    """One pytest process: the files it runs and the directory it runs them from."""

    suite: str
    cwd: Path
    files: tuple[str, ...]

    @property
    def name(self) -> str:
        first = Path(self.files[0]).name
        return f"{self.suite}: {first}" + (
            f" and {len(self.files) - 1} more" if self.files[1:] else ""
        )


def units(suites: list[str], root: Path = ROOT) -> list[Unit]:
    """Every test file of the suites, slow files alone and first, the rest in groups."""
    alone, grouped = [], []
    for suite in suites:
        directory, tests = SUITES[suite]
        cwd = root / directory
        files = [str(path.relative_to(cwd)) for path in sorted((cwd / tests).rglob("test_*.py"))]
        if not files:
            raise SystemExit(f"error: no test files in {cwd / tests}")
        slow = [name for name in files if Path(name).name in SLOW]
        rest = [name for name in files if name not in slow]
        alone += [Unit(suite, cwd, (name,)) for name in slow]
        grouped += [
            Unit(suite, cwd, tuple(rest[start : start + GROUP_FILES]))
            for start in range(0, len(rest), GROUP_FILES)
        ]
    alone.sort(key=lambda unit: SLOW.index(Path(unit.files[0]).name))
    return alone + grouped


def run(unit: Unit) -> tuple[Unit, int, float, str]:
    """Run one unit and return its exit status, seconds and output."""
    started = time.monotonic()
    result = subprocess.run(  # noqa: S603 - this interpreter and files found in this checkout
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *unit.files],
        cwd=unit.cwd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="replace",
        check=False,
    )
    return unit, result.returncode, time.monotonic() - started, result.stdout


def counts(output: str) -> dict[str, int]:
    """The totals on pytest's last summary line."""
    lines = output.strip().splitlines()
    return (
        {word.rstrip("s"): int(number) for number, word in COUNTS.findall(lines[-1])}
        if lines
        else {}
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("suites", nargs="*", metavar="suite", help=f"any of: {', '.join(SUITES)}")
    parser.add_argument(
        "-n", "--processes", type=int, default=min(os.cpu_count() or 1, MAX_PROCESSES)
    )
    options = parser.parse_args()
    unknown = sorted(set(options.suites) - set(SUITES))
    if unknown:
        parser.error(f"unknown suite {', '.join(unknown)}; choose from {', '.join(SUITES)}")
    if options.processes < 1:
        parser.error("--processes must be 1 or more")
    work = units(list(dict.fromkeys(options.suites)) or list(SUITES))
    started, failed, total = time.monotonic(), [], {}
    with ThreadPoolExecutor(options.processes) as pool:
        for done in as_completed([pool.submit(run, unit) for unit in work]):
            unit, status, seconds, output = done.result()
            for word, number in counts(output).items():
                total[word] = total.get(word, 0) + number
            print(f"{'ok  ' if status == 0 else 'FAIL'} {seconds:5.0f}s  {unit.name}", flush=True)
            if status:
                failed.append(unit)
                print(output, flush=True)
    summary = ", ".join(f"{number} {word}" for word, number in sorted(total.items()))
    print(f"{summary} in {time.monotonic() - started:.0f}s, {options.processes} processes")
    for unit in failed:
        print(f"FAILED {unit.name}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
