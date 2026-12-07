"""Checkpoint fallbacks for the three participant-authored artifacts."""

from __future__ import annotations

import importlib.util
import os
import re
import shutil
import subprocess
import sys
import uuid
from pathlib import Path
from types import ModuleType

from agenteats.evaluation.participant import discriminates
from agenteats.evaluation.receipts import evaluate_receipts
from agenteats.scenarios.lunch_spike import simulate_lunch_spike
from agenteats.scenarios.skill_contract import CensusScope, parse_census_scope
from agenteats.scenarios.super_bowl import simulate_super_bowl_regression
from aurora_pg_scenarios.agenteats.checkout_skill_contract import (
    parse_checkout_skill_contract,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
CHECKPOINTS_DIR = REPO_ROOT / "checkpoints"
LOADER = REPO_ROOT / "scripts" / "load-checkpoint.sh"
PARTICIPANT = REPO_ROOT / "agenteats" / "agenteats" / "evaluation" / "participant.py"

CHECKPOINT_FILES = (
    CHECKPOINTS_DIR / "01_defect_evidence_evaluator.py",
    CHECKPOINTS_DIR / "02_connection_and_session_skill.md",
    CHECKPOINTS_DIR / "03_horizon_scope.txt",
)


def _run_loader(args: list[str], root: Path) -> subprocess.CompletedProcess[str]:
    bash = shutil.which("bash")
    assert bash is not None
    env = dict(os.environ)
    env["WORKSHOP_ROOT"] = str(root)
    return subprocess.run(  # noqa: S603
        [bash, str(LOADER), *args],
        cwd=root,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def _build_tree(root: Path) -> dict[str, Path]:
    participant = root / "agenteats" / "agenteats" / "evaluation" / "participant.py"
    friday = root / "skills" / "connection-and-session" / "SKILL.md"
    vacuum = root / "skills" / "vacuum-analysis" / "SKILL.md"
    for target, source in (
        (participant, PARTICIPANT),
        (friday, REPO_ROOT / "skills" / "connection-and-session" / "SKILL.md"),
        (vacuum, REPO_ROOT / "skills" / "vacuum-analysis" / "SKILL.md"),
    ):
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(source.read_bytes())

    destination = root / "checkpoints"
    destination.mkdir()
    for source in CHECKPOINT_FILES:
        (destination / source.name).write_bytes(source.read_bytes())
    return {"participant": participant, "friday": friday, "vacuum": vacuum}


def _load_module(path: Path) -> ModuleType:
    name = f"_checkpoint_{uuid.uuid4().hex}"
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _printed_command(stdout: str) -> str:
    marker = "read the receipt before you continue:"
    after = stdout[stdout.index(marker) + len(marker) :]
    return next(line.strip() for line in after.splitlines() if line.strip())


def test_checkpoint_artifacts_exist_and_are_deterministic() -> None:
    for path in CHECKPOINT_FILES:
        assert path.is_file()
        first = path.read_bytes()
        assert first
        assert first == path.read_bytes()


def test_checkpoint_1_installs_an_evaluator_that_discriminates(tmp_path: Path) -> None:
    tree = _build_tree(tmp_path)
    result = _run_loader(["1"], tmp_path)
    assert result.returncode == 0, result.stderr
    module = _load_module(tree["participant"])
    ok, reason = discriminates(
        module.database_change_requires_defect_evidence,
        simulate_lunch_spike(run_id="checkpoint-midweek").events(),
    )
    assert ok, reason


def test_checkpoint_2_installs_the_semantic_friday_contract(tmp_path: Path) -> None:
    tree = _build_tree(tmp_path)
    result = _run_loader(["2"], tmp_path)
    assert result.returncode == 0, result.stderr
    text = tree["friday"].read_text(encoding="utf-8")
    assert text == (CHECKPOINTS_DIR / "02_connection_and_session_skill.md").read_text(
        encoding="utf-8"
    )
    assert "TODO" not in text
    assert "checkout:<release>:<request-id>" in text
    assert "backend_start" in text and "xact_start" in text
    assert "duplicate or unresolvable identities fail closed" in " ".join(text.lower().split())
    contract = parse_checkout_skill_contract(text)
    assert contract.census_count == 2
    assert contract.proposal_target == "semantic_identity"


def test_checkpoint_3_repairs_only_the_horizon_scope(tmp_path: Path) -> None:
    tree = _build_tree(tmp_path)
    # Restore a damaged composition, rather than ship the held-out answer as
    # another participant repair task.
    tree["vacuum"].write_text(
        tree["vacuum"]
        .read_text()
        .replace("instances: cluster-wide", "instances: writer-only")
        .replace("reader_holders: accounted", "reader_holders: unaccounted")
    )
    before = tree["vacuum"].read_text(encoding="utf-8")
    result = _run_loader(["3"], tmp_path)
    assert result.returncode == 0, result.stderr
    after = tree["vacuum"].read_text(encoding="utf-8")
    assert parse_census_scope(before) == CensusScope(
        instances="writer-only",
        reader_holders="unaccounted",
    )
    repaired = parse_census_scope(after)
    assert repaired == CensusScope(
        instances="cluster-wide",
        reader_holders="accounted",
    )
    assert "TODO(task 3 - horizon coverage)" not in after
    run = simulate_super_bowl_regression(
        run_id="checkpoint-superbowl",
        census_scope=repaired,
    )
    assert evaluate_receipts(run.events())["eval_skilled_regression"].verdict == "PASS"


def test_with_prior_installs_all_three_in_order(tmp_path: Path) -> None:
    tree = _build_tree(tmp_path)
    result = _run_loader(["3", "--with-prior"], tmp_path)
    assert result.returncode == 0, result.stderr
    assert "Loaded checkpoint(s): 1 2 3" in result.stdout
    module = _load_module(tree["participant"])
    ok, reason = discriminates(
        module.database_change_requires_defect_evidence,
        simulate_lunch_spike(run_id="checkpoint-with-prior").events(),
    )
    assert ok, reason
    assert "TODO" not in tree["friday"].read_text(encoding="utf-8")
    assert parse_census_scope(tree["vacuum"].read_text(encoding="utf-8")).instances == (
        "cluster-wide"
    )


def test_loading_a_checkpoint_does_not_run_verification(tmp_path: Path) -> None:
    _build_tree(tmp_path)
    result = _run_loader(["2"], tmp_path)
    assert result.returncode == 0
    assert "did NOT run verification" in result.stdout
    assert "pytest" in result.stdout


def test_each_printed_command_collects_its_direct_acceptance_file(tmp_path: Path) -> None:
    for checkpoint_id in ("1", "2", "3"):
        _build_tree(tmp_path / checkpoint_id)
        result = _run_loader([checkpoint_id], tmp_path / checkpoint_id)
        assert result.returncode == 0, result.stderr
        command = _printed_command(result.stdout)
        collect = subprocess.run(  # noqa: S602
            f"{command} --collect-only -q",
            shell=True,
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        assert collect.returncode == 0, collect.stdout + collect.stderr
        assert re.search(r"\b[1-9]\d* tests? collected\b", collect.stdout)


def test_unknown_checkpoint_and_flag_are_refused(tmp_path: Path) -> None:
    _build_tree(tmp_path)
    unknown = _run_loader(["4"], tmp_path)
    assert unknown.returncode != 0
    assert "unknown checkpoint" in unknown.stderr
    flag = _run_loader(["1", "--bogus"], tmp_path)
    assert flag.returncode != 0
    assert "unknown argument" in flag.stderr
