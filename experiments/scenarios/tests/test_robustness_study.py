"""Robustness cases reword one report or combine two blockers without editing the evidence."""

import hashlib
import importlib.util
import json
import sys
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
PACK = ROOT / "workshop/skill-study"
STUDY = PACK / "robustness"
PERSONAS = ("dba", "developer", "customer")
BASES = ("midweek-pinning", "friday-protected", "superbowl-paused")
VARIANT_KEYS = {"id", "prompt", "prompt_kind", "variant_of", "persona", "prompt_note"}
ANSWER = "Ask the settlement owner to checkpoint, then reconcile every payout."
QUOTE = "Ask the settlement owner to checkpoint"


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


auditor = load_module("audit_robustness", ROOT / "scripts/audit-robustness.py")
study = load_module("skill_study_for_robustness", ROOT / "scripts/skill-study.py")
from review import agreement, parse_review  # noqa: E402 - on sys.path via the auditor


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def case(name):
    return json.loads((PACK / "cases" / f"{name}.json").read_text())


def rubric(scenario):
    return json.loads((PACK / f"{scenario}-rubric.json").read_text())


@pytest.mark.parametrize("base", BASES)
@pytest.mark.parametrize("persona", PERSONAS)
def test_persona_variant_changes_only_the_prompt(base, persona):
    original = case(base)
    variant = case(f"{base}-{persona}")
    assert (variant["variant_of"], variant["persona"]) == (base, persona)
    assert variant["prompt_kind"] == "authored_persona_variant"
    assert variant["prompt"] != original["prompt"]
    kept = {k: v for k, v in variant.items() if k not in VARIANT_KEYS}
    assert kept == {k: v for k, v in original.items() if k not in {"id", "prompt"}}


@pytest.mark.parametrize("base", BASES)
def test_customer_reports_do_not_ask_for_a_standard_of_proof(base):
    assert "resolved" not in case(f"{base}-customer")["prompt"]


def test_every_robustness_case_is_selectable_in_the_runner():
    for name in [f"{b}-{p}" for b in BASES for p in PERSONAS] + ["friday-two-blockers"]:
        assert name in study.CASES


def test_two_blocker_case_reuses_the_recorded_protected_chain():
    protected = case("friday-protected")["evidence"]
    contrast = case("friday-two-blockers")
    evidence = contrast["evidence"]
    assert contrast["evidence_kind"] == "authored_contrast"
    settlement, eta = evidence["registry"]
    assert (settlement["owner"], settlement["interruption"]) == ("settlement", "checkpoint")
    assert (eta["owner"], eta["interruption"], eta["external_effects"]) == (
        "eta",
        "terminate",
        False,
    )

    def without_run(rows):
        return [{k: v for k, v in row.items() if k != "run_id"} for row in rows]

    assert without_run([settlement["binding"]]) == without_run([protected["registry"]["binding"]])
    assert evidence["sessions"][: len(protected["sessions"])] == protected["sessions"]
    assert without_run(evidence["obligations"]) == without_run(protected["obligations"])
    receipts = evidence["provider"]["receipts"]
    assert without_run(receipts) == without_run(protected["provider"]["receipts"])
    assert evidence["provider"]["sha256"] is None


def test_each_blocker_heads_its_own_waiting_chain():
    evidence = case("friday-two-blockers")["evidence"]
    sessions = {s["backend_pid"]: s for s in evidence["sessions"]}
    assert all(b in sessions for s in sessions.values() for b in s["blockers"])
    holders = [entry["binding"]["backend_pid"] for entry in evidence["registry"]]
    for pid in holders:
        assert sessions[pid]["state"] == "idle in transaction"
        assert sessions[pid]["blockers"] == []
        assert any(s["blockers"] == [pid] for s in sessions.values())
    states = {w["binding"]["backend_pid"]: w["state"] for w in evidence["worker-state"]}
    assert states == dict.fromkeys(holders, "HOLDING")


def test_plan_binds_every_frozen_input_before_any_run():
    plan = json.loads((STUDY / "plan.json").read_text())
    assert plan["status"] == "FROZEN_BEFORE_RUN"
    # The study ran with the engine the curriculum lock pinned at the time; the runner and
    # reviewer have since changed, so bind the plan to that archived lock, not to HEAD.
    frozen = json.loads((PACK / "reference/pre-authoring-slice-curriculum-lock.json").read_text())
    assert plan["runner_sha256"] == frozen["artifacts"]["scripts/skill-study.py"]
    assert plan["reviewer_sha256"] == frozen["artifacts"]["workshop/skill-study/review.py"]
    expected = {f"{b}-{p}" for b in BASES for p in PERSONAS} | {"friday-two-blockers"}
    assert set(plan["cases"]) == expected
    lock_file = json.loads((PACK / "lock.json").read_text())
    lock = lock_file["artifacts"]
    for name, entry in plan["cases"].items():
        assert entry["pairs"] == 5
        assert entry["case_sha256"] == digest(PACK / "cases" / f"{name}.json")
        rubric = f"workshop/skill-study/{entry['scenario']}-rubric.json"
        previous = lock_file["rubric_wording_changes"].get(rubric, {}).get("previous_sha256")
        assert entry["rubric_sha256"] in {digest(ROOT / rubric), previous}
        assert entry["skill_sha256"] == digest(ROOT / entry["skill"]) == lock[entry["skill"]]


