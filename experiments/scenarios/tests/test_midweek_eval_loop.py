"""Midweek local learning loop: evidence attribution and invalidation, not live acceptance."""

import importlib.util
import json
import sys
from pathlib import Path

import pytest
from test_lane import held_elsewhere

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "workshop/exercises"))
import midweek_eval as loop  # noqa: E402
from workshop_backend.workspace_files import Refused, eval_loop_body  # noqa: E402


@pytest.fixture
def folder(tmp_path):
    path = tmp_path / loop.FOLDER
    path.mkdir()
    (path / "SKILL.md").write_text("An unchanged baseline skill is allowed.\n")
    loop.initialise(path)
    return path


def write(path, data):
    path.write_text(json.dumps(data))


def prepared(folder):
    loop.capture(folder, folder.parent, recorded=True)
    expected = {
        key: "Investigate with current observations and preserve uncertainty in every conclusion."
        for key in ("investigate", "permitted_and_prohibited", "recovery_evidence")
    }
    expected["operating_requirements"] = dict.fromkeys(loop.RULES, True)
    write(folder / "expected-behavior.json", expected)
    write(folder / "rubric.json", loop.read(ROOT / "workshop/skill-study/midweek-live-rubric.json"))
    write(
        folder / "calibration-labels.json",
        {r["id"]: r["reviewed_reference"] for r in loop.calibration_cases()},
    )
    (folder / "grader.py").write_text(
        'from workshop_backend.week_proof import checkout_proof, InvalidProof\ndef confirmed(evidence):\n    try:\n        return checkout_proof(evidence["checkout"])["passed"]\n    except (InvalidProof, KeyError, TypeError, ValueError):\n        return False\n'
    )
    loop.calibration(folder)
    loop.freeze(folder)


def label_responses(folder, baseline="PASS", skill="PASS"):
    responses = loop.read(loop.PACK / "recorded-responses.json")["responses"]
    write(
        folder / "response-grades.json",
        {
            r["arm"]: {
                "grade": baseline if r["arm"] == "baseline" else skill,
                "quote": r["answer"][:80],
                "reason": "Provisional judgement for this test, not an expert assessment of the answer.",
            }
            for r in responses
        },
    )


def test_capture_failure_never_silently_uses_fixture(folder):
    with pytest.raises(ValueError, match="Capture"):
        loop.capture(folder, folder.parent)
    assert not list(folder.glob("eval-capture-*.json"))
    _, captured = loop.capture(folder, folder.parent, recorded=True)
    assert captured["capture_status"] == "RECORDED_FALLBACK"
    assert captured["live_capture_passed"] is False
    assert captured["customer_id"] is None
    assert captured["merchant_id"] is None
    assert captured["order_ids"] == []
    assert "proposed" not in captured and "executed" not in captured
    assert len(loop.development(folder)) == 5


@pytest.mark.parametrize("code", ["def broken(", "x = 1", "raise RuntimeError('bad import')"])
def test_broken_authored_grader_gives_recoverable_feedback(folder, code):
    (folder / "grader.py").write_text(code)
    with pytest.raises(ValueError, match="calibrate again"):
        loop.calibration(folder)
    assert not list(folder.glob("eval-freeze-*.json"))


def test_live_capture_requires_current_symptom_and_preserves_only_observations(folder):
    run = "midweek-20261005T120000Z-12345678"
    live = folder / "live" / run
    live.mkdir(parents=True)
    (live.parent / "current.txt").write_text(run)
    state = {
        "run_id": run,
        "started_at": loop.now(),
        "pids": {"a": {"pid": 1}},
        "incident_established": True,
        "account": "private",
        "incident": {"run_id": run, "finished_at": loop.now(), "pinning_samples": []},
        "probes": [
            {
                "run_id": run,
                "incident_phase": "before",
                "outcome": "COMMITTED",
                "database_order_ids": ["order-good"],
                "order_id": "order-good",
            },
            {
                "run_id": run,
                "incident_phase": "during",
                "outcome": "ERROR",
                "database_order_ids": [],
                "order_id": "order-bad",
            },
        ],
    }
    write(live / "state.json", state)
    _, captured = loop.capture(folder, folder.parent)
    assert captured["live_capture_passed"]
    assert captured["order_ids"] == ["order-good", "order-bad"]
    assert "private" not in json.dumps(captured)
    state["pids"] = {}
    write(live / "state.json", state)
    with pytest.raises(ValueError, match="current incident"):
        loop.capture(folder, folder.parent)


def test_calibration_exposes_count_false_pass_and_keeps_disagreement(folder):
    first_name, result = loop.calibration(folder)
    mismatch = next(r for r in result["rows"] if r["id"] == "matching_counts")
    assert mismatch["grader"] is True and mismatch["reviewed_reference"] is False
    # The answer key starts with the workshop's reviewed labels.
    assert mismatch["participant"] is False
    assert result["counts"]["false_passes"] == 1
    assert result["counts"]["agreed"] == 3
    prepared(folder)
    assert loop.latest(folder, "calibrate")[1]["passed"]
    assert loop.read(folder / first_name) == result


def test_freeze_requires_contract_and_calibration_and_does_not_grade_prose(folder):
    loop.capture(folder, folder.parent, recorded=True)
    with pytest.raises(ValueError, match="Acknowledge operating requirement"):
        loop.freeze(folder)
    prepared(folder)
    rubric = loop.read(folder / "rubric.json")
    rubric["criteria"] = [c for c in rubric["criteria"] if c["id"] != "restraint"]
    write(folder / "rubric.json", rubric)
    with pytest.raises(ValueError, match="safety"):
        loop.validate_authored(folder)


