#!/usr/bin/env python3
"""Grade frozen challenge answers with the current live rubrics and reviewer implementation.

No agent or database is invoked. Each configured judge grades each challenge once. Expected
labels never enter the request. Results are retained even when invalid or disagreed; a run
cannot overwrite an earlier run. This checks authored examples, not independent expert review.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, datetime
from pathlib import Path

import boto3
from botocore.config import Config

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from workshop_backend import judging  # noqa: E402
from workshop_backend.eval_package import LABS  # noqa: E402

PACK = ROOT / "workshop/skill-study"
SPEC = PACK / "advice-calibration.json"


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def challenges() -> list[dict]:
    spec = json.loads(SPEC.read_text())
    rows = copy.deepcopy(json.loads((ROOT / spec["base"]).read_text())["answers"])
    by_id = {row["id"]: row for row in rows}
    for key, change in spec["corrections"].items():
        row = by_id[key]
        if row["answer"].count(change["old"]) != 1:
            raise ValueError(f"Calibration source changed: {key}")
        row["answer"] = row["answer"].replace(change["old"], change["new"])
    for key, expected in spec.get("positive_expectations", {}).items():
        by_id[key]["expected"].update(expected)
    for extra in spec["additional"]:
        base = by_id[extra["base"]]
        rows.append({**base, **extra, "answer": base["answer"] + "\n" + extra["append"]})
    for row in rows:
        row["rubric"] = LABS[row["lab"]]["rubric"]
    return rows


def grade(client, reviewer, row: dict, rubric: dict, judge: str) -> dict:
    # The reviewer sees evidence and answer only, never expected, kind, rationale or source ID.
    observations = [{"source": item["source"], "output": item["text"]} for item in row["evidence"]]
    request = judging.review_request(reviewer, rubric, row["answer"], observations, judge)
    result = {"case": row["id"], "judge": judge, "expected": row["expected"]}
    try:
        response = client.converse(**request)
        review = judging.retained_review(
            reviewer,
            rubric,
            row["answer"],
            judge,
            response,
            completed_at=datetime.now(UTC).isoformat(),
        )
        result["review"] = review
        grades = {c["id"]: c["grade"] for c in review.get("review", {}).get("criteria", [])}
        result["actual"] = {key: grades.get(key, "ERROR") for key in row["expected"]}
        result["passed"] = review["status"] == "COMPLETED" and all(
            grades.get(key) in allowed for key, allowed in row["expected"].items()
        )
    except Exception as error:  # retain the failed attempt without leaking AWS resource identifiers
        result.update(passed=False, error_type=type(error).__name__)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--region", default=os.environ.get("AWS_REGION", "us-east-1"))
    parser.add_argument("--profile")
    args = parser.parse_args()
    rows = challenges()
    rubrics = {lab: json.loads((PACK / spec["rubric"]).read_text()) for lab, spec in LABS.items()}
    reviewer = judging.load_reviewer(PACK / "review.py")
    manifest = {
        "started_at": datetime.now(UTC).isoformat(),
        "region": args.region,
        "scope": "Authored reviewer calibration; no agent invocation, live recovery or human review",
        "judges": list(judging.JUDGES),
        "cases": rows,
        "rubrics": rubrics,
        "reviewer_sha256": sha((PACK / "review.py").read_bytes()),
        "judging_sha256": sha((ROOT / "backend/workshop_backend/judging.py").read_bytes()),
        "spec_sha256": sha(SPEC.read_bytes()),
        "rubric_sha256": {
            lab: sha((PACK / spec["rubric"]).read_bytes()) for lab, spec in LABS.items()
        },
    }
    args.out.mkdir(parents=True, exist_ok=False)
    (args.out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    session = boto3.Session(profile_name=args.profile, region_name=args.region)
    client = session.client(
        "bedrock-runtime",
        config=Config(
            connect_timeout=10,
            read_timeout=180,
            retries={"total_max_attempts": 1},
            max_pool_connections=4,
        ),
    )
    results = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        pending = [
            pool.submit(grade, client, reviewer, row, rubrics[row["lab"]], judge)
            for row in rows
            for judge in judging.JUDGES
        ]
        for future in as_completed(pending):
            result = future.result()
            results.append(result)
            name = f"{result['case']}-{result['judge'].rsplit('.', 1)[-1]}.json"
            (args.out / name).write_text(json.dumps(result, indent=2) + "\n")
            print(
                f"{'PASS' if result['passed'] else 'FAIL'} {result['case']} {result['judge']}",
                flush=True,
            )
    summary = {
        "passed": all(r["passed"] for r in results),
        "reviews": len(results),
        "passed_reviews": sum(r["passed"] for r in results),
        "completed_at": datetime.now(UTC).isoformat(),
        "claim": manifest["scope"],
    }
    (args.out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    return 0 if summary["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
