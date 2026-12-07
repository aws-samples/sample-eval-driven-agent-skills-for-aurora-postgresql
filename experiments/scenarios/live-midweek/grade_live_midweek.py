"""Validate historical engineering reviews for the original three paired trials.

Current rubrics require blind repeated grading through blind_regrade.py; a
single engineering review cannot establish that method.
"""

import argparse
import hashlib
import json
from pathlib import Path

from checks import require
from comparison_checks import ARMS, parity, review_result


def evaluate(batch):
    summary = json.loads((batch / "summary.json").read_text())
    protocol = json.loads((batch / "protocol.json").read_text())
    rubric = json.loads((batch / "spec/rubric.json").read_text())
    require(
        rubric.get("version") == 1,
        "This historical grader supports only the original engineering-review rubric. "
        "Use experiments/scenarios/blind_regrade.py for current blind repeated grading.",
    )
    assignments = protocol["assignments"]
    cycles = summary["cycles"]
    require(len(cycles) == len(assignments) == 6, "Every scheduled trial must be retained.")
    for cycle, expected in zip(cycles, assignments, strict=True):
        require(
            all(cycle[k] == expected[k] for k in ("number", "pair", "arm")), "Assignment changed."
        )
        require(cycle["status"] not in ("PENDING", "RUNNING"), "The schedule is unfinished.")
    trials = []
    for cycle in cycles:
        path = batch / f"cycle-{cycle['number']}"
        agent = Path(cycle["agent_directory"]) if cycle.get("agent_directory") else None
        answer_path = agent / "answer-complete.txt" if agent else None
        answer = answer_path.read_text() if answer_path and answer_path.exists() else ""
        invocation = cycle.get("agent_report", {})
        completed = invocation.get("status") == "COMPLETED" and invocation.get(
            "answer_complete", False
        )
        review_path = path / "review.json"
        if answer:
            require(review_path.exists(), f"Review missing for trial {cycle['number']}.")
            review = json.loads(review_path.read_text())
            require(
                review["answer_sha256"] == hashlib.sha256(answer.encode()).hexdigest(),
                "The reviewed answer changed.",
            )
            result = review_result(review, rubric, answer, completed)
        else:
            review = {
                "criteria": [{"id": c["id"], "grade": "NOT_ASSESSABLE"} for c in rubric["criteria"]]
            }
            result = {"full_pass": False, "passed_criteria": 0, "review_method": rubric["method"]}
        trials.append(
            {
                "number": cycle["number"],
                "pair": cycle["pair"],
                "arm": cycle["arm"],
                "mechanical_status": cycle["status"],
                "invocation_status": invocation.get("status", "NOT_RUN"),
                "answer_complete": completed,
                "elapsed_seconds": invocation.get("elapsed_seconds"),
                "model_turns": invocation.get("model_turns"),
                "tool_calls": invocation.get("tool_calls"),
                "usage": invocation.get("usage"),
                "criteria": {c["id"]: c["grade"] for c in review["criteria"]},
                **result,
            }
        )
    pairs = []
    expected = {}
    if "tool_profile" in protocol:
        expected = {
            "tool_profile": protocol["tool_profile"],
            "disclosed_rubric_sha256": (
                hashlib.sha256((batch / "spec/rubric.json").read_bytes()).hexdigest()
                if protocol["rubric_disclosure"] == "COMPLETE_RUBRIC"
                else None
            ),
        }
    for number in range(1, 4):
        selected = [c for c in cycles if c["pair"] == number]
        try:
            conditions = parity(*(Path(c["agent_directory"]) for c in selected), expected=expected)
            valid = all(c["status"] == "PASS" for c in selected)
        except (RuntimeError, KeyError, OSError) as exc:
            conditions = {"status": "FAIL", "error": str(exc)}
            valid = False
        results = {t["arm"]: t["full_pass"] for t in trials if t["pair"] == number}
        outcome = (
            "INVALID_CONDITIONS"
            if not valid
            else "TIE"
            if results["baseline"] == results["correct_skill"]
            else "CANDIDATE_WIN"
            if results["correct_skill"]
            else "BASELINE_WIN"
        )
        pairs.append({"pair": number, "outcome": outcome, "conditions": conditions})
    arms = {}
    for arm in sorted(ARMS):
        selected = [t for t in trials if t["arm"] == arm]
        arms[arm] = {
            "scheduled": len(selected),
            "completed": sum(t["answer_complete"] for t in selected),
            "full_pass": sum(t["full_pass"] for t in selected),
            "criterion_passes": {
                c["id"]: sum(t["criteria"][c["id"]] == "PASS" for t in selected)
                for c in rubric["criteria"]
            },
        }
    result = {
        "protocol": protocol["comparison_protocol"],
        "method": rubric["method"],
        "valid_pairs": sum(p["outcome"] != "INVALID_CONDITIONS" for p in pairs),
        "arms": arms,
        "pairs": pairs,
        "trials": trials,
        "interpretation_boundary": rubric["decision"],
        "execution_boundary": rubric["execution_boundary"],
    }
    (batch / "evaluation.json").write_text(json.dumps(result, indent=2) + "\n")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("batch", type=Path)
    args = parser.parse_args()
    print(json.dumps(evaluate(args.batch), indent=2))


if __name__ == "__main__":
    main()
