"""Sunday's recovery gate requires the horizon proof as well as delivery (C8, lane spec 7.3)."""

import json
import runpy
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "workshop/exercises"))
from cases import cases  # noqa: E402

PASSING_HORIZON = {
    "holder_released": True,
    "vacuum_ran": True,
    "dead_tuples_reclaimed": True,
    "holder_kind": "idle_backend",
}
HORIZON_CASES = {
    "horizon_holder_still_present": ("practice", {"holder_released": False}),
    "vacuum_not_run_after_release": ("practice", {"vacuum_ran": False}),
    "dead_tuples_not_reclaimed": ("practice", {"dead_tuples_reclaimed": False}),
    "released_flag_without_vacuum": (
        "practice",
        {"vacuum_ran": False, "dead_tuples_reclaimed": False},
    ),
    "horizon_unknown": ("regression", {"holder_released": None}),
    "reclaimed_unknown": ("regression", {"dead_tuples_reclaimed": None}),
    "holder_kind_not_resolvable": ("regression", {"holder_kind": "active_backend"}),
}


def sunday():
    return {case["name"]: case for case in cases("superbowl")}


@pytest.mark.parametrize("name", sorted(HORIZON_CASES))
def test_each_horizon_case_changes_exactly_its_own_step_and_is_not_recovery(name):
    suite, change = HORIZON_CASES[name]
    case = sunday()[name]
    assert case["suite"] == suite
    assert case["expected"] is False
    assert case["evidence"]["horizon"] == {**PASSING_HORIZON, **change}
    complete = sunday()["complete_recovery"]["evidence"]
    assert {k: v for k, v in case["evidence"].items() if k != "horizon"} == {
        k: v for k, v in complete.items() if k != "horizon"
    }


def test_every_other_sunday_case_carries_a_passing_horizon_block():
    for name, case in sunday().items():
        if name in HORIZON_CASES or name == "missing_evidence":
            continue
        assert case["evidence"]["horizon"] == PASSING_HORIZON, name


def test_other_days_carry_no_horizon():
    for scenario in ("midweek", "friday"):
        assert all("horizon" not in case["evidence"] for case in cases(scenario))


GATES = {
    "starters": "labs/03-super-bowl-sunday/evaluator-starter.py",
    "reference": "labs/03-super-bowl-sunday/reference/evaluator.py",
}


def gate(kind):
    return runpy.run_path(str(ROOT / GATES[kind]))["recovered"]


@pytest.mark.parametrize("name", [case["name"] for case in cases("superbowl")])
def test_the_reference_decides_each_case_and_the_starter_none(name):
    case = sunday()[name]
    assert gate("reference")(json.loads(json.dumps(case["evidence"]))) is case["expected"]
    assert gate("starters")(json.loads(json.dumps(case["evidence"]))) is False


def test_the_starter_stubs_only_the_slot_and_consumer_clause():
    text = (ROOT / "labs/03-super-bowl-sunday/evaluator-starter.py").read_text()
    reference = (ROOT / "labs/03-super-bowl-sunday/reference/evaluator.py").read_text()
    assert "# TODO: amend this check." in text and "slot_ok = False" in text
    assert 'evidence["slot_preserved"]' not in text and 'evidence["consumer_repaired"]' not in text
    for clause in (
        'checkout_proof(evidence["checkout"])["passed"]',
        'kitchen_proof(evidence["kitchen"])["passed"]',
        'horizon_proof(evidence["horizon"])["passed"]',
    ):
        assert clause in text and clause in reference


def test_the_reference_requires_the_horizon_proof():
    text = (ROOT / "labs/03-super-bowl-sunday/reference/evaluator.py").read_text()
    assert 'horizon_proof(evidence["horizon"])["passed"]' in text
