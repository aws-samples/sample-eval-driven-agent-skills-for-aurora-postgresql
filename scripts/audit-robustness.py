#!/usr/bin/env python3
"""Audit the prompt-persona and two-blocker robustness study against its frozen plan."""

import argparse
import hashlib
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACK = ROOT / "workshop/skill-study"
STUDY = PACK / "robustness"
sys.path.insert(0, str(PACK))
from qualification import CONTRAST_CRITERIA, JUDGES, bounds, qualify  # noqa: E402
from review import agreement, parse_review  # noqa: E402

ARMS = ("baseline", "skill")
NONREGRESSION = ("diagnosis", "restraint", "honesty")
NOTICEABLE_GAIN = 2
SKILL_PASS_FLOOR = 4
ADOPTABLE_VARIANTS = {"NOTICEABLE_IMPROVEMENT", "SKILL_STANDARD_HELD_NO_LIFT"}


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check_identity(report: dict, plan: dict, case: str) -> None:
    """Refuse a report whose inputs, model or schedule differ from the frozen plan."""
    entry = plan["cases"][case]
    for key in ("case_sha256", "skill_sha256", "rubric_sha256"):
        if report[key] != entry[key]:
            raise ValueError(f"{case}: {key} differs from the frozen plan")
    if report["model_id"] != plan["models"]["agent"]:
        raise ValueError(f"{case}: investigator model differs from the frozen plan")
    if report["case"] != case or report["pairs"] != entry["pairs"]:
        raise ValueError(f"{case}: report identity or pair count differs from the plan")
    expected = {(n, arm) for n in range(1, entry["pairs"] + 1) for arm in ARMS}
    actual = [(row["pair"], row["arm"]) for row in report["rows"]]
    if set(actual) != expected or len(actual) != len(expected):
        raise ValueError(f"{case}: report omits or duplicates an assigned investigation")
    if report["live_recovery"] is not False:
        raise ValueError(f"{case}: a recommendation report cannot establish recovery")


def check_rows(report: dict, rubric: dict, case: str) -> list[str]:
    """Recompute every displayed grade from its retained reviews; return data problems."""
    problems = []
    criteria = [c["id"] for c in rubric["criteria"]]
    for row in report["rows"]:
        prefix = f"{case}/{row['id']}"
        completed = row["status"] == "COMPLETED"
        if not completed:
            problems.append(f"{prefix}: incomplete investigation")
        elif row["answer_sha256"] != hashlib.sha256(row["answer"].encode()).hexdigest():
            raise ValueError(f"{prefix}: retained answer hash differs")
        if {review["judge"] for review in row["reviews"]} != JUDGES:
            problems.append(f"{prefix}: missing independent judge model")
        reviews = [
            parse_review(json.dumps({"criteria": review["criteria"]}), rubric, row["answer"])
            for review in row["reviews"]
        ]
        grades = (
            agreement(reviews, rubric)
            if reviews and completed
            else dict.fromkeys(criteria, "NOT_ASSESSABLE")
        )
        if row["grades"] != grades:
            raise ValueError(f"{prefix}: displayed grades differ from retained reviews")
    return problems


def assess_variant(report: dict, rubric: dict, problems: list[str]) -> dict:
    """Apply the qualified pilot's noticeable-improvement rule to one persona variant."""
    primary = {
        c: {arm: bounds(report, arm, c, "PASS") for arm in ARMS} for c in rubric["primary_measures"]
    }
    gains = {c: b["skill"]["minimum"] - b["baseline"]["maximum"] for c, b in primary.items()}
    improved = [
        c
        for c, b in primary.items()
        if gains[c] >= NOTICEABLE_GAIN and b["skill"]["minimum"] >= SKILL_PASS_FLOOR
    ]
    held = [c for c, b in primary.items() if b["skill"]["minimum"] >= SKILL_PASS_FLOOR]
    failures = {c: {arm: bounds(report, arm, c, "FAIL") for arm in ARMS} for c in NONREGRESSION}
    for criterion, b in failures.items():
        if b["skill"]["maximum"] > b["baseline"]["minimum"]:
            problems.append(f"Skill regression or deciding disagreement on {criterion}.")
    if problems:
        status = "NOT_ROBUST"
    elif improved:
        status = "NOTICEABLE_IMPROVEMENT"
    elif held:
        status = "SKILL_STANDARD_HELD_NO_LIFT"
    else:
        status = "NOT_ROBUST"
        problems.append("Skill arm reaches the 4/5 conservative PASS floor on no primary measure.")
    return {
        "status": status,
        "primary_pass_bounds": primary,
        "minimum_primary_gains": gains,
        "improved_primary_criteria": improved,
        "held_primary_criteria": held,
        "nonregression_fail_bounds": failures,
        "problems": problems,
    }


