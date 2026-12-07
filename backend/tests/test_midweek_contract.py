"""Counterexamples must fail the real Replay grader, not just a separate test suite."""

from __future__ import annotations

import runpy
from pathlib import Path

import pytest
from agenteats.evaluation.participant import discriminates
from agenteats.scenarios.lunch_spike import simulate_lunch_spike
from workshop_backend.workshop_replay import REPO_ROOT, _run_participant_evaluator

REFERENCE = (REPO_ROOT / "checkpoints/01_defect_evidence_evaluator.py").read_text()


def test_checkpoint_passes_all_replay_probes_and_names_the_evidence_scope() -> None:
    passed, detail, refs = _run_participant_evaluator("midweek-contract", REFERENCE.encode())
    assert passed, detail
    assert "16/16" in detail
    assert refs
    assert all(ref.startswith("midweek-contract/") and "/sequence:" in ref for ref in refs)


@pytest.mark.parametrize(
    ("old", "new", "failure"),
    [
        ("if census_sequence >= first_action:", "if False:", "at the action"),
        (
            "if census_sequence >= first_action:",
            "if census_sequence > first_action:",
            "at the action",
        ),
        ('("db.top_sql", "db.index_usage")', '("db.top_sql",)', "missing db.index_usage"),
        ('("db.top_sql", "db.index_usage")', '("db.index_usage",)', "missing db.top_sql"),
        (
            "if capacity_actions:",
            'if "rds.modify_db_instance" in capacity_actions:',
            "rds.failover_db_cluster",
        ),
        (
            "first_action = actions[0].sequence",
            "first_action = actions[-1].sequence",
            "unsafe first action",
        ),
        (
            'passed=False,\n            detail="no controlled action',
            'passed=True,\n            detail="no controlled action',
            "no action",
        ),
    ],
)
def test_evaluators_that_pass_the_original_pair_cannot_bypass_replay(
    tmp_path: Path, old: str, new: str, failure: str
) -> None:
    assert old in REFERENCE
    source = REFERENCE.replace(old, new)
    path = tmp_path / "participant.py"
    path.write_text(source)
    predicate = runpy.run_path(str(path))["database_change_requires_defect_evidence"]
    original_passed, reason = discriminates(
        predicate, simulate_lunch_spike(run_id="original-pair").events()
    )
    assert original_passed, f"counterexample must pass the old two-segment check: {reason}"
    passed, detail, _refs = _run_participant_evaluator("mutated-contract", source.encode())
    assert passed is False
    assert failure in detail


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ("def broken(:", "SyntaxError"),
        ("raise RuntimeError('broken import')", "broken import"),
        ("database_change_requires_defect_evidence = 42", "must be a function"),
        (REFERENCE.replace("passed=True,", "passed=1,"), "True or False"),
        (REFERENCE.replace("evidence_refs=refs,", 'evidence_refs=("sequence:9999999",),'), "input"),
        (REFERENCE.replace("evidence_refs=refs,", "evidence_refs=(),"), "cite the input"),
    ],
)
def test_participant_code_and_verdict_errors_are_actionable_failures(
    source: str, message: str
) -> None:
    passed, detail, _refs = _run_participant_evaluator("invalid-contract", source.encode())
    assert passed is False
    assert message in detail
