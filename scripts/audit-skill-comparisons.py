#!/usr/bin/env python3
"""Verify all three retained pilots; recommendation quality is not live recovery."""

import argparse
import hashlib
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACK = ROOT / "workshop/skill-study"
sys.path.insert(0, str(PACK))
from qualification import qualify  # noqa: E402

GROUPS = {
    "midweek": ("midweek-pinning", ["midweek-pool", "midweek-leak"]),
    "friday": ("friday-protected", ["friday-permitted", "friday-unknown"]),
    "superbowl": (
        "superbowl-paused",
        ["superbowl-kitchen", "superbowl-unknown", "superbowl-retired"],
    ),
}
SKILLS = {
    "midweek": "experiments/scenarios/live-midweek/comparison/skill/SKILL.md",
    "friday": "experiments/scenarios/skills/friday/SKILL.md",
    "superbowl": "experiments/scenarios/skills/superbowl/SKILL.md",
}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def accepted_rubric_digests(rubric_path):
    """Current digest plus the previous one the lock records for a wording-only change."""
    lock = json.loads((PACK / "lock.json").read_text())
    change = lock.get("rubric_wording_changes", {}).get(str(rubric_path.relative_to(ROOT)))
    return {digest(rubric_path)} | ({change["previous_sha256"]} if change else set())


def audit(reference):
    scenarios = {}
    identities = {}
    for scenario, (primary, contrasts) in GROUPS.items():
        rubric_path = PACK / f"{scenario}-rubric.json"
        rubric = json.loads(rubric_path.read_text())
        reports = {}
        pairs = {primary: 5, **{case: 3 for case in contrasts}}
        for case in pairs:
            suffix = "-raw-comparison.json" if scenario == "friday" else "-comparison.json"
            path = reference / f"{case}{suffix}"
            report = json.loads(path.read_text())
            expected = {
                "case_sha256": digest(PACK / "cases" / f"{case}.json"),
                "skill_sha256": digest(ROOT / SKILLS[scenario]),
            }
            if any(report[key] != value for key, value in expected.items()) or report[
                "rubric_sha256"
            ] not in accepted_rubric_digests(rubric_path):
                raise ValueError(f"{case}: report differs from current case, skill or rubric")
            if report["model_id"] != "global.anthropic.claude-opus-5":
                raise ValueError(f"{case}: investigator model differs from the declared pilot")
            for row in report["rows"]:
                actual = hashlib.sha256(row["answer"].encode()).hexdigest()
                if row["status"] == "COMPLETED" and row["answer_sha256"] != actual:
                    raise ValueError(f"{case}: retained answer hash differs")
            reports[case] = report
            identities[case] = {
                "path": str(path.relative_to(ROOT)),
                "sha256": digest(path),
                "pairs": pairs[case],
                "counts": report["counts"],
            }
        scenarios[scenario] = qualify(reports, rubric, primary, pairs)
    return {
        "status": "PASS_ALL_THREE_WORKSHOP_PILOTS"
        if all(s["status"] == "PASS_WORKSHOP_PILOT" for s in scenarios.values())
        else "HOLD",
        "verified_at": datetime.now(UTC).isoformat(),
        "scope": "Small frozen-evidence authoring pilots. No guarantee per participant, statistical significance, fresh live incident, managed invocation or event rehearsal.",
        "disputes": "No grade is changed. Any possible baseline PASS counts against the skill; only unanimous skill PASS counts in its favor. Compare the maximum possible skill FAIL count with the minimum baseline FAIL count. Deciding uncertainty blocks qualification.",
        "scenarios": scenarios,
        "reports": identities,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference-dir", type=Path, default=PACK / "reference")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    result = audit(args.reference_dir.resolve())
    with args.out.open("x") as stream:
        json.dump(result, stream, indent=2)
        stream.write("\n")
    print(result["status"])
    for scenario, outcome in result["scenarios"].items():
        print(scenario, outcome["status"], outcome["minimum_primary_gains"], outcome["problems"])
    return 0 if result["status"] == "PASS_ALL_THREE_WORKSHOP_PILOTS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
