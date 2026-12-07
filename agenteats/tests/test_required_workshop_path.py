"""The required participant path follows the canonical scenarios and real recovery gates."""

from __future__ import annotations

import json
import runpy
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]


def gate_path(scenario: str, key: str) -> Path:
    """The lab's starter or reference gate, as its ``labs/*/lab.json`` names it."""
    for path in (REPO_ROOT / "labs").glob("*/lab.json"):
        manifest = json.loads(path.read_text())
        if manifest["lab"] == scenario:
            return REPO_ROOT / str(manifest["gate"][key]["path"])
    raise AssertionError(f"no lab manifest names {scenario}")


EXERCISES = REPO_ROOT / "docs/workshop-exercises.md"
README = REPO_ROOT / "README.md"
WORKSHOP_SETUP = REPO_ROOT / "docs/workshop-setup.md"
CASE_BANK = runpy.run_path(str(REPO_ROOT / "workshop/exercises/cases.py"))


def test_required_path_has_exactly_three_canonical_scenarios() -> None:
    contract = json.loads((REPO_ROOT / "experiments/scenarios/scenarios.json").read_text())
    assert [(s["id"], s["title"]) for s in contract["scenarios"]] == [
        ("midweek", "Midweek Munch"),
        ("friday", "Friday Frenzy"),
        ("superbowl", "Super Bowl Sunday"),
    ]
    assert list(CASE_BANK["SKILLS"]) == ["midweek", "friday", "superbowl"]
    text = EXERCISES.read_text()
    assert "Replace `midweek` with `friday` or `sunday`" in text
    for scenario in contract["scenarios"]:
        assert scenario["title"] in text
    assert "docs/workshop-exercises.md" in (REPO_ROOT / "contentspec.yaml").read_text()
    assert not (REPO_ROOT / "docs/workshop-labs.md").exists()


@pytest.mark.parametrize("scenario", ["midweek", "friday", "superbowl"])
def test_each_scenario_has_real_skill_and_discriminating_practice_and_regression(scenario) -> None:
    skill = REPO_ROOT / CASE_BANK["SKILLS"][scenario]
    assert skill.is_file() and "name:" in skill.read_text()
    cases = CASE_BANK["cases"](scenario)
    assert {case["expected"] for case in cases} == {False, True}
    reference = runpy.run_path(str(gate_path(scenario, "reference")))
    starter = runpy.run_path(str(gate_path(scenario, "starter")))
    for suite in ("practice", "regression"):
        selected = [case for case in cases if case["suite"] == suite]
        assert len(selected) >= 7
        if suite == "practice":
            assert any(case["expected"] is True for case in selected)
        assert len({case["name"] for case in selected}) == len(selected)
        for case in selected:
            assert reference["recovered"](case["evidence"]) is case["expected"], case["name"]
    assert any(starter["recovered"](case["evidence"]) is not case["expected"] for case in cases)


def test_current_roles_and_proof_boundaries_cannot_be_relabelled_as_live_execution() -> None:
    text = EXERCISES.read_text()
    normalized = " ".join(text.split())
    assert "unfinished participant code, not an agent's answer" in normalized
    assert "no AWS/model calls or database changes" in normalized
    assert "evaluates no skill semantics" in normalized
    assert "no execution authority" in normalized
    assert "independent business receipts" in normalized
    assert "authored regression" in normalized and "not a secret held-out benchmark" in normalized
    assert "Each starter fails its complete-recovery case on purpose" in normalized
    assert "recovered(evidence)" in normalized


def test_existing_cluster_upgrade_instructions_select_the_provisioned_target() -> None:
    for path in (README, WORKSHOP_SETUP):
        text = path.read_text(encoding="utf-8")
        upgrade = text.index(".venv/bin/python -m aurora_pg_scenarios.agenteats upgrade-schema")
        preflight = text.index("./scripts/preflight.sh", upgrade)
        environment = text.rfind("set -a && source .env && set +a", 0, upgrade)
        assert environment != -1, f"{path} must load the provisioned target before upgrading"
        assert upgrade < preflight, f"{path} must run the guarded preflight after upgrade"


def test_retained_mechanism_runbooks_remain_available_without_becoming_current_labs() -> None:
    maintenance = (REPO_ROOT / "docs/storefront-mechanisms.md").read_text()
    index = (REPO_ROOT / "research/runbooks/README.md").read_text()
    for name in (
        "missing-index.md",
        "connection-saturation.md",
        "vacuum-horizon-blockage.md",
        "replica-staleness.md",
        "hot-row-contention.md",
    ):
        assert (REPO_ROOT / "research/runbooks" / name).is_file()
        assert name in maintenance and name in index
    assert "earlier mechanisms current lab instructions" in maintenance
    assert "workshop-exercises.md" in maintenance
