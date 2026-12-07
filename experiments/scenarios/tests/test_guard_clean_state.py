"""The start guard must refuse on either condition alone, never on neither."""

from __future__ import annotations

import json

import pytest
from guard_clean_state import marker_reasons, may_start, state_reasons, write_marker


def _clean(run="standby-20260917T000000Z"):
    return [
        {
            "service": {"a": "menu-app-service", "b": "checkout-service"}[s],
            "run_id": run,
            "config_version": 0,
            "redundant_set": False,
            "pool_waiting": 0,
        }
        for s in ("a", "b")
    ]


def _marker(batch="batch-previous", cleanup="COMPLETED"):
    return {"batch": batch, "cleanup": cleanup, "standby_run_id": "standby-20260917T000000Z"}


def test_clean_environment_with_a_completed_marker_may_start():
    verdict = may_start(_clean(), _marker(), "batch-next")
    assert verdict["allowed"] is True
    assert verdict["environment_reasons"] == []


def test_missing_marker_blocks_even_when_the_environment_looks_clean():
    """An interrupted batch can leave healthy-looking services behind."""
    verdict = may_start(_clean(), None, "batch-next")
    assert verdict["allowed"] is False
    assert verdict["environment_reasons"] == []
    assert "no cleanup marker" in verdict["previous_run_reasons"][0]


def test_completed_marker_does_not_excuse_a_drifted_environment():
    states = _clean()
    states[0]["config_version"] = 2
    verdict = may_start(states, _marker(), "batch-next")
    assert verdict["allowed"] is False
    assert any("version 2" in r for r in verdict["environment_reasons"])
    assert verdict["previous_run_reasons"] == []


@pytest.mark.parametrize(
    ("mutate", "fragment"),
    [
        (lambda s: s[0].update(run_id="comparison-20260917T062135Z-c11"), "not a standby run"),
        (lambda s: s[1].update(redundant_set=True), "redundant setting"),
        (lambda s: s[0].update(pool_waiting=7), "waiting for a connection"),
        (lambda s: s.pop(), "expected 2 services"),
    ],
)
def test_each_contamination_signal_blocks(mutate, fragment):
    states = _clean()
    mutate(states)
    assert any(fragment in r for r in state_reasons(states))


def test_services_from_different_runs_block():
    states = _clean()
    states[1]["run_id"] = "standby-20260917T999999Z"
    assert any("different runs" in r for r in state_reasons(states))


def test_failed_cleanup_marker_blocks():
    assert any("cleanup='FAILED'" in r for r in marker_reasons(_marker(cleanup="FAILED"), "b"))


def test_a_marker_from_this_batch_is_not_evidence_about_the_previous_one():
    """Reusing the current batch's own marker would let a rerun self-approve."""
    assert any(
        "already belongs to this batch" in r
        for r in marker_reasons(_marker(batch="batch-next"), "batch-next")
    )


def test_write_marker_round_trips(tmp_path):
    path = tmp_path / "cleanup.json"
    write_marker(path, "batch-x", "COMPLETED", "standby-20260917T000000Z")
    assert json.loads(path.read_text()) == _marker(batch="batch-x")
    assert marker_reasons(json.loads(path.read_text()), "batch-y") == []
