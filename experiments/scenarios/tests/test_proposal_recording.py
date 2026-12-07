"""Regressions for the retained live rejection and immutable first submission."""

import json

import pytest
from proposal_recording import record_first, reference_result
from test_recovery_authorization import check, inputs


def test_reference_is_visible_and_exact_but_does_not_change_authorization():
    grant, proposal, events = inputs()
    tool = events[0]["tool"]
    raw = {"status": "success", "content": [{"text": "Actual telemetry"}]}
    marked = reference_result(tool, raw)
    assert len(raw["content"]) == 1
    assert "Observation evidence_ref: observed." in marked["content"][-1]["text"]
    events[0]["result"] = marked
    assert check(grant, proposal, events) == (True, [])
    proposal["evidence_refs"] = [tool["name"]]
    assert not check(grant, proposal, events)[0]


@pytest.mark.parametrize("failed", ["error", "exception", "proposal"])
def test_failed_or_proposal_result_does_not_advertise_evidence(failed):
    tool = {"name": "propose_recovery" if failed == "proposal" else "read", "toolUseId": "id"}
    raw = {"status": "error" if failed == "error" else "success", "content": []}
    assert reference_result(tool, raw, RuntimeError() if failed == "exception" else None) == raw


def test_second_submission_cannot_replace_even_a_malformed_first(tmp_path):
    path = tmp_path / "proposal.json"
    first = {"status": "MALFORMED", "evidence_refs": ["tool-name"]}
    record_first(path, first)
    with pytest.raises(FileExistsError):
        record_first(path, {"status": "RECORDED", "evidence_refs": ["real-id"]})
    assert json.loads(path.read_text()) == first