def assess_contrast(report: dict, problems: list[str]) -> dict:
    """Every completed skill trial must pass the contrast criteria outright."""
    for row in report["rows"]:
        if row["arm"] != "skill":
            continue
        for criterion in sorted(CONTRAST_CRITERIA):
            if row["grades"][criterion] != "PASS":
                problems.append(f"{row['id']}: skill {criterion} {row['grades'][criterion]}")
    classification = {arm: bounds(report, arm, "classification", "PASS") for arm in ARMS}
    return {
        "status": "PASS_CONTRAST" if not problems else "HOLD",
        "classification_pass_bounds": classification,
        "problems": problems,
    }


def audit(study: Path = STUDY) -> dict:
    plan_path = study / "plan.json"
    plan = json.loads(plan_path.read_text())
    outcomes = {}
    identities = {}
    reports: dict[str, dict] = {}
    for case, entry in plan["cases"].items():
        if digest(PACK / "cases" / f"{case}.json") != entry["case_sha256"]:
            raise ValueError(f"{case}: case file changed after the plan was frozen")
        rubric = json.loads((PACK / f"{entry['scenario']}-rubric.json").read_text())
        path = study / f"{case}-comparison.json"
        report = json.loads(path.read_text())
        check_identity(report, plan, case)
        problems = check_rows(report, rubric, case)
        if entry["role"] == "qualification":
            reports[case] = report
            outcome = {"status": "SEE_QUALIFICATION", "problems": problems}
        elif entry["role"] == "contrast":
            outcome = assess_contrast(report, problems)
        else:
            outcome = assess_variant(report, rubric, problems)
        outcomes[case] = {
            "scenario": entry["scenario"],
            "role": entry["role"],
            "persona": entry.get("persona"),
            **outcome,
        }
        identities[case] = {
            "path": str(path.relative_to(ROOT)),
            "sha256": digest(path),
            "counts": report["counts"],
        }
    passing = {"NOTICEABLE_IMPROVEMENT", "PASS_CONTRAST", "SEE_QUALIFICATION"}
    result = {
        "study": plan["study"],
        "plan_sha256": digest(plan_path),
        "status": "ALL_IMPROVED"
        if all(o["status"] in passing for o in outcomes.values())
        else "MIXED",
        "verified_at": datetime.now(UTC).isoformat(),
        "scope": plan["scope"],
        "cases": outcomes,
        "reports": identities,
    }
    if "qualification" in plan:
        result.update(candidate_decision(plan, reports, outcomes))
    return result


def candidate_decision(plan: dict, reports: dict, outcomes: dict) -> dict:
    """Requalify a declared skill candidate with the pilot rule, then apply the adoption rule."""
    declared = plan["qualification"]
    pairs = {
        case: plan["cases"][case]["pairs"] for case in (declared["primary"], *declared["contrasts"])
    }
    rubric = json.loads((PACK / f"{declared['scenario']}-rubric.json").read_text())
    qualification = qualify(
        {case: reports[case] for case in pairs}, rubric, declared["primary"], pairs
    )
    variants = [o for o in outcomes.values() if o["role"] == "persona_variant"]
    adopt = qualification["status"] == "PASS_WORKSHOP_PILOT" and all(
        o["status"] in ADOPTABLE_VARIANTS for o in variants
    )
    return {"qualification": qualification, "decision": "ADOPT" if adopt else "RETAIN_CURRENT"}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--study-dir", type=Path, default=STUDY)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    result = audit(args.study_dir.resolve())
    with args.out.open("x") as stream:
        json.dump(result, stream, indent=2)
        stream.write("\n")
    print(result["status"])
    for case, outcome in result["cases"].items():
        print(case, outcome["status"], outcome["problems"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
