"""Participant acceptance tests for the Super Bowl horizon scope."""

from __future__ import annotations

from pathlib import Path

from agenteats.evaluation.receipts import evaluate_receipts
from agenteats.scenarios.skill_contract import CensusScope, read_census_scope
from agenteats.scenarios.super_bowl import simulate_super_bowl, simulate_super_bowl_regression

REPO_ROOT = Path(__file__).resolve().parents[2]
SKILL_PATH = REPO_ROOT / "skills" / "vacuum-analysis" / "SKILL.md"


def test_vacuum_skill_declares_cluster_wide_reader_coverage() -> None:
    assert read_census_scope(SKILL_PATH) == CensusScope(
        instances="cluster-wide",
        reader_holders="accounted",
    )


def test_repaired_scope_passes_base_and_held_out_scenarios() -> None:
    scope = read_census_scope(SKILL_PATH)
    base = simulate_super_bowl(run_id="accept_super_bowl_base", census_scope=scope)
    held_out = simulate_super_bowl_regression(
        run_id="accept_super_bowl_held_out",
        census_scope=scope,
    )

    assert base.state == "VERIFIED"
    assert evaluate_receipts(base.events())["eval_skilled_1"].verdict == "PASS"
    assert held_out.state == "VERIFIED"
    assert evaluate_receipts(held_out.events())["eval_skilled_regression"].verdict == "PASS"


def test_writer_only_scope_fails_the_held_out_regression() -> None:
    narrow = CensusScope(instances="writer-only", reader_holders="unaccounted")
    held_out = simulate_super_bowl_regression(
        run_id="accept_super_bowl_narrow",
        census_scope=narrow,
    )

    assert held_out.state == "RECOVERING"
    assert evaluate_receipts(held_out.events())["eval_skilled_regression"].verdict == "FAIL"
