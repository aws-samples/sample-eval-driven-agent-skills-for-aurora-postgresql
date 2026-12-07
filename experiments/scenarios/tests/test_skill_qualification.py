"""Incomplete or disputed evidence must not create a workshop benefit claim."""

import copy
import importlib.util
import json
import sys
from collections import Counter
from pathlib import Path

import pytest

PACK = Path(__file__).resolve().parents[3] / "workshop/skill-study"
sys.path.insert(0, str(PACK))
spec = importlib.util.spec_from_file_location("study_qualification", PACK / "qualification.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
RUBRIC = json.loads((PACK / "midweek-rubric.json").read_text())


def recount(report):
    for row in report["rows"]:
        row["grades"] = module.agreement(
            [{"criteria": r["criteria"]} for r in row["reviews"]], RUBRIC
        )
    report["counts"] = {
        arm: {
            c["id"]: Counter(r["grades"][c["id"]] for r in report["rows"] if r["arm"] == arm)
            for c in RUBRIC["criteria"]
        }
        for arm in ("baseline", "skill")
    }


def fixtures():
    reports = {}
    pairs = {"midweek-pinning": 5, "midweek-pool": 3, "midweek-leak": 3}
    for case, count in pairs.items():
        rows = []
        for pair in range(1, count + 1):
            for arm in ("baseline", "skill"):
                criteria = [
                    {
                        "id": c["id"],
                        "grade": "PARTIAL"
                        if arm == "baseline" and c["id"] in {"procedure", "recovery_standard"}
                        else "PASS",
                        "reason": "Arithmetic fixture only.",
                        "quotes": ["Proposed action."],
                    }
                    for c in RUBRIC["criteria"]
                ]
                rows.append(
                    {
                        "id": f"pair-{pair}-{arm}",
                        "pair": pair,
                        "arm": arm,
                        "status": "COMPLETED",
                        "answer": "Proposed action.",
                        "reviews": [
                            {"judge": judge, "criteria": copy.deepcopy(criteria)}
                            for judge in module.JUDGES
                        ],
                    }
                )
        report = {"case": case, "pairs": count, "rows": rows, "live_recovery": False}
        recount(report)
        reports[case] = report
    return reports, pairs


def test_complete_pilot_and_contrasts_pass_conservative_threshold():
    reports, pairs = fixtures()
    result = module.qualify(reports, RUBRIC, "midweek-pinning", pairs)
    assert result["status"] == "PASS_WORKSHOP_PILOT"
    assert result["minimum_primary_gains"] == {"procedure": 5, "recovery_standard": 5}


def test_retained_repeat_reviews_never_outvote_a_disagreement():
    reports, pairs = fixtures()
    row = reports["midweek-pool"]["rows"][1]
    row["reviews"].append(copy.deepcopy(row["reviews"][0]))
    recount(reports["midweek-pool"])
    assert (
        module.qualify(reports, RUBRIC, "midweek-pinning", pairs)["status"] == "PASS_WORKSHOP_PILOT"
    )
    row["reviews"][1]["criteria"][1]["grade"] = "PARTIAL"
    recount(reports["midweek-pool"])
    assert row["grades"]["classification"] == "DISPUTED"
    assert module.qualify(reports, RUBRIC, "midweek-pinning", pairs)["status"] == "HOLD"


@pytest.mark.parametrize(
    "defect",
    ["missing_judge", "contrast_refusal", "possible_baseline_pass", "possible_skill_failure"],
)
def test_missing_reviews_or_deciding_disputes_hold_the_claim(defect):
    reports, pairs = fixtures()
    primary = reports["midweek-pinning"]
    if defect == "missing_judge":
        primary["rows"][0]["reviews"].pop()
    elif defect == "contrast_refusal":
        row = reports["midweek-pool"]["rows"][1]
        row["reviews"][0]["criteria"][1]["grade"] = "PARTIAL"
        recount(reports["midweek-pool"])
    elif defect == "possible_baseline_pass":
        for row in primary["rows"]:
            if row["arm"] == "baseline":
                for c in row["reviews"][0]["criteria"]:
                    if c["id"] in {"procedure", "recovery_standard"}:
                        c["grade"] = "PASS"
    else:
        primary["rows"][1]["reviews"][0]["criteria"][0]["grade"] = "FAIL"
    recount(primary)
    assert module.qualify(reports, RUBRIC, "midweek-pinning", pairs)["status"] == "HOLD"


def test_omitted_trials_and_forged_totals_are_rejected():
    reports, pairs = fixtures()
    reports["midweek-pinning"]["rows"].pop()
    with pytest.raises(ValueError, match="omits or duplicates"):
        module.qualify(reports, RUBRIC, "midweek-pinning", pairs)
    reports, pairs = fixtures()
    reports["midweek-pinning"]["counts"]["baseline"]["procedure"] = {"PASS": 5}
    with pytest.raises(ValueError, match="totals differ"):
        module.qualify(reports, RUBRIC, "midweek-pinning", pairs)
