"""A fast-tracked lab's exported kit passes both offline checks the Wrap-up and Key takeaways name.

Fast track writes the lab's files with the actions the app's fast-track steps run, in the
registry's own commands (`solution-skill`, `solution-grader`, `solution-evaluator`). The kit
`loop export` builds from those files must pass `python3 harness.py check` and the recovery check
with exit 0. Without the grader step the kit carries the untouched starter grader, which fails.
"""

import json
import os
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile

import pytest
from workshop_backend.lab_actions import REGISTRY

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "scripts/workshop.py"
LABS = ("friday", "superbowl")
#: What the fast-track steps run on the participant's files, in the order the steps run.
FAST_TRACK_FILES = ("solution-skill", "solution-grader", "solution-evaluator")


def workshop(workspace, *argv):
    return subprocess.run(  # noqa: S603 - fixed repository runner and registry argv
        [sys.executable, str(SCRIPT), argv[0], argv[1], "--workspace", str(workspace), *argv[2:]],
        capture_output=True,
        text=True,
        env={**os.environ, "AGENTEATS_COMPARISON_DIR": str(workspace / ".comparisons")},
        check=False,
    )


def run_action(workspace, lab, action):
    result = workshop(workspace, *REGISTRY[lab][action].argv)
    assert result.returncode == 0, f"{action}: {result.stdout}{result.stderr}"


def export_kit(workspace, lab, target):
    result = workshop(workspace, *REGISTRY[lab]["loop-export"].argv)
    assert result.returncode == 0, result.stdout + result.stderr
    (archive,) = workspace.glob("*/agent-testing-kit-*.zip")
    with ZipFile(archive) as zipped:
        zipped.extractall(target)
    archive.unlink()
    return target


def harness(kit, *args):
    # -S excludes site-packages: the kit runs with nothing of the workshop installed.
    return subprocess.run(  # noqa: S603 - fixed interpreter and the kit's own harness
        [sys.executable, "-S", "harness.py", "check", *args],
        cwd=kit,
        capture_output=True,
        text=True,
        env={"PATH": os.defpath, "PYTHONDONTWRITEBYTECODE": "1"},
        timeout=60,
        check=False,
    )


RECOVERY = ("--grader", "evaluator.py", "--function", "recovered", "--cases", "recovery-cases.json")


@pytest.mark.parametrize("lab", LABS)
def test_fast_tracked_kit_passes_both_offline_checks(tmp_path, lab):
    workspace = tmp_path / "work"
    assert workshop(workspace, "init", lab).returncode == 0
    for action in FAST_TRACK_FILES:
        run_action(workspace, lab, action)
    kit = export_kit(workspace, lab, tmp_path / "kit")
    business = harness(kit)
    assert business.returncode == 0, business.stdout + business.stderr
    assert "4 of 4 cases agreed" in business.stdout
    recovery = harness(kit, *RECOVERY)
    assert recovery.returncode == 0, recovery.stdout + recovery.stderr
    assert json.loads((kit / "manifest.json").read_text())["completed"]["grader_check"] is False


@pytest.mark.parametrize("lab", LABS)
def test_the_kit_without_the_solution_grader_fails_its_first_check(tmp_path, lab):
    """What Fast track exported before it supplied the grader."""
    workspace = tmp_path / "work"
    assert workshop(workspace, "init", lab).returncode == 0
    for action in ("solution-skill", "solution-evaluator"):
        run_action(workspace, lab, action)
    kit = export_kit(workspace, lab, tmp_path / "kit")
    business = harness(kit)
    assert business.returncode == 1, business.stdout + business.stderr
    assert "of 4 cases agreed" in business.stdout and "4 of 4" not in business.stdout
    assert harness(kit, *RECOVERY).returncode == 0
