"""Historical engineering reviews must never claim current blind grading."""

import json
from pathlib import Path

import pytest
from comparison_checks import schedule
from grade_live_midweek import evaluate

SPEC = Path(__file__).resolve().parents[1] / "live-midweek/comparison"


def _batch(tmp_path, rubric_name):
    (tmp_path / "spec").mkdir()
    (tmp_path / "spec/rubric.json").write_bytes((SPEC / rubric_name).read_bytes())
    assignments = schedule()
    (tmp_path / "protocol.json").write_text(
        json.dumps({"assignments": assignments, "comparison_protocol": "matched-live-2"})
    )
    (tmp_path / "summary.json").write_text(
        json.dumps({"cycles": [{**trial, "status": "SKIPPED"} for trial in assignments]})
    )
    return tmp_path


def test_single_engineering_review_refuses_current_blind_rubric(tmp_path):
    batch = _batch(tmp_path, "rubric.json")
    with pytest.raises(RuntimeError, match=r"blind_regrade\.py"):
        evaluate(batch)
    assert not (batch / "evaluation.json").exists()


def test_original_rubric_preserves_all_incomplete_historical_trials(tmp_path):
    batch = _batch(tmp_path, "exploratory-rubric.json")
    result = evaluate(batch)
    assert result["method"] == json.loads((SPEC / "exploratory-rubric.json").read_text())["method"]
    assert len(result["trials"]) == 6
    assert result["valid_pairs"] == 0
    assert all(trial["answer_complete"] is False for trial in result["trials"])
    assert all(arm["scheduled"] == 3 and arm["full_pass"] == 0 for arm in result["arms"].values())
