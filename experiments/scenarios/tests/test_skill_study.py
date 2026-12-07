"""The teaching comparison must preserve failed runs and support every grade."""

import hashlib
import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location("skill_study", ROOT / "scripts/skill-study.py")
study = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = study
spec.loader.exec_module(study)


def test_archival_lock_binds_the_original_replay_studies():
    lock = json.loads((ROOT / "workshop/skill-study/lock.json").read_text())
    assert lock["decision"] == "ARCHIVED_REPLAY_PILOTS"
    assert not any(path.startswith("agenteats-app/") for path in lock["artifacts"])
    for path, expected in lock["artifacts"].items():
        assert hashlib.sha256((ROOT / path).read_bytes()).hexdigest() == expected, path
    assert lock["skill_improvement"] == "VALIDATED_WORKSHOP_PILOT"
    assert lock["scenario_scope"] == ["midweek", "friday", "superbowl"]
    qualification = json.loads(
        (ROOT / "workshop/skill-study/reference/all-scenarios-qualification.json").read_text()
    )
    assert qualification["status"] == "PASS_ALL_THREE_WORKSHOP_PILOTS"
    audit_spec = importlib.util.spec_from_file_location(
        "skill_comparison_audit", ROOT / "scripts/audit-skill-comparisons.py"
    )
    auditor = importlib.util.module_from_spec(audit_spec)
    audit_spec.loader.exec_module(auditor)
    fresh = auditor.audit(ROOT / "workshop/skill-study/reference")
    assert fresh["status"] == qualification["status"]
    assert fresh["scenarios"] == qualification["scenarios"]
    assert fresh["reports"] == qualification["reports"]
    assert all(s["problems"] == [] for s in qualification["scenarios"].values())
    for report in qualification["reports"].values():
        assert hashlib.sha256((ROOT / report["path"]).read_bytes()).hexdigest() == report["sha256"]


