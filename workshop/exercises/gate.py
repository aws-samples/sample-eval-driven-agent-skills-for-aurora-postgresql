"""Recovery-gate practice: freeze records, suite checks and their receipts.

No AWS calls, agent invocations or database mutations. Used by ``scripts/workshop.py``
for practice and by ``promote`` for the frozen regression suite.
"""

from __future__ import annotations

import ast
import hashlib
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

LIVE = str(Path(__file__).resolve().parents[1] / "live")
if LIVE not in sys.path:
    sys.path.insert(0, LIVE)

from authored import AuthoredTimeout, run_authored  # noqa: E402
from cases import cases  # noqa: E402
from result_color import paint_result  # noqa: E402

EVALUATOR_TIMEOUT_SECONDS = 10

ENGINE_FILES = (
    "scripts/workshop.py",
    "workshop/exercises/cases.py",
    "workshop/exercises/report.py",
    "workshop/exercises/gate.py",
    "workshop/exercises/authored.py",
    "workshop/exercises/sandbox.py",
    "workshop/live/gate_child.py",
    "backend/workshop_backend/week_proof.py",
)


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def artifacts(folder: Path) -> dict[str, str]:
    return {name: digest(folder / name) for name in ("evaluator.py", "SKILL.md")}


def engine(root: Path) -> dict[str, str]:
    return {name: digest(root / name) for name in ENGINE_FILES}


def json_text(value: dict) -> str:
    """The exact text ``write_json`` writes for ``value``."""
    return json.dumps(value, indent=2) + "\n"


def write_json(path: Path, value: dict) -> None:
    """Publish a JSON record once and atomically: it appears complete, or not at all.

    The record is written to a temporary file and hard-linked into place, which fails if the
    target exists. A write that fails, for a full disk or a file size limit, removes the
    temporary file; only a process killed mid-write leaves one, hidden.
    """
    temporary = path.with_name(f".{path.name}.{uuid4().hex[:8]}.tmp")
    try:
        temporary.write_text(json_text(value))
        os.link(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def freeze(root: Path, folder: Path, scenario: str) -> Path:
    """Write an immutable freeze record and point ``current-freeze.txt`` at it."""
    frozen = folder / f"freeze-{uuid4().hex[:12]}.json"
    write_json(
        frozen,
        {"scenario": scenario, "artifacts": artifacts(folder), "engine": engine(root)},
    )
    pointer = folder / "current-freeze.txt"
    temporary = pointer.with_name(f".{pointer.name}.{uuid4().hex[:8]}.tmp")
    try:
        temporary.write_text(frozen.name + "\n")
        os.replace(temporary, pointer)
    finally:
        temporary.unlink(missing_ok=True)
    return frozen


def check_freeze(root: Path, folder: Path, scenario: str) -> Path:
    """Return the current freeze record, or raise if files changed since it was written."""
    pointer = folder / "current-freeze.txt"
    if not pointer.is_file():
        raise ValueError("Freeze your recovery check and skill before regression: run submit.")
    frozen = folder / pointer.read_text().strip()
    if frozen.parent != folder or not frozen.name.startswith("freeze-"):
        raise ValueError("Invalid freeze pointer.")
    record = json.loads(frozen.read_text())
    if record != {"scenario": scenario, "artifacts": artifacts(folder), "engine": engine(root)}:
        raise ValueError("Files changed after freeze. Keep earlier results, then run submit again.")
    return frozen


def check_loadable(path: Path) -> None:
    """Refuse an evaluator that cannot be parsed or defines no ``recovered``."""
    try:
        tree = ast.parse(path.read_text(), filename=path.name)
    except (OSError, SyntaxError, ValueError) as error:
        raise ValueError(
            f"Cannot load your recovery check: {type(error).__name__}: {error}"
        ) from error
    if not any(
        isinstance(node, ast.FunctionDef) and node.name == "recovered" for node in tree.body
    ):
        raise ValueError("Cannot load your recovery check: define recovered(evidence).")


def _outcome(evaluator: Path, case: dict) -> dict:
    row = {"case": case["name"], "expected": case["expected"]}
    try:
        report = run_authored(evaluator, "recovered", case["evidence"], EVALUATOR_TIMEOUT_SECONDS)
    except AuthoredTimeout as error:
        return {**row, "error": f"Timeout: {error}", "passed": False}
    if "returned" in report:
        actual = report["returned"]
        return {
            **row,
            "actual": repr(actual),
            "passed": type(actual) is bool and actual == case["expected"],
        }
    if "raised" in report:
        return {**row, "error": f"{report['raised']}: {report['message']}", "passed": False}
    return {**row, "error": report["failed"], "passed": False}


def run_suite(
    root: Path, folder: Path, scenario: str, suite: str, frozen: Path | None
) -> tuple[Path, dict]:
    """Run one authored suite against the participant's evaluator and retain its receipt."""
    started_artifacts, started_engine = artifacts(folder), engine(root)
    evaluator = folder / "evaluator.py"
    check_loadable(evaluator)
    outcomes = []
    for case in cases(scenario):
        if case["suite"] != suite:
            continue
        outcome = _outcome(evaluator, case)
        outcomes.append(outcome)
        print(paint_result(f"{'PASS' if outcome['passed'] else 'FAIL'} {case['name']}"))
    if started_artifacts != artifacts(folder) or started_engine != engine(root):
        raise ValueError("Files changed during the check. Rerun against stable files.")
    passed = all(row["passed"] for row in outcomes)
    receipt = folder / f"result-{suite}-{uuid4().hex[:12]}.json"
    record = {
        "evidence_kind": "authored_practice",
        "scenario": scenario,
        "suite": suite,
        "completed_at": datetime.now(UTC).isoformat(),
        "artifacts": artifacts(folder),
        "engine": engine(root),
        "freeze": frozen.name if frozen else None,
        "skill_semantics_evaluated": False,
        "agent_invoked": False,
        "live_recovery": False,
        "passed": passed,
        "outcomes": outcomes,
    }
    write_json(receipt, record)
    return receipt, record
