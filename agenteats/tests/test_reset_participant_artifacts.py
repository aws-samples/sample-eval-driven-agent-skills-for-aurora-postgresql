"""The workshop reset restores every current participant task, not only legacy cases."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
LOADER = REPO_ROOT / "scripts/load-checkpoint.sh"
RESET = REPO_ROOT / "scripts/reset-participant-artifacts.py"


def _copy(relative: str, root: Path) -> None:
    source = REPO_ROOT / relative
    target = root / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, target)


def test_reset_restores_two_repair_starters_and_a_complete_capstone(
    tmp_path: Path,
) -> None:
    for relative in (
        "agenteats/agenteats/evaluation/participant.py",
        "skills/connection-and-session/SKILL.md",
        "skills/vacuum-analysis/SKILL.md",
        "checkpoints/01_defect_evidence_evaluator.py",
        "checkpoints/02_connection_and_session_skill.md",
        "checkpoints/03_horizon_scope.txt",
    ):
        _copy(relative, tmp_path)

    env = {**os.environ, "WORKSHOP_ROOT": str(tmp_path)}
    subprocess.run(  # noqa: S603 - fixed repository script with controlled arguments
        [str(LOADER), "3", "--with-prior"],
        check=True,
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
    )

    subprocess.run(  # noqa: S603 - current interpreter and fixed repository script
        [sys.executable, str(RESET), "--root", str(tmp_path)],
        check=True,
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
    )

    participant = (tmp_path / "agenteats/agenteats/evaluation/participant.py").read_text()
    connection = (tmp_path / "skills/connection-and-session/SKILL.md").read_text()
    vacuum = (tmp_path / "skills/vacuum-analysis/SKILL.md").read_text()

    assert "raise NotImplementedError" in participant
    assert (
        ".venv/bin/python -m pytest agenteats/acceptance/test_midweek_evaluator.py -v"
        in participant
    )
    assert "-k midweek_evaluator" not in participant
    assert "from agenteats.policy import CONTROL_PLANE_ACTIONS" not in participant
    assert '_CENSUS_TOOLS = ("db.top_sql", "db.index_usage")' not in participant
    assert connection.count("TODO(task 2") == 2
    assert "Classify by conjunction, never by one signal" not in connection
    assert 'affected_role = "TODO"' in connection
    assert "requires_backend_xid = false" in connection
    assert 'proposal_target = "TODO"' in connection
    assert "instances: cluster-wide" in vacuum
    assert "reader_holders: accounted" in vacuum
    assert "TODO(task 3 - horizon coverage)" not in vacuum


def test_workshop_reset_invokes_the_current_participant_reset() -> None:
    reset_source = (REPO_ROOT / "scripts/reset-workshop-state.sh").read_text()
    assert 'reset-participant-artifacts.py" --root "$ROOT"' in reset_source