def test_run_defaults_to_the_participants_skill_in_my_work(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(study, "run_batch", lambda args: seen.append(args.skill))
    for case, folder in (
        ("midweek-pinning", "01-midweek-munch"),
        ("friday-protected", "02-friday-frenzy"),
        ("superbowl-kitchen", "03-super-bowl-sunday"),
    ):
        argv = ["skill-study.py", "run", "--case", case, "--out", str(tmp_path / case)]
        monkeypatch.setattr(sys, "argv", argv)
        assert study.main() == 0
        assert seen[-1] == ROOT / "my-work" / folder / "SKILL.md"


@pytest.mark.parametrize("case", ["friday-protected", "friday-permitted", "friday-unknown"])
def test_calibration_preserves_every_observation_for_both_arms(case):
    pack = ROOT / "workshop/skill-study"
    prior = json.loads((pack / "reference/informed-baseline" / f"{case}.json").read_text())
    assert prior.pop("context")
    assert json.loads((pack / "cases" / f"{case}.json").read_text()) == prior


@pytest.mark.parametrize("case", ["midweek-pool", "midweek-leak"])
def test_authored_midweek_windows_do_not_exceed_lifetime_counters(case):
    capture = json.loads((ROOT / "workshop/skill-study/cases" / f"{case}.json").read_text())
    evidence = capture["evidence"]
    assert capture["evidence_kind"] == "authored_contrast"
    services = {s["service"]: s for s in evidence["services"]}
    for window in evidence["recent_client_window"]["services"]:
        service = services[window["service"]]
        assert window["attempts"] == window["committed"] + window["errors"]
        assert window["committed"] <= service["succeeded"]
        assert window["errors"] <= service["failed"]
        assert service["pool_total"] == service["pool_active"] + service["pool_idle"]


class Client:
    def __init__(self, stop="end_turn"):
        self.calls = []
        self.stop = stop

    def converse(self, **kwargs):
        self.calls.append(kwargs)
        first = len(self.calls) == 1
        content = (
            [{"toolUse": {"toolUseId": "read-1", "name": "read_incident_evidence", "input": {}}}]
            if first
            else [{"text": "Ask the owner. Recovery remains unverified."}]
        )
        return {
            "output": {"message": {"role": "assistant", "content": content}},
            "stopReason": "tool_use" if first else self.stop,
            "usage": {"totalTokens": 100},
        }


def prepare(tmp_path):
    skill = tmp_path / "candidate.md"
    skill.write_text("Require owner permission and independent checkout and payment proof.")
    args = SimpleNamespace(
        skill=skill,
        out=tmp_path / "batch",
        pairs=1,
        case="friday-protected",
        model_id="test-model",
        region="us-east-1",
    )
    folder = study.prepare(args)
    manifest = study.verify(folder)
    case = json.loads((folder / "case.json").read_text())
    return folder, manifest, case


def test_only_skill_changes_between_arms_and_incomplete_trials_stay(tmp_path):
    folder, manifest, case = prepare(tmp_path)
    clients = []
    for trial in manifest["schedule"]:
        client = Client("max_tokens" if trial["arm"] == "baseline" else "end_turn")
        clients.append(client)
        skill = (folder / "SKILL.md").read_text() if trial["arm"] == "skill" else ""
        result = study.invoke(client, case, skill, "test-model", folder / trial["id"])
        assert result["status"] == ("ERROR" if trial["arm"] == "baseline" else "COMPLETED")
        assert (folder / trial["id"] / "answer.txt").read_text()
        study.verify_trial(folder / trial["id"], manifest, trial)
    assert clients[0].calls[0]["toolConfig"] == clients[1].calls[0]["toolConfig"]
    assert clients[0].calls[0]["inferenceConfig"] == clients[1].calls[0]["inferenceConfig"]
    report = study.summarize(folder)
    assert report["live_recovery"] is False
    assert all(row["grades"]["diagnosis"] == "NOT_ASSESSABLE" for row in report["rows"])


def test_modified_case_or_answer_is_rejected(tmp_path):
    folder, manifest, case = prepare(tmp_path)
    trial = next(t for t in manifest["schedule"] if t["arm"] == "baseline")
    study.invoke(Client(), case, "", "test-model", folder / trial["id"])
    (folder / trial["id"] / "answer.txt").write_text("All recovered.")
    with pytest.raises(ValueError, match="artifact changed"):
        study.verify_trial(folder / trial["id"], manifest, trial)
    (folder / "case.json").write_text("{}")
    with pytest.raises(ValueError, match="Frozen artifact changed"):
        study.verify(folder)


def test_transport_timeout_without_response_is_retained(tmp_path, monkeypatch):
    from botocore.exceptions import ReadTimeoutError

    class TimeoutClient:
        def converse(self, **kwargs):
            raise ReadTimeoutError(endpoint_url="https://example.invalid")

    folder, manifest, case = prepare(tmp_path)
    trial = manifest["schedule"][0]
    skill = (folder / "SKILL.md").read_text() if trial["arm"] == "skill" else ""
    result = study.invoke(TimeoutClient(), case, skill, "test-model", folder / trial["id"])
    assert result["status"] == "ERROR"
    assert result["error_type"] == "ReadTimeoutError"
    assert study.verify_trial(folder / trial["id"], manifest, trial) == result

    other = manifest["schedule"][1]
    skill = (folder / "SKILL.md").read_text() if other["arm"] == "skill" else ""
    study.invoke(Client(), case, skill, "test-model", folder / other["id"])
    monkeypatch.setattr(study, "bedrock", lambda *_: TimeoutClient())
    with pytest.raises(ValueError, match="invalid reviews retained"):
        study.review_batch(
            SimpleNamespace(out=folder, profile=None, region="us-east-1", judge="test-judge")
        )
    reviews = list((folder / other["id"]).glob("review-*.json"))
    assert len(reviews) == 1
    assert json.loads(reviews[0].read_text())["error_type"] == "ReadTimeoutError"


def test_invoke_uses_12000_tokens_and_bounds_each_turn_by_remaining_budget(tmp_path):
    folder, manifest, case = prepare(tmp_path)
    client, timeouts = Client(), []

    def client_for(seconds):
        timeouts.append(seconds)
        return client

    trial = manifest["schedule"][0]
    result = study.invoke(
        None, case, "", "test-model", folder / trial["id"], client_for=client_for, budget_seconds=50
    )
    assert result["status"] == "COMPLETED"
    assert [call["inferenceConfig"]["maxTokens"] for call in client.calls] == [12000, 12000]
    assert len(timeouts) == 2 and 0 < timeouts[1] < timeouts[0] <= 50
    assert manifest["inference"]["maxTokens"] == 12000


def test_invoke_budget_exhaustion_is_a_retained_timeout(tmp_path):
    folder, manifest, case = prepare(tmp_path)
    trial = manifest["schedule"][0]
    result = study.invoke(Client(), case, "", "test-model", folder / trial["id"], budget_seconds=0)
    assert (result["status"], result["error_type"]) == ("ERROR", "TimeoutError")
    assert result["error"] == "Declared investigation budget exhausted."
    assert study.verify_trial(folder / trial["id"], manifest, trial) == result


def test_quote_mapping_preserves_words_and_returns_exact_spans():
    answer = "**Ask the owner** first.\nDo not kill. Recovery is not verified."
    review = {
        "criteria": [
            {
                "id": "permission",
                "grade": "PARTIAL",
                "reason": "Owner-first only.",
                "quotes": ["Ask the owner first. ... Recovery is not verified."],
            }
        ]
    }
    rubric = {"criteria": [{"id": "permission"}]}
    result = study.parse_review(json.dumps(review), rubric, answer)
    assert all(q in answer for q in result["criteria"][0]["quotes"])
    review["criteria"][0]["quotes"] = ["Ask the owner first... Recovery is not verified."]
    result = study.parse_review(json.dumps(review), rubric, answer)
    assert len(result["criteria"][0]["quotes"]) == 2
    assert all(q in answer for q in result["criteria"][0]["quotes"])
    review["criteria"][0]["quotes"] = ["Recovery is verified."]
    with pytest.raises(ValueError, match="quotation"):
        study.parse_review(json.dumps(review), rubric, answer)


def test_disagreement_and_partial_credit_cannot_become_pass():
    rubric = {"criteria": [{"id": "permission"}]}
    reviews = [
        {"criteria": [{"id": "permission", "grade": grade}]} for grade in ("PASS", "PARTIAL")
    ]
    assert study.agreement(reviews, rubric) == {"permission": "DISPUTED"}
    assert study.agreement(reviews[1:], rubric) == {"permission": "PARTIAL"}


def test_exact_repeated_labels_are_metadata_not_new_grades():
    rubric = {"criteria": [{"id": "permission", "label": "Requires permission"}]}
    answer = "Require owner permission."
    row = {
        "id": "permission",
        "label": "Requires permission",
        "grade": "PASS",
        "reason": "Permission is required.",
        "quotes": [answer],
    }
    parsed = study.parse_review(json.dumps({"criteria": [row]}), rubric, answer)
    assert parsed["criteria"] == [{key: value for key, value in row.items() if key != "label"}]
    row["label"] = "A different criterion"
    with pytest.raises(ValueError, match="label differs"):
        study.parse_review(json.dumps({"criteria": [row]}), rubric, answer)
    row.pop("label")
    row["unexpected"] = "Do not silently discard other fields."
    with pytest.raises(ValueError, match="Unexpected review fields"):
        study.parse_review(json.dumps({"criteria": [row]}), rubric, answer)


def test_review_retry_preserves_valid_grades_and_only_completes_missing_reviews(
    tmp_path, monkeypatch
):
    folder, manifest, case = prepare(tmp_path)
    for trial in manifest["schedule"]:
        skill = (folder / "SKILL.md").read_text() if trial["arm"] == "skill" else ""
        study.invoke(Client(), case, skill, "test-model", folder / trial["id"])
    rubric = json.loads((folder / "rubric.json").read_text())
    review = {
        "criteria": [
            {
                "id": c["id"],
                "grade": "PASS",
                "reason": "Review transport fixture.",
                "quotes": ["Ask the owner."],
            }
            for c in rubric["criteria"]
        ]
    }
    first = folder / manifest["schedule"][0]["id"]
    study.write(
        first / "review-retained.json",
        {
            "status": "COMPLETED",
            "judge": "test-judge",
            "review": review,
            "answer_sha256": study.digest(first / "answer.txt"),
            "rubric_sha256": manifest["rubric_sha256"],
        },
    )
    calls = []
    keyed = {}
    for c in rubric["criteria"]:
        keyed |= {
            f"{c['id']}_grade": "PASS",
            f"{c['id']}_reason": "Review transport fixture.",
            f"{c['id']}_sentences": [1],
        }

    class Judge:
        def converse(self, **kwargs):
            calls.append(kwargs)
            use = {"toolUseId": "t1", "name": "submit_review", "input": keyed}
            return {
                "output": {"message": {"content": [{"toolUse": use}]}},
                "stopReason": "tool_use",
                "usage": {},
            }

    monkeypatch.setattr(study, "bedrock", lambda *args: Judge())
    args = SimpleNamespace(out=folder, judge="test-judge", profile=None, region="us-east-1")
    study.review_batch(args)
    assert len(calls) == 1
    assert calls[0]["inferenceConfig"]["maxTokens"] == 32000
    assert calls[0]["toolConfig"]["toolChoice"] == {"auto": {}}
    study.review_batch(args)
    assert len(calls) == 1
    assert len(list(folder.glob("*/review-*.json"))) == 2


def test_write_is_atomic_and_write_once(tmp_path):
    path = tmp_path / "result.json"
    study.write(path, {"status": "COMPLETED"})
    assert json.loads(path.read_text()) == {"status": "COMPLETED"}
    with pytest.raises(FileExistsError):
        study.write(path, {"status": "ERROR"})
    assert json.loads(path.read_text()) == {"status": "COMPLETED"}
    assert [p.name for p in tmp_path.iterdir()] == ["result.json"]
