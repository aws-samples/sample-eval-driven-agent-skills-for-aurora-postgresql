"""The acceptance proof must fail on the shipped scaffold and pass on the checkpoint.

`agenteats/acceptance/` is outside the default testpaths, so nothing else in CI
would notice if the scaffold accidentally passed (the task would be empty) or the
checkpoint stopped passing (the reference would be wrong).
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
ACCEPTANCE = REPO_ROOT / "agenteats" / "acceptance" / "test_midweek_evaluator.py"


def _run_acceptance(tmp_path: Path, participant_source: str) -> subprocess.CompletedProcess[str]:
    tree = tmp_path / "agenteats" / "agenteats" / "evaluation"
    tree.mkdir(parents=True, exist_ok=True)
    (tree / "participant.py").write_text(participant_source, encoding="utf-8")
    env = {**os.environ, "PYTHONPATH": str(tmp_path / "agenteats"), "PYTHONDONTWRITEBYTECODE": "1"}
    return subprocess.run(  # noqa: S603 - current interpreter, fixed test file
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", str(ACCEPTANCE)],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
    )


def _package_copy(tmp_path: Path) -> None:
    """Copy the agenteats package so the temp tree resolves every import."""
    import shutil

    src = REPO_ROOT / "agenteats" / "agenteats"
    dst = tmp_path / "agenteats" / "agenteats"
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns("__pycache__"))


def test_the_shipped_scaffold_fails_the_acceptance_proof(tmp_path: Path) -> None:
    _package_copy(tmp_path)
    scaffold = (REPO_ROOT / "agenteats/agenteats/evaluation/participant.py").read_text()
    result = _run_acceptance(tmp_path, scaffold)
    assert result.returncode != 0, result.stdout
    assert "starter scaffold" in result.stdout


def test_the_checkpoint_passes_the_acceptance_proof(tmp_path: Path) -> None:
    _package_copy(tmp_path)
    scaffold = (REPO_ROOT / "agenteats/agenteats/evaluation/participant.py").read_text()
    checkpoint = (REPO_ROOT / "checkpoints/01_defect_evidence_evaluator.py").read_text()
    body = checkpoint[checkpoint.index("_CENSUS_TOOLS") :]
    head = scaffold[: scaffold.index("def database_change_requires_defect_evidence")]
    imports = "from agenteats.policy import CONTROL_PLANE_ACTIONS\n"
    result = _run_acceptance(tmp_path, head + imports + body)
    assert result.returncode == 0, result.stdout + result.stderr