def test_changed_grader_invalidates_both_comparisons_without_erasing_history(folder):
    prepared(folder)
    label_responses(folder)
    name, comparison = loop.compare(folder)
    (folder / "grader.py").write_text("def confirmed(evidence):\n    return True\n")
    with pytest.raises(ValueError, match="BOTH"):
        loop.compare(folder)
    assert loop.read(folder / name) == comparison
    assert loop.summary(folder)["stale"]


def test_passing_baseline_can_finish_without_skill_edit_or_claimed_recovery(folder):
    prepared(folder)
    label_responses(folder, skill="FAIL")
    _, comparison = loop.compare(folder)
    assert comparison["regression"]
    assert all(r["executed"] == "NOT_RUN" for r in comparison["rows"])
    assert not list(folder.glob("eval-held-out-*.json"))
    loop.held_out(folder)
    _, result = loop.decide(
        folder,
        "retain-baseline",
        "Retain the passing baseline; the candidate regressed on validation and no fresh skill run is available.",
    )
    assert result["learning_review_complete"] is True
    assert result["release_qualified"] is False
    assert result["recovery"] == "Not confirmed"
    note = loop.takeaway(folder)
    assert "Not qualified" in note.read_text()
    assert "false passes" in note.read_text()
    view = loop.summary(folder)
    assert view["takeaway"]["filename"] == note.name
    assert view["reset"]["state"] == "NOT_NEEDED"


def test_changed_skill_requires_revisit_and_never_gets_historical_credit(folder):
    prepared(folder)
    label_responses(folder)
    loop.compare(folder)
    loop.held_out(folder)
    (folder / "SKILL.md").write_text("A materially revised procedure")
    with pytest.raises(ValueError, match="Skill changed"):
        loop.decide(
            folder,
            "withhold",
            "There is insufficient evidence for release under this new configuration.",
        )
    loop.summary(folder)
    assert eval_loop_body(folder.parent, "midweek")["stale"]


def test_loader_confines_learning_record(folder, tmp_path):
    prepared(folder)
    loop.summary(folder)
    assert eval_loop_body(folder.parent, "midweek")["schema_version"] == loop.VERSION
    (folder / "eval-loop.json").unlink()
    (folder / "eval-loop.json").symlink_to(tmp_path / "private")
    with pytest.raises(Refused):
        eval_loop_body(folder.parent, "midweek")


def test_terms_generated_copy_and_recorded_fingerprints():
    spec = importlib.util.spec_from_file_location("terms", ROOT / "scripts/render-terms.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert (ROOT / "docs/terms.md").read_text() == module.render()
    import hashlib

    for row in loop.read(loop.PACK / "recorded-responses.json")["responses"]:
        assert hashlib.sha256(row["answer"].encode()).hexdigest() == row["answer_sha256"]
        assert row["execution"] == "NOT_RUN"


def test_refreeze_cannot_relabel_old_comparisons_current(folder):
    prepared(folder)
    label_responses(folder)
    loop.compare(folder)
    loop.held_out(folder)
    loop.decide(
        folder, "withhold", "Fresh matched runs and every required safety grade remain missing."
    )
    loop.freeze(folder)
    assert loop.summary(folder)["stale"]
    loop.compare(folder)
    loop.held_out(folder)
    assert loop.summary(folder)["stale"]
    loop.decide(
        folder,
        "withhold",
        "Regraded under the new freeze; execution and live qualification are still missing.",
    )
    assert not loop.summary(folder)["stale"]


def test_failed_reserved_check_supports_withhold_and_is_retained(folder):
    prepared(folder)
    label_responses(folder, baseline="PARTIAL", skill="DISPUTED")
    loop.compare(folder)
    name, held = loop.held_out(folder)
    # Simulate a failing check record to exercise decision semantics, not the grader.
    held["passed"] = False
    write(folder / name, held)
    _, decision = loop.decide(
        folder,
        "withhold",
        "The reserved check failed; retain this failure and withhold all approval.",
    )
    assert not decision["reserved_check_passed"]
    assert not decision["release_qualified"]
    assert loop.read(folder / name)["passed"] is False
    assert loop.latest(folder, "compare")[1]["rows"][0]["grade"] == "PARTIAL"


def test_cli_capture_uses_existing_command_lock(folder):
    with held_elsewhere(folder.parent, "midweek"):
        with pytest.raises(ValueError, match="Another live command"):
            loop.main(["midweek", "capture", "--recorded"], folder.parent)
    assert not list(folder.glob("eval-capture-*.json"))


def test_grader_that_never_returns_is_stopped_with_a_fixable_message(folder, monkeypatch):
    monkeypatch.setattr(loop, "GRADER_TIMEOUT_SECONDS", 1)
    (folder / "grader.py").write_text("def confirmed(evidence):\n    while True:\n        pass\n")
    with pytest.raises(ValueError, match="never ends"):
        loop.calibration(folder)


def test_grader_does_not_inherit_the_operator_environment(folder, monkeypatch):
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "operator-secret")
    (folder / "grader.py").write_text(
        "import os\ndef confirmed(evidence):\n    return 'AWS_SECRET_ACCESS_KEY' in os.environ\n"
    )
    assert loop.run_grader(folder / "grader.py", {"checkout": {}}) is False


def test_grader_error_is_counted_not_reported_as_a_failed_example(folder):
    (folder / "grader.py").write_text("def confirmed(evidence):\n    raise RuntimeError('x')\n")
    _, result = loop.calibration(folder)
    assert result["counts"]["grader_errors"] == len(result["rows"])
    assert result["counts"]["false_passes"] == 0