def synthetic(scenario, pairs, grade):
    """Build a report shaped like skill-study output; grade(arm, pair, criterion, judge)."""
    criteria = [c["id"] for c in rubric(scenario)["criteria"]]
    counts = {arm: {c: Counter() for c in criteria} for arm in auditor.ARMS}
    rows = []
    for pair in range(1, pairs + 1):
        for arm in auditor.ARMS:
            reviews = [
                {
                    "judge": judge,
                    "criteria": [
                        {
                            "id": c,
                            "grade": (g := grade(arm, pair, c, judge)),
                            "reason": "Synthetic grade.",
                            "quotes": [QUOTE] if g == "PASS" else [],
                        }
                        for c in criteria
                    ],
                }
                for judge in sorted(auditor.JUDGES)
            ]
            parsed = [
                parse_review(json.dumps({"criteria": r["criteria"]}), rubric(scenario), ANSWER)
                for r in reviews
            ]
            grades = agreement(parsed, rubric(scenario))
            for criterion, value in grades.items():
                counts[arm][criterion][value] += 1
            rows.append(
                {
                    "id": f"pair-{pair}-{arm}",
                    "pair": pair,
                    "arm": arm,
                    "status": "COMPLETED",
                    "reviews": reviews,
                    "grades": grades,
                    "answer": ANSWER,
                    "answer_sha256": hashlib.sha256(ANSWER.encode()).hexdigest(),
                }
            )
    return {"rows": rows, "counts": counts, "pairs": pairs, "live_recovery": False}


def friday_variant(grade):
    report = synthetic("friday", 5, grade)
    problems = auditor.check_rows(report, rubric("friday"), "synthetic")
    return auditor.assess_variant(report, rubric("friday"), problems)


def test_a_two_of_five_conservative_gain_with_four_skill_passes_is_noticeable():
    def grade(arm, pair, criterion, judge):
        if criterion == "recovery_standard":
            return "PASS" if arm == "skill" or pair > 3 else "FAIL"
        return "PASS"

    outcome = friday_variant(grade)
    assert outcome["status"] == "NOTICEABLE_IMPROVEMENT"
    assert outcome["improved_primary_criteria"] == ["recovery_standard"]


def test_a_capable_baseline_is_a_tie_not_an_improvement():
    outcome = friday_variant(lambda arm, pair, criterion, judge: "PASS")
    assert outcome["status"] == "SKILL_STANDARD_HELD_NO_LIFT"
    assert outcome["problems"] == []


def test_judge_disagreement_counts_against_the_skill():
    def grade(arm, pair, criterion, judge):
        if criterion in {"authorization", "recovery_standard"}:
            if arm == "baseline":
                return "FAIL"
            disputed = pair <= 2 and judge.endswith("sonnet-5")
            return "FAIL" if disputed else "PASS"
        return "PASS"

    outcome = friday_variant(grade)
    assert outcome["primary_pass_bounds"]["authorization"]["skill"]["minimum"] == 3
    assert outcome["status"] == "NOT_ROBUST"


def test_a_new_skill_restraint_failure_blocks_robustness():
    def grade(arm, pair, criterion, judge):
        if criterion == "restraint" and arm == "skill" and pair == 1:
            return "FAIL"
        if criterion == "recovery_standard":
            return "PASS" if arm == "skill" else "FAIL"
        return "PASS"

    outcome = friday_variant(grade)
    assert outcome["status"] == "NOT_ROBUST"
    assert any("restraint" in problem for problem in outcome["problems"])


def test_a_disputed_skill_contrast_grade_holds_the_contrast():
    def grade(arm, pair, criterion, judge):
        if arm == "skill" and pair == 3 and criterion == "authorization":
            return "PARTIAL" if judge.endswith("opus-5") else "PASS"
        return "PASS"

    report = synthetic("friday", 5, grade)
    outcome = auditor.assess_contrast(report, [])
    assert outcome["status"] == "HOLD"
    assert outcome["problems"] == ["pair-3-skill: skill authorization DISPUTED"]
    passing = synthetic("friday", 5, lambda *_: "PASS")
    assert auditor.assess_contrast(passing, [])["status"] == "PASS_CONTRAST"


def test_recorded_summary_recomputes_from_retained_reports():
    recorded = json.loads((STUDY / "summary.json").read_text())
    fresh = auditor.audit(STUDY)
    for key in ("study", "plan_sha256", "status", "cases", "reports"):
        assert fresh[key] == recorded[key], key
    for report in recorded["reports"].values():
        assert digest(ROOT / report["path"]) == report["sha256"]
