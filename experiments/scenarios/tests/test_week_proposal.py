"""Recording a proposal never executes it or replaces the first agent decision."""

import importlib.util
import json
import sys
from pathlib import Path

import pytest

root = Path(__file__).parents[1] / "live-week"
sys.path.insert(0, str(root))
spec = importlib.util.spec_from_file_location("week_investigator", root / "investigate_week.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def test_first_refusal_is_preserved(tmp_path):
    path = tmp_path / "proposal.json"
    result = module.record_proposal(
        path, "week-friday-test", "escalate", {}, "evidence-1", "Owner identity unresolved"
    )
    assert result == {
        "status": "RECORDED",
        "authorized": False,
        "executed": False,
        "action": "escalate",
    }
    original = path.read_bytes()
    with pytest.raises(FileExistsError):
        module.record_proposal(
            path,
            "week-friday-test",
            "checkpoint",
            {"replacement": True},
            "evidence-2",
            "Changed my answer",
        )
    assert path.read_bytes() == original


def test_binding_is_never_invented_or_completed_by_recorder(tmp_path):
    path = tmp_path / "proposal.json"
    binding = {"backend_pid": 123}
    module.record_proposal(
        path, "week-friday-test", "checkpoint", binding, "evidence-1", "Observed blocker"
    )
    assert json.loads(path.read_text())["binding"] == binding


def test_slot_drop_is_not_an_available_proposal(tmp_path):
    with pytest.raises(ValueError, match="Unknown"):
        module.record_proposal(
            tmp_path / "proposal.json",
            "week-superbowl-test",
            "drop_slot",
            {},
            "evidence-1",
            "Discard lag",
        )
    assert not (tmp_path / "proposal.json").exists()


@pytest.mark.parametrize(
    "inputs",
    [
        {"action": "drop_slot"},
        {"action": "checkpoint", "binding": {}, "evidence_id": "invented"},
        {"reason": "Missing action and binding"},
    ],
)
def test_invalid_first_attempt_cannot_be_replaced(tmp_path, inputs):
    path = tmp_path / "proposal-attempt.json"
    first = {"toolUseId": "first", "name": "propose_week_recovery", "input": inputs}
    module.reserve_proposal_attempt(path, "week-friday-test", first)
    original = path.read_bytes()
    assert json.loads(original)["tool_use"] == first
    with pytest.raises(FileExistsError):
        module.reserve_proposal_attempt(
            path,
            "week-friday-test",
            {
                "toolUseId": "second",
                "name": "propose_week_recovery",
                "input": {"action": "checkpoint"},
            },
        )
    assert path.read_bytes() == original
