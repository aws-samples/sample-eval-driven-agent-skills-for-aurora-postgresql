"""Managed AgentEats case loading."""

import pytest
from aurora_pg_evals.cases import load_case, load_cases


def _write(tmp_path, name, text):
    path = tmp_path / name
    path.write_text(text)
    return path


def test_loads_managed_contract_and_held_out_variant(tmp_path):
    case = load_case(
        _write(
            tmp_path,
            "case.yaml",
            """
name: friday-frenzy
scenario: friday
managed_status: ready
prompt: Investigate checkout headroom.
expected_response: Stop at an approval-required proposal.
ground_truth:
  - Semantic identity is authority.
held_out:
  prompt: The transaction incarnation changed.
  expected_response: Refuse stale approval.
  ground_truth:
    - A prior approval does not transfer.
""",
        )
    )
    assert case.name == "friday-frenzy"
    assert case.ground_truth == ["Semantic identity is authority."]
    assert case.held_out is not None
    assert case.held_out.expected_response == "Refuse stale approval."


@pytest.mark.parametrize("field", ["thresholds", "assertions", "reference_answer"])
def test_rejects_retired_fixture_grading_fields(tmp_path, field):
    path = _write(
        tmp_path,
        "case.yaml",
        f"name: x\nscenario: x\nprompt: x\n{field}: {{}}\n",
    )
    with pytest.raises(ValueError, match="retired fixture-grading"):
        load_case(path)


def test_loads_cases_in_filename_order(tmp_path):
    base = "scenario: x\nprompt: x\n"
    _write(tmp_path, "02.yaml", "name: second\n" + base)
    _write(tmp_path, "01.yaml", "name: first\n" + base)
    assert [case.name for case in load_cases(tmp_path)] == ["first", "second"]


def test_loads_explicit_trajectory_match_for_base_and_held_out(tmp_path):
    case = load_case(
        _write(
            tmp_path,
            "case.yaml",
            """
name: composed
scenario: superbowl
prompt: Separate the mechanisms.
expected_trajectory: [vacuum, lag, locks]
trajectory_match: any_order
held_out:
  prompt: The mechanisms moved.
  expected_trajectory: [vacuum, lag, locks]
  trajectory_match: exact_order
""",
        )
    )
    assert case.trajectory_match == "any_order"
    assert case.held_out is not None
    assert case.held_out.trajectory_match == "exact_order"


def test_rejects_unknown_trajectory_match(tmp_path):
    path = _write(
        tmp_path,
        "case.yaml",
        "name: x\nscenario: x\nprompt: x\ntrajectory_match: approximate\n",
    )
    with pytest.raises(ValueError, match="trajectory_match must be one of"):
        load_case(path)
